"""Loads the bundled rubrics and sample items into an empty database."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..importer import import_items
from ..judge.prompts import DEFAULT_JUDGE_PROMPT
from ..models import Item, Rubric

log = logging.getLogger(__name__)
SEED_DIR = Path(__file__).parent
SAMPLE_DATASET = SEED_DIR / "sample_300.json"


def seed_rubrics(db: Session) -> int:
    if db.scalar(select(func.count()).select_from(Rubric)):
        return 0
    rubrics = json.loads((SEED_DIR / "rubrics.json").read_text(encoding="utf-8"))
    for r in rubrics:
        db.add(Rubric(judge_prompt=DEFAULT_JUDGE_PROMPT, version=1, is_active=True, **r))
    log.info("Loaded %d default rubrics", len(rubrics))
    return len(rubrics)


def seed_sample_items(db: Session, enabled: bool = True) -> int:
    """Load the 300 bundled items, but only into a database that has no items yet."""
    if db.scalar(select(func.count()).select_from(Item)):
        return 0
    if not enabled:
        log.info("Sample items not loaded because LOAD_SAMPLE_DATA is off. Import your own items on the Import page.")
        return 0
    result = import_items(db, SAMPLE_DATASET.read_bytes(), SAMPLE_DATASET.name)
    if not result.ok:  # the bundled file is tested, so this means someone edited it badly
        raise RuntimeError("Bundled sample dataset is invalid: " + "; ".join(result.errors))
    log.info("Loaded %d sample items", result.created)
    return result.created
