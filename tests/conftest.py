import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from gradebench.config import Settings
from gradebench.judge import runner
from gradebench.judge.client import ChatClient

SMALL_DATASET = Path(__file__).parent / "fixtures" / "seed_items.json"


def fake_judge_transport(score_fn):
    """An OpenAI-compatible endpoint that answers with score_fn(prompt) -> (score, rationale)."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        score, rationale = score_fn(prompt)
        content = json.dumps({"rationale": rationale, "score": score})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    return httpx.MockTransport(handler)


def length_based_score(prompt: str):
    """Deterministic stand-in judge: longer candidate answers score higher."""
    cand = re.search(r"Candidate answer:\n<<<\n(.*?)\n>>>", prompt, re.DOTALL).group(1)
    words = len(cand.split())
    return min(5, max(1, words // 15 + 1)), f"JUDGE-RATIONALE length={words}"


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'test.db'}", secret_key="test-secret",
                    judge_base_url="http://judge.test/v1", judge_api_key="k", judge_model="gemini-test",
                    judge_rpm=0, judge_timeout_s=5, log_level="WARNING")


@pytest.fixture
def app_client(settings, monkeypatch):
    from gradebench.web import create_app

    def factory():
        return ChatClient(settings.judge_base_url, "k", settings.judge_model, rpm=0,
                          transport=fake_judge_transport(length_based_score), sleep=lambda s: None)

    # Run judge jobs inline so tests are deterministic.
    monkeypatch.setattr("gradebench.web.start_in_background", lambda run_id, f: runner.execute_run(run_id, f))
    # The web flows run on the 12-item fixture; the bundled 300 items are tested in test_dataset.py.
    monkeypatch.setattr("gradebench.seed.SAMPLE_DATASET", SMALL_DATASET)
    app = create_app(settings, client_factory=factory)
    with TestClient(app) as c:
        yield c


def login(client, username, password):
    client.post("/logout")
    r = client.post("/login", data={"username": username, "password": password}, follow_redirects=False)
    assert r.status_code == 303, r.text


@pytest.fixture
def admin(app_client):
    r = app_client.post("/setup", data={"username": "lead", "password": "lead-pass-1"}, follow_redirects=False)
    assert r.status_code == 303
    return app_client
