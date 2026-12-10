"""The Day 5 error pass: each failure shows a clear message, is logged, and never shows raw exception text."""
import json
import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from gradebench.db import session_scope
from gradebench.judge import runner
from gradebench.judge.client import ChatClient
from gradebench.models import JudgeGrade, JudgeRun
from tests.conftest import SMALL_DATASET, fake_judge_transport, length_based_score

HEADER = "external_id,task_type,question,reference_answer,candidate_answer\n"


@pytest.fixture
def lab(settings, monkeypatch):
    """An app whose judge endpoint the test can break and repair while it runs."""
    from gradebench.web import create_app
    state = {"transport": fake_judge_transport(length_based_score)}

    def factory(profile):
        return ChatClient(profile.base_url, "k", profile.model, rpm=0, max_attempts=2,
                          transport=httpx.MockTransport(lambda req: state["transport"].handle_request(req)),
                          sleep=lambda s: None)
    monkeypatch.setattr("gradebench.web.start_in_background", lambda run_id, f: runner.execute_run(run_id, f))
    monkeypatch.setattr("gradebench.seed.SAMPLE_DATASET", SMALL_DATASET)
    app = create_app(settings, client_factory=factory)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/setup", data={"username": "lead", "password": "lead-pass-1"})
        yield c, state, app


def _start(c, **data):
    r = c.post("/judge", data={"profile": "default", "repeats": 1, **data}, follow_redirects=False)
    return int(re.search(r"/judge/(\d+)", r.headers["location"]).group(1))


def test_network_drops_mid_run_then_resume_finishes(lab, caplog):
    c, state, _ = lab
    good, calls = state["transport"], {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] > 6:
            raise httpx.ConnectError("connection refused")
        return good.handle_request(request)
    state["transport"] = httpx.MockTransport(flaky)
    with caplog.at_level(logging.INFO, logger="gradebench"):
        run_id = _start(c, swap="true")
    page = c.get(f"/judge/{run_id}").text
    assert "Stopped after 5 failed calls in a row" in page and "network error" in page and "press Resume" in page
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        assert (run.status, run.done_calls, run.failed_calls) == ("failed", 11, 5)
    assert f"Judge run {run_id} finished: failed" in caplog.text
    assert "Traceback" not in page

    state["transport"] = good
    with caplog.at_level(logging.INFO, logger="gradebench"):
        c.post(f"/judge/{run_id}/resume")
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        assert run.status == "done" and run.total_calls == 24
        grades = db.query(JudgeGrade).filter(JudgeGrade.run_id == run_id).all()
        # The failed calls were retried in place: one stored result per call, all scored.
        assert len(grades) == 24 and all(g.score is not None and g.error is None for g in grades)
    assert f"Resuming judge run {run_id}" in caplog.text and f"Judge run {run_id} finished: done" in caplog.text


def test_wrong_api_key_stops_at_once_with_the_providers_message(lab, caplog):
    c, state, _ = lab
    state["transport"] = httpx.MockTransport(
        lambda r: httpx.Response(401, json={"error": {"message": "API key not valid. Please pass a valid API key."}}))
    with caplog.at_level(logging.INFO, logger="gradebench"):
        run_id = _start(c)
    page = c.get(f"/judge/{run_id}").text
    assert "HTTP 401" in page and "API key not valid" in page
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        assert (run.status, run.done_calls) == ("failed", 0)  # one call, no retries, nothing stored
    assert f"Judge run {run_id} finished: failed (HTTP 401" in caplog.text


@pytest.mark.parametrize("name, body, message", [
    ("broken.csv", b"\xff\xfe\x00garbage\x00\x81", "UTF-8"),
    ("cols.csv", b"id,question\n1,Q?\n", "missing required columns: external_id, task_type"),
    ("empty.csv", b"", "empty"),
    ("types.json", json.dumps({"items": [{"external_id": 5, "task_type": "law", "question": ["a", "b"],
                                          "reference_answer": None, "candidate_answer": {"x": 1}}]}).encode(),
     "Row 1"),
    ("notalist.json", b'{"items": "nope"}', "list"),
    ("bad.json", b'{"items": [', "JSON"),
    ("dupes.csv", (HEADER + "d-1,law,Q?,R,C\nd-1,law,Q2?,R,C\n").encode(), "appears more than once in the file"),
    ("notes.txt", b"hello", "CSV or JSON"),
])
def test_bad_imports_are_refused_with_a_clear_message(lab, caplog, name, body, message):
    c, _, _ = lab
    with caplog.at_level(logging.INFO, logger="gradebench"):
        r = c.post("/import", files={"file": (name, body, "application/octet-stream")})
    assert r.status_code == 400 and "Nothing was imported" in r.text
    assert message.lower() in r.text.lower()
    assert "Traceback" not in r.text and "ValidationError" not in r.text and "pydantic" not in r.text.lower()
    assert f"Import of {name} rejected" in caplog.text
    assert c.get("/health").json()["items"] == 12


def test_a_20_mb_file_is_refused(lab):
    c, _, _ = lab
    big = HEADER.encode() + b"x" * (20 * 1024 * 1024)
    r = c.post("/import", files={"file": ("big.csv", big, "text/csv")})
    assert r.status_code == 400 and "larger than 10 MB" in r.text


def test_unexpected_errors_show_a_plain_page_and_log_the_traceback(lab, caplog):
    c, _, app = lab

    def boom():
        raise RuntimeError("secret internal detail")
    app.add_api_route("/boom", boom)
    with caplog.at_level(logging.INFO, logger="gradebench"):
        r = c.get("/boom")
    assert r.status_code == 500 and "Something went wrong on our side" in r.text
    assert "secret internal detail" not in r.text and "RuntimeError" not in r.text
    assert "Unexpected error on GET /boom" in caplog.text and "secret internal detail" in caplog.text
    assert any(rec.exc_info for rec in caplog.records if "Unexpected error" in rec.getMessage())


def test_failed_logins_are_logged_without_the_password(lab, caplog):
    c, _, _ = lab
    c.post("/logout")
    with caplog.at_level(logging.INFO, logger="gradebench"):
        r = c.post("/login", data={"username": "lead", "password": "wrong-password-123"})
    assert "Wrong username or password" in r.text
    assert "Failed login for 'lead'" in caplog.text and "wrong-password-123" not in caplog.text
