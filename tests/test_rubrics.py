"""Tests for the rubric editor: versions, validation, and keeping versions apart in analytics."""
import re

from sqlalchemy import select

from gradebench.db import session_scope
from gradebench.models import JudgeRun, Rubric
from tests.conftest import login
from tests.test_web import grade_all


def _form(client, task="law"):
    page = client.get(f"/rubrics/{task}").text
    def field(name):
        m = re.search(rf'<textarea id="{name}"[^>]*>(.*?)</textarea>', page, re.S)
        return m.group(1).replace("&#34;", '"').replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return {"name": re.search(r'id="name" name="name" value="([^"]*)"', page).group(1),
            "scale_min": "1", "scale_max": "5", "criteria": field("criteria"), "judge_prompt": field("judge_prompt")}


def _versions(task="law"):
    with session_scope() as db:
        return [(r.version, r.is_active) for r in db.scalars(select(Rubric).where(Rubric.task_type == task)
                                                           .order_by(Rubric.version))]


def test_editing_creates_a_new_active_version(admin):
    form = _form(admin)
    form["criteria"] += "\nA new line for graders."
    r = admin.post("/rubrics/law", data=form, follow_redirects=False)
    assert r.status_code == 303
    assert _versions() == [(1, False), (2, True)]
    page = admin.get("/rubrics/law").text
    assert "Saved the law rubric as version 2" in page and "Version history" in page
    assert "A new line for graders." in admin.get("/grade?task=law", follow_redirects=True).text
    # Saving the same text again makes no new version.
    admin.post("/rubrics/law", data=_form(admin))
    assert _versions() == [(1, False), (2, True)]
    assert _versions("tax") == [(1, True)]  # other task types are untouched


def test_bad_rubrics_are_rejected_with_the_reason(admin):
    form = _form(admin)
    cases = [
        ({"judge_prompt": "Grade this: {{ question }}"}, "must include {{ answers }}"),
        ({"judge_prompt": "{{ answers }} {{ nonsense }}"}, "Template error"),
        ({"judge_prompt": "{{ answers }} {{ 1 / 0 }}"}, "ZeroDivisionError"),
        ({"judge_prompt": "{{ answers }} {% if %}"}, "Template error"),
        ({"scale_min": "5", "scale_max": "3"}, "lowest score must be below the highest"),
        ({"scale_max": "x"}, "must be whole numbers"),
        ({"name": "  "}, "Give the rubric a name"),
        ({"criteria": ""}, "Describe what each score means"),
    ]
    for change, message in cases:
        r = admin.post("/rubrics/law", data={**form, **change})
        assert r.status_code == 400, change
        assert message.replace("{", "&#123;") in r.text or message in r.text, (change, message)
        assert "Nothing was saved" in r.text
    assert _versions() == [(1, True)]


def test_new_version_starts_grading_again_and_keeps_old_grades_apart(admin):
    grade_all(admin, lambda html: 4)
    before = admin.get("/export/human_grades.csv").text
    assert "Version 1 has 4 human grades" in admin.get("/rubrics/law").text
    form = _form(admin)
    form["name"] += " (revised)"
    admin.post("/rubrics/law", data=form)

    assert admin.get("/export/human_grades.csv").text == before  # nothing deleted
    page = admin.get("/grade?task=law", follow_redirects=True).text
    assert "0 of 4 graded in law" in page  # law starts again under version 2
    analytics = admin.get("/analytics").text
    law = analytics.split("Law <span")[1].split("Tax <span")[0]
    assert "No law item has a human grade or a judge score yet" in law


def test_edit_is_blocked_while_the_judge_runs_and_graders_cannot_edit(admin):
    with session_scope() as db:
        db.add(JudgeRun(model="m", base_url="u", status="running"))
    r = admin.post("/rubrics/law", data={**_form(admin), "name": "Changed"})
    assert r.status_code == 400 and "A judge run is in progress" in r.text
    assert _versions() == [(1, True)]
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    assert admin.get("/rubrics").status_code == 403
    assert admin.post("/rubrics/law", data={"name": "x"}).status_code == 403
