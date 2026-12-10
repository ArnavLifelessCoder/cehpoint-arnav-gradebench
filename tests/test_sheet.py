"""Tests for grading in a spreadsheet: download, fill in, upload. Test data only, in a temporary database."""
import csv
import io

import pytest
from markupsafe import escape

from gradebench import __main__ as cli
from gradebench.db import session_scope
from gradebench.models import HumanGrade, Item
from tests.conftest import login


def _download(client, task=None):
    r = client.get("/grading-sheet.csv" + (f"?task={task}" if task else ""))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.content.startswith(b"\xef\xbb\xbf")  # byte order mark, so Excel reads UTF-8
    return list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))


def _upload(client, rows, name="sheet.csv", encoding="utf-8", delimiter=","):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), delimiter=delimiter)
    w.writeheader()
    w.writerows(rows)
    return client.post("/grading-sheet", files={"file": (name, buf.getvalue().encode(encoding), "text/csv")})


def _grades(username):
    with session_scope() as db:
        return {g.item.external_id: (g.score, g.comment, g.seconds_spent)
                for g in db.query(HumanGrade).join(HumanGrade.grader) if g.grader.username == username}


def test_sheet_shows_only_what_a_grader_may_see(admin):
    rows = _download(admin)
    assert len(rows) == 12 and list(rows[0]) == ["item", "task_type", "question", "reference_answer",
                                                 "candidate_answer", "rubric", "score", "comment"]
    assert all(r["score"] == "" and r["comment"] == "" for r in rows)
    assert rows[0]["rubric"].startswith("Score 1 to 5.\n5 - ")
    text = admin.get("/grading-sheet.csv").text
    assert "seed-handwritten" not in text and "subtly_wrong" not in text and "quality_tier" not in text
    assert {r["task_type"] for r in _download(admin, "tax")} == {"tax"}


def test_upload_saves_filled_rows_and_leaves_the_rest(admin):
    rows = _download(admin)
    rows[0]["score"], rows[0]["comment"] = "4", "Misses the filing deadline."
    rows[1]["score"] = "2.0"  # how Excel may write a number
    r = _upload(admin, rows)
    assert r.status_code == 200 and "2 new grades" in r.text and "10 rows had no score yet" in r.text
    got = _grades("lead")
    assert got == {rows[0]["item"]: (4, "Misses the filing deadline.", None), rows[1]["item"]: (2, "", None)}
    # The Grade page queue and the next sheet skip the graded items.
    assert len(_download(admin)) == 10
    assert "2 <span" in admin.get("/").text or "2 of" in admin.get("/").text
    # Uploading the same file again changes nothing; changing a score updates it.
    assert "already the same" in _upload(admin, rows).text
    rows[0]["score"] = "5"
    assert "1 changed" in _upload(admin, rows).text and _grades("lead")[rows[0]["item"]][0] == 5


@pytest.mark.parametrize("change, message", [
    ({"score": "7"}, "whole number from 1 to 5, not '7'"),
    ({"score": "abc"}, "not 'abc'"),
    ({"score": "3.5"}, "not '3.5'"),
    ({"item": "made-up-id", "score": "3"}, "no item with this name"),
    ({"comment": "x" * 2001, "score": "3"}, "longer than 2000 characters"),
])
def test_one_bad_row_saves_nothing(admin, change, message):
    rows = _download(admin)
    rows[0]["score"] = "4"
    rows[1].update(change)
    r = _upload(admin, rows)
    assert r.status_code == 400 and "Nothing was saved" in r.text and str(escape(message)) in r.text
    assert "Row 3" in r.text  # the header is row 1, as Excel numbers rows
    assert _grades("lead") == {}


def test_duplicates_wrong_files_and_excel_variants(admin):
    rows = _download(admin)
    rows[0]["score"] = rows[1]["score"] = "3"
    rows[1]["item"] = rows[0]["item"]
    assert "appears more than once" in _upload(admin, rows).text
    r = admin.post("/grading-sheet", files={"file": ("x.csv", b"external_id,task_type\nlaw-1,law\n", "text/csv")})
    assert r.status_code == 400 and "not a grading sheet" in r.text
    assert "empty" in admin.post("/grading-sheet", files={"file": ("x.csv", b"", "text/csv")}).text
    # Excel's plain CSV in the Windows code page, with semicolons as in some regions.
    rows = _download(admin)
    rows[0]["score"], rows[0]["comment"] = "3", "Café opening hours are wrong"
    r = _upload(admin, rows, encoding="cp1252", delimiter=";")
    assert r.status_code == 200 and "1 new grade" in r.text
    assert _grades("lead")[rows[0]["item"]][1] == "Café opening hours are wrong"


def test_graders_only_get_and_upload_their_own_items(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    admin.post("/users", data={"username": "bob", "password": "bob-pass-1", "role": "grader"})
    with session_scope() as db:
        from gradebench.models import User
        ids = [u.id for u in db.query(User).filter(User.username.in_(["ann", "bob"])).order_by(User.username)]
    admin.post("/assignments", data={"grader": [str(i) for i in ids], "overlap_law": "2", "overlap_tax": "2",
                                     "overlap_support": "2"})
    login(admin, "ann", "ann-pass-1")
    ann_rows = _download(admin)
    assert len(ann_rows) == 9  # 6 shared + half of the other 6
    with session_scope() as db:
        from gradebench.models import Assignment
        shared = {e for (e,) in db.query(Item.external_id).join(Assignment, Assignment.item_id == Item.id)
                  .filter(Assignment.overlap)}
    assert {r["item"] for r in ann_rows[:6]} == shared  # shared items come first
    login(admin, "bob", "bob-pass-1")
    bob_only = [r for r in _download(admin) if r["item"] not in shared]
    login(admin, "ann", "ann-pass-1")
    ann_rows[0]["item"], ann_rows[0]["score"] = bob_only[0]["item"], "3"
    r = _upload(admin, ann_rows)
    assert r.status_code == 400 and "not one of yours" in r.text


def test_sheet_from_the_command_line(admin, settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GRADEBENCH_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["sheet", "--user", "lead", "--out", "s.csv"]) == 0
    assert "Wrote s.csv: 12 items for lead to grade." in capsys.readouterr().out
    rows = list(csv.DictReader(io.StringIO((tmp_path / "s.csv").read_text(encoding="utf-8-sig"))))
    rows[0]["score"] = "5"
    with open(tmp_path / "s.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    assert cli.main(["sheet", "--user", "lead", "--upload", "s.csv"]) == 0
    assert "Saved for lead: 1 new, 0 changed, 0 already the same, 11 rows without a score" in capsys.readouterr().out
    assert cli.main(["sheet", "--user", "nobody", "--out", "x.csv"]) == 1
    with session_scope() as db:
        assert db.query(HumanGrade).count() == 1 and db.query(Item).count() == 12
