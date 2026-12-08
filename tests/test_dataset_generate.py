"""Tests for the candidate answer generator: plan, prompts, reply checks, caching and outputs."""
import json
from collections import Counter

import httpx
import pytest

from gradebench.judge.client import ChatClient
from scripts.dataset import generate as gen


def _selected():
    return {
        task: [{"source_id": f"{task}-{i:03d}", "rank": i, "question": f"Q {task} {i}?",
                "reference_answer": f"Reference {task} {i}."} for i in range(100)]
        for task in gen.TASKS
    }


@pytest.fixture(scope="module")
def plan():
    return gen.build_plan(_selected())


def test_plan_balances_tiers_writers_and_lengths(plan):
    for task in gen.TASKS:
        rows = [e for e in plan if e["task_type"] == task]
        assert len(rows) == 100
        assert Counter(e["tier"] for e in rows) == {t: 25 for t in gen.TIERS}
        writers = Counter(e["writer"] for e in rows)
        assert writers["human"] == 10 and abs(writers["A"] - writers["B"]) <= 2
        for tier in gen.TIERS:
            tier_rows = [e for e in rows if e["tier"] == tier]
            assert 2 <= sum(e["writer"] == "human" for e in tier_rows) <= 3
            assert len({e["length"] for e in tier_rows}) == 3  # length varies inside every tier
    assert all(("poor_style" in e) == (e["tier"] == "poor") for e in plan)


def test_plan_is_reproducible(plan):
    assert gen.build_plan(_selected()) == plan


def _entry(tier="subtly_wrong", length="short", **extra):
    entry = {"source_id": "law-001", "task_type": "law", "tier": tier, "length": length, "writer": "A",
             "question": "Is a verbal contract binding?", "reference_answer": "Usually yes, with exceptions."}
    entry.update(extra)
    return entry


def test_prompt_hides_reference_from_poor_tier_and_asks_for_notes():
    poor = gen.build_prompt(_entry(tier="poor", poor_style="refusal"))
    assert "Usually yes" not in poor and gen.POOR_TASK["refusal"] in poor
    wrong = gen.build_prompt(_entry())
    assert "Usually yes" in wrong and gen.NOTE_MARK in wrong
    assert gen.NOTE_MARK not in gen.build_prompt(_entry(tier="strong"))


def test_spot_check_rules_reach_model_prompts_but_not_the_author_guide(plan, tmp_path):
    assert gen.TIER_RULES["partial"] in gen.build_prompt(_entry(tier="partial"))
    assert gen.TIER_RULES["subtly_wrong"] in gen.build_prompt(_entry())
    assert gen.POOR_RULES["refusal"] in gen.build_prompt(_entry(tier="poor", poor_style="refusal"))
    hw = tmp_path / "handwritten.json"
    gen.sync_handwritten(plan, hw)
    guide = hw.read_text(encoding="utf-8")
    rules = list(gen.TIER_RULES.values()) + list(gen.POOR_RULES.values())
    assert not any(json.dumps(r)[1:-1] in guide for r in rules)


def test_parse_reply_handles_fences_notes_and_labels():
    words = " ".join(["word"] * 40)
    text = f"```text\nAnswer: **Yes**, {words}\n---NOTE---\nChanged the deadline\nfrom 30 to 60 days.\n```"
    answer, note, flags = gen.parse_reply(text, _entry())
    assert answer.startswith("Yes, word") and "**" not in answer
    assert note == "Changed the deadline from 30 to 60 days."
    assert flags == []


def test_parse_reply_normalises_typographic_dashes_and_spaces():
    answer, _, _ = gen.parse_reply("A caption‑on phone costs — nothing.", _entry(tier="strong"))
    assert answer == "A caption-on phone costs - nothing."


def test_parse_reply_flags_copied_reference_but_not_for_poor():
    ref = "You must file the return within sixty days of the notice or the penalty applies to the full amount owed."
    entry = _entry(tier="partial", reference_answer=ref)
    copied = "Note that " + ref + " " + " ".join(["more"] * 30) + f"\n{gen.NOTE_MARK}\nLeft out X."
    assert "copies_reference" in gen.parse_reply(copied, entry)[2]
    reworded = ("File within sixty days after the notice arrives, otherwise a penalty is charged on everything you owe. "
                + " ".join(["more"] * 30) + f"\n{gen.NOTE_MARK}\nLeft out X.")
    assert gen.parse_reply(reworded, entry)[2] == []
    contact = "Call us Monday to Friday, 8 a.m. to 8 p.m. Eastern Time at (800) 555-0142 for help."
    assert not gen.copies_text("We answer Monday to Saturday, 8 a.m. to 8 p.m. Eastern Time at (800) 555-0142.", contact)
    poor = _entry(tier="poor", poor_style="generic", reference_answer=ref)
    assert "copies_reference" not in gen.parse_reply(copied.split(gen.NOTE_MARK)[0], poor)[2]


def test_parse_reply_flags_problems():
    _, _, flags = gen.parse_reply("Short.", _entry())
    assert "missing_note" in flags and "length_off" in flags
    _, _, flags = gen.parse_reply(" ".join(["x"] * 40) + " Unlike the reference answer, this is shorter.", _entry(tier="strong"))
    assert "mentions_setup" in flags
    assert gen.usable(["length_off"]) and not gen.usable(["length_off", "empty"])


def test_load_generators_requires_two_families():
    env = {"GEN_A_BASE_URL": "http://a/v1", "GEN_A_MODEL": "gemini-2.5-flash",
           "GEN_B_BASE_URL": "http://b/v1/", "GEN_B_MODEL": "llama-3.3-70b-versatile", "GEN_B_RPM": "30"}
    gens = gen.load_generators(env)
    assert gens["B"].base_url == "http://b/v1" and gens["B"].rpm == 30 and gens["A"].rpm == 10
    env["GEN_B_MODEL"] = "gemini-2.0-flash"
    with pytest.raises(SystemExit, match="same model family"):
        gen.load_generators(env)
    assert set(gen.load_generators({"GEN_B_BASE_URL": "http://b", "GEN_B_MODEL": "llama-3"})) == {"B"}


def _client(handler, model="gemini-2.5-flash"):
    return ChatClient("http://fake/v1", "k", model, rpm=0, max_attempts=1,
                      transport=httpx.MockTransport(handler), sleep=lambda s: None)


def _good_handler(calls):
    def handler(request):
        prompt = json.loads(request.content)["messages"][-1]["content"]
        calls.append(prompt)
        lo, hi = next(v for k, v in gen.LENGTHS.items() if f"between {v[0]} and {v[1]}" in prompt)
        text = " ".join(["word"] * ((lo + hi) // 2))
        if gen.NOTE_MARK in prompt:
            text += f"\n{gen.NOTE_MARK}\nLeft out the exception."
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})
    return handler


def test_run_generation_caches_and_resumes(plan, tmp_path):
    gens = {"A": gen.Generator("A", "http://fake/v1", "k", "gemini-2.5-flash", 0)}
    calls = []
    counts = gen.run_generation(plan, gens, {"A": _client(_good_handler(calls))}, tmp_path, limit=5)
    assert counts == {"ok": 5} and len(calls) == 5
    assert len(list(tmp_path.glob("*.json"))) == 5

    first_run = list(calls)
    calls.clear()
    counts = gen.run_generation(plan, gens, {"A": _client(_good_handler(calls))}, tmp_path, limit=5)
    assert counts == {"ok": 5}
    assert len(list(tmp_path.glob("*.json"))) == 10
    assert not set(calls) & set(first_run)  # cached items were not asked for again


def test_run_generation_retries_unusable_replies_then_records_flags(plan, tmp_path):
    entry = next(e for e in plan if e["writer"] == "A" and e["tier"] == "partial")
    gens = {"A": gen.Generator("A", "http://fake/v1", "k", "gemini-2.5-flash", 0)}
    calls = []

    def no_note(request):
        calls.append(1)
        return httpx.Response(200, json={"choices": [{"message": {"content": " ".join(["w"] * 100)}}]})

    counts = gen.run_generation([entry], gens, {"A": _client(no_note)}, tmp_path)
    assert counts == {"flagged": 1} and len(calls) == gen.MAX_ATTEMPTS
    record = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert "missing_note" in record["flags"] and record["attempts"] == gen.MAX_ATTEMPTS

    calls.clear()
    assert gen.run_generation([entry], gens, {"A": _client(no_note)}, tmp_path) == {}
    gen.run_generation([entry], gens, {"A": _client(_good_handler([]))}, tmp_path, retry_flagged=True)
    record = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert record["flags"] == [] and record["note"] == "Left out the exception."


def test_run_generation_redoes_stale_and_requested_items(plan, tmp_path):
    entries = [e for e in plan if e["writer"] == "A" and e["tier"] == "strong"][:3]
    gens = {"A": gen.Generator("A", "http://fake/v1", "k", "gemini-2.5-flash", 0)}
    assert gen.run_generation(entries, gens, {"A": _client(_good_handler([]))}, tmp_path) == {"ok": 3}
    assert gen.run_generation(entries, gens, {"A": _client(_good_handler([]))}, tmp_path) == {}
    changed = dict(entries[0], reference_answer=entries[0]["reference_answer"][:-1])  # a trimmed tail counts
    counts = gen.run_generation([changed] + entries[1:], gens, {"A": _client(_good_handler([]))}, tmp_path,
                                redo=frozenset({entries[2]["source_id"]}))
    assert counts == {"ok": 2}
    cached = gen.read_cache(gen.cache_path(tmp_path, changed, "gemini-2.5-flash"), changed)
    assert gen._block(changed["reference_answer"]) in cached["prompt"]


def test_bad_key_stops_that_generator_without_caching(plan, tmp_path):
    gens = {"A": gen.Generator("A", "http://fake/v1", "bad", "gemini-2.5-flash", 0)}
    calls = []

    def unauthorised(request):
        calls.append(1)
        return httpx.Response(401, json={"error": {"message": "API key not valid"}})

    counts = gen.run_generation(plan, gens, {"A": _client(unauthorised)}, tmp_path, limit=4)
    assert counts == {"skipped": 4} and len(calls) == 1
    assert not list(tmp_path.glob("*.json"))


def test_handwritten_file_keeps_answers_and_generated_reports_status(plan, tmp_path):
    hw = tmp_path / "handwritten.json"
    total, filled = gen.sync_handwritten(plan, hw)
    assert (total, filled) == (30, 0)
    doc = json.loads(hw.read_text(encoding="utf-8"))
    poor = next(i for i in doc["items"] if i["tier"] == "poor")
    assert "reference_answer" not in poor and poor["poor_style_means"]
    doc["items"][0]["candidate_answer"] = "An answer the author wrote."
    hw.write_text(json.dumps(doc), encoding="utf-8")
    assert gen.sync_handwritten(plan, hw) == (30, 1)

    cache = tmp_path / "cache"
    gens = {"A": gen.Generator("A", "http://fake/v1", "k", "gemini-2.5-flash", 0)}
    gen.run_generation(plan, gens, {"A": _client(_good_handler([]))}, cache, limit=3)
    out = tmp_path / "generated.json"
    status = gen.write_generated(plan, gens, cache, hw, out)
    assert status == {"ok": 4, "pending": 296}
    rows = json.loads(out.read_text(encoding="utf-8"))["items"]
    human = next(r for r in rows if r["candidate_answer"] == "An answer the author wrote.")
    assert human["candidate_source"] == gen.HUMAN_SOURCE
    assert {r["candidate_source"] for r in rows if r["writer"] == "B"} == {None}
