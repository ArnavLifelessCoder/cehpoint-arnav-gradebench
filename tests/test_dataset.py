"""Tests for the bundled 300-item dataset and the assemble step that builds it."""
import dataclasses
import json
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from gradebench.analytics import model_family
from gradebench.config import Settings
from gradebench.importer import parse_items
from gradebench.seed import SAMPLE_DATASET
from scripts.dataset import assemble

TIERS = {"strong", "partial", "subtly_wrong", "poor"}


@pytest.fixture(scope="module")
def bundled():
    data = SAMPLE_DATASET.read_bytes()
    items, errors = parse_items(data, SAMPLE_DATASET.name)
    assert errors == []
    return items, json.loads(data)["items"]


def test_bundled_dataset_shape(bundled):
    items, _ = bundled
    assert len(items) == 300
    assert Counter(i.task_type for i in items) == {"law": 100, "tax": 100, "support": 100}
    for task in ("law", "tax", "support"):
        assert {i.quality_tier for i in items if i.task_type == task} == TIERS
    families = {model_family(i.candidate_source) for i in items if i.candidate_source != "human-author"}
    assert len(families) >= 2
    assert any(i.candidate_source == "human-author" for i in items)


def test_bundled_dataset_has_attribution_and_no_placeholders(bundled):
    _, raw = bundled
    for item in raw:
        assert item["source_url"].startswith("https://") and item["licence"]
        text = item["question"] + item["reference_answer"] + item["candidate_answer"]
        assert "{{" not in text and "}}" not in text, item["external_id"]


def test_app_loads_bundled_dataset_once(tmp_path):
    from gradebench.web import create_app

    settings = Settings(data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'fresh.db'}", secret_key="s",
                        judge_base_url="", judge_api_key="", judge_model="", judge_rpm=0, judge_timeout_s=5,
                        log_level="WARNING")
    for _ in range(2):  # a second start must not add the items again
        with TestClient(create_app(settings)) as client:
            assert client.get("/health").json()["items"] == 300


def test_app_can_start_without_the_sample_items(tmp_path):
    from gradebench.web import create_app

    settings = Settings(data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'empty.db'}", secret_key="s",
                        judge_base_url="", judge_api_key="", judge_model="", judge_rpm=0, judge_timeout_s=5,
                        log_level="WARNING", load_sample_data=False)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").json()["items"] == 0
    # Turning it back on later loads them into the still-empty database, as on a first start.
    with TestClient(create_app(dataclasses.replace(settings, load_sample_data=True))) as client:
        assert client.get("/health").json()["items"] == 300


def _raw_and_generated(status="ok"):
    raw = {f"law-{i}": {"source_id": f"law-{i}", "question": "Q?", "reference_answer": "R.",
                        "source_url": "https://example.org", "licence": "CC BY-SA 4.0"} for i in range(2)}
    gen = [{"source_id": f"law-{i}", "task_type": "law", "tier": "strong", "candidate_answer": "A.",
            "candidate_source": "gemini-2.5-flash", "status": status} for i in range(2)]
    return raw, gen


def test_build_items_refuses_unfinished_answers():
    raw, gen = _raw_and_generated()
    assert [i["external_id"] for i in assemble.build_items(raw, gen)] == ["law-0", "law-1"]
    raw, gen = _raw_and_generated(status="pending")
    with pytest.raises(assemble.AssembleError, match="not ready"):
        assemble.build_items(raw, gen)


def test_validate_reports_broken_rules():
    raw, gen = _raw_and_generated()
    with pytest.raises(assemble.AssembleError, match="expected 300 items"):
        assemble.validate(assemble.build_items(raw, gen))


def test_spot_check_sheet_round_trip_and_no_overwrite(tmp_path, bundled):
    _, raw_items = bundled
    sheet = tmp_path / "spot.csv"
    assemble.write_spot_check(raw_items, [], sheet)
    rows = assemble.read_spot_check(sheet)
    assert len(rows) == 30 and Counter(r["task_type"] for r in rows) == {"law": 10, "tax": 10, "support": 10}
    per_tier = Counter((r["task_type"], r["quality_tier"]) for r in rows)
    assert len(per_tier) == 12 and set(per_tier.values()) == {2, 3}  # every tier of every task is checked
    with pytest.raises(assemble.AssembleError, match="not overwritten"):
        assemble.write_spot_check(raw_items, [], sheet)

    rows[0]["tier_matches"], rows[1]["tier_matches"], rows[1]["comment"] = "Yes", "n", "Reads as complete."
    section = assemble.spot_check_section(rows)
    assert "28 items are still to be checked" in section
    assert f"`{rows[1]['external_id']}` ({rows[1]['quality_tier']}): Reads as complete." in section
    assert "Checked by: Nobody yet." in section  # a verdict without a name is not attributed to anyone
    assert {"checked_by", "resolution"} <= set(rows[0])

    rows[0]["checked_by"] = rows[1]["checked_by"] = "A. Reviewer"
    rows[1]["resolution"] = "Regenerated."
    section = assemble.spot_check_section(rows)
    assert "Checked by: A. Reviewer, 2 items." in section
    assert "Reads as complete. History: Regenerated." in section
    assert "changed after the first check" not in section

    rows[0]["resolution"] = "First check: no. Regenerated."
    section = assemble.spot_check_section(rows)
    assert f"`{rows[0]['external_id']}` ({rows[0]['quality_tier']}): " in section.split("now match:")[1]


def test_spot_check_verdicts():
    assert [assemble.spot_check_verdict(v) for v in ["YES", " y", "No", "", "maybe"]] == ["yes", "yes", "no", "open", "open"]


def test_replace_section_needs_markers():
    text = "a\n<!-- generated:x start -->\nold\n<!-- generated:x end -->\nb"
    assert assemble.replace_section(text, "x", "new") == "a\n<!-- generated:x start -->\nnew\n<!-- generated:x end -->\nb"
    with pytest.raises(assemble.AssembleError):
        assemble.replace_section("no markers", "x", "new")


def test_new_data_test_items_import_cleanly():
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "docs" / "new_data_test" / "new_items.csv"
    items, errors = parse_items(path.read_bytes(), path.name)
    assert errors == []
    assert [i.external_id for i in items] == [f"new-{n:02d}" for n in range(1, 11)]
    assert {i.task_type for i in items} == {"support"}
