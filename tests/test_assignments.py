"""Tests for grader assignments: the split plan and how the grading queue uses it."""
import re
from collections import Counter

from gradebench import assignments
from gradebench.assignments import PlanItem
from tests.conftest import login
from tests.test_web import grade_all

TIERS = ("strong", "partial", "subtly_wrong", "poor")


def _items():
    items, n = [], 0
    for task in ("law", "tax", "support"):
        for k in range(100):
            n += 1
            items.append(PlanItem(n, task, TIERS[k % 4]))
    return items


def test_overlap_is_shared_and_no_item_is_lost():
    items = _items()
    rows = assignments.plan(items, [7, 3, 5], {"law": 30, "tax": 30, "support": 30})
    shared = {i for i, _, o in rows if o}
    assert len(shared) == 90
    for item_id in shared:
        assert {g for i, g, _ in rows if i == item_id} == {3, 5, 7}
    split = [i for i, _, o in rows if not o]
    assert len(split) == len(set(split)) == 210  # every other item goes to exactly one grader
    assert {i for i, _, _ in rows} == {it.id for it in items}


def test_overlap_and_split_are_balanced_by_task_and_tier():
    items = _items()
    tier = {it.id: (it.task_type, it.tier) for it in items}
    rows = assignments.plan(items, [1, 2], {"law": 30, "tax": 30, "support": 10})
    shared = Counter(tier[i] for i, g, o in rows if o and g == 1)
    assert sum(v for (t, _), v in shared.items() if t == "law") == 30
    assert max(shared.values()) - min(v for (t, _), v in shared.items() if t == "law") <= 1  # 30 over 4 tiers
    for task in ("law", "tax", "support"):
        per_grader = Counter(g for i, g, o in rows if not o and tier[i][0] == task)
        assert abs(per_grader[1] - per_grader[2]) <= 1
        for t in TIERS:
            per_tier = Counter(g for i, g, o in rows if not o and tier[i] == (task, t))
            assert abs(per_tier[1] - per_tier[2]) <= 1


def test_plan_is_reproducible_and_handles_edge_cases():
    items = _items()
    overlap = {"law": 5, "tax": 0, "support": 500}
    assert assignments.plan(items, [1, 2], overlap) == assignments.plan(items, [2, 1], overlap)
    rows = assignments.plan(items, [1, 2], overlap)
    assert sum(1 for i, g, o in rows if o and g == 1) == 5 + 0 + 100  # overlap is capped at the item count
    assert assignments.plan(items, [], overlap) == []
    one = assignments.plan(items, [4], {"law": 10})
    assert len(one) == 300 and {g for _, g, _ in one} == {4}


def _item_ids(client, path="/grade"):
    """Walk this user's queue with Skip and return the item ids they are offered."""
    seen = []
    r = client.get(path, follow_redirects=False)
    while r.status_code == 303:
        item_id = int(re.search(r"/grade/(\d+)", r.headers["location"]).group(1))
        if item_id in seen:
            break
        seen.append(item_id)
        r = client.get(f"/grade?after={item_id}", follow_redirects=False)
    return seen


def _home_progress(client):
    m = re.search(r'class="stat">(\d+) <span class="muted small">of (\d+) assigned to you', client.get("/").text)
    return int(m.group(1)), int(m.group(2))


def _assign(client, ids, **overlap):
    data = {"grader": [str(i) for i in ids]}
    data.update({f"overlap_{t}": str(overlap.get(t, 1)) for t in ("law", "tax", "support")})
    return client.post("/assignments", data=data, follow_redirects=False)


def _user_ids(client):
    page = client.get("/assignments").text
    return {name: int(uid) for uid, name in re.findall(r'name="grader" value="(\d+)"[^>]*> (\w+)', page)}


def test_assignments_page_queue_and_reassign_keep_grades(admin):
    admin.post("/users", data={"username": "ann", "password": "ann-pass-1", "role": "grader"})
    assert "every grader sees all 12 items" in admin.get("/assignments").text
    ids = _user_ids(admin)

    r = _assign(admin, [ids["lead"], ids["ann"]], law=1, tax=1, support=2)
    assert r.status_code == 303
    page = admin.get("/assignments").text
    assert "4 shared by everyone, 8 split between them" in page

    login(admin, "ann", "ann-pass-1")
    mine = _item_ids(admin)
    assert len(mine) == 4 + 4  # 4 shared plus half of the 8 others
    assert _home_progress(admin) == (0, 8)
    other = next(i for i in range(1, 13) if i not in mine)
    assert admin.get(f"/grade/{other}").status_code == 403

    grade_all(admin, lambda html: 3)
    assert _home_progress(admin) == (8, 8)

    # Assign again with no overlap: ann keeps her 8 graded items, and no grade is lost.
    login(admin, "lead", "lead-pass-1")
    before = admin.get("/export/human_grades.csv").text
    r = _assign(admin, [ids["lead"], ids["ann"]], law=0, tax=0, support=0)
    assert r.status_code == 303
    assert "already graded stay assigned to them" in admin.get("/assignments").text
    assert admin.get("/export/human_grades.csv").text == before
    login(admin, "ann", "ann-pass-1")
    done, total = _home_progress(admin)
    assert done == 8 and total >= 8

    # Removing all assignments gives everyone every item again.
    login(admin, "lead", "lead-pass-1")
    admin.post("/assignments/clear")
    assert len(_item_ids(admin)) == 12


def test_assignments_validation_and_access(admin):
    ids = _user_ids(admin)
    r = admin.post("/assignments", data={"overlap_law": "1"})
    assert r.status_code == 400 and "Pick at least one grader" in r.text
    r = _assign(admin, [ids["lead"]], law=99)
    assert r.status_code == 400 and "Overlap for law must be a whole number from 0 to 4" in r.text
    admin.post("/users", data={"username": "bob", "password": "bob-pass-1", "role": "grader"})
    _assign(admin, [ids["lead"]])
    login(admin, "bob", "bob-pass-1")
    assert admin.get("/assignments").status_code == 403
    assert "No items are assigned to you" in admin.get("/grade").text
