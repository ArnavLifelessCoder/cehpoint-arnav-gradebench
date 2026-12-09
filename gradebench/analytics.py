"""Turns stored grades into the numbers on the Analytics page and in the study report."""
from __future__ import annotations

import itertools
import math
import re
import statistics
from dataclasses import dataclass, field

import numpy as np
from scipy import stats as sps
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import stats
from .models import HumanGrade, Item, JudgeGrade, JudgeRun, Rubric, User

# Decision thresholds (DESIGN.md, "Decision rule").
MAX_KAPPA_GAP = 0.10
MIN_STABILITY = 0.90
BIAS_ALPHA = 0.05


def model_family(model: str) -> str:
    """'gemini-2.5-flash' -> 'gemini', 'meta-llama/llama-3.1-8b' -> 'llama'."""
    name = model.lower().rsplit("/", 1)[-1]
    return re.split(r"[-_:.\d]", name, maxsplit=1)[0] or name


@dataclass
class ItemRow:
    item: Item
    human: dict[str, int]             # grader username -> score
    comments: dict[str, str]
    judge_calls: list[JudgeGrade]

    @property
    def judge_scores(self) -> list[int]:
        return [g.score for g in self.judge_calls if g.score is not None]

    @property
    def judge_median(self) -> float | None:
        s = self.judge_scores
        return statistics.median(s) if s else None

    @property
    def judge_score(self) -> int | None:
        """Median rounded to the nearest score; .5 ties go to the even score (Python round)."""
        m = self.judge_median
        return None if m is None else int(round(m))

    @property
    def human_mean(self) -> float | None:
        return statistics.fmean(self.human.values()) if self.human else None

    def order_median(self, order: str) -> float | None:
        s = [g.score for g in self.judge_calls if g.order == order and g.score is not None]
        return statistics.median(s) if s else None


@dataclass
class TaskReport:
    task_type: str
    labels: list[int]
    n_items: int = 0
    n_human_graded: int = 0
    n_overlap: int = 0
    n_judged: int = 0
    human_pairs: list[dict] = field(default_factory=list)
    judge_vs_human: list[dict] = field(default_factory=list)
    human_kappa: float = math.nan
    judge_kappa: float = math.nan
    gap: float = math.nan
    gap_ci: tuple[float, float] = (math.nan, math.nan)
    fleiss: float = math.nan
    fleiss_n: int = 0
    spearman: float = math.nan
    stability: float = math.nan
    position_flip_rate: float = math.nan
    confusion: list[list[int]] = field(default_factory=list)
    probes: list[dict] = field(default_factory=list)
    verdict: str = "not enough data"
    verdict_reasons: list[str] = field(default_factory=list)
    rubric_version: int | None = None
    other_version_calls: int = 0  # judge calls in this run made with another rubric version, left out


def load_rows(db: Session, task_type: str, run_id: int | None, rubric_id: int | None = None) -> list[ItemRow]:
    """Human and judge grades are limited to rubric_id when given, so grades from another rubric version are not mixed in."""
    items = db.scalars(select(Item).where(Item.task_type == task_type).order_by(Item.id)).all()
    rows = {i.id: ItemRow(i, {}, {}, []) for i in items}
    q = (select(HumanGrade, User.username).join(User, HumanGrade.grader_id == User.id)
         .join(Item, HumanGrade.item_id == Item.id).where(Item.task_type == task_type))
    if rubric_id is not None:
        q = q.where(HumanGrade.rubric_id == rubric_id)
    for g, username in db.execute(q):
        rows[g.item_id].human[username] = g.score
        if g.comment:
            rows[g.item_id].comments[username] = g.comment
    if run_id is not None:
        q = (select(JudgeGrade).join(Item, JudgeGrade.item_id == Item.id)
             .where(JudgeGrade.run_id == run_id, Item.task_type == task_type))
        if rubric_id is not None:
            q = q.where(JudgeGrade.rubric_id == rubric_id)
        for g in db.scalars(q):
            rows[g.item_id].judge_calls.append(g)
    return list(rows.values())


def _pair_kappa(rows: list[ItemRow], a: str, b: str, labels: list[int], judge: bool = False) -> tuple[float, int]:
    xs, ys = [], []
    for r in rows:
        x = r.judge_score if judge and a == "__judge__" else r.human.get(a)
        y = r.human.get(b)
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    return stats.cohen_kappa(xs, ys, labels, "quadratic"), len(xs)


def _mean_kappa(rows: list[ItemRow], pairs: list[tuple[str, str]], labels: list[int], judge: bool) -> float:
    vals = [k for a, b in pairs if not math.isnan(k := _pair_kappa(rows, a, b, labels, judge)[0])]
    return float(np.mean(vals)) if vals else math.nan


def build_task_report(db: Session, task_type: str, run: JudgeRun | None) -> TaskReport:
    rubric = db.scalar(select(Rubric).where(Rubric.task_type == task_type, Rubric.is_active))
    labels = list(range(rubric.scale_min, rubric.scale_max + 1)) if rubric else [1, 2, 3, 4, 5]
    rows = load_rows(db, task_type, run.id if run else None, rubric.id if rubric else None)
    rep = TaskReport(task_type=task_type, labels=labels, n_items=len(rows),
                     rubric_version=rubric.version if rubric else None)
    if run and rubric:
        rep.other_version_calls = db.scalar(
            select(func.count()).select_from(JudgeGrade).join(Item, JudgeGrade.item_id == Item.id)
            .where(JudgeGrade.run_id == run.id, Item.task_type == task_type, JudgeGrade.rubric_id != rubric.id))
    graders = sorted({u for r in rows for u in r.human})
    rep.n_human_graded = sum(1 for r in rows if r.human)
    rep.n_overlap = sum(1 for r in rows if len(r.human) >= 2)
    rep.n_judged = sum(1 for r in rows if r.judge_score is not None)

    human_pairs = list(itertools.combinations(graders, 2))
    for a, b in human_pairs:
        k, n = _pair_kappa(rows, a, b, labels)
        rep.human_pairs.append({"a": a, "b": b, "kappa": k, "n": n})
    judge_pairs = [("__judge__", g) for g in graders]
    for _, g in judge_pairs:
        k, n = _pair_kappa(rows, "__judge__", g, labels, judge=True)
        rep.judge_vs_human.append({"grader": g, "kappa": k, "n": n})

    # Compare judge and humans on the same items: those with 2+ human grades and a judge score.
    shared = [r for r in rows if len(r.human) >= 2 and r.judge_score is not None]
    if human_pairs and shared:
        rep.human_kappa = _mean_kappa(shared, human_pairs, labels, judge=False)
        rep.judge_kappa = _mean_kappa(shared, judge_pairs, labels, judge=True)
        rep.gap = rep.human_kappa - rep.judge_kappa

        def gap_stat(idx: np.ndarray) -> float:
            sample = [shared[i] for i in idx]
            return (_mean_kappa(sample, human_pairs, labels, False)
                    - _mean_kappa(sample, judge_pairs, labels, True))
        rep.gap_ci = stats.bootstrap_ci(gap_stat, len(shared))

    # Fleiss on items graded by every grader.
    if len(graders) >= 2:
        full = [[r.human[g] for g in graders] for r in rows if all(g in r.human for g in graders)]
        rep.fleiss_n = len(full)
        if full:
            rep.fleiss = stats.fleiss_kappa(stats.fleiss_table(full, labels))

    both = [r for r in rows if r.human and r.judge_median is not None]
    if both:
        rep.spearman = stats.spearman([r.judge_median for r in both], [r.human_mean for r in both])[0]
        pairs = [(r.judge_score, s) for r in both for s in r.human.values()]
        rep.confusion = stats.confusion_matrix([p[0] for p in pairs], [p[1] for p in pairs], labels).tolist()

    judged = [r for r in rows if len(r.judge_scores) >= 2]
    if judged:
        rep.stability = sum(len(set(r.judge_scores)) == 1 for r in judged) / len(judged)
    swapped = [r for r in rows if r.order_median("ref_first") is not None and r.order_median("cand_first") is not None]
    if swapped:
        rep.position_flip_rate = sum(r.order_median("ref_first") != r.order_median("cand_first") for r in swapped) / len(swapped)

    rep.probes = bias_probes(both, swapped, run)
    _decide(rep)
    return rep


def bias_probes(both: list[ItemRow], swapped: list[ItemRow], run: JudgeRun | None) -> list[dict]:
    probes: list[dict] = []

    diffs = [r.judge_median - r.human_mean for r in both]
    lengths = [len(r.item.candidate_answer.split()) for r in both]
    rho, p = stats.spearman(lengths, diffs)
    probes.append({"name": "Length", "n": len(both), "effect": rho, "p": p,
                   "meaning": "Spearman rho between answer length (words) and judge minus human score. "
                              "Positive means the judge rewards longer answers more than humans do."})

    pos_p, pos_effect = math.nan, math.nan
    if len(swapped) >= 5:
        a = [r.order_median("ref_first") for r in swapped]
        b = [r.order_median("cand_first") for r in swapped]
        pos_effect = float(np.mean(np.subtract(b, a)))
        if any(x != y for x, y in zip(a, b)):
            pos_p = float(sps.wilcoxon(a, b, zero_method="zsplit").pvalue)
        else:
            pos_p = 1.0
    probes.append({"name": "Position", "n": len(swapped), "effect": pos_effect, "p": pos_p,
                   "meaning": "Mean score with the candidate shown first minus with the reference first "
                              "(paired Wilcoxon). Needs position swap enabled."})

    sp_p, sp_effect, n_own = math.nan, math.nan, 0
    if run is not None:
        family = model_family(run.model)
        own = [d for r, d in zip(both, diffs) if family in r.item.candidate_source.lower()]
        other = [d for r, d in zip(both, diffs) if family not in r.item.candidate_source.lower()]
        n_own = len(own)
        if len(own) >= 5 and len(other) >= 5:
            sp_effect = float(np.mean(own) - np.mean(other))
            sp_p = float(sps.mannwhitneyu(own, other).pvalue)
    probes.append({"name": "Self-preference", "n": n_own, "effect": sp_effect, "p": sp_p,
                   "meaning": "Judge minus human score on answers written by the judge's own model family, "
                              "minus the same on other answers (Mann-Whitney U)."})

    for probe, adj in zip(probes, stats.holm([pr["p"] for pr in probes])):
        probe["p_holm"] = adj
    return probes


def _decide(rep: TaskReport) -> None:
    reasons = []
    if rep.n_overlap < 10 or math.isnan(rep.gap_ci[1]):
        rep.verdict = "not enough data"
        rep.verdict_reasons = [f"Need at least 10 items graded by two or more people and by the judge "
                               f"(have {rep.n_overlap} with 2+ human grades, {rep.n_judged} judged)."]
        return
    agrees = rep.gap_ci[1] < MAX_KAPPA_GAP
    reasons.append(f"Human-human kappa {rep.human_kappa:.2f}, judge-human kappa {rep.judge_kappa:.2f}; "
                   f"gap 95% CI upper bound {rep.gap_ci[1]:.2f} "
                   f"({'below' if agrees else 'not below'} {MAX_KAPPA_GAP}).")
    stable = math.isnan(rep.stability) or rep.stability >= MIN_STABILITY
    if not math.isnan(rep.stability):
        reasons.append(f"Judge gave the same score on every call for {rep.stability:.0%} of items "
                       f"({'meets' if stable else 'below'} {MIN_STABILITY:.0%}).")
    else:
        reasons.append("Stability not measured: run the judge with repeats or position swap.")
    biased = [p["name"] for p in rep.probes if not math.isnan(p["p_holm"]) and p["p_holm"] < BIAS_ALPHA]
    reasons.append(f"Significant bias: {', '.join(biased)}." if biased else "No bias probe significant after Holm correction.")

    if not agrees:
        rep.verdict = "keep humans"
    elif stable and not biased:
        rep.verdict = "judge can replace humans"
    else:
        rep.verdict = "use judge with spot checks"
    rep.verdict_reasons = reasons


def disagreements(db: Session, task_type: str | None, run_id: int, limit: int = 50) -> list[dict]:
    task_types = [task_type] if task_type else [t for (t,) in db.execute(select(Item.task_type).distinct())]
    active = {r.task_type: r.id for r in db.scalars(select(Rubric).where(Rubric.is_active))}
    out = []
    for t in task_types:
        for r in load_rows(db, t, run_id, active.get(t)):
            if r.human and r.judge_median is not None:
                out.append({"row": r, "gap": r.judge_median - r.human_mean})
    out.sort(key=lambda d: abs(d["gap"]), reverse=True)
    return out[:limit]
