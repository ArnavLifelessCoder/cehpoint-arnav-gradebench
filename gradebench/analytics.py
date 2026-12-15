"""Turns stored grades into the numbers on the Analytics page and in the study report."""
from __future__ import annotations

import copy
import itertools
import math
import re
import statistics
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from scipy import stats as sps
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import stats
from .models import TASK_TYPES, HumanGrade, Item, JudgeGrade, JudgeRun, Rubric, User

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
    human_kappa_ci: tuple[float, float] = (math.nan, math.nan)  # only filled with kappa_cis=True (study report)
    judge_kappa_ci: tuple[float, float] = (math.nan, math.nan)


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


def gap_statistic(rows: list[ItemRow], human_pairs: list[tuple[str, str]], judge_pairs: list[tuple[str, str]],
                  labels: list[int]) -> Callable[[np.ndarray], float]:
    """Mean human-human kappa minus mean judge-human kappa on a resample of rows, for the bootstrap.

    Gives the same value as _mean_kappa(sample, human_pairs) - _mean_kappa(sample, judge_pairs) on
    [rows[i] for i in idx], but every score is looked up once, up front, as an array of label positions, so
    one resample costs a few array operations instead of rebuilding lists and judge medians 2,000 times.
    """
    human, judge = kappa_statistic(rows, human_pairs, labels), kappa_statistic(rows, judge_pairs, labels)
    return lambda idx: human(idx) - judge(idx)


def kappa_statistic(rows: list[ItemRow], pairs: list[tuple[str, str]],
                    labels: list[int]) -> Callable[[np.ndarray], float]:
    """Mean quadratic weighted kappa over pairs on a resample of rows (see gap_statistic)."""
    missing = -1
    position = {lab: i for i, lab in enumerate(labels)}
    raters = {g for pair in pairs for g in pair}
    codes = {g: np.array([position[r.judge_score] if r.judge_score is not None else missing for r in rows]
                         if g == "__judge__" else
                         [position[r.human[g]] if g in r.human else missing for r in rows], dtype=np.int64)
             for g in raters}
    def kappa(x: np.ndarray, y: np.ndarray) -> float:
        """Quadratic weighted kappa, the same value as stats.cohen_kappa(..., "quadratic").

        With weights (i - j)^2 the observed disagreement is sum((x - y)^2) and the chance disagreement
        sum_ij row_i * col_j * (i - j)^2 / n works out to sum(x^2) + sum(y^2) - 2 * sum(x) * sum(y) / n.
        The (k - 1)^2 scaling cancels, so no k x k table is needed.
        """
        keep = (x != missing) & (y != missing)
        n = int(keep.sum())
        if n == 0:
            return math.nan
        xs, ys = x[keep].astype(float), y[keep].astype(float)
        sx, sy = xs.sum(), ys.sum()
        chance = (xs @ xs) + (ys @ ys) - 2 * sx * sy / n
        if chance <= 1e-12 * n:  # both raters gave one score each: undefined, as in stats.cohen_kappa
            return math.nan
        diff = xs - ys
        return float(1 - (diff @ diff) / chance)

    def mean_kappa(idx: np.ndarray) -> float:
        vals = [v for a, b in pairs if not math.isnan(v := kappa(codes[a][idx], codes[b][idx]))]
        return float(np.mean(vals)) if vals else math.nan

    return mean_kappa


# ---------- cache ----------
# A report takes about a second of bootstrap work, far longer on a small server. It depends only on the data
# and the settings, so it is kept and reused until either changes. The key holds the database, a fingerprint of
# every table a report reads, and every decision setting, so a stale report cannot be shown.
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 128

_FINGERPRINT_SQL = text("""select
  (select count(*) || ':' || coalesce(max(id), 0) || ':' || coalesce(sum(id * score + rubric_id * 7 + grader_id * 13), 0) from human_grades),
  (select count(*) || ':' || coalesce(max(id), 0) || ':' || coalesce(sum(id * coalesce(score, 0) + rubric_id * 7 + length("order")), 0) from judge_grades),
  (select count(*) || ':' || coalesce(max(id), 0) || ':' || coalesce(sum(id * (length(candidate_answer) + length(coalesce(candidate_source, '')) + length(task_type))), 0) from items),
  (select count(*) || ':' || coalesce(sum(id * (is_active + 1) + scale_min * 3 + scale_max * 5 + version), 0) from rubrics),
  (select count(*) || ':' || coalesce(sum(id * done_calls + length(model)), 0) from judge_runs),
  (select count(*) || ':' || coalesce(sum(id * length(username)), 0) from users)""")


def data_fingerprint(db: Session) -> tuple:
    return (str(db.get_bind().url),) + tuple(db.execute(_FINGERPRINT_SQL).one())


def _settings_key() -> tuple:
    return tuple((name, value) for module in (globals(), vars(stats)) for name, value in sorted(module.items())
                 if name.isupper() and isinstance(value, (int, float)))


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def build_task_report(db: Session, task_type: str, run: JudgeRun | None,
                      item_ids: set[int] | None = None, kappa_cis: bool = False) -> TaskReport:
    """Agreement report for one task type. With item_ids, only those items count (used to compare judges).
    Served from the cache when nothing it depends on has changed."""
    key = (data_fingerprint(db), _settings_key(), task_type, run.id if run else None,
           frozenset(item_ids) if item_ids is not None else None, kappa_cis)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return copy.deepcopy(hit)
    rep = _build_task_report(db, task_type, run, item_ids, kappa_cis)
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = copy.deepcopy(rep)
    return rep


def warm_cache(db: Session) -> None:
    """Build the reports the Analytics page shows first: every finished run, and the two latest runs compared."""
    runs = db.scalars(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id.desc())).all()
    for run in runs:
        for task in TASK_TYPES:
            build_task_report(db, task, run)
    if len(runs) >= 2:
        compare_runs(db, runs[0], runs[1])


def _build_task_report(db: Session, task_type: str, run: JudgeRun | None,
                       item_ids: set[int] | None = None, kappa_cis: bool = False) -> TaskReport:
    rubric = db.scalar(select(Rubric).where(Rubric.task_type == task_type, Rubric.is_active))
    labels = list(range(rubric.scale_min, rubric.scale_max + 1)) if rubric else [1, 2, 3, 4, 5]
    rows = load_rows(db, task_type, run.id if run else None, rubric.id if rubric else None)
    if item_ids is not None:
        rows = [r for r in rows if r.item.id in item_ids]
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

        rep.gap_ci = stats.bootstrap_ci(gap_statistic(shared, human_pairs, judge_pairs, labels), len(shared))
        if kappa_cis:
            rep.human_kappa_ci = stats.bootstrap_ci(kappa_statistic(shared, human_pairs, labels), len(shared))
            rep.judge_kappa_ci = stats.bootstrap_ci(kappa_statistic(shared, judge_pairs, labels), len(shared))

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


MIN_PROBE_GROUP = 5  # fewest items on each side before the self-preference test is run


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

    sp_p, sp_effect, n_own, n_other, family = math.nan, math.nan, 0, 0, None
    if run is not None:
        # Exact family match: a substring test would let a judge called "o3" match every source with an "o".
        family = model_family(run.model)
        own = [d for r, d in zip(both, diffs) if model_family(r.item.candidate_source) == family]
        other = [d for r, d in zip(both, diffs) if model_family(r.item.candidate_source) != family]
        n_own, n_other = len(own), len(other)
        if n_own >= MIN_PROBE_GROUP and n_other >= MIN_PROBE_GROUP:
            sp_effect = float(np.mean(own) - np.mean(other))
            sp_p = float(sps.mannwhitneyu(own, other).pvalue)
    probes.append({"name": "Self-preference", "n": n_own, "n_other": n_other, "family": family,
                   "effect": sp_effect, "p": sp_p,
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


def disagreements(db: Session, task_type: str | None, run_id: int, limit: int = 50,
                  direction: str | None = None, humans_agree: bool = False) -> list[dict]:
    """Items sorted by |judge median - human mean|.

    direction "higher" keeps items the judge scored above the humans, "lower" below. humans_agree keeps items
    that two or more graders gave the same score: there the judge is most clearly the one that is off.
    """
    task_types = [task_type] if task_type else [t for (t,) in db.execute(select(Item.task_type).distinct())]
    active = {r.task_type: r.id for r in db.scalars(select(Rubric).where(Rubric.is_active))}
    out = []
    for t in task_types:
        for r in load_rows(db, t, run_id, active.get(t)):
            if not r.human or r.judge_median is None:
                continue
            gap = r.judge_median - r.human_mean
            if direction == "higher" and gap <= 0 or direction == "lower" and gap >= 0:
                continue
            if humans_agree and (len(r.human) < 2 or len(set(r.human.values())) != 1):
                continue
            out.append({"row": r, "gap": gap})
    out.sort(key=lambda d: abs(d["gap"]), reverse=True)
    return out[:limit]


def judged_item_ids(db: Session, run_id: int, task_type: str) -> set[int]:
    """Items with at least one scored judge call in this run under the active rubric of the task type."""
    rubric = db.scalar(select(Rubric).where(Rubric.task_type == task_type, Rubric.is_active))
    if rubric is None:
        return set()
    return set(db.scalars(select(JudgeGrade.item_id).where(
        JudgeGrade.run_id == run_id, JudgeGrade.rubric_id == rubric.id, JudgeGrade.score.is_not(None))))


def compare_runs(db: Session, run_a: JudgeRun, run_b: JudgeRun) -> list[dict]:
    """Per task type, both judges' reports on only the items both runs judged, so the numbers are comparable."""
    out = []
    for task in TASK_TYPES:
        common = judged_item_ids(db, run_a.id, task) & judged_item_ids(db, run_b.id, task)
        out.append({"task_type": task, "n_common": len(common),
                    "a": build_task_report(db, task, run_a, common) if common else None,
                    "b": build_task_report(db, task, run_b, common) if common else None})
    return out
