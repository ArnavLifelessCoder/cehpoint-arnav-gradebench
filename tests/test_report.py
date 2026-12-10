"""Tests for the study report: generated numbers, the author's notes and the standalone download."""
import math
import re

from markupsafe import escape

from gradebench import __main__ as cli
from gradebench import analytics
from gradebench.db import session_scope
from gradebench.models import JudgeRun
from gradebench.report import parse_notes, probe_sentence, render_notes, report_runs
from tests.conftest import login
from tests.test_web import grade_all

def _graded_and_judged(admin):
    """Two graders who score by a fixed pattern, and one judge run. Test data only, in a temporary database."""
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    turn = iter(range(1000))
    grade_all(admin, lambda html: 1 + next(turn) % 5)
    login(admin, "ann", "ann-pass-1")
    turn2 = iter(range(1000))
    grade_all(admin, lambda html: 1 + (next(turn2) * 2) % 5)
    login(admin, "lead", "lead-pass-1")
    r = admin.post("/judge", data={"profile": "default", "repeats": 2, "swap": "true"}, follow_redirects=False)
    return int(re.search(r"/judge/(\d+)", r.headers["location"]).group(1))


def test_report_without_judge_runs(admin):
    page = admin.get("/report").text
    for heading in ["1. Summary", "2. Data", "3. Method", "4. Results per task type", "5. Bias checks",
                    "6. Where the judge fails", "7. Sanity check by intended quality tier", "8. Limitations",
                    "9. Recommendation for Cehpoint"]:
        assert heading in page
    assert "No judge run has results yet" in page
    assert page.count("Not written yet.") == 4  # limitations + one recommendation per task type
    assert "12 items: 4 law, 4 tax, 4 support" in page
    assert "0 of 12 candidate answers were written by language models" in page  # the test set is hand-written


def test_report_numbers_come_from_analytics(admin):
    run_id = _graded_and_judged(admin)
    page = admin.get("/report").text
    with session_scope() as db:
        run = db.get(JudgeRun, run_id)
        law = analytics.build_task_report(db, "law", run, kappa_cis=True)
    law_section = page.split("<h3>Law</h3>")[1].split("<h3>Tax</h3>")[0]
    assert not math.isnan(law.judge_kappa)
    assert f"{law.judge_kappa:.2f} [{law.judge_kappa_ci[0]:.2f}, {law.judge_kappa_ci[1]:.2f}]" in law_section
    assert f"<strong>{law.verdict}</strong>" in law_section
    assert f">{law.n_overlap}<" in law_section
    # Data section: both graders, 12 grades each.
    assert re.search(r"<td>ann</td>(<td class=\"num\">4</td>){3}<td class=\"num\">12</td>", page)
    # Method: the run's settings.
    assert f"<td>#{run_id}</td><td>gemini-test</td><td>gemini</td><td>judge.test</td>" in page
    # Failures: examples are real items with the judge's own rationale.
    assert "JUDGE-RATIONALE length=" in page and "HUMAN-COMMENT" in page
    # Sanity check: one row per tier with the item count.
    assert page.count("<td>subtly_wrong</td><td class=\"num\">1</td>") == 3
    assert "Humans rank strong &gt; partial &gt; poor" in page


def test_report_reads_the_authors_notes_and_escapes_them(admin, settings):
    (settings.data_dir / "report_notes.md").write_text(
        "# Report notes\n<!-- ignored comment -->\n\n## Limitations\nOnly two graders.\n\n- Not lawyers\n- US only\n\n"
        "## Recommendation: law\nKeep humans <script>alert(1)</script>.\n\n## Recommendation: tax\n\n", encoding="utf-8")
    page = admin.get("/report").text
    assert "<p>Only two graders.</p><ul><li>Not lawyers</li><li>US only</li></ul>" in page
    assert "Keep humans &lt;script&gt;alert(1)&lt;/script&gt;." in page and "<script>alert" not in page
    assert "ignored comment" not in page
    assert page.count("Written by the author:") == 2 and page.count("Not written yet.") == 2
    assert f"read from <code>{escape(str(settings.data_dir / 'report_notes.md'))}</code>" in page


def test_report_download_is_self_contained(admin):
    _graded_and_judged(admin)
    r = admin.get("/report/download")
    assert r.status_code == 200 and r.headers["content-disposition"] == 'attachment; filename="study_report.html"'
    html = r.text
    assert html.startswith("<!doctype html>") and "<style>" in html and "--accent:" in html
    assert not re.search(r'<(link|script|img)\b|src="|href="/', html)  # no outside files or app links
    assert "1. Summary" in html and "9. Recommendation for Cehpoint" in html
    template = admin.get("/report/notes-template")
    assert "## Recommendation: support" in template.text and parse_notes(template.text) == {
        "Limitations": "", "Recommendation: law": "", "Recommendation: tax": "", "Recommendation: support": ""}


def test_report_picks_the_latest_finished_run_per_model(admin):
    first = _graded_and_judged(admin)
    admin.post("/judge", data={"profile": "default", "task_type": "law", "repeats": 1})
    with session_scope() as db:
        second = max(r.id for r in db.query(JudgeRun))
        assert [r.id for r in report_runs(db)] == [second]
        db.get(JudgeRun, second).status = "failed"
    with session_scope() as db:
        assert [r.id for r in report_runs(db)] == [first]  # a finished run wins over a newer unfinished one
        assert [r.id for r in report_runs(db, [second])] == [second]
    page = admin.get(f"/report?runs={second}").text
    assert f'value="{second}" checked' in page and f'href="/report/download?runs={second}"' in page


def test_report_command_writes_the_file(admin, settings, tmp_path, monkeypatch, capsys):
    _graded_and_judged(admin)
    monkeypatch.setenv("GRADEBENCH_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["report", "--out", "study.html"]) == 0
    assert "Wrote study.html (judge runs: #1 gemini-test; author's notes: not written yet)." in capsys.readouterr().out
    assert "9. Recommendation for Cehpoint" in (tmp_path / "study.html").read_text(encoding="utf-8")
    assert cli.main(["report", "--runs", "one"]) == 1


def test_report_is_admin_only(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    for url in ["/report", "/report/download", "/report/notes-template"]:
        assert admin.get(url).status_code == 403


def test_probe_sentences():
    base = {"n": 40, "n_other": 30, "family": "gemini"}
    assert probe_sentence({**base, "name": "Length", "effect": 0.31, "p_holm": 0.01}) == (
        "Length: significant. The judge gives longer answers higher scores than the humans do "
        "(effect +0.31, p = 0.010 after Holm correction, 40 items).")
    assert probe_sentence({**base, "name": "Position", "effect": -0.2, "p_holm": 0.02}).startswith(
        "Position: significant. The judge scores lower when the candidate answer is shown before")
    assert probe_sentence({**base, "name": "Length", "effect": 0.05, "p_holm": 0.6}).startswith(
        "Length: no significant effect (effect +0.05, p = 0.600")
    assert probe_sentence({**base, "name": "Self-preference", "n": 2, "effect": math.nan, "p_holm": math.nan}) == (
        "Self-preference: not tested. The judge family is gemini; 2 graded answers come from that family and 30 "
        "from others, and the test needs at least 5 on each side.")


def test_render_notes_paragraphs_and_bullets():
    assert str(render_notes("One\nline.\n\n- a\n- b & c\n\nEnd")) == \
        "<p>One line.</p><ul><li>a</li><li>b &amp; c</li></ul><p>End</p>"
