"""Grader assignments: which items each grader is asked to grade.

Overlap items go to every selected grader, so agreement between graders can be measured on them. The other
items are split between the graders, balanced by task type and by quality tier. The tier is used only to keep
the split even; graders never see it. With no assignments at all, every grader sees every item.
"""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import TASK_TYPES, Assignment, HumanGrade, Item, Rubric, User

SEED = 300
DEFAULT_OVERLAP = 30


@dataclass(frozen=True)
class PlanItem:
    id: int
    task_type: str
    tier: str  # "" when the item has no tier


@dataclass
class AssignResult:
    graders: int
    overlap_items: int
    split_items: int
    kept: int  # items a grader had already graded outside the new plan, kept so their work still counts


def _by_tier(items: list[PlanItem], task: str, seed: int) -> list[list[PlanItem]]:
    groups: dict[str, list[PlanItem]] = defaultdict(list)
    for it in sorted(items, key=lambda i: i.id):
        groups[it.tier].append(it)
    out = []
    for tier in sorted(groups):
        group = groups[tier]
        random.Random(f"{seed}-{task}-{tier}").shuffle(group)
        out.append(group)
    return out


def plan(items: list[PlanItem], grader_ids: list[int], overlap: dict[str, int],
         seed: int = SEED) -> list[tuple[int, int, bool]]:
    """Return (item_id, grader_id, is_overlap) for every assignment. Pure and reproducible."""
    graders = sorted(set(grader_ids))
    if not graders:
        return []
    rows: list[tuple[int, int, bool]] = []
    for task in sorted({i.task_type for i in items}):
        groups = _by_tier([i for i in items if i.task_type == task], task, seed)
        # Overlap: take tiers in turn so the shared set has every tier in about equal numbers.
        interleaved, pos = [], 0
        while any(pos < len(g) for g in groups):
            interleaved += [g[pos] for g in groups if pos < len(g)]
            pos += 1
        n_overlap = max(0, min(overlap.get(task, 0), len(interleaved)))
        shared = {i.id for i in interleaved[:n_overlap]}
        rows += [(item_id, g, True) for item_id in sorted(shared) for g in graders]
        # Split: walk tier by tier and deal round-robin, so each grader gets each tier in equal numbers (within one).
        order = graders[:]
        random.Random(f"{seed}-{task}-graders").shuffle(order)
        n = 0
        for group in groups:
            for it in group:
                if it.id not in shared:
                    rows.append((it.id, order[n % len(order)], False))
                    n += 1
    return rows


def has_assignments(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(Assignment)) > 0


def assign(db: Session, grader_ids: list[int], overlap: dict[str, int]) -> AssignResult:
    """Replace all assignments with a new plan. Grades are never touched."""
    items = [PlanItem(i.id, i.task_type, i.quality_tier or "") for i in db.scalars(select(Item))]
    rows = plan(items, grader_ids, overlap)
    planned = {(item_id, g) for item_id, g, _ in rows}
    graded = set(db.execute(select(HumanGrade.item_id, HumanGrade.grader_id)
                            .where(HumanGrade.grader_id.in_(grader_ids))).all())
    kept = sorted(set(map(tuple, graded)) - planned)
    db.execute(delete(Assignment))
    db.add_all([Assignment(item_id=i, grader_id=g, overlap=o) for i, g, o in rows])
    db.add_all([Assignment(item_id=i, grader_id=g, overlap=False) for i, g in kept])
    db.flush()
    return AssignResult(graders=len(set(grader_ids)), overlap_items=len({i for i, _, o in rows if o}),
                        split_items=len({i for i, _, o in rows if not o}), kept=len(kept))


def clear(db: Session) -> int:
    n = db.scalar(select(func.count()).select_from(Assignment))
    db.execute(delete(Assignment))
    return n


def visible_item_ids(db: Session, grader_id: int, task: str | None = None) -> list[int]:
    """Items this grader should grade: their assignments, or every item when nothing is assigned."""
    q = select(Item.id)
    if task:
        q = q.where(Item.task_type == task)
    if has_assignments(db):
        q = q.join(Assignment, Assignment.item_id == Item.id).where(Assignment.grader_id == grader_id)
    return list(db.scalars(q))


def graded_item_ids(db: Session, grader_id: int) -> set[int]:
    """Items this grader has graded under the active rubric of their task type."""
    active = select(Rubric.id).where(Rubric.is_active)
    return set(db.scalars(select(HumanGrade.item_id).where(HumanGrade.grader_id == grader_id,
                                                           HumanGrade.rubric_id.in_(active))))


def progress(db: Session) -> list[dict]:
    """Per grader: items to grade and how many are done, counting only their own items."""
    out = []
    for u in db.scalars(select(User).order_by(User.username)):
        ids = set(visible_item_ids(db, u.id))
        out.append({"username": u.username, "role": u.role, "total": len(ids),
                    "done": len(ids & graded_item_ids(db, u.id))})
    return out


def summary(db: Session) -> list[dict]:
    """Per grader: assigned items per task type, overlap items and graded items, for the admin page."""
    users = {u.id: u for u in db.scalars(select(User))}
    per = defaultdict(lambda: {"tasks": defaultdict(int), "overlap": 0, "total": 0})
    for grader_id, task, is_overlap in db.execute(
            select(Assignment.grader_id, Item.task_type, Assignment.overlap).join(Item)).all():
        row = per[grader_id]
        row["tasks"][task] += 1
        row["overlap"] += is_overlap
        row["total"] += 1
    rows = []
    for gid, row in per.items():
        done = len(set(visible_item_ids(db, gid)) & graded_item_ids(db, gid))
        rows.append({"username": users[gid].username, "role": users[gid].role,
                     "tasks": {t: row["tasks"][t] for t in TASK_TYPES}, "overlap": row["overlap"],
                     "total": row["total"], "done": done})
    return sorted(rows, key=lambda r: r["username"])
