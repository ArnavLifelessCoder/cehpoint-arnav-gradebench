"""Tests for model families, the self-preference probe and comparing two judge runs."""
import json
import math
import re

import pytest

from gradebench import analytics
from gradebench.analytics import ItemRow, bias_probes, model_family
from gradebench.models import Item, JudgeGrade, JudgeRun
from tests.conftest import login
from tests.test_web import grade_all


@pytest.mark.parametrize("model, family", [
    ("gemini-2.5-flash", "gemini"),            # generator A and the Day 1 judge
    ("openai/gpt-oss-120b", "gpt"),            # generator B on Groq
    ("human-author", "human"),                 # the author's hand-written answers
    ("llama-3.3-70b-versatile", "llama"),
    ("meta-llama/llama-3.1-8b-instruct", "llama"),
    ("llama3.1:8b", "llama"),                  # Ollama style
    ("gpt-4o-mini", "gpt"),
    ("o3-mini", "o"),
])
def test_model_family_on_real_model_ids(model, family):
    assert model_family(model) == family


def _row(source, judge, human):
    item = Item(external_id=source, task_type="law", question="q", reference_answer="r",
                candidate_answer="word " * 20, candidate_source=source)
    return ItemRow(item, {"ann": human}, {}, [JudgeGrade(order="ref_first", repeat_idx=0, score=judge)])


def test_self_preference_matches_the_family_exactly():
    # Gemini judge scores gemini answers 2 points above the humans and gpt answers at the human score.
    rows = [_row("gemini-2.5-flash", 5, 3) for _ in range(6)] + [_row("openai/gpt-oss-120b", 3, 3) for _ in range(6)]
    probe = next(p for p in bias_probes(rows, [], JudgeRun(model="gemini-2.5-flash"))
                 if p["name"] == "Self-preference")
    assert (probe["family"], probe["n"], probe["n_other"]) == ("gemini", 6, 6)
    assert probe["effect"] == pytest.approx(2.0) and probe["p"] < 0.05

    # A judge from a family with no answers in the set matches nothing, not every source containing an "o".
    probe = next(p for p in bias_probes(rows + [_row("human-author", 3, 3)], [], JudgeRun(model="o3-mini"))
                 if p["name"] == "Self-preference")
    assert (probe["family"], probe["n"], probe["n_other"]) == ("o", 0, 13)
    assert probe["effect"] != probe["effect"]  # not tested: NaN


def test_compare_two_judges_on_the_same_items(admin, settings):
    (settings.data_dir / "judges.json").write_text(json.dumps(
        [{"name": "second", "base_url": "http://other.test/v1", "model": "llama-test", "rpm": 0}]), encoding="utf-8")
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    grade_all(admin, lambda html: 3)
    login(admin, "ann", "ann-pass-1")
    grade_all(admin, lambda html: 3)
    login(admin, "lead", "lead-pass-1")

    first = admin.post("/judge", data={"profile": "default", "repeats": 1, "swap": "true"}, follow_redirects=False)
    second = admin.post("/judge", data={"profile": "second", "task_type": "law", "repeats": 1}, follow_redirects=False)
    a = int(re.search(r"/judge/(\d+)", first.headers["location"]).group(1))
    b = int(re.search(r"/judge/(\d+)", second.headers["location"]).group(1))

    page = admin.get(f"/analytics?run_id={a}&compare_id={b}").text
    assert f"Compare judges: #{a} gemini-test and #{b} llama-test" in page
    law = page.split("<h3>Law</h3>")[1].split("<h3>Tax</h3>")[0]
    assert "4 (4 with 2+ human grades)" in law
    # Neither judge's family wrote any of the answers, so self-preference says why it was not tested.
    assert "Not tested: no answers in this data were written by the gemini family." in law
    assert "Not tested: no answers in this data were written by the llama family." in law
    tax = page.split("<h3>Tax</h3>")[1].split("<h3>Support</h3>")[0]
    assert "No tax item was scored by both runs" in tax  # run b only judged law
    assert "Compare judges" not in admin.get(f"/analytics?run_id={a}").text
    assert "Compare judges" not in admin.get(f"/analytics?run_id={a}&compare_id={a}").text


def test_compare_counts_only_items_both_runs_scored(admin):
    admin.post("/judge", data={"profile": "default", "task_type": "law", "repeats": 1})
    admin.post("/judge", data={"profile": "default", "task_type": "law", "repeats": 1})
    from gradebench.db import session_scope
    with session_scope() as db:
        run_a, run_b = db.query(JudgeRun).order_by(JudgeRun.id).all()
        failed = db.query(JudgeGrade).filter(JudgeGrade.run_id == run_b.id).first()
        failed.score, failed.error = None, "parse error"
        comparison = analytics.compare_runs(db, run_a, run_b)
    law = next(c for c in comparison if c["task_type"] == "law")
    assert law["n_common"] == 3 and law["a"].n_items == law["b"].n_items == 3


def _graded_and_judged(admin):
    """Two graders: lead gives every item 2, ann alternates 2 and 5, so half the items have agreeing humans."""
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    grade_all(admin, lambda html: 2)
    login(admin, "ann", "ann-pass-1")
    turn = iter(range(1000))
    grade_all(admin, lambda html: 2 if next(turn) % 2 == 0 else 5)
    login(admin, "lead", "lead-pass-1")
    r = admin.post("/judge", data={"profile": "default", "repeats": 2, "swap": "true"}, follow_redirects=False)
    return int(re.search(r"/judge/(\d+)", r.headers["location"]).group(1))


def test_disagreement_filters(admin):
    run_id = _graded_and_judged(admin)
    from gradebench.db import session_scope
    with session_scope() as db:
        everything = analytics.disagreements(db, None, run_id)
        higher = analytics.disagreements(db, None, run_id, direction="higher")
        lower = analytics.disagreements(db, None, run_id, direction="lower")
        agree = analytics.disagreements(db, None, run_id, humans_agree=True)
        both = analytics.disagreements(db, None, run_id, direction="higher", humans_agree=True)
        assert higher and all(d["gap"] > 0 for d in higher)
        assert all(d["gap"] < 0 for d in lower)
        assert len(higher) + len(lower) == sum(d["gap"] != 0 for d in everything)
        assert 0 < len(agree) < len(everything)
        assert all(len(set(d["row"].human.values())) == 1 and len(d["row"].human) >= 2 for d in agree)
        assert {d["row"].item.id for d in both} == {d["row"].item.id for d in higher} & {d["row"].item.id for d in agree}

    page = admin.get(f"/disagreements?run_id={run_id}&direction=higher&agree=1").text
    assert 'value="higher" selected' in page and 'name="agree" value="1" checked' in page
    assert page.count('<details class="panel"') == len(both)
    assert "only items that two or more graders scored the same" in page
    # With no human grades at all, the page says so instead of blaming the filters.
    login(admin, "lead", "lead-pass-1")
    with session_scope() as db:
        from gradebench.models import HumanGrade
        db.query(HumanGrade).delete()
    page = admin.get(f"/disagreements?run_id={run_id}&direction=higher&agree=1").text
    assert "No item has both a human grade and a judge score yet" in page and "No item matches" not in page
    # An unknown direction is ignored rather than failing.
    assert admin.get(f"/disagreements?run_id={run_id}&direction=sideways").status_code == 200


def test_disagreement_filters_with_no_match_offer_to_clear(admin):
    run_id = _graded_and_judged(admin)
    from gradebench.db import session_scope
    with session_scope() as db:  # make every judge score the top of the scale, so nothing is "lower"
        for g in db.query(JudgeGrade).filter(JudgeGrade.run_id == run_id):
            g.score = 5
    page = admin.get(f"/disagreements?run_id={run_id}&direction=lower").text
    assert "No item matches these filters" in page and "Clear the filters" in page


def test_judge_item_page_shows_exact_prompts_and_raw_replies(admin):
    run_id = _graded_and_judged(admin)
    from gradebench.db import session_scope
    from gradebench.judge.prompts import SYSTEM_PROMPT, render_prompt
    from gradebench.models import Rubric
    with session_scope() as db:
        grade = db.query(JudgeGrade).filter(JudgeGrade.run_id == run_id).first()
        item, rubric = db.get(Item, grade.item_id), db.get(Rubric, grade.rubric_id)
        item_id, external_id = item.id, item.external_id
        expected = {order: render_prompt(rubric.judge_prompt, question=item.question,
                                         reference=item.reference_answer, candidate=item.candidate_answer,
                                         criteria=rubric.criteria, scale_min=rubric.scale_min,
                                         scale_max=rubric.scale_max, order=order)
                    for order in ("ref_first", "cand_first")}
        calls = db.query(JudgeGrade).filter(JudgeGrade.run_id == run_id, JudgeGrade.item_id == item_id).all()
        failed = calls[0]
        replies = [g.raw_response for g in calls if g.id != failed.id]
        failed.score, failed.raw_response, failed.error = None, "", "Timed out after 60 s"

    page = admin.get(f"/judge/{run_id}/items/{item_id}").text
    from markupsafe import escape
    assert expected["ref_first"] != expected["cand_first"]
    for prompt in expected.values():
        assert escape(prompt) in page
    assert escape(SYSTEM_PROMPT) in page
    assert len(replies) == 3 and all(r and escape(r) in page for r in replies)
    assert "Timed out after 60 s" in page and "(no reply received)" in page
    assert "HUMAN-COMMENT" in page and "Reference first" in page and "Candidate first" in page

    assert f'href="/judge/{run_id}/items/{item_id}"' in admin.get(f"/disagreements?run_id={run_id}").text
    assert admin.get(f"/judge/{run_id}/items/999999").status_code == 404
    assert admin.get(f"/judge/999999/items/{item_id}").status_code == 404
    login(admin, "ann", "ann-pass-1")
    assert admin.get(f"/judge/{run_id}/items/{item_id}").status_code == 403
    assert external_id


def test_fast_gap_statistic_equals_the_plain_definition():
    """The bootstrap uses an array version of the gap; it must give the same number on every resample."""
    import numpy as np
    rng = np.random.default_rng(7)
    rows = []
    for n in range(60):
        human = {g: int(rng.integers(1, 6)) for g in ("ann", "bob", "cy") if rng.random() < 0.8}
        calls = [] if n % 13 == 0 else [JudgeGrade(order="ref_first", repeat_idx=0, score=int(rng.integers(1, 6)))]
        rows.append(ItemRow(Item(external_id=str(n), task_type="law", question="q", reference_answer="r",
                                 candidate_answer="a", candidate_source="x"), human, {}, calls))
    labels = [1, 2, 3, 4, 5]
    human_pairs = [("ann", "bob"), ("ann", "cy"), ("bob", "cy")]
    judge_pairs = [("__judge__", g) for g in ("ann", "bob", "cy")]
    fast = analytics.gap_statistic(rows, human_pairs, judge_pairs, labels)
    for _ in range(200):
        idx = rng.integers(0, len(rows), int(rng.integers(1, len(rows) + 1)))
        sample = [rows[i] for i in idx]
        plain = (analytics._mean_kappa(sample, human_pairs, labels, False)
                 - analytics._mean_kappa(sample, judge_pairs, labels, True))
        got = fast(idx)
        assert (got != got and plain != plain) or got == pytest.approx(plain, abs=1e-12)
    # All scores the same: kappa is undefined in both versions.
    flat = [ItemRow(r.item, {"ann": 3, "bob": 3}, {}, [JudgeGrade(order="ref_first", repeat_idx=0, score=3)])
            for r in rows[:5]]
    assert math.isnan(analytics.gap_statistic(flat, [("ann", "bob")], [("__judge__", "ann")], labels)(np.arange(5)))


def test_compare_explains_a_self_preference_check_with_too_few_answers(admin, settings):
    from gradebench.db import session_scope
    with session_scope() as db:
        for item in db.query(Item).filter(Item.task_type == "law").limit(2):
            item.candidate_source = "gemini-2.5-flash"
    (settings.data_dir / "judges.json").write_text(json.dumps(
        [{"name": "second", "base_url": "http://other.test/v1", "model": "llama-test", "rpm": 0}]), encoding="utf-8")
    grade_all(admin, lambda html: 3)
    first = admin.post("/judge", data={"profile": "default", "task_type": "law", "repeats": 1}, follow_redirects=False)
    second = admin.post("/judge", data={"profile": "second", "task_type": "law", "repeats": 1}, follow_redirects=False)
    a = int(re.search(r"/judge/(\d+)", first.headers["location"]).group(1))
    b = int(re.search(r"/judge/(\d+)", second.headers["location"]).group(1))
    law = admin.get(f"/analytics?run_id={a}&compare_id={b}").text.split("<h3>Law</h3>")[1].split("<h3>Tax</h3>")[0]
    assert "Not tested: 2 answers from the gemini family and 2 from others; it needs at least" in law
