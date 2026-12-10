"""Grading in a spreadsheet: download your items as CSV, fill in scores, upload the file back.

The sheet holds only what the Grade page shows a grader (no intended tier, no answer writer, no other grades, no
judge). Uploaded scores go through the same checks as the Grade page and are stored the same way, so they count
exactly like grades made in the browser. Time spent is not known for these grades and is left empty.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import assignments
from .models import Assignment, HumanGrade, Item, Rubric, User

COLUMNS = ["item", "task_type", "question", "reference_answer", "candidate_answer", "rubric", "score", "comment"]
MAX_COMMENT = 2000


def sheet_items(db: Session, user: User, task: str | None, order_fn) -> list[Item]:  # noqa: ANN001
    """The user's items not yet graded under the active rubric: shared items first, each part in grading order."""
    ids = assignments.visible_item_ids(db, user.id, task)
    graded = assignments.graded_item_ids(db, user.id)
    shared = set(db.scalars(select(Assignment.item_id).where(Assignment.grader_id == user.id, Assignment.overlap)))
    order = order_fn(user.id, ids)
    todo = [i for i in order if i not in graded]
    todo = [i for i in todo if i in shared] + [i for i in todo if i not in shared]
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(todo)))}
    return [items[i] for i in todo]


def build_sheet(db: Session, user: User, task: str | None, order_fn) -> tuple[str, int]:  # noqa: ANN001
    """(CSV text with a byte order mark so Excel reads it as UTF-8, number of items)."""
    rubrics = {r.task_type: r for r in db.scalars(select(Rubric).where(Rubric.is_active))}
    items = sheet_items(db, user, task, order_fn)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for i in items:
        r = rubrics[i.task_type]
        w.writerow([i.external_id, i.task_type, i.question, i.reference_answer, i.candidate_answer,
                    f"Score {r.scale_min} to {r.scale_max}.\n{r.criteria}", "", ""])
    return "﻿" + buf.getvalue(), len(items)


@dataclass
class SheetResult:
    saved: int = 0        # new grades
    updated: int = 0      # grades that existed with another score or comment
    unchanged: int = 0
    blank: int = 0        # rows with no score yet, left for later
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Excel's plain "CSV (Comma delimited)" saves in the Windows code page instead of UTF-8.
        return data.decode("cp1252", errors="replace")


def _score(raw: str) -> int | None:
    raw = raw.strip()
    try:
        value = float(raw)  # Excel may write 4 as "4.0"
    except ValueError:
        return None
    return int(value) if value.is_integer() else None


def read_sheet(db: Session, user: User, data: bytes) -> SheetResult:
    """Check every filled-in row; save them all only if none has a problem."""
    result = SheetResult()
    text = _decode(data)
    if not text.strip():
        result.errors.append("The file is empty.")
        return result
    first = text.splitlines()[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","  # Excel in some regions saves with ;
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fields = [f.strip().lower() for f in (reader.fieldnames or [])]
    if "item" not in fields or "score" not in fields:
        result.errors.append("This is not a grading sheet: it needs the columns 'item' and 'score'. "
                             "Download a new sheet and type the scores into it.")
        return result
    reader.fieldnames = fields

    rubrics = {r.task_type: r for r in db.scalars(select(Rubric).where(Rubric.is_active))}
    visible = set(assignments.visible_item_ids(db, user.id))
    seen: set[str] = set()
    pending = []
    for n, row in enumerate(reader, start=2):  # row 1 is the header, as Excel numbers it
        ext = (row.get("item") or "").strip()
        raw = (row.get("score") or "").strip()
        comment = (row.get("comment") or "").strip()
        if not ext and not raw:
            continue
        if not raw:
            result.blank += 1
            continue
        where = f"Row {n} ({ext or 'no item'})"
        if ext in seen:
            result.errors.append(f"{where}: this item appears more than once.")
            continue
        seen.add(ext)
        item = db.scalar(select(Item).where(Item.external_id == ext))
        if item is None:
            result.errors.append(f"{where}: no item with this name. Do not change the 'item' column.")
            continue
        if item.id not in visible:
            result.errors.append(f"{where}: this item is not one of yours.")
            continue
        rubric = rubrics.get(item.task_type)
        score = _score(raw)
        if rubric is None:
            result.errors.append(f"{where}: there is no active rubric for {item.task_type}.")
        elif score is None or not rubric.scale_min <= score <= rubric.scale_max:
            result.errors.append(f"{where}: the score must be a whole number from {rubric.scale_min} to "
                                 f"{rubric.scale_max}, not '{raw}'.")
        elif len(comment) > MAX_COMMENT:
            result.errors.append(f"{where}: the comment is longer than {MAX_COMMENT} characters.")
        else:
            pending.append((item, rubric, score, comment))
    if result.errors:
        return result

    for item, rubric, score, comment in pending:
        grade = db.scalar(select(HumanGrade).where(HumanGrade.item_id == item.id, HumanGrade.grader_id == user.id,
                                                   HumanGrade.rubric_id == rubric.id))
        if grade is None:
            db.add(HumanGrade(item_id=item.id, grader_id=user.id, rubric_id=rubric.id, score=score, comment=comment,
                              seconds_spent=None))
            result.saved += 1
        elif (grade.score, grade.comment) == (score, comment):
            result.unchanged += 1
        else:
            grade.score, grade.comment = score, comment
            result.updated += 1
    db.flush()
    return result
