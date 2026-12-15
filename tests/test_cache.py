"""The Analytics reports are cached; a change to the data or the settings must never show an old report."""
from gradebench import analytics
from gradebench.db import session_scope
from gradebench.models import HumanGrade
from tests.test_web import grade_all


def test_a_new_grade_is_seen_at_once(admin):
    with session_scope() as db:
        before = analytics.build_task_report(db, "law", None)
    assert before.n_human_graded == 0
    grade_all(admin, lambda html: 3)
    with session_scope() as db:
        after = analytics.build_task_report(db, "law", None)
    assert after.n_human_graded == after.n_items > 0


def test_a_changed_score_is_seen_at_once(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    grade_all(admin, lambda html: 3)
    from tests.conftest import login
    login(admin, "ann", "ann-pass-1")
    grade_all(admin, lambda html: 3)
    with session_scope() as db:
        before = repr(analytics.build_task_report(db, "law", None).human_pairs)
        grade = db.query(HumanGrade).join(HumanGrade.item).filter_by(task_type="law").first()
        grade.score = 5
    with session_scope() as db:
        after = repr(analytics.build_task_report(db, "law", None).human_pairs)
    assert after != before  # the two graders no longer agree on every item

def test_a_cached_report_cannot_be_changed_by_its_reader(admin, monkeypatch):
    grade_all(admin, lambda html: 4)
    with session_scope() as db:
        first = analytics.build_task_report(db, "law", None)
        first.verdict = "edited by a caller"
        first.probes.append({"name": "junk"})
        calls = []
        monkeypatch.setattr(analytics, "_build_task_report", lambda *a, **k: calls.append(1))
        second = analytics.build_task_report(db, "law", None)
    assert calls == []  # served from the cache
    assert second.verdict != "edited by a caller" and {"name": "junk"} not in second.probes


def test_a_changed_setting_builds_a_new_report(admin, monkeypatch):
    grade_all(admin, lambda html: 4)
    with session_scope() as db:
        analytics.build_task_report(db, "law", None)
        calls = []
        real = analytics._build_task_report
        monkeypatch.setattr(analytics, "_build_task_report", lambda *a, **k: calls.append(1) or real(*a, **k))
        monkeypatch.setattr(analytics, "MIN_STABILITY", 0.5)
        analytics.build_task_report(db, "law", None)
    assert calls == [1]
