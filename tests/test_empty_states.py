"""Every admin page on an empty install says what to do next, and errors get the normal error page."""
import dataclasses

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login


@pytest.fixture
def empty(settings):
    from gradebench import web
    # LOAD_SAMPLE_DATA=false: a fresh install with no items.
    with TestClient(web.create_app(dataclasses.replace(settings, load_sample_data=False))) as c:
        c.post("/setup", data={"username": "lead", "password": "lead-pass-1"})
        yield c


@pytest.mark.parametrize("path, hint", [
    ("/", "Import a dataset"),
    ("/", "Agreement needs at least two human graders"),
    ("/", "Import items first"),
    ("/import", "The database has no items yet"),
    ("/users", "You are the only account"),
    ("/assignments", "There are no items to assign yet"),
    ("/judge", "There are no items to judge yet"),
    ("/analytics", "There are no items yet"),
    ("/disagreements", "No judge run has results yet"),
    ("/grade", "Nothing to grade yet"),
])
def test_empty_pages_point_to_the_next_step(empty, path, hint):
    r = empty.get(path)
    assert r.status_code == 200 and hint in r.text


def test_analytics_names_task_types_that_have_no_items(empty):
    own = ("external_id,task_type,question,reference_answer,candidate_answer\n"
           "own-1,support,Where is my order?,It ships in 5 days.,It ships soon.\n")
    assert empty.post("/import", files={"file": ("own.csv", own, "text/csv")}).status_code == 200
    page = empty.get("/analytics").text
    assert "There are no law items" in page and "There are no tax items" in page
    assert "No support item has a human grade" in page and "Grade law items" not in page


def test_judge_page_with_items_but_no_runs(admin):
    page = admin.get("/judge").text
    assert "No runs yet. Start one with the form above." in page
    assert "Start one on the Judge page" in admin.get("/").text


def test_unknown_pages_and_missing_records_use_the_error_page(admin):
    r = admin.get("/no-such-page")
    assert r.status_code == 404 and "This page does not exist" in r.text and "<html" in r.text
    assert "This judge run does not exist" in admin.get("/judge/999").text
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    r = admin.get("/judge")
    assert r.status_code == 403 and "Only admins can open this page" in r.text
