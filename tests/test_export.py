"""Tests for the full export zip."""
import csv
import io
import json
import zipfile

from gradebench.db import session_scope
from gradebench.importer import import_items
from tests.conftest import login
from tests.test_web import grade_all


def _zip(admin):
    r = admin.get("/export/all.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"].startswith('attachment; filename="gradebench-export-')
    z = zipfile.ZipFile(io.BytesIO(r.content))
    folder = z.namelist()[0].split("/")[0]
    return {name.split("/", 1)[1]: z.read(name).decode("utf-8") for name in z.namelist()}, folder


def test_full_export_has_every_table(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    grade_all(admin, lambda html: 4)
    login(admin, "lead", "lead-pass-1")
    admin.post("/judge", data={"profile": "default", "repeats": 2, "swap": "true"})

    files, folder = _zip(admin)
    assert sorted(files) == ["README.txt", "human_grades.csv", "items.csv", "judge_grades.csv", "judge_runs.csv",
                             "rubrics.json"]
    assert folder.startswith("gradebench-export-")
    rows = lambda name: list(csv.DictReader(io.StringIO(files[name])))  # noqa: E731
    assert len(rows("items.csv")) == 12
    humans = rows("human_grades.csv")
    assert len(humans) == 12 and {h["grader"] for h in humans} == {"ann"} and humans[0]["comment"] == "HUMAN-COMMENT"
    judge = rows("judge_grades.csv")
    assert len(judge) == 12 * 2 * 2 and all(j["raw_response"].startswith("{") for j in judge)
    (run,) = rows("judge_runs.csv")
    assert (run["model"], run["repeats"], run["swap"], run["status"], run["done_calls"]) == \
        ("gemini-test", "2", "True", "done", "48")
    rubrics = json.loads(files["rubrics.json"])
    assert {r["task_type"] for r in rubrics} == {"law", "tax", "support"} and "judge_prompt" in rubrics[0]
    assert {h["rubric_id"] for h in humans} <= {str(r["id"]) for r in rubrics}
    # The same rows as the single CSV downloads.
    assert files["human_grades.csv"] == admin.get("/export/human_grades.csv").text.replace("\r\n", "\n")
    # Nothing secret: no password hashes, session secret or API key.
    everything = "\n".join(files.values())
    assert "pbkdf2" not in everything and "scrypt" not in everything and "test-secret" not in everything
    assert "lead-pass-1" not in everything and '"k"' not in everything


def test_exported_items_import_again_unchanged(admin):
    files, _ = _zip(admin)
    with session_scope() as db:
        result = import_items(db, files["items.csv"].encode("utf-8"), "items.csv")
        assert result.ok and (result.created, result.updated, result.unchanged) == (0, 0, 12), result.errors


def test_full_export_is_admin_only(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    assert admin.get("/export/all.zip").status_code == 403
    login(admin, "lead", "lead-pass-1")
    assert 'href="/export/all.zip"' in admin.get("/import").text


def test_reimporting_graded_items_unchanged_is_not_a_warning(admin):
    grade_all(admin, lambda html: 3)
    files, _ = _zip(admin)
    with session_scope() as db:
        result = import_items(db, files["items.csv"].encode("utf-8"), "items.csv")
    assert (result.unchanged, result.skipped_graded) == (12, [])
    changed = files["items.csv"].replace("seed-law-001,law,", "seed-law-001,law,Changed ", 1)
    with session_scope() as db:
        result = import_items(db, changed.encode("utf-8"), "items.csv")
    assert (result.unchanged, result.skipped_graded) == (11, ["seed-law-001"])
