"""Tests for the command line: the judge command with profiles and resume."""
import json

import httpx
import pytest

from gradebench import __main__ as cli
from gradebench.judge import client as client_mod
from tests.conftest import SMALL_DATASET, fake_judge_transport, length_based_score


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here, so real keys are never read
    for var in ("JUDGE_PROFILES", "DATABASE_URL", "LOAD_SAMPLE_DATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GRADEBENCH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("JUDGE_BASE_URL", "http://judge.test/v1")
    monkeypatch.setenv("JUDGE_MODEL", "gemini-test")
    monkeypatch.setenv("JUDGE_API_KEY", "k")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setattr("gradebench.seed.SAMPLE_DATASET", SMALL_DATASET)
    state = {"transport": fake_judge_transport(length_based_score)}
    real = client_mod.ChatClient

    def fake_client(base_url, api_key, model, **kw):
        kw.update(rpm=0, transport=state["transport"], sleep=lambda s: None)
        return real(base_url, api_key, model, **kw)
    monkeypatch.setattr(client_mod, "ChatClient", fake_client)
    return state


def test_cli_judge_with_a_named_profile(cli_env, tmp_path, capsys, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "judges.json").write_text(json.dumps(
        [{"name": "second", "base_url": "http://other.test/v1", "model": "llama-test", "api_key_env": "OTHER_KEY"}]),
        encoding="utf-8")
    monkeypatch.setenv("OTHER_KEY", "x")
    assert cli.main(["judge", "--judge", "second", "--task", "law", "--repeats", "1"]) == 0
    out = capsys.readouterr().out
    assert "judge 'second' (llama-test)" in out and "Run #1: done, 8/8 calls, 0 failed." in out
    assert cli.main(["judge", "--judge", "nobody"]) == 1
    assert "No judge profile 'nobody'. Configured: default, second." in capsys.readouterr().err


def test_cli_judge_resume_continues_a_failed_run(cli_env, capsys):
    cli_env["transport"] = httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "bad key"}))
    assert cli.main(["judge", "--task", "law", "--repeats", "1"]) == 1
    assert "Run #1: failed, 0/8 calls" in capsys.readouterr().out

    cli_env["transport"] = fake_judge_transport(length_based_score)
    assert cli.main(["judge", "--resume", "1"]) == 0
    out = capsys.readouterr().out
    assert "resumed" in out and "Run #1: done, 8/8 calls, 0 failed." in out
    assert cli.main(["judge", "--resume", "1"]) == 1  # done runs cannot be resumed
    assert "is not failed or cancelled" in capsys.readouterr().err


def test_cli_import_without_the_sample_items(cli_env, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LOAD_SAMPLE_DATA", "false")
    items = [{"external_id": f"own-{i}", "task_type": "support", "question": "Q?", "reference_answer": "R.",
              "candidate_answer": "A."} for i in range(3)]
    (tmp_path / "own.json").write_text(json.dumps(items), encoding="utf-8")
    assert cli.main(["import", str(tmp_path / "own.json")]) == 0
    assert "3 new" in capsys.readouterr().out
    import sqlite3
    with sqlite3.connect(tmp_path / "data" / "gradebench.db") as db:
        assert db.execute("select count(*) from items").fetchone()[0] == 3


def test_cli_reports_a_setting_it_cannot_read(cli_env, capsys, monkeypatch):
    monkeypatch.setenv("LOAD_SAMPLE_DATA", "maybe")
    assert cli.main(["import", "missing.json"]) == 2
    assert "LOAD_SAMPLE_DATA must be true or false" in capsys.readouterr().err
