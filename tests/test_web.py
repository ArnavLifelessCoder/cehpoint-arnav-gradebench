import re

from tests.conftest import login


def grade_all(client, score_fn):
    """Grade every item this user has left. score_fn(page_html) -> score."""
    for _ in range(100):
        r = client.get("/grade", follow_redirects=False)
        if r.status_code != 303:
            assert "graded every" in r.text
            return
        page = client.get(r.headers["location"])
        item_id = int(re.search(r'action="/grade/(\d+)"', page.text).group(1))
        rubric_id = re.search(r'name="rubric_id" value="(\d+)"', page.text).group(1)
        client.post(f"/grade/{item_id}", data={"score": score_fn(page.text), "rubric_id": rubric_id,
                                               "comment": "HUMAN-COMMENT"})
    raise AssertionError("grading did not finish")


def tier_score(html):
    # Graders cannot see tiers, so score from the text like a person would: here, crude length.
    cand = re.search(r"Answer to grade</h3>\s*<div class=\"answer\">(.*?)</div>", html, re.DOTALL).group(1)
    return min(5, max(1, len(cand.split()) // 15 + 1))


def test_setup_only_once_and_login_required(app_client):
    assert app_client.get("/", follow_redirects=False).headers["location"].startswith("/login")
    assert app_client.get("/login", follow_redirects=False).headers["location"] == "/setup"
    app_client.post("/setup", data={"username": "lead", "password": "lead-pass-1"})
    r = app_client.post("/setup", data={"username": "other", "password": "other-pass"}, follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_stylesheet_address_follows_its_contents(admin):
    # A browser that cached an old stylesheet must get the new one after an update, so the address carries
    # a fingerprint of the file rather than the app version.
    import hashlib
    from pathlib import Path

    css = Path(__file__).parent.parent / "gradebench" / "static" / "style.css"
    tag = hashlib.sha256(css.read_bytes()).hexdigest()[:10]
    page = admin.get("/").text
    assert f'href="/static/style.css?v={tag}"' in page
    assert admin.get(f"/static/style.css?v={tag}").status_code == 200


def test_favicon_is_served_without_login(app_client):
    r = app_client.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")


def test_bad_login_and_short_password(admin):
    r = admin.post("/users", data={"username": "ann", "password": "short"})
    assert r.status_code == 400 and "at least 8" in r.text
    admin.post("/logout")
    r = admin.post("/login", data={"username": "lead", "password": "wrong-password"})
    assert r.status_code == 400 and "Wrong username or password" in r.text


def test_sample_data_loaded_and_health(admin):
    h = admin.get("/health").json()
    assert h["status"] == "ok" and h["items"] == 12 and h["judge_configured"]
    assert "12" in admin.get("/").text


def test_grader_cannot_open_admin_pages(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    login(admin, "ann", "ann-pass-1")
    for path in ["/judge", "/analytics", "/disagreements", "/import", "/users", "/export/human_grades.csv"]:
        assert admin.get(path).status_code == 403, path


def test_full_flow_and_blindness(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    grade_all(admin, tier_score)  # the admin grades too

    # Judge run with swap and 2 repeats over all 12 items.
    r = admin.post("/judge", data={"repeats": 2, "swap": "true", "temperature": 0.5}, follow_redirects=True)
    assert "done" in r.text and "48 of 48 calls" in r.text

    # A second grader sees no other grade, comment or judge output while grading.
    login(admin, "ann", "ann-pass-1")
    r = admin.get("/grade", follow_redirects=True)
    assert "Answer to grade" in r.text
    for leak in ["HUMAN-COMMENT", "JUDGE-RATIONALE", "seed-handwritten", "subtly_wrong", "quality_tier"]:
        assert leak not in r.text, leak
    grade_all(admin, lambda html: max(1, tier_score(html) - 1))

    login(admin, "lead", "lead-pass-1")
    page = admin.get("/analytics").text
    assert "Law" in page and "Judge vs human kappa" in page
    assert "lead vs ann" in page or "ann vs lead" in page

    d = admin.get("/disagreements").text
    assert "HUMAN-COMMENT" in d and "JUDGE-RATIONALE" in d

    csv_text = admin.get("/export/human_grades.csv").text
    assert csv_text.count("\n") == 1 + 24  # header + 12 items x 2 graders
    assert admin.get("/export/judge_grades.csv").text.count("\n") == 1 + 48


def test_skip_moves_to_another_item(admin):
    first = admin.get("/grade", follow_redirects=False).headers["location"]
    first_id = int(first.split("/")[-1])
    nxt = admin.get(f"/grade?after={first_id}", follow_redirects=False).headers["location"]
    assert nxt != first


def test_score_out_of_range_rejected(admin):
    page = admin.get("/grade", follow_redirects=True).text
    item_id = re.search(r'action="/grade/(\d+)"', page).group(1)
    rubric_id = re.search(r'name="rubric_id" value="(\d+)"', page).group(1)
    r = admin.post(f"/grade/{item_id}", data={"score": 9, "rubric_id": rubric_id})
    assert r.status_code == 400 and "between 1 and 5" in r.text


def test_import_valid_and_invalid(admin):
    good = ("external_id,task_type,question,reference_answer,candidate_answer\n"
            "new-1,tax,Q?,Ref,Cand\n").encode()
    r = admin.post("/import", files={"file": ("x.csv", good, "text/csv")})
    assert r.status_code == 200 and "1 new item" in r.text

    bad = ("external_id,task_type,question,reference_answer,candidate_answer\n"
           "b-1,medicine,Q?,Ref,Cand\n"
           "b-2,law,,Ref,Cand\n").encode()
    r = admin.post("/import", files={"file": ("x.csv", bad, "text/csv")})
    assert r.status_code == 400 and "Nothing was imported" in r.text
    assert "Row 1, task_type" in r.text and "Row 2, question" in r.text
    assert admin.get("/health").json()["items"] == 13


def test_judge_not_configured_message(settings, monkeypatch):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from gradebench.web import create_app
    app = create_app(replace(settings, judge_base_url="", judge_model=""))
    with TestClient(app) as c:
        c.post("/setup", data={"username": "lead", "password": "lead-pass-1"})
        assert "not configured" in c.get("/judge").text
