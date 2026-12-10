"""Runs the judge over items: every item x order x repeat, stored one row per call.

A run can be resumed: calls already stored for the run are skipped.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import session_scope
from ..models import Item, JudgeGrade, JudgeRun, Rubric, utcnow
from .client import ChatClient, JudgeError
from .prompts import SYSTEM_PROMPT, parse_verdict, render_prompt

log = logging.getLogger(__name__)

MAX_CONSECUTIVE_FAILURES = 5


def create_run(db: Session, *, model: str, base_url: str, task_type: str | None,
               repeats: int, swap: bool, temperature: float) -> JudgeRun:
    if not 1 <= repeats <= 10:
        raise ValueError("Repeats must be between 1 and 10.")
    if not 0.0 <= temperature <= 2.0:
        raise ValueError("Temperature must be between 0 and 2.")
    q = select(Item.id)
    if task_type:
        q = q.where(Item.task_type == task_type)
    n_items = len(db.scalars(q).all())
    if n_items == 0:
        raise ValueError("There are no items to judge. Import a dataset first.")
    run = JudgeRun(model=model, base_url=base_url, task_type=task_type, repeats=repeats, swap=swap,
                   temperature=temperature, status="queued",
                   total_calls=n_items * repeats * (2 if swap else 1))
    db.add(run)
    db.flush()
    return run


def execute_run(run_id: int, client_factory: Callable[[], ChatClient]) -> None:
    """Runs synchronously. Call from a background thread for the web UI."""
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        run.status, run.error = "running", None
        q = select(Item).order_by(Item.id)
        if run.task_type:
            q = q.where(Item.task_type == run.task_type)
        items = db.scalars(q).all()
        rubrics = {r.task_type: r for r in db.scalars(select(Rubric).where(Rubric.is_active))}
        # On resume, retry calls that failed last time.
        failed = db.scalars(select(JudgeGrade).where(JudgeGrade.run_id == run_id, JudgeGrade.error.is_not(None))).all()
        for g in failed:
            db.delete(g)
        run.done_calls -= len(failed)
        run.failed_calls = 0
        db.flush()
        done = {(g.item_id, g.order, g.repeat_idx)
                for g in db.scalars(select(JudgeGrade).where(JudgeGrade.run_id == run_id))}
        orders = ["ref_first", "cand_first"] if run.swap else ["ref_first"]
        repeats, temperature = run.repeats, run.temperature
        missing_rubric = sorted({i.task_type for i in items} - rubrics.keys())
        if missing_rubric:
            run.status, run.finished_at = "failed", utcnow()
            run.error = f"No active rubric for task type(s): {', '.join(missing_rubric)}."
            return

    try:
        client = client_factory()
    except JudgeError as exc:
        _finish(run_id, "failed", str(exc))
        return

    consecutive_failures = 0
    try:
        for item in items:
            rubric = rubrics[item.task_type]
            for order in orders:
                for rep in range(repeats):
                    if (item.id, order, rep) in done:
                        continue
                    if _is_cancelled(run_id):
                        _finish(run_id, "cancelled", None)
                        return
                    grade = _judge_one(client, item, rubric, order, rep, temperature, run_id)
                    consecutive_failures = consecutive_failures + 1 if grade.error else 0
                    with session_scope() as db:
                        db.add(grade)
                        r = db.get(JudgeRun, run_id)
                        r.done_calls += 1
                        r.failed_calls += 1 if grade.error else 0
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        _finish(run_id, "failed",
                                f"Stopped after {MAX_CONSECUTIVE_FAILURES} failed calls in a row. "
                                f"Last error: {grade.error}. Fix the cause and press Resume.")
                        return
    except JudgeError as exc:  # auth or config problems that no retry will fix
        _finish(run_id, "failed", str(exc))
        return
    except Exception as exc:  # keep the run row honest about crashes
        log.exception("Judge run %s crashed", run_id)
        _finish(run_id, "failed", f"Unexpected error: {exc}")
        return
    finally:
        client.close()
    _finish(run_id, "done", None)


def _judge_one(client: ChatClient, item: Item, rubric: Rubric, order: str, rep: int,
               temperature: float, run_id: int) -> JudgeGrade:
    prompt = render_prompt(rubric.judge_prompt, question=item.question, reference=item.reference_answer,
                           candidate=item.candidate_answer, criteria=rubric.criteria,
                           scale_min=rubric.scale_min, scale_max=rubric.scale_max, order=order)
    grade = JudgeGrade(run_id=run_id, item_id=item.id, rubric_id=rubric.id, order=order, repeat_idx=rep)
    try:
        reply = client.chat(SYSTEM_PROMPT, prompt, temperature)
    except JudgeError as exc:
        if exc.fatal:
            raise
        grade.error = str(exc)
        log.warning("Item %s %s #%d: %s", item.external_id, order, rep, exc)
        return grade
    verdict = parse_verdict(reply.text, rubric.scale_min, rubric.scale_max)
    grade.score, grade.rationale, grade.error = verdict.score, verdict.rationale, verdict.error
    grade.raw_response, grade.latency_ms = reply.text, reply.latency_ms
    if verdict.error:
        log.warning("Item %s %s #%d: %s", item.external_id, order, rep, verdict.error)
    return grade


def active_run_for(db: Session, model: str, base_url: str) -> JudgeRun | None:
    """The queued or running run of this judge, if any. Different judges may run at the same time (each has its
    own provider quota); the same judge may not, because two runs would share one rate limit."""
    return db.scalar(select(JudgeRun).where(JudgeRun.status.in_(["queued", "running"]), JudgeRun.model == model,
                                            JudgeRun.base_url == base_url))


def recover_interrupted_runs(db: Session) -> int:
    """At server start no run can really be running, so mark leftovers as failed and resumable."""
    runs = db.scalars(select(JudgeRun).where(JudgeRun.status.in_(["queued", "running"]))).all()
    for run in runs:
        run.status, run.finished_at = "failed", utcnow()
        run.error = "The server stopped during this run. Press Resume to continue where it left off."
    if runs:
        log.warning("Marked %d interrupted judge run(s) as failed", len(runs))
    return len(runs)


def _is_cancelled(run_id: int) -> bool:
    with session_scope() as db:
        return db.get(JudgeRun, run_id).status == "cancelled"


def _finish(run_id: int, status: str, error: str | None) -> None:
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        run.status, run.error, run.finished_at = status, error, utcnow()
    log.info("Judge run %s finished: %s%s", run_id, status, f" ({error})" if error else "")


def start_in_background(run_id: int, client_factory: Callable[[], ChatClient]) -> threading.Thread:
    t = threading.Thread(target=execute_run, args=(run_id, client_factory), name=f"judge-run-{run_id}", daemon=True)
    t.start()
    return t
