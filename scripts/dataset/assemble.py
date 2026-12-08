"""Assemble the bundled 300-item dataset, the author's spot-check sheet and DATA_SOURCES.md numbers.

Run from the repository root after collect.py and generate.py:

    python -m scripts.dataset.assemble --spot-check   # write spot_check.csv (10 random items per task)
    python -m scripts.dataset.assemble                # validate, write the dataset, update DATA_SOURCES.md

The dataset is checked with the app's own importer, so it imports exactly as
a reviewer's upload would. Every count in DATA_SOURCES.md between the
"generated" markers is written here from the data, never by hand.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

from gradebench.analytics import model_family
from gradebench.importer import parse_items

from .collect import RAW_DIR, SEED, word_count
from .generate import GENERATED_FILE, HUMAN_SOURCE, TASKS, TIERS

log = logging.getLogger("assemble")

ROOT = Path(__file__).resolve().parents[2]
DATASET_FILE = ROOT / "gradebench" / "seed" / "sample_300.json"
DATA_SOURCES_FILE = ROOT / "DATA_SOURCES.md"
SPOT_CHECK_FILE = Path(__file__).resolve().parent / "spot_check.csv"
SPOT_CHECK_PER_TASK = 10
SPOT_CHECK_COLUMNS = ["external_id", "task_type", "quality_tier", "candidate_source", "generator_note",
                      "question", "reference_answer", "candidate_answer", "tier_matches", "comment",
                      "checked_by", "resolution"]


class AssembleError(Exception):
    """The inputs are incomplete or invalid; the message says what to do."""


# --------------------------------------------------------------------------
# Building and validating the dataset
# --------------------------------------------------------------------------

def load_inputs(raw_dir: Path = RAW_DIR, generated: Path = GENERATED_FILE) -> tuple[dict[str, dict], list[dict]]:
    raw = {}
    for task in TASKS:
        doc = json.loads((raw_dir / f"{task}.json").read_text(encoding="utf-8"))
        raw.update({i["source_id"]: i for i in doc["items"] if i["selected"]})
    if not generated.is_file():
        raise AssembleError(f"{generated} is missing. Run 'python -m scripts.dataset.generate' first.")
    return raw, json.loads(generated.read_text(encoding="utf-8"))["items"]


def build_items(raw: dict[str, dict], generated: list[dict]) -> list[dict]:
    not_ready = [f"{g['source_id']} ({g['status']})" for g in generated if g["status"] != "ok"]
    if not_ready:
        raise AssembleError("Some candidate answers are not ready: " + ", ".join(not_ready)
                            + ". Run generate again, or finish scripts/dataset/handwritten.json.")
    missing = set(raw) - {g["source_id"] for g in generated}
    if missing:
        raise AssembleError(f"{len(missing)} selected items have no candidate answer, e.g. {sorted(missing)[:3]}. "
                            "Run 'python -m scripts.dataset.generate'.")
    items = []
    for g in generated:
        src = raw[g["source_id"]]
        items.append({
            "external_id": g["source_id"],
            "task_type": g["task_type"],
            "question": src["question"],
            "reference_answer": src["reference_answer"],
            "candidate_answer": g["candidate_answer"],
            "candidate_source": g["candidate_source"],
            "quality_tier": g["tier"],
            "source_url": src["source_url"],
            "licence": src["licence"],
        })
    items.sort(key=lambda i: (TASKS.index(i["task_type"]), i["external_id"]))
    return items


def validate(items: list[dict]) -> None:
    """Check with the app's importer plus the dataset rules from the build plan."""
    data = json.dumps({"items": items}, ensure_ascii=False).encode("utf-8")
    parsed, errors = parse_items(data, DATASET_FILE.name)
    if errors:
        raise AssembleError("The importer rejects the dataset:\n  " + "\n  ".join(errors[:20]))
    problems = []
    if len(parsed) != 300:
        problems.append(f"expected 300 items, found {len(parsed)}")
    for task in TASKS:
        rows = [i for i in items if i["task_type"] == task]
        if len(rows) != 100:
            problems.append(f"{task}: expected 100 items, found {len(rows)}")
        tiers = Counter(i["quality_tier"] for i in rows)
        if set(tiers) != set(TIERS):
            problems.append(f"{task}: tiers present {sorted(tiers)}, need all of {list(TIERS)}")
    families = {model_family(i["candidate_source"]) for i in items if i["candidate_source"] != HUMAN_SOURCE}
    if len(families) < 2:
        problems.append(f"need answers from at least two model families, found {sorted(families)}")
    if problems:
        raise AssembleError("Dataset rules not met: " + "; ".join(problems))


def write_dataset(items: list[dict], path: Path = DATASET_FILE) -> None:
    doc = {
        "description": ("GradeBench sample dataset: 100 law, 100 tax and 100 support items built from public "
                        "questions, with candidate answers of four intended quality tiers. See DATA_SOURCES.md."),
        "licence_note": ("Each item keeps the licence of its source text in 'licence' and a link in 'source_url'. "
                         "These fields are for attribution; the importer ignores them."),
        "items": items,
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------
# Spot check
# --------------------------------------------------------------------------

def spot_check_sample(items: list[dict]) -> list[dict]:
    """10 random items per task type, 2 or 3 from every tier, so each tier label gets checked."""
    rng = random.Random(f"{SEED}-spot-check")
    sample = []
    for t_index, task in enumerate(TASKS):
        base, extra = divmod(SPOT_CHECK_PER_TASK, len(TIERS))
        for k, tier in enumerate(TIERS):
            quota = base + (1 if (k - t_index) % len(TIERS) < extra else 0)
            pool = [i for i in items if i["task_type"] == task and i["quality_tier"] == tier]
            sample += rng.sample(pool, quota)
    return sample


def write_spot_check(items: list[dict], generated: list[dict], path: Path = SPOT_CHECK_FILE) -> None:
    if path.exists():
        raise AssembleError(f"{path} already exists. It may hold your verdicts, so it is not overwritten. "
                            "Delete it first if you really want a fresh sheet.")
    notes = {g["source_id"]: g.get("note") or "" for g in generated}
    # utf-8-sig so Excel on Windows shows accented and curly characters correctly.
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SPOT_CHECK_COLUMNS)
        writer.writeheader()
        for item in spot_check_sample(items):
            row = {k: item.get(k, "") for k in SPOT_CHECK_COLUMNS}
            row["generator_note"] = notes.get(item["external_id"], "")
            writer.writerow(row)


def read_spot_check(path: Path = SPOT_CHECK_FILE) -> list[dict] | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def spot_check_verdict(value: str) -> str:
    """'yes', 'no', or 'open' for a blank cell or anything that is not a clear yes or no."""
    v = (value or "").strip().lower()
    if v in ("yes", "y"):
        return "yes"
    if v in ("no", "n"):
        return "no"
    return "open"


# --------------------------------------------------------------------------
# DATA_SOURCES.md generated sections
# --------------------------------------------------------------------------

def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def summary_section(items: list[dict]) -> str:
    rows = []
    for task in TASKS:
        t = [i for i in items if i["task_type"] == task]
        rows.append([task, len(t)] + [sum(i["quality_tier"] == tier for i in t) for tier in TIERS])
    out = [_table(["Task type", "Items"] + list(TIERS), rows), ""]

    sources = Counter(i["candidate_source"] for i in items)
    out.append(_table(["Candidate source", "Family", "Items"],
                      [[s, "author" if s == HUMAN_SOURCE else model_family(s), n] for s, n in sources.most_common()]))
    out.append("")

    words = []
    for task in TASKS:
        t = [i for i in items if i["task_type"] == task]
        words.append([task,
                      statistics.median(word_count(i["question"]) for i in t),
                      statistics.median(word_count(i["reference_answer"]) for i in t),
                      statistics.median(word_count(i["candidate_answer"]) for i in t)])
    out.append(_table(["Task type", "Median question words", "Median reference words", "Median candidate words"], words))
    out.append("")
    licences = Counter(i["licence"] for i in items)
    out.append(_table(["Licence of the source text", "Items"], [[k, v] for k, v in licences.most_common()]))
    return "\n".join(out)


def spot_check_section(rows: list[dict] | None) -> str:
    if rows is None:
        return "The spot-check sheet has not been created yet."
    verdicts = [(r["task_type"], spot_check_verdict(r["tier_matches"]), r) for r in rows]
    open_n = sum(v == "open" for _, v, _ in verdicts)
    checkers = Counter((r.get("checked_by") or "").strip() for _, v, r in verdicts if v != "open")
    who = " and ".join(f"{name}, {n} items" for name, n in sorted(checkers.items()) if name) or "Nobody yet"
    table = _table(["Task type", "Checked", "Tier matches", "Tier does not match", "Not yet checked"],
                   [[t, sum(1 for tt, v, _ in verdicts if tt == t and v in ("yes", "no")),
                     sum(1 for tt, v, _ in verdicts if tt == t and v == "yes"),
                     sum(1 for tt, v, _ in verdicts if tt == t and v == "no"),
                     sum(1 for tt, v, _ in verdicts if tt == t and v == "open")] for t in TASKS])
    out = [f"{len(rows)} items were drawn at random (seed {SEED}, 2 or 3 per tier per task type) and read to "
           f"decide whether each candidate answer matches its intended tier. Checked by: {who}. "
           "Verdicts are for the answers as they are in the dataset.", "", table]
    if open_n:
        out += ["", f"{open_n} items are still to be checked."]

    def line(r: dict, with_history: bool) -> str:
        text = f"- `{r['external_id']}` ({r['quality_tier']}): {r['comment'].strip() or 'no reason given'}"
        history = (r.get("resolution") or "").strip()
        return text + (f" History: {history}" if with_history and history else "")

    misses = [r for _, v, r in verdicts if v == "no"]
    if misses:
        out += ["", "Items where the tier does not match, with the reason and what was tried:", ""]
        out += [line(r, True) for r in misses]
    changed = [r for _, v, r in verdicts if v == "yes" and (r.get("resolution") or "").strip()]
    if changed:
        out += ["", "Items whose answer was changed after the first check and now match:", ""]
        out += [f"{line(r, False)} History: {r['resolution'].strip()}" for r in changed]
    return "\n".join(out)


def attribution_section(items: list[dict], raw: dict[str, dict]) -> str:
    law = [i for i in items if i["task_type"] == "law"]
    rows = []
    for i in law:
        att = raw[i["external_id"]]["attribution"]
        title = i["question"].split("\n", 1)[0].replace("|", "/")
        rows.append([f"`{i['external_id']}`", f"[{title}]({i['source_url']})", att["question_author"],
                     f"[{att['answer_author']}]({att['answer_url']})", i["licence"]])
    return _table(["Item", "Question", "Asked by", "Answer by", "Licence"], rows)


def replace_section(text: str, name: str, body: str) -> str:
    pattern = re.compile(rf"(<!-- generated:{name} start -->\n).*?(<!-- generated:{name} end -->)", re.S)
    if not pattern.search(text):
        raise AssembleError(f"DATA_SOURCES.md has no 'generated:{name}' markers.")
    return pattern.sub(lambda m: m.group(1) + body + "\n" + m.group(2), text)


def update_data_sources(items: list[dict], raw: dict[str, dict], spot_rows: list[dict] | None,
                        path: Path = DATA_SOURCES_FILE) -> None:
    text = path.read_text(encoding="utf-8")
    text = replace_section(text, "summary", summary_section(items))
    text = replace_section(text, "spot-check", spot_check_section(spot_rows))
    text = replace_section(text, "attribution", attribution_section(items, raw))
    path.write_text(text, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--spot-check", action="store_true", help="write the spot-check sheet for the author")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        raw, generated = load_inputs()
        items = build_items(raw, generated)
        validate(items)
        if args.spot_check:
            write_spot_check(items, generated)
            log.info("Wrote %s. Open it in Excel or a text editor and fill in tier_matches (yes or no) and a "
                     "comment for each row, then run this command without --spot-check.", SPOT_CHECK_FILE)
            return 0
        write_dataset(items)
        update_data_sources(items, raw, read_spot_check())
    except AssembleError as exc:
        log.error("%s", exc)
        return 1
    log.info("Wrote %s (%d items) and updated %s", DATASET_FILE, len(items), DATA_SOURCES_FILE.name)
    spot = read_spot_check()
    if spot is not None:
        counts = Counter(spot_check_verdict(r["tier_matches"]) for r in spot)
        log.info("Spot check: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
