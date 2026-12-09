"""Tests for the grading page: position in the queue, the Back link and the first-visit help."""
import re


def _open_next(client, task=None):
    r = client.get("/grade" + (f"?task={task}" if task else ""), follow_redirects=False)
    item_id = int(re.search(r"/grade/(\d+)", r.headers["location"]).group(1))
    return item_id, client.get(r.headers["location"]).text


def _save(client, item_id, page, score=3):
    rubric_id = re.search(r'name="rubric_id" value="(\d+)"', page).group(1)
    client.post(f"/grade/{item_id}", data={"score": score, "rubric_id": rubric_id})


def _back(page):
    m = re.search(r'href="/grade/(\d+)[^"]*"[^>]*>Back</a>', page)
    return int(m.group(1)) if m else None


def test_position_back_link_and_help(admin):
    first, page = _open_next(admin)
    assert "Item 1 of 12" in page and "Not sure? Skip it" in page and _back(page) is None
    _save(admin, first, page)

    second, page = _open_next(admin)
    assert second != first
    assert "Item 2 of 12" in page and "Not sure? Skip it" not in page  # help only before the first grade
    assert _back(page) == first
    _save(admin, second, page)

    third, page = _open_next(admin)
    assert _back(page) == second
    revisit = admin.get(f"/grade/{second}").text
    assert "Graded earlier" in revisit and _back(revisit) == first  # Back walks further back
    assert _back(admin.get(f"/grade/{first}").text) is None


def test_task_filter_keeps_position_and_back_inside_the_task(admin):
    item_id, page = _open_next(admin, "tax")
    assert "Item 1 of 4" in page and "in tax" in page
    _save(admin, item_id, page)
    _, page = _open_next(admin, "law")
    assert "Item 1 of 4" in page and _back(page) is None  # the tax grade is not in the law queue
    _, page = _open_next(admin, "tax")
    assert _back(page) == item_id and "?task=tax" in re.search(r'href="(/grade/\d+[^"]*)"[^>]*>Back', page).group(1)
