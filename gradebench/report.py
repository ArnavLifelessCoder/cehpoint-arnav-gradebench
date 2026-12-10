"""The study report: every number comes from analytics.py and the database, never typed by hand.

Sections 8 (limitations) and 9 (recommendation) also need the author's own words. Those come from a small
markdown file, `report_notes.md`, which the report reads and shows as the author's text, clearly marked.
"""
from __future__ import annotations

import html
import math
import os
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from markupsafe import Markup
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import __version__, analytics, stats
from .config import Settings
from .importer import item_counts
from .models import TASK_TYPES, Assignment, HumanGrade, Item, JudgeRun, Rubric, User

TIERS = ["strong", "partial", "subtly_wrong", "poor"]
EXAMPLES_PER_TASK = 3
NOTE_SECTIONS = ["Limitations"] + [f"Recommendation: {t}" for t in TASK_TYPES]
NOTES_TEMPLATE = """# Report notes

Write these after reading the numbers in the report. Plain paragraphs and "- " bullet lines are supported.
Lines inside HTML comments are ignored. Do not type numbers from the report here: the report shows them.

## Limitations
<!-- Who graded and their background, how representative the answers are, the coverage of the
     law and tax material, sample size, and why the thresholds are a judgement call. -->

## Recommendation: law
<!-- What Cehpoint should do for law questions, and why. -->

## Recommendation: tax
<!-- What Cehpoint should do for tax questions, and why. -->

## Recommendation: support
<!-- What Cehpoint should do for customer support replies, and why. -->
"""


# ---------- author's notes ----------

def notes_path(settings: Settings) -> Path:
    env = os.environ.get("REPORT_NOTES", "").strip()
    return Path(env) if env else settings.data_dir / "report_notes.md"


def parse_notes(text: str) -> dict[str, str]:
    """Section title -> body text, for the '## ' sections of the notes file. Comments are dropped."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    out: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            out[current] = ""
        elif current is not None:
            out[current] += line + "\n"
    return {k: v.strip() for k, v in out.items()}


def render_notes(body: str) -> Markup:
    """Paragraphs and '- ' bullets to HTML. Everything is escaped, so the notes cannot inject markup."""
    parts, bullets = [], []

    def flush() -> None:
        if bullets:
            parts.append("<ul>" + "".join(f"<li>{html.escape(b)}</li>" for b in bullets) + "</ul>")
            bullets.clear()
    for block in re.split(r"\n\s*\n", body.strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        para = []
        for ln in lines:
            if ln.startswith("- "):
                if para:
                    parts.append(f"<p>{html.escape(' '.join(para))}</p>")
                    para = []
                bullets.append(ln[2:].strip())
            else:
                flush()
                para.append(ln)
        flush()
        if para:
            parts.append(f"<p>{html.escape(' '.join(para))}</p>")
    return Markup("".join(parts))


def load_notes(settings: Settings) -> tuple[dict[str, Markup], Path, bool]:
    """(section -> rendered text or empty, path, whether the file exists)."""
    path = notes_path(settings)
    parsed = parse_notes(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {s: render_notes(parsed[s]) if parsed.get(s) else Markup("") for s in NOTE_SECTIONS}, path, path.is_file()


# ---------- choosing runs ----------

def report_runs(db: Session, run_ids: list[int] | None = None) -> list[JudgeRun]:
    """The given runs, or for each judge model its latest finished run (else its latest run with results)."""
    if run_ids:
        runs = [db.get(JudgeRun, i) for i in run_ids]
        return [r for r in runs if r is not None and r.done_calls > 0]
    chosen: dict[str, JudgeRun] = {}
    for run in db.scalars(select(JudgeRun).where(JudgeRun.done_calls > 0).order_by(JudgeRun.id.desc())):
        best = chosen.get(run.model)
        if best is None or (best.status != "done" and run.status == "done"):
            chosen[run.model] = run
    return sorted(chosen.values(), key=lambda r: r.id)


# ---------- plain words ----------

def fmt(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{digits}f}"


_DIRECTION = {
    "Length": ("gives longer answers higher scores than the humans do",
               "gives longer answers lower scores than the humans do"),
    "Position": ("scores higher when the candidate answer is shown before the reference",
                 "scores lower when the candidate answer is shown before the reference"),
    "Self-preference": ("scores answers from its own model family higher, relative to the humans, than other answers",
                        "scores answers from its own model family lower, relative to the humans, than other answers"),
}


def probe_sentence(probe: dict) -> str:
    name, effect, p = probe["name"], probe["effect"], probe["p_holm"]
    if math.isnan(p) or math.isnan(effect):
        if name == "Self-preference" and probe.get("family"):
            return (f"Self-preference: not tested. The judge family is {probe['family']}; {probe['n']} graded answers "
                    f"come from that family and {probe.get('n_other', 0)} from others, and the test needs at least "
                    f"{analytics.MIN_PROBE_GROUP} on each side.")
        return f"{name}: not tested on these items ({probe['n']} usable)."
    detail = f"effect {effect:+.2f}, p = {p:.3f} after Holm correction, {probe['n']} items"
    if p < analytics.BIAS_ALPHA:
        up, down = _DIRECTION[name]
        return f"{name}: significant. The judge {up if effect > 0 else down} ({detail})."
    return f"{name}: no significant effect ({detail})."


# ---------- the report ----------

@dataclass
class JudgeColumn:
    run: JudgeRun
    family: str
    host: str
    reports: dict[str, analytics.TaskReport] = field(default_factory=dict)
    examples: dict[str, list[dict]] = field(default_factory=dict)


def _tier_table(db: Session, task: str, rubric_id: int | None, columns: list[JudgeColumn]) -> dict:
    """Mean human score and mean judge score by intended quality tier, with a plain check of the ranking."""
    human_rows = analytics.load_rows(db, task, None, rubric_id)
    judge_rows = {c.run.id: {r.item.id: r for r in analytics.load_rows(db, task, c.run.id, rubric_id)} for c in columns}
    table = []
    for tier in TIERS:
        rows = [r for r in human_rows if r.item.quality_tier == tier]
        if not rows:
            continue
        hm = [r.human_mean for r in rows if r.human]
        entry = {"tier": tier, "n": len(rows), "n_human": len(hm),
                 "human": statistics.fmean(hm) if hm else math.nan, "judges": {}}
        for c in columns:
            jm = [judge_rows[c.run.id][r.item.id].judge_median for r in rows
                  if judge_rows[c.run.id][r.item.id].judge_median is not None]
            entry["judges"][c.run.id] = statistics.fmean(jm) if jm else math.nan
        table.append(entry)

    def ranks(values: dict[str, float]) -> str | None:
        need = [values.get(t, math.nan) for t in ("strong", "partial", "poor")]
        if any(math.isnan(v) for v in need):
            return None
        return "yes" if need[0] > need[1] > need[2] else "no"

    checks = [("Humans", ranks({e["tier"]: e["human"] for e in table}))]
    misses = []
    for c in columns:
        checks.append((f"Judge {c.run.model} (run #{c.run.id})", ranks({e["tier"]: e["judges"][c.run.id] for e in table})))
        gaps = [(abs(e["judges"][c.run.id] - e["human"]), e["tier"], e["judges"][c.run.id] - e["human"])
                for e in table if not math.isnan(e["judges"][c.run.id]) and not math.isnan(e["human"])]
        if gaps:
            _, tier, diff = max(gaps)
            misses.append({"run": c.run, "tier": tier, "diff": diff})
    return {"rows": table, "checks": checks, "misses": misses}


def _examples(db: Session, task: str, run: JudgeRun) -> list[dict]:
    """The biggest disagreements, preferring items where the humans agree with each other."""
    picked = analytics.disagreements(db, task, run.id, limit=EXAMPLES_PER_TASK, humans_agree=True)
    if len(picked) < EXAMPLES_PER_TASK:
        seen = {d["row"].item.id for d in picked}
        more = [d for d in analytics.disagreements(db, task, run.id, limit=EXAMPLES_PER_TASK * 3)
                if d["row"].item.id not in seen and d["gap"] != 0]
        picked += more[:EXAMPLES_PER_TASK - len(picked)]
    for d in picked:
        r = d["row"]
        scored = [g for g in r.judge_calls if g.score is not None and g.rationale]
        # The rationale of the call whose score is closest to the judge's median stands for the judge.
        d["rationale"] = min(scored, key=lambda g: abs(g.score - r.judge_median)).rationale if scored else ""
        d["humans_agree"] = len(r.human) >= 2 and len(set(r.human.values())) == 1
    return picked


def build_report(db: Session, settings: Settings, run_ids: list[int] | None = None) -> dict:
    runs = report_runs(db, run_ids)
    rubrics = {r.task_type: r for r in db.scalars(select(Rubric).where(Rubric.is_active))}
    columns = [JudgeColumn(run, analytics.model_family(run.model), urlparse(run.base_url).netloc or run.base_url)
               for run in runs]
    for c in columns:
        for task in TASK_TYPES:
            c.reports[task] = analytics.build_task_report(db, task, c.run, kappa_cis=True)
            c.examples[task] = _examples(db, task, c.run)
    human_only = {t: analytics.build_task_report(db, t, None) for t in TASK_TYPES}

    # Data section.
    counts = item_counts(db)
    sources = defaultdict(Counter)
    tiers = defaultdict(Counter)
    for task, source, tier in db.execute(select(Item.task_type, Item.candidate_source, Item.quality_tier)):
        sources[task][source] += 1
        tiers[task][tier or "none"] += 1
    graded = defaultdict(Counter)
    for username, task in db.execute(
            select(User.username, Item.task_type).select_from(HumanGrade)
            .join(User, HumanGrade.grader_id == User.id).join(Item, HumanGrade.item_id == Item.id)
            .join(Rubric, HumanGrade.rubric_id == Rubric.id).where(Rubric.is_active)):
        graded[username][task] += 1
    assigned_overlap = dict(db.execute(
        select(Item.task_type, func.count(func.distinct(Assignment.item_id))).join(Item, Assignment.item_id == Item.id)
        .where(Assignment.overlap).group_by(Item.task_type)).all())

    notes, notes_file, notes_exist = load_notes(settings)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "version": __version__,
        "columns": columns,
        "task_types": TASK_TYPES,
        "rubrics": rubrics,
        "human_only": human_only,
        "counts": counts,
        "total_items": sum(counts.values()),
        "sources": {t: sources[t].most_common() for t in TASK_TYPES},
        "tiers": {t: [(k, tiers[t][k]) for k in TIERS + ["none"] if tiers[t][k]] for t in TASK_TYPES},
        "graders": sorted(((u, dict(c), sum(c.values())) for u, c in graded.items()), key=lambda g: g[0]),
        "assigned_overlap": assigned_overlap,
        "tier_tables": {t: _tier_table(db, t, rubrics[t].id if t in rubrics else None, columns) for t in TASK_TYPES},
        "thresholds": {"gap": analytics.MAX_KAPPA_GAP, "stability": analytics.MIN_STABILITY,
                       "alpha": analytics.BIAS_ALPHA, "probe_group": analytics.MIN_PROBE_GROUP},
        "n_boot": stats.N_BOOT,
        "model_written_share": _model_written_share(sources),
        "notes": notes, "notes_file": notes_file, "notes_exist": notes_exist,
        "probe_sentence": probe_sentence, "fmt": fmt,
    }


def render_standalone(env, r: dict) -> str:  # noqa: ANN001
    """The report as one HTML file: the app's stylesheet inlined, no links to outside files."""
    css = (Path(__file__).parent / "static" / "style.css").read_text(encoding="utf-8")
    return env.get_template("report_standalone.html").render(r=r, css=Markup(css))


def is_person_written(source: str) -> bool:
    """'human-author' in the bundled dataset, 'seed-handwritten' in the small test set."""
    return source.lower().startswith("human") or "handwritten" in source.lower()


def _model_written_share(sources: dict) -> tuple[int, int]:
    total = sum(sum(c.values()) for c in sources.values())
    human = sum(n for c in sources.values() for src, n in c.items() if is_person_written(src))
    return total - human, total
