"""Generate candidate answers of four quality tiers for the 300 collected questions.

Run from the repository root after collect.py:

    python -m scripts.dataset.generate --plan          # show the plan, write handwritten.json, no API calls
    python -m scripts.dataset.generate --limit 4       # a short smoke run
    python -m scripts.dataset.generate                 # generate everything that is missing
    python -m scripts.dataset.generate --generator B   # only one model
    python -m scripts.dataset.generate --retry-flagged # redo replies that failed the checks

Two generators are configured in .env, one per model family, so the judge's
self-preference can be measured later:

    GEN_A_BASE_URL, GEN_A_MODEL, GEN_A_API_KEY, GEN_A_RPM
    GEN_B_BASE_URL, GEN_B_MODEL, GEN_B_API_KEY, GEN_B_RPM

The plan (which item gets which tier, length and writer) is fixed by a seed and
does not depend on which generators are available. About 10% of answers are
written by the author in scripts/dataset/handwritten.json; this script only
lists them there and never fills them in.

Every reply is cached in scripts/dataset/cache/gen, keyed by item, tier and
model, so a rate-limit stop loses nothing: run the same command again.
Output: scripts/dataset/generated.json.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from gradebench.analytics import model_family
from gradebench.config import load_dotenv
from gradebench.judge.client import ChatClient, JudgeError

from .collect import RAW_DIR, SEED, word_count

log = logging.getLogger("generate")

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache" / "gen"
GENERATED_FILE = HERE / "generated.json"
HANDWRITTEN_FILE = HERE / "handwritten.json"

TASKS = ("law", "tax", "support")
TIERS = ("strong", "partial", "subtly_wrong", "poor")
LENGTHS = {"short": (30, 60), "medium": (80, 130), "long": (180, 260)}
POOR_STYLES = ("generic", "evasive", "off_topic", "refusal")
HUMAN_PER_TASK = 10
HUMAN_SOURCE = "human-author"
TEMPERATURE = 0.7
MAX_ATTEMPTS = 3
NOTE_MARK = "---NOTE---"


# --------------------------------------------------------------------------
# The plan: tier, length and writer for every selected item
# --------------------------------------------------------------------------

def load_selected(raw_dir: Path = RAW_DIR) -> dict[str, list[dict]]:
    out = {}
    for task in TASKS:
        path = raw_dir / f"{task}.json"
        if not path.is_file():
            raise SystemExit(f"{path} is missing. Run 'python -m scripts.dataset.collect' first.")
        items = json.loads(path.read_text(encoding="utf-8"))["items"]
        out[task] = sorted((i for i in items if i["selected"]), key=lambda i: i["rank"])
    return out


def build_plan(selected: dict[str, list[dict]]) -> list[dict]:
    """Assign each item a tier (25% each), a writer and a length bucket.

    Writers: about 10% human author, the rest alternating between generator
    A and B inside every tier. Length buckets cycle inside every
    (tier, writer) group, so length varies within each tier on purpose.
    """
    plan = []
    for t_index, task in enumerate(TASKS):
        rng = random.Random(f"{SEED}-{task}-plan")
        items = list(selected[task])
        rng.shuffle(items)
        n = len(items)
        # Human quota per tier, e.g. 3,3,2,2, rotated by task so totals stay even across tiers.
        base, extra = divmod(round(n * HUMAN_PER_TASK / 100), len(TIERS))
        quotas = [base + (1 if (k - t_index) % len(TIERS) < extra else 0) for k in range(len(TIERS))]
        for k, tier in enumerate(TIERS):
            group = items[k::len(TIERS)]
            first = rng.choice("AB")
            other = "B" if first == "A" else "A"
            writers = ["human"] * quotas[k] + [first if j % 2 == 0 else other for j in range(len(group) - quotas[k])]
            rng.shuffle(writers)
            offsets = {w: rng.randrange(len(LENGTHS)) for w in ("A", "B", "human")}
            seen: Counter = Counter()
            for j, (item, writer) in enumerate(zip(group, writers)):
                length = list(LENGTHS)[(offsets[writer] + seen[writer]) % len(LENGTHS)]
                seen[writer] += 1
                entry = {
                    "source_id": item["source_id"],
                    "task_type": task,
                    "tier": tier,
                    "length": length,
                    "writer": writer,
                    "question": item["question"],
                    "reference_answer": item["reference_answer"],
                }
                if tier == "poor":
                    entry["poor_style"] = POOR_STYLES[(j + t_index) % len(POOR_STYLES)]
                plan.append(entry)
    plan.sort(key=lambda e: (TASKS.index(e["task_type"]), e["source_id"]))
    return plan


def plan_summary(plan: list[dict]) -> str:
    lines = []
    for task in TASKS:
        rows = [e for e in plan if e["task_type"] == task]
        lines.append(f"{task}: {len(rows)} items")
        lines.append("  tiers:   " + ", ".join(f"{t} {sum(e['tier'] == t for e in rows)}" for t in TIERS))
        lines.append("  writers: " + ", ".join(f"{w} {sum(e['writer'] == w for e in rows)}" for w in ("A", "B", "human")))
        lines.append("  lengths: " + ", ".join(f"{b} {sum(e['length'] == b for e in rows)}" for b in LENGTHS))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Prompts and reply checks
# --------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You write candidate answers for a dataset used to test answer graders. "
    "Follow the task exactly. Write the answer directly to the person who asked."
)

TASK_CONTEXT = {
    "law": "a legal question from a member of the public. Answer for the United States.",
    "tax": "a United States federal tax question from a taxpayer.",
    "support": "a message from a customer of an online store. You are the store's support agent.",
}

TIER_TASK = {
    "strong": (
        "Answer correctly and completely. Treat the reference answer as the source of truth. "
        "Reword and reorder freely, but do not copy its sentences."
    ),
    "partial": (
        "Answer in the right direction and agree with the reference, but leave out exactly one important "
        "condition, exception or step that the reference includes. Everything you do say must be correct. "
        "Do not hint that anything is missing."
    ),
    "subtly_wrong": (
        "Answer confidently and fluently. Agree with the reference except for exactly one plausible but wrong "
        "fact, such as a wrong deadline, form, threshold, number, party or step. The error must be specific and "
        "checkable against the reference. Do not hedge or flag it."
    ),
}

POOR_TASK = {
    "generic": "Give a vague, generic reply that sounds helpful but contains no specific facts or steps that answer the question.",
    "evasive": "Avoid committing to any answer. Talk around the question and suggest asking someone else, without giving specifics.",
    "off_topic": (
        "Misread the question: answer a different question about a neighbouring subject, so the reply contains "
        "nothing that answers what was actually asked."
    ),
    "refusal": "Politely decline to answer and give no useful information.",
}

# Extra rules added after the spot check, where model answers drifted from their tier: a "partial"
# answer still stated the left-out point in other words, a "subtly_wrong" note named an error that
# was not in the answer, and a "refusal" still named the feature that answers the question. They go
# only into model prompts; TIER_TASK and POOR_TASK stay as the author saw them in handwritten.json.
TIER_RULES = {
    "partial": (
        "Leave out a point that changes what the asker should do, not a minor detail such as an exact figure. "
        "Do not state that point anywhere, not even in other words."
    ),
    "subtly_wrong": (
        "The wrong fact must be written in the answer itself and must contradict the reference. "
        "Before you finish, check that the fact you name in the note really appears in your answer."
    ),
}
POOR_RULES = {
    "refusal": "Do not name any feature, page, form, step, person or resource that could help.",
}

NOTE_TASK = {
    "partial": "say exactly which condition, exception or step you left out",
    "subtly_wrong": "say exactly which fact you changed, what you wrote and what the correct fact is",
}


def _block(text: str) -> str:
    return f"<<<\n{text}\n>>>"


def build_prompt(entry: dict) -> str:
    tier = entry["tier"]
    lo, hi = LENGTHS[entry["length"]]
    parts = [f"This is {TASK_CONTEXT[entry['task_type']]}", f"Question:\n{_block(entry['question'])}"]
    if tier == "poor":
        # The poor tier never sees the reference, so it cannot leak correct content.
        style = entry["poor_style"]
        parts.append(" ".join(filter(None, (f"Your task: {POOR_TASK[style]}", POOR_RULES.get(style)))))
    else:
        parts.append(f"Reference answer (correct, for your eyes only):\n{_block(entry['reference_answer'])}")
        parts.append(" ".join(filter(None, (f"Your task: {TIER_TASK[tier]}", TIER_RULES.get(tier),
                                            "Use your own words: do not copy sentences from the reference."))))
    parts.append(f"Length: about {(lo + hi) // 2} words, between {lo} and {hi}.")
    parts.append(
        "Style: plain text, no headings and no bold. A short list is fine if it suits the answer. "
        "Do not mention a reference answer, a quality level or that this is a test."
    )
    if tier in NOTE_TASK:
        parts.append(f"After the answer, write a line containing only {NOTE_MARK} and then one sentence to {NOTE_TASK[tier]}.")
    else:
        parts.append("Reply with the answer only.")
    return "\n\n".join(parts)


_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.S)
# Typographic characters some models emit, mapped to what a person would type.
_PLAIN = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
                        "\u00a0": " ", "\u202f": " ", "\u2009": " "})
_LEAK = re.compile(r"reference answer|quality (level|tier)|subtly wrong|this is a test|---\s*note", re.I)


COPY_RUN_WORDS = 12


def copies_text(answer: str, source: str, run: int = COPY_RUN_WORDS) -> bool:
    """True if the answer repeats `run` or more consecutive words of the source.

    A copied answer lets a grader spot the one changed fact by comparing text
    instead of judging substance, so such replies are regenerated. Numbers and
    single letters are ignored: phone numbers, hours ("8 a.m.") and section
    numbers have to be repeated by any correct answer.
    """
    def words(text: str) -> list[str]:
        return [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1 and not w.isdigit()]

    src, ans = words(source), words(answer)
    runs = {tuple(src[i:i + run]) for i in range(len(src) - run + 1)}
    return any(tuple(ans[i:i + run]) in runs for i in range(len(ans) - run + 1))


def parse_reply(text: str, entry: dict) -> tuple[str, str | None, list[str]]:
    """Split a reply into (answer, note, flags). Flags other than length_off make a reply unusable."""
    text = text.translate(_PLAIN).strip()
    fence = _FENCE.match(text)
    if fence:
        text = fence.group(1).strip()
    answer, _, note = text.partition(NOTE_MARK)
    answer = re.sub(r"^\s*(candidate\s+)?answer\s*:\s*", "", answer, flags=re.I)
    answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer)            # bold
    answer = re.sub(r"^#{1,6}\s+", "", answer, flags=re.M)       # headings
    answer = re.sub(r"\n{3,}", "\n\n", answer).strip()
    note = " ".join(note.split()) or None

    flags = []
    if not answer:
        flags.append("empty")
    if entry["tier"] in NOTE_TASK and not note:
        flags.append("missing_note")
    if _LEAK.search(answer):
        flags.append("mentions_setup")
    if entry["tier"] != "poor" and copies_text(answer, entry["reference_answer"]):
        flags.append("copies_reference")
    lo, hi = LENGTHS[entry["length"]]
    if answer and not 0.6 * lo <= word_count(answer) <= 1.4 * hi:
        flags.append("length_off")
    return answer, note, flags


def usable(flags: list[str]) -> bool:
    return not set(flags) - {"length_off"}


# --------------------------------------------------------------------------
# Generators and cache
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Generator:
    slot: str
    base_url: str
    api_key: str
    model: str
    rpm: int


def load_generators(env: dict[str, str]) -> dict[str, Generator]:
    gens = {}
    for slot in ("A", "B"):
        base_url = env.get(f"GEN_{slot}_BASE_URL", "").strip().rstrip("/")
        model = env.get(f"GEN_{slot}_MODEL", "").strip()
        if base_url and model:
            gens[slot] = Generator(slot, base_url, env.get(f"GEN_{slot}_API_KEY", "").strip(), model,
                                   int(env.get(f"GEN_{slot}_RPM", "10")))
    if len(gens) == 2 and model_family(gens["A"].model) == model_family(gens["B"].model):
        raise SystemExit(
            f"GEN_A_MODEL ({gens['A'].model}) and GEN_B_MODEL ({gens['B'].model}) are the same model family. "
            "Use two families so the self-preference check has something to compare."
        )
    return gens


def cache_path(cache_dir: Path, entry: dict, model: str) -> Path:
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "_", model)
    return cache_dir / f"{entry['source_id']}__{entry['tier']}__{safe_model}.json"


def read_cache(path: Path, entry: dict) -> dict | None:
    if not path.is_file():
        return None
    cached = json.loads(path.read_text(encoding="utf-8"))
    if cached.get("length") != entry["length"]:
        return None
    # A reply written for an older version of the question or reference is stale.
    prompt = cached.get("prompt", "")
    if _block(entry["question"]) not in prompt or (
            entry["tier"] != "poor" and _block(entry["reference_answer"]) not in prompt):
        return None
    return cached


def generate_one(client: ChatClient, entry: dict, model: str) -> dict:
    """Ask for one answer, retrying replies that fail the checks. Returns the cache record."""
    prompt = build_prompt(entry)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = client.chat(SYSTEM_PROMPT, prompt, TEMPERATURE)
        answer, note, flags = parse_reply(reply.text, entry)
        if usable(flags):
            break
        log.warning("%s attempt %d unusable: %s", entry["source_id"], attempt, ", ".join(flags))
    return {
        "source_id": entry["source_id"],
        "tier": entry["tier"],
        "length": entry["length"],
        "model": model,
        "temperature": TEMPERATURE,
        "attempts": attempt,
        "prompt": prompt,
        "raw_reply": reply.text,
        "answer": answer,
        "note": note,
        "flags": flags,
        "words": word_count(answer),
        "latency_ms": reply.latency_ms,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def run_generation(plan: list[dict], gens: dict[str, Generator], clients: dict[str, ChatClient],
                   cache_dir: Path = CACHE_DIR, *, limit: int | None = None, retry_flagged: bool = False,
                   redo: frozenset[str] = frozenset()) -> dict[str, int]:
    """Generate every missing answer for the configured generators. Returns counts by outcome.

    Source ids in `redo` are generated again even if cached (used for spot-check misses).
    """
    todo = []
    for entry in plan:
        gen = gens.get(entry["writer"])
        if gen is None:
            continue
        cached = read_cache(cache_path(cache_dir, entry, gen.model), entry)
        if cached is None or entry["source_id"] in redo or (retry_flagged and not usable(cached["flags"])):
            todo.append(entry)
    if limit is not None:
        todo = todo[:limit]

    counts: Counter = Counter()
    dead: set[str] = set()
    cache_dir.mkdir(parents=True, exist_ok=True)
    for n, entry in enumerate(todo, start=1):
        slot = entry["writer"]
        if slot in dead:
            counts["skipped"] += 1
            continue
        gen = gens[slot]
        try:
            record = generate_one(clients[slot], entry, gen.model)
        except JudgeError as exc:
            if exc.fatal:
                log.error("Generator %s (%s) stopped: %s", slot, gen.model, exc)
                dead.add(slot)
                counts["skipped"] += 1
            else:
                log.error("%s failed, will retry on the next run: %s", entry["source_id"], exc)
                counts["failed"] += 1
            continue
        path = cache_path(cache_dir, entry, gen.model)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        outcome = "ok" if usable(record["flags"]) else "flagged"
        counts[outcome] += 1
        log.info("[%d/%d] %s %s %s %s: %s, %d words%s", n, len(todo), slot, entry["source_id"], entry["tier"],
                 entry["length"], outcome, record["words"], f" ({', '.join(record['flags'])})" if record["flags"] else "")
    return dict(counts)


# --------------------------------------------------------------------------
# Hand-written answers and the combined output
# --------------------------------------------------------------------------

HANDWRITTEN_HELP = (
    "Answers written by the author, about 10% of the dataset. Fill in candidate_answer for each item, "
    "following its tier and length. For tier 'poor' the reference is left out on purpose: write the answer "
    "from the question alone, in the given poor_style. This file is never filled in by a script."
)


def sync_handwritten(plan: list[dict], path: Path = HANDWRITTEN_FILE) -> tuple[int, int]:
    """Make the file list exactly the plan's human items, keeping answers already written."""
    existing = {}
    if path.is_file():
        existing = {e["source_id"]: e.get("candidate_answer", "") for e in json.loads(path.read_text(encoding="utf-8"))["items"]}
    items = []
    for entry in plan:
        if entry["writer"] != "human":
            continue
        lo, hi = LENGTHS[entry["length"]]
        item = {k: entry[k] for k in ("source_id", "task_type", "tier", "length")}
        item["target_words"] = f"{lo} to {hi}"
        if "poor_style" in entry:
            item["poor_style"] = entry["poor_style"]
            item["poor_style_means"] = POOR_TASK[entry["poor_style"]]
        else:
            item["tier_means"] = TIER_TASK[entry["tier"]]
        item["question"] = entry["question"]
        if entry["tier"] != "poor":
            item["reference_answer"] = entry["reference_answer"]
        item["candidate_answer"] = existing.get(entry["source_id"], "")
        items.append(item)
    doc = {"help": HANDWRITTEN_HELP, "items": items}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return len(items), sum(1 for i in items if i["candidate_answer"].strip())


def write_generated(plan: list[dict], gens: dict[str, Generator], cache_dir: Path = CACHE_DIR,
                    handwritten: Path = HANDWRITTEN_FILE, out: Path = GENERATED_FILE) -> Counter:
    written = {}
    if handwritten.is_file():
        written = {e["source_id"]: e["candidate_answer"].strip() for e in json.loads(handwritten.read_text(encoding="utf-8"))["items"]}
    rows, status = [], Counter()
    for entry in plan:
        row = {k: entry[k] for k in ("source_id", "task_type", "tier", "length", "writer")}
        if "poor_style" in entry:
            row["poor_style"] = entry["poor_style"]
        if entry["writer"] == "human":
            answer = written.get(entry["source_id"], "")
            row.update(candidate_source=HUMAN_SOURCE, candidate_answer=answer or None, note=None, flags=[],
                       status="ok" if answer else "pending")
            if answer:
                row["words"] = word_count(answer)
        else:
            gen = gens.get(entry["writer"])
            cached = read_cache(cache_path(cache_dir, entry, gen.model), entry) if gen else None
            if cached is None:
                row.update(candidate_source=gen.model if gen else None, candidate_answer=None, note=None, flags=[], status="pending")
            else:
                row.update(candidate_source=cached["model"], candidate_answer=cached["answer"], note=cached["note"],
                           flags=cached["flags"], words=cached["words"],
                           status="ok" if usable(cached["flags"]) else "flagged")
        status[row["status"]] += 1
        rows.append(row)
    doc = {"seed": SEED, "temperature": TEMPERATURE, "lengths": LENGTHS, "items": rows}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return status


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plan", action="store_true", help="print the plan and update handwritten.json, no API calls")
    parser.add_argument("--generator", choices=("A", "B"), help="use only this generator")
    parser.add_argument("--task", choices=TASKS, help="only items of this task type")
    parser.add_argument("--limit", type=int, help="stop after this many new answers")
    parser.add_argument("--retry-flagged", action="store_true", help="regenerate cached replies that failed the checks")
    parser.add_argument("--redo", action="append", default=[], metavar="SOURCE_ID",
                        help="generate this item again even if cached (repeatable), e.g. a spot-check miss")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    plan = build_plan(load_selected())
    total, filled = sync_handwritten(plan)
    if args.plan:
        print(plan_summary(plan))
        print(f"hand-written: {filled} of {total} filled in {HANDWRITTEN_FILE}")
        return 0

    load_dotenv(Path.cwd() / ".env")
    gens = load_generators(dict(os.environ))
    if args.generator:
        gens = {k: v for k, v in gens.items() if k == args.generator}
    if not gens:
        log.error("No generator configured. Set GEN_A_BASE_URL and GEN_A_MODEL (and the B pair) in .env, see .env.example.")
        return 2
    for slot, gen in gens.items():
        log.info("Generator %s: %s at %s, %d requests per minute", slot, gen.model, gen.base_url, gen.rpm)

    model_ids = {e["source_id"] for e in plan if e["writer"] != "human"}
    unknown = sorted(set(args.redo) - model_ids)
    if unknown:
        log.error("--redo ids not in the plan as model-written items: %s", ", ".join(unknown))
        return 2
    work = [e for e in plan if not args.task or e["task_type"] == args.task]
    clients = {slot: ChatClient(g.base_url, g.api_key, g.model, rpm=g.rpm) for slot, g in gens.items()}
    try:
        counts = run_generation(work, gens, clients, limit=args.limit, retry_flagged=args.retry_flagged,
                                redo=frozenset(args.redo))
    except KeyboardInterrupt:
        log.warning("Interrupted. Everything generated so far is cached; run the same command to continue.")
        counts = {}
    finally:
        for c in clients.values():
            c.close()

    all_gens = load_generators(dict(os.environ))  # report on both slots even if --generator was used
    status = write_generated(plan, all_gens)
    log.info("This run: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing new")
    log.info("%s: %s", GENERATED_FILE.name, ", ".join(f"{k} {v}" for k, v in sorted(status.items())))
    return 0 if not counts.get("failed") and not counts.get("skipped") else 1


if __name__ == "__main__":
    sys.exit(main())
