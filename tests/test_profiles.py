"""Tests for judge profiles: the profiles file, its checks, and choosing a profile for a run."""
import json
import re

from sqlalchemy import select

from gradebench.db import session_scope
from gradebench.judge.profiles import load_profiles
from gradebench.models import JudgeRun

SECOND = {"name": "second", "base_url": "http://other.test/v1", "model": "llama-3.3-70b", "api_key_env": "OTHER_KEY",
          "rpm": 0}


def _write(settings, profiles):
    (settings.data_dir / "judges.json").write_text(json.dumps(profiles), encoding="utf-8")


def test_default_profile_comes_from_judge_settings(settings):
    profiles = load_profiles(settings)
    assert [p.name for p in profiles.profiles] == ["default"] and not profiles.errors
    default = profiles.get("default")
    assert (default.model, default.base_url, default.api_key()) == ("gemini-test", "http://judge.test/v1", "k")
    assert "key='" not in repr(default)  # the key value is never printed


def test_profiles_file_adds_judges_and_reads_keys_by_name(settings, monkeypatch):
    _write(settings, [SECOND, {"name": "local", "base_url": "http://localhost:11434/v1/", "model": "llama3.1:8b"}])
    monkeypatch.delenv("OTHER_KEY", raising=False)
    profiles = load_profiles(settings)
    assert [p.name for p in profiles.profiles] == ["default", "second", "local"] and not profiles.errors
    assert profiles.get("second").key_missing
    monkeypatch.setenv("OTHER_KEY", "secret-value")
    assert profiles.get("second").api_key() == "secret-value"
    local = profiles.get("local")
    assert local.base_url == "http://localhost:11434/v1" and not local.key_missing and local.rpm == 15
    assert profiles.for_run("llama-3.3-70b", "http://other.test/v1").name == "second"


def test_profiles_file_problems_are_reported_and_skipped(settings):
    _write(settings, [
        {**SECOND, "api_key_env": "gsk_abcdefghijklmnopqrstuvwx"},
        {**SECOND, "name": "pasted", "api_key_env": "AbCdEfGhIjKlMnOpQrStUvWxYz123456"},
        {**SECOND, "name": "lower", "api_key_env": "my_key"},
        {**SECOND, "name": "ok", "api_key_env": "A_VERY_LONG_BUT_PERFECTLY_FINE_KEY_NAME"},
        {"name": "default", "base_url": "http://x.test", "model": "m"},
        {**SECOND, "name": "same-model"},
        {"name": "bad name!", "base_url": "ftp://x", "model": "", "colour": "red"},
        {**SECOND, "name": "slow", "model": "m2", "rpm": -1},
        "just a string",
    ])
    profiles = load_profiles(settings)
    text = "\n".join(profiles.errors)
    assert [p.name for p in profiles.profiles] == ["default", "ok"]
    assert text.count("looks like an API key") == 2
    assert "must be an environment variable name in capitals" in text
    assert "the name is used twice" in text and "already uses llama-3.3-70b" in text
    assert "unknown field 'colour'" in text and "base_url must start with http" in text and "model is missing" in text
    assert "rpm must be a whole number" in text and "Profile 9 is not an object" in text
    assert "gsk_" not in text  # the pasted key is not echoed back


def test_unreadable_or_missing_profiles_file(settings, monkeypatch, tmp_path):
    (settings.data_dir / "judges.json").write_text("{not json", encoding="utf-8")
    assert "could not be read" in load_profiles(settings).errors[0]
    (settings.data_dir / "judges.json").write_text('{"name": "x"}', encoding="utf-8")
    assert "must contain a list" in load_profiles(settings).errors[0]
    monkeypatch.setenv("JUDGE_PROFILES", str(tmp_path / "nowhere.json"))
    assert "does not exist" in load_profiles(settings).errors[0]


def test_run_with_a_chosen_profile_and_resume_needs_it(admin, settings, monkeypatch):
    monkeypatch.setenv("OTHER_KEY", "secret-value")
    _write(settings, [SECOND])
    page = admin.get("/judge").text
    assert '<option value="second">second: llama-3.3-70b</option>' in page
    assert "OTHER_KEY is set" in page and "secret-value" not in page

    r = admin.post("/judge", data={"profile": "second", "task_type": "law", "repeats": 1}, follow_redirects=False)
    run_id = int(re.search(r"/judge/(\d+)", r.headers["location"]).group(1))
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        assert (run.model, run.base_url, run.status) == ("llama-3.3-70b", "http://other.test/v1", "done")
        run.status = "cancelled"

    _write(settings, [])  # the profile is removed: resuming must say so, not use another judge
    r = admin.post(f"/judge/{run_id}/resume", follow_redirects=True)
    assert "No judge profile uses llama-3.3-70b" in r.text
    _write(settings, [SECOND])
    admin.post(f"/judge/{run_id}/resume")
    with session_scope() as db:
        assert db.get(JudgeRun, run_id).status == "done"

    r = admin.post("/judge", data={"profile": "nobody", "repeats": 1}, follow_redirects=True)
    assert "There is no judge profile called &#39;nobody&#39;" in r.text
    with session_scope() as db:
        assert len(db.scalars(select(JudgeRun)).all()) == 1


def test_different_judges_may_run_at_the_same_time_but_not_the_same_judge(admin, settings, monkeypatch, capsys):
    from gradebench import __main__ as cli
    monkeypatch.setenv("OTHER_KEY", "secret-value")
    _write(settings, [SECOND])
    admin.post("/judge", data={"profile": "default", "task_type": "law", "repeats": 1})
    with session_scope() as db:
        first = db.scalars(select(JudgeRun)).one()
        first.status = "running"  # as if the default judge were still working
        first_id = first.id

    # The same judge is refused, with the busy run named, in the web app and on the command line.
    r = admin.post("/judge", data={"profile": "default", "repeats": 1}, follow_redirects=True)
    assert f"Judge &#39;default&#39; is busy with run #{first_id}" in r.text
    monkeypatch.setenv("GRADEBENCH_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.setenv("JUDGE_BASE_URL", settings.judge_base_url)
    monkeypatch.setenv("JUDGE_MODEL", settings.judge_model)
    assert cli.main(["judge", "--judge", "default", "--repeats", "1"]) == 1
    assert f"Judge 'default' is busy with run #{first_id}" in capsys.readouterr().err

    # Another judge starts and finishes while the first one is still running.
    r = admin.post("/judge", data={"profile": "second", "task_type": "law", "repeats": 1}, follow_redirects=False)
    second_id = int(re.search(r"/judge/(\d+)", r.headers["location"]).group(1))
    with session_scope() as db:
        assert db.get(JudgeRun, second_id).status == "done" and db.get(JudgeRun, first_id).status == "running"
        assert db.get(JudgeRun, second_id).model == "llama-3.3-70b"

    # A stopped run of the busy judge cannot be resumed next to it.
    with session_scope() as db:
        db.get(JudgeRun, second_id).status = "cancelled"
        extra = JudgeRun(model=settings.judge_model, base_url=settings.judge_base_url, task_type="law", repeats=1,
                         swap=False, temperature=0.0, total_calls=1, status="failed")
        db.add(extra)
        db.flush()
        extra_id = extra.id
    r = admin.post(f"/judge/{extra_id}/resume", follow_redirects=True)
    assert f"is busy with run #{first_id}" in r.text
    assert cli.main(["judge", "--resume", str(extra_id)]) == 1
    with session_scope() as db:
        assert db.get(JudgeRun, extra_id).status == "failed"

    # Rubrics still cannot change while any judge is working.
    r = admin.post("/rubrics/law", data={"name": "x", "scale_min": "1", "scale_max": "5", "criteria": "c",
                                         "judge_prompt": "p {question} {reference} {candidate} {criteria}"})
    assert "A judge run is in progress" in r.text
