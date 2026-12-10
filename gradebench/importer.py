"""Validate and import items from CSV or JSON.

All-or-nothing: if any row fails validation, nothing is written and every
problem is reported with its row number.
"""
from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import HumanGrade, Item, JudgeGrade, TASK_TYPES

REQUIRED_COLUMNS = ("external_id", "task_type", "question", "reference_answer", "candidate_answer")
OPTIONAL_COLUMNS = ("candidate_source", "quality_tier")
MAX_TEXT = 20_000


class ItemIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=100)
    task_type: Literal["law", "tax", "support"]
    question: str = Field(min_length=1, max_length=MAX_TEXT)
    reference_answer: str = Field(min_length=1, max_length=MAX_TEXT)
    candidate_answer: str = Field(min_length=1, max_length=MAX_TEXT)
    candidate_source: str | None = Field(default="unknown", max_length=100)
    quality_tier: str | None = Field(default=None, max_length=20)

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):  # noqa: ANN001
        # Empty CSV cells become None so required fields fail clearly.
        if isinstance(v, str):
            return v.strip() or None
        return v

    @field_validator("candidate_source", mode="after")
    @classmethod
    def _default_source(cls, v):  # noqa: ANN001
        return v or "unknown"

    @field_validator("task_type", mode="before")
    @classmethod
    def _lower(cls, v):  # noqa: ANN001
        return v.lower() if isinstance(v, str) else v


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0  # already present with exactly the same values
    skipped_graded: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _rows_from_bytes(data: bytes, filename: str) -> list[dict]:
    text = data.decode("utf-8-sig")
    name = filename.lower()
    if name.endswith(".json"):
        parsed = json.loads(text)
        rows = parsed.get("items") if isinstance(parsed, dict) else parsed
        if not isinstance(rows, list):
            raise ValueError('JSON must be a list of items or an object with an "items" list.')
        return rows
    if name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"CSV is missing required columns: {', '.join(missing)}.")
        return list(reader)
    raise ValueError("Upload a .csv or .json file.")


def parse_items(data: bytes, filename: str) -> tuple[list[ItemIn], list[str]]:
    try:
        rows = _rows_from_bytes(data, filename)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], [str(exc)]
    if not rows:
        return [], ["The file has no items."]

    items, errors, seen = [], [], set()
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            errors.append(f"Row {i}: expected an object with item fields.")
            continue
        try:
            item = ItemIn.model_validate({k: v for k, v in row.items() if k in REQUIRED_COLUMNS + OPTIONAL_COLUMNS})
        except ValidationError as exc:
            for err in exc.errors():
                loc = ".".join(str(p) for p in err["loc"]) or "row"
                errors.append(f"Row {i}, {loc}: {err['msg']}")
            continue
        if item.external_id in seen:
            errors.append(f"Row {i}: external_id '{item.external_id}' appears more than once in the file.")
            continue
        seen.add(item.external_id)
        items.append(item)
    return items, errors


def import_items(db: Session, data: bytes, filename: str) -> ImportResult:
    result = ImportResult()
    items, result.errors = parse_items(data, filename)
    if result.errors:
        return result

    existing = {i.external_id: i for i in db.scalars(select(Item).where(Item.external_id.in_([x.external_id for x in items])))}
    graded_ids = set()
    if existing:
        ids = [i.id for i in existing.values()]
        graded_ids |= set(db.scalars(select(HumanGrade.item_id).where(HumanGrade.item_id.in_(ids))))
        graded_ids |= set(db.scalars(select(JudgeGrade.item_id).where(JudgeGrade.item_id.in_(ids))))

    for incoming in items:
        current = existing.get(incoming.external_id)
        values = incoming.model_dump()
        if current is None:
            db.add(Item(**values))
            result.created += 1
        elif all(getattr(current, k) == v for k, v in values.items()):
            result.unchanged += 1
        elif current.id in graded_ids:
            # Changing an item after it has grades would make those grades meaningless.
            result.skipped_graded.append(incoming.external_id)
        else:
            for k, v in values.items():
                setattr(current, k, v)
            result.updated += 1
    db.flush()
    return result


def item_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(Item.task_type, func.count()).group_by(Item.task_type)).all()
    counts = {t: 0 for t in TASK_TYPES}
    counts.update({t: n for t, n in rows})
    return counts
