"""Exports: the two grade CSVs and one zip with everything needed to redo the analysis elsewhere."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import __version__
from .importer import OPTIONAL_COLUMNS, REQUIRED_COLUMNS
from .models import HumanGrade, Item, JudgeGrade, JudgeRun, Rubric, User

ITEM_COLUMNS = list(REQUIRED_COLUMNS + OPTIONAL_COLUMNS)  # the Import page accepts this file back as it is
HUMAN_COLUMNS = ["external_id", "task_type", "grader", "rubric_id", "score", "comment", "seconds_spent", "created_at"]
JUDGE_COLUMNS = ["run_id", "model", "external_id", "task_type", "rubric_id", "order", "repeat", "score", "rationale",
                 "error", "latency_ms", "raw_response"]
RUN_COLUMNS = ["run_id", "model", "base_url", "task_type", "repeats", "swap", "temperature", "status", "total_calls",
               "done_calls", "failed_calls", "error", "started_at", "finished_at"]


def to_csv(header: list[str], rows) -> str:  # noqa: ANN001
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def human_rows(db: Session) -> list[tuple]:
    q = (select(Item.external_id, Item.task_type, User.username, HumanGrade.rubric_id, HumanGrade.score,
                HumanGrade.comment, HumanGrade.seconds_spent, HumanGrade.created_at)
         .join(Item, HumanGrade.item_id == Item.id).join(User, HumanGrade.grader_id == User.id)
         .order_by(Item.external_id, User.username))
    return [tuple(r) for r in db.execute(q).all()]


def judge_rows(db: Session) -> list[tuple]:
    q = (select(JudgeGrade.run_id, JudgeRun.model, Item.external_id, Item.task_type, JudgeGrade.rubric_id,
                JudgeGrade.order, JudgeGrade.repeat_idx, JudgeGrade.score, JudgeGrade.rationale,
                JudgeGrade.error, JudgeGrade.latency_ms, JudgeGrade.raw_response)
         .join(Item, JudgeGrade.item_id == Item.id).join(JudgeRun, JudgeGrade.run_id == JudgeRun.id)
         .order_by(JudgeGrade.run_id, Item.external_id, JudgeGrade.order, JudgeGrade.repeat_idx))
    return [tuple(r) for r in db.execute(q).all()]


def item_rows(db: Session) -> list[tuple]:
    return [tuple(getattr(i, c) for c in ITEM_COLUMNS)
            for i in db.scalars(select(Item).order_by(Item.task_type, Item.external_id))]


def run_rows(db: Session) -> list[tuple]:
    return [(r.id, r.model, r.base_url, r.task_type or "all", r.repeats, r.swap, r.temperature, r.status,
             r.total_calls, r.done_calls, r.failed_calls, r.error, r.started_at, r.finished_at)
            for r in db.scalars(select(JudgeRun).order_by(JudgeRun.id))]


def rubrics_json(db: Session) -> str:
    rubrics = [{"id": r.id, "task_type": r.task_type, "version": r.version, "name": r.name, "is_active": r.is_active,
                "scale_min": r.scale_min, "scale_max": r.scale_max, "criteria": r.criteria,
                "judge_prompt": r.judge_prompt}
               for r in db.scalars(select(Rubric).order_by(Rubric.task_type, Rubric.version))]
    return json.dumps(rubrics, indent=2, ensure_ascii=False) + "\n"


def full_export(db: Session) -> tuple[str, bytes]:
    """(file name, zip bytes) with items, both kinds of grades, judge runs and every rubric version."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    files = {
        "items.csv": to_csv(ITEM_COLUMNS, item_rows(db)),
        "human_grades.csv": to_csv(HUMAN_COLUMNS, human_rows(db)),
        "judge_grades.csv": to_csv(JUDGE_COLUMNS, judge_rows(db)),
        "judge_runs.csv": to_csv(RUN_COLUMNS, run_rows(db)),
        "rubrics.json": rubrics_json(db),
        "README.txt": (f"GradeBench {__version__} export, made {stamp} UTC.\n\n"
                       "items.csv         every item; the Import page accepts this file back as it is\n"
                       "human_grades.csv  one row per human grade (rubric_id points into rubrics.json)\n"
                       "judge_grades.csv  one row per judge call, with the raw reply\n"
                       "judge_runs.csv    settings and status of every judge run\n"
                       "rubrics.json      every rubric version, including the judge prompt template\n"
                       "No passwords, API keys or session data are included.\n"),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(f"gradebench-export-{stamp}/{name}", text.encode("utf-8"))
    return f"gradebench-export-{stamp}.zip", buf.getvalue()
