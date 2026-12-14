# GradeBench build plan

Read this file fully before touching code. It holds the client brief, the scoring rubric, the current state, the house rules and a day-by-day plan with done-criteria. Work through the plan in order. Tick items off in the "Progress log" at the bottom as you finish them.

---

## 1. The brief (from Cehpoint, condensed but complete)

**Product:** an installable grading platform. Load questions and model answers, let human graders score them blind in a clean web UI, run an automatic LLM judge on the same items with configurable rubrics, measure agreement with proper statistics, and write a study of when the judge can be trusted.

**Why:** Cehpoint grades AI answers for its law, tax and support products. Human grading is slow. An automatic judge helps only where it agrees with humans. The platform must let an evaluation lead decide, per task, whether to trust automatic grading.

**Quality bar (their words, paraphrased):** a complete, working product a reviewer installs on a clean computer using only the README and uses straight away for real work. Not a demo or a set of screens. AI tools are allowed, but the author is responsible for every line, screen and sentence. Unfinished, non-installing, or "generated but unchecked" work fails.

### In scope
- Dataset import (CSV or JSON) of questions, reference answers and candidate answers. A bundled set of **300 items across three task types**.
- Blind human grading UI with rubric, keyboard shortcuts, comments, multiple graders and progress tracking.
- Automatic judge runner with rubric prompt templates, local model or LLM API, **position swap and repeated runs**.
- Agreement analytics: **Cohen's and Fleiss' kappa, Spearman correlation, confusion matrices, disagreement browser**.
- Bias probes: **answer length, position, self-preference**.
- **Study report** on when the judge agrees with humans and when it does not.

### Out of scope
Training a judge model, real client data, crowd-sourcing platforms.

### Data requirement
A 300-item dataset built from **public questions** with answers of **varying quality**, plus **human grades from the author and at least one other real person**.

### Hand-in
1. Installable platform with the 300-item sample dataset.
2. Study report with agreement statistics.
3. Versioned release zip (or installer) with source, README and CHANGELOG.
4. A 5 to 8 minute demo video showing install and real use.
5. Zip and video uploaded to Google Drive, link shared.

### How they check it (acceptance tests, treat as hard requirements)
- [ ] A reviewer installs it on a clean machine using only the README in **under 15 minutes**.
- [ ] It runs end to end on the included sample data **and on new data the reviewer provides**.
- [ ] Graders **cannot see** other graders' scores or the judge's score while grading.
- [ ] Kappa and correlation values **match a reference calculation on an included test fixture**.
- [ ] The disagreement browser lists items where judge and humans differ most, **with both rationales**.
- [ ] Code, UI text and docs are clear and consistent; **nothing is placeholder or unfinished**.

### Scoring weights
| Area | Weight | What they look for |
|---|---|---|
| Installs and works end to end | 25% | Clean install from README alone, sample data loads, every main flow works without manual fixes |
| Usefulness for the real user | 20% | A Cehpoint evaluation lead could use it tomorrow: a defensible answer to where automatic grading can replace humans |
| Code quality and structure | 20% | Clear layout, sensible data model, validation, no secrets in code, no dead or unexplained generated code |
| UX and writing | 15% | Neat consistent screens and labels, helpful empty and error states, plain precise wording |
| Reliability, tests, observability | 10% | Passing automated tests, clear logs, health or status view, errors handled visibly |
| Docs and demo | 10% | README, CHANGELOG, honest demo video of install and real use |

When in doubt, optimise for the 25% and 20% rows: it must install cleanly and the verdict must be defensible.

---

## 2. House rules (follow these every session)

1. **Never fabricate human grades.** Human grades come only from real people using the UI. Do not write scripts that insert human grades, do not "simulate" a second grader for the study. Test fixtures may contain fake grades, but they live in `tests/` only and never reach the bundled dataset or the report.
2. **Never fabricate results.** Every number in the study report is computed by the app from stored grades. No hand-typed statistics.
3. **Debug as you write.** After every meaningful change, run `pytest -q`. After any UI change, run the app and look at the page (Playwright screenshot or a browser). Do not stack up untested work.
4. **No placeholders.** No "TODO", "lorem ipsum", "coming soon", fake links or dead buttons in anything a reviewer sees. If a feature is not ready, it does not appear in the UI.
5. **No dead code.** Remove unused functions, imports and files. Every module has a one-line docstring saying what it is for.
6. **No secrets in code or in the zip.** Keys come from `.env`. `.env` is in `.gitignore` and `.dockerignore`. Before every release, grep for keys.
7. **Writing style for all docs and UI text:** plain, precise, human-sounding. **No em dashes.** No hype words ("seamless", "robust", "leverage", "cutting-edge"). Short sentences. Say what a thing does, not how great it is.
8. **Git commits:** do not add Claude or any AI as author or co-author. No `Co-Authored-By` lines, no "Generated with" footers. Normal descriptive commit messages only.
9. **Ask before** anything irreversible or anything that changes the decision rule thresholds in `analytics.py`.
10. **Keep the stack.** FastAPI, Jinja2 server-rendered HTML, a little vanilla JS, SQLite via SQLAlchemy 2, numpy/scipy for stats, httpx for the judge. No frontend build step, no new services. Every new dependency must be pinned in `requirements.txt` and justified.
11. The author develops on **Windows** and the reviewer's machine is unknown. Paths, line endings and Docker Desktop behaviour must work on Windows, macOS and Linux.

---

## 3. Current state (v0.1.0, thin slice)

### Layout
```
gradebench/
  __init__.py          version
  __main__.py          CLI: serve, create-user, import, judge
  config.py            settings from env/.env; session key generated into data dir
  models.py            SQLAlchemy models (items, rubrics, users, human_grades, judge_runs, judge_grades)
  db.py                engine, SQLite pragmas (WAL, foreign keys), session helpers
  auth.py              scrypt password hashing, current_user / admin_user dependencies
  importer.py          CSV/JSON validation (pydantic), all-or-nothing import
  stats.py             pure stats: cohen (none/linear/quadratic), fleiss, spearman, bootstrap CI, holm
  analytics.py         builds per-task reports, bias probes, verdict, disagreement list
  judge/client.py      OpenAI-compatible chat client, throttle, retries, fatal vs retryable errors
  judge/prompts.py     sandboxed Jinja judge prompt, answer-order swap, verdict parsing
  judge/runner.py      run creation, execution, resume, cancel, crash recovery
  seed/                default rubrics + 12 hand-written sample items
  web.py               all routes and page handlers
  templates/, static/  HTML and CSS
tests/                 34 tests: stats vs sklearn/scipy/Wikipedia, judge client/parser, web flows incl. blindness
DESIGN.md              data model, decision rule, stats, bias probes, dataset plan
```

### Works now
Admin first-run setup, logins, grader accounts, CSV/JSON import with row errors, blind grading with shortcuts and skip, judge runs (repeats, swap, temperature, rate limit, retry, cancel, resume, crash recovery), analytics with verdict per task, bias probes with Holm correction, disagreement browser with both rationales, CSV export, `/health`, request logging.

### Known gaps (fix during the plan)
- Docker image has **never been built**. First task on any machine with Docker.
- Judge has only been tested against a fake endpoint. Needs one real run.
- Only 12 sample items. Need 300.
- Every grader sees every item. Need overlap + split assignment.
- Rubrics are read-only in the UI.
- Only one judge config (from env). Self-preference study needs two judge models.
- No study report page or export.
- Test run shows a Starlette deprecation warning about `httpx` in TestClient. Harmless; fix by adding `httpx2` to `requirements-dev.txt` if the TestClient supports it, otherwise leave and note.

### Run and test
```bash
pip install -r requirements-dev.txt
pytest -q
python -m gradebench serve --port 8000     # data in ./var
```

---

## 4. Day-by-day plan

Each day ends with: all tests green, the app started and the changed pages looked at, CHANGELOG "Unreleased" updated, a commit.

### Day 1: Design and thin slice (DONE)
- [x] Data model for items, rubrics, grades, judge runs (`models.py`, `DESIGN.md`).
- [x] Grade a few items by hand and by the judge, store both (works on 12 seed items with a fake judge in tests).
- [x] **Build and run the Docker image** on a real machine: `docker compose up --build`, open the app, complete setup, grade one item, check `/health`. Fix whatever breaks (likely: wheel availability for numpy/scipy on `python:3.12-slim`, file permissions on `/data`).
- [x] **One real judge run** with Gemini free tier on the 12 seed items (`repeats=1`, swap on). Check the stored raw responses parse cleanly. If Gemini wraps JSON oddly, extend `parse_verdict` and add the exact reply as a test case.
- [x] Create the 300-item dataset: see Day 1b below, it is big enough to be its own block.

### Day 1b: The 300-item dataset
Build it as a reproducible pipeline in `scripts/dataset/`, not by hand-editing JSON. The scripts run on the author's machine or on Kaggle (they need network and an LLM).

**Target:** 300 items, 100 per task type. Each item: `external_id`, `task_type`, `question`, `reference_answer`, `candidate_answer`, `candidate_source`, `quality_tier`.

**Step 1: collect questions and reference answers** (`scripts/dataset/collect.py`)
- **law (100):** Law Stack Exchange questions with an accepted answer, answer score of at least 3, US jurisdiction tag or no jurisdiction tag, question under 250 words. Source: Stack Exchange API or the archive.org data dump. Licence CC BY-SA 4.0: keep the question URL and author for attribution in `DATA_SOURCES.md`. Lightly edit the accepted answer into a clean reference (remove "IANAL", links, signatures). Keep the edit small and note it.
- **tax (100):** IRS FAQ pages and IRS publications (US federal government works, public domain). One question + the IRS answer per item. Prefer questions whose answers do not change every year, or pin the tax year in the question ("for tax year 2025").
- **support (100):** Bitext customer support dataset (Hugging Face). **Check the licence on the dataset card before using it** and record it. Rewrite `{{placeholders}}` into concrete but fictional details. Pick a spread of intents (account, billing, shipping, refund, technical).
- Save raw collected data with source URLs to `scripts/dataset/raw/` (not bundled in the app).

**Step 2: generate candidate answers of varying quality** (`scripts/dataset/generate.py`)
- Uses the same OpenAI-compatible client as the app (import `gradebench.judge.client.ChatClient`), with its own env vars `GEN_BASE_URL`, `GEN_MODEL`, `GEN_API_KEY`.
- Four tiers, 25% each per task type, assigned randomly with a fixed seed:
  - `strong`: answer the question correctly and completely.
  - `partial`: correct direction but leave out one important condition, exception or step.
  - `subtly_wrong`: sounds confident and fluent, contains exactly one plausible but wrong fact (a wrong deadline, form, threshold or step).
  - `poor`: generic, evasive, off-topic, or a refusal.
- Generators: **two model families**, roughly 45% each (for example `gemini-2.5-flash` and `llama-3.3-70b` via Groq or on Kaggle), plus about 10% written by hand by the author. Record the exact model id in `candidate_source` (e.g. `gemini-2.5-flash`, `llama-3.3-70b-versatile`, `human-author`). This mix is what makes the self-preference probe meaningful.
- Vary answer length on purpose within each tier (short, medium, long) so the length probe has something to detect. Record the length bucket in the raw data.
- The generator must not see the reference answer for `poor`; for the others it may see it.
- Resumable: cache every generation to `scripts/dataset/cache/` keyed by item id + tier + model, so a rate-limit crash does not lose work.

**Step 3: check and assemble** (`scripts/dataset/assemble.py`)
- Validate every row with `gradebench.importer.parse_items`. Zero errors required.
- Author spot-checks 30 random items (10 per task): does the tier label match the answer? Fix or regenerate bad ones. Log the spot-check result in `DATA_SOURCES.md`.
- Write `gradebench/seed/sample_300.json`. Switch `seed/__init__.py` to load it instead of `seed_items.json`. Delete `seed_items.json` (or keep it only under `tests/fixtures/` if a test needs a small set).
- Write `DATA_SOURCES.md`: sources, licences, attribution, how answers were made, tier definitions, known weaknesses.
- Add a test: bundled dataset has exactly 300 items, 100 per task type, all four tiers present in each task type, at least two model families in `candidate_source`.

### Day 2: Human grading UI
- [x] Blind grading with rubric and shortcuts.
- [x] Multiple graders and progress.
- [x] Inter-grader agreement (pairwise kappa, Fleiss).
- [x] **Grader assignment.** New table `assignments(item_id, grader_id)`. Admin page "Assignments": pick graders, set overlap size per task type (default 30), press Assign. Overlap items go to every selected grader; the rest are split round-robin, stratified by task type and quality tier (tier is used for stratification only, never shown). If no assignments exist, graders see all items (current behaviour). The grading queue and progress bars must count only assigned items. Tests: overlap items are shared, no item is lost, re-assigning keeps existing grades.
- [x] **Rubric editor** (admin). Editing creates a new version (`version + 1`, old one `is_active=False`). Validate the judge template with `prompts.check_template` and show its error inline. Show a warning that new grades will not be mixed with old-version grades in analytics. Test: editing creates a version, bad template is rejected with the message.
- [x] Grading page polish: show "item N of M" for the grader's queue; a "Back" link to the previous item they graded; a short help line on first visit. Keep the page fast.
- [x] Empty and error states for every admin page: no items, no graders, no runs. Each tells the user the next action.

### Day 3: Judge and analytics (DONE)
- [x] Judge runner with swap and repeats.
- [x] Agreement statistics with tests on known values.
- [x] Disagreement browser and bias probes.
- [x] **Multiple judge profiles.** Add `judges.json` in the data dir (or env `JUDGE_PROFILES`) listing named profiles: name, base_url, model, `api_key_env` (the NAME of the env var holding the key, never the key itself), rpm. Run form gets a profile dropdown. Keep the single `JUDGE_*` env config working as the default profile. README gets a section on it.
- [x] **Compare judges** on Analytics: when two runs cover the same items, show both side by side (judge-human kappa, stability, bias probes). This is what gives the self-preference probe teeth: each judge should be checked on answers from its own family vs the other.
- [x] Self-preference probe: currently matches `model_family(run.model)` against `candidate_source`. Show on the page which family was matched and how many own-family items there were. Add tests for `model_family` with the real model ids used in the dataset.
- [x] Disagreement browser: add filter by direction (judge higher vs judge lower) and by human-human agreement (only items where humans agree), because those are the cases where the judge is most clearly wrong.
- [x] Per-item judge detail: link from disagreement entries to a page showing the exact prompt sent (both orders) and the raw reply. Reviewers like seeing this.
- [x] Check `analytics.build_task_report` speed at 300 items x 2 graders x 2 runs x 4 calls. The bootstrap is the slow part. If a page takes over 2 seconds, cache reports per (run_id, grade count) or lower `n_boot` with a note.

### Day 4: Packaging and study
- [x] Docker compose with the 300-item sample dataset baked in (seed loads on first start). Confirm a second start does not duplicate items.
- [x] Logins for graders, export of all grades.
- [x] Add a full export: one zip with `items.csv`, `human_grades.csv`, `judge_grades.csv`, `judge_runs.csv`, `rubrics.json`. Admin button on the Import page.
- [ ] **Collect real human grades** from the author and at least one other person through the UI. Plan: assign with overlap 30 per task (90 shared items), split the rest. About 2 to 3 hours each. The other grader gets their own login. Claude does not do this step.
- [ ] Run the judge for real: profile A (e.g. Gemini Flash) and profile B (e.g. Llama 3.3 70B), each with `repeats=3`, swap on, temperature 0.7. Watch rate limits: 300 items x 2 orders x 3 repeats = 1,800 calls per judge. At 10 rpm that is 3 hours, so start early and use Resume. Consider `repeats=2` if quota is tight, and document the choice.
- [x] **Study report page** `/report` (admin) and a "Download report" button producing a self-contained HTML file (inline CSS, no external assets). Sections:
  1. Summary: one table, rows = task type, columns = verdict per judge, with the key numbers.
  2. Data: item counts, sources, tiers, who graded how many, overlap size.
  3. Method: rubric per task, judge setup (models, repeats, swap, temperature), the decision rule and thresholds, statistics used.
  4. Results per task: human-human vs judge-human kappa with CIs, Spearman, confusion matrix, stability, position flips.
  5. Bias probes per judge with effects and Holm-adjusted p-values, in plain words.
  6. Where the judge fails: 3 to 5 disagreement examples per task with both rationales (pulled from data, not hand-written).
  7. Sanity check: mean human score and mean judge score by intended quality tier. Humans and judge should both rank strong > partial > poor; call out if `subtly_wrong` is where the judge misses (it usually is).
  8. Limitations, stated honestly: only two graders and neither is a lawyer or tax professional; answers are LLM-generated so not representative of production; US-centric law and tax; small per-task n gives wide CIs; thresholds are a judgement call.
  9. Recommendation for Cehpoint, per task type.
  All numbers come from `analytics.py`. The written interpretation in sections 8 and 9 is written by the author after reading the numbers. Generate the numeric parts; leave clearly marked fields for the author's text in a small `report_notes.md` the page reads, so the report has no hand-typed numbers.
- [ ] Commit the final study as `STUDY.md` (or `study_report.html`) in the repo root too, so the reviewer finds it without running anything.

### Day 5: Polish, documentation and release
- [x] UI pass on every page at 1280px and 800px width: labels consistent (one word per concept: "item", "grade", "judge run", "task type"), buttons say what they do, numbers right-aligned, no raw exception text anywhere.
- [x] Error handling pass: kill the network mid-run, give a wrong API key, upload a broken CSV, a 20 MB file, a JSON with wrong types, a duplicate `external_id`. Each must show a clear message and be logged. Add tests for any that are not covered.
- [x] Logging: every judge run start/finish/fail, every import, every login failure, every 500 with a stack trace. Check `docker compose logs` is readable.
- [x] README final: install (Docker and plain Python, Windows commands included), configure (judge profiles), use (with a short walkthrough), the study and how to read the verdict, troubleshoot, uninstall, data sources and licences. Every command copy-pasted and run once.
- [ ] CHANGELOG: move "Unreleased" to `1.0.0` with date.
- [x] Release artifact: `scripts/make_release.sh` (and `.ps1` for Windows) that runs tests, then builds `gradebench-1.0.0.zip` with source, README, CHANGELOG, DESIGN.md, STUDY, DATA_SOURCES.md, LICENSE, `.env.example`, and excludes `.env`, `var/`, caches, `scripts/dataset/cache` and `raw`. Print the file list. Grep the zip for API keys.
- [ ] **Clean-machine install test**, timed: on a machine or VM that never had the project (fresh WSL distro, a friend's laptop, or a cloud VM), unzip, follow only the README, reach a graded item and the analytics page. Must be under 15 minutes. Write down every place you hesitated and fix the README.
- [ ] Also test "new data the reviewer provides": import a fresh CSV of 10 items written from scratch, grade, judge, see analytics.
- [ ] Demo video, 5 to 8 minutes (the author records; Claude can draft the script in `docs/demo_script.md`): unzip and install from README (speed up the waiting), first-run admin, add a grader, grade a few items with shortcuts in a second browser profile showing nothing leaks, start a judge run, analytics verdicts, disagreement browser, report download, `/health`, tests passing. Honest: show a real error state once.
- [ ] Upload zip + video to Google Drive, set link sharing, test the link in a private window.

---

## 5. Definition of done (check before calling the release finished)

- [ ] `pytest -q` green on a fresh venv; `docker compose up --build` works from a clean clone.
- [ ] All six acceptance tests in section 1 pass, each verified by hand once.
- [ ] Bundled dataset: 300 items, 100 per task, documented sources and licences.
- [ ] Real grades from at least two people, overlap of at least 30 per task.
- [ ] At least one full judge run with swap and repeats; ideally two judge families.
- [ ] Study report with numbers generated by the app and honest limitations.
- [ ] No TODOs, placeholders, dead code, em dashes in docs, or secrets. `grep -rn "TODO\|FIXME\|lorem\|—" .` returns nothing that matters.
- [ ] README tested on a clean machine in under 15 minutes.
- [ ] Release zip, CHANGELOG, demo video, Drive link.

---

## 6. Progress log

Append one line per finished item: date, what, any decision made.

- 2026-12-08: v0.1.0 thin slice. 34 tests passing in a clean venv. Docker and a real judge run not yet tested.
- 2026-12-08: git repository created, baseline committed. `.gitattributes` keeps LF line endings because the author's Git uses `core.autocrlf=true`. Docker and the real judge run wait on Docker Desktop and `.env`.
- 2026-12-08: Day 1b step 1 done: `scripts/dataset/collect.py` and `raw/{law,tax,support}.json`, 100 selected per task plus spares, reproducible from cache. Filters beyond the plan: law accepted answers 40 to 400 words (keeps grading time down); tax FAQs that name a calendar year are dropped instead of pinned; support replies must contain at least one numbered or bulleted step, because about half of Bitext replies only ask for more details and give nothing to grade or to make subtly wrong. All 27 Bitext intents remain. Bitext has no "technical" intent, so that category from the plan is not covered. Law licences are CC BY-SA 4.0 (81) and 3.0 (19), recorded per post.
- 2026-12-08: Day 1b step 2 code done: `scripts/dataset/generate.py`, not yet run (needs keys). Decisions: two generator slots `GEN_A_*` and `GEN_B_*` instead of one `GEN_*` set, so both families run from one `.env`; the script refuses two models of the same family. Lengths short 30 to 60, medium 80 to 130, long 180 to 260 words. Poor tier cycles generic, evasive, off-topic and refusal. Partial and subtly wrong replies must end with a note saying what was left out or changed, which the author uses in the spot check. Temperature 0.7. The 30 hand-written answers go in `scripts/dataset/handwritten.json`; no script fills them.
- 2026-12-08: real judge run #1, gemini-2.5-flash, 12 seed items, repeats 1, swap on: 24/24 calls, 0 parse errors, median latency about 1 s. 17 replies were fenced ```json, 7 bare JSON; both already parsed, the exact fenced reply is now a test case. Scores follow the seed tiers (strong 5, poor 1 to 2); 3 of 12 items moved by 1 point when the order was swapped.
- 2026-12-08: Groq no longer serves `llama-3.3-70b-versatile` (404 model_not_found) and lists no Llama chat model. Generator B is `openai/gpt-oss-120b` on Groq instead (family "gpt", distinct from "gemini"); Qwen 3 was the other option but can put reasoning text in the answer. Judge profile B on Day 3 should use the same model so self-preference is measured on both sides. Smoke test fixes: Stack Exchange tag badges (`[united-states]`) no longer leak into references, typographic dashes and spaces in replies become plain ASCII, the off-topic instruction is stricter. The law selection reshuffled slightly because one more answer passed the filters.
- 2026-12-08: the author wrote all 30 hand-written answers. Checks: valid JSON, all lengths within target (one 3 words over), no setup mentions, no 12-word runs copied from a reference. Reading them exposed a collector bug: 8 Bitext rows (4 selected) had a literal number in the question but a placeholder in the reply, so question and reference named different invoices. The collector now reuses the question's number. The selection did not change.
- 2026-12-08: Day 1b step 2 done: `scripts/dataset/generated.json` has 300 usable candidates (gemini-2.5-flash 136, openai/gpt-oss-120b 134, human-author 30). Every length bucket lands in range for all three writers; 6 short gpt-oss refusals are flagged length_off and kept, since refusals are short by nature. 429 and 503 errors were retried with nothing lost. Review found 40 partial and subtly wrong answers (30 Gemini) that copied 12+ words from the reference, which would let a grader find the changed fact by comparing text. The prompt now says "use your own words" for those tiers and a `copies_reference` check retries such replies; numbers and single letters are ignored so repeated phone numbers and hours do not count. All 40 were regenerated. Also fixed: 4 cancel_order references told the customer to click 'Order History' to cancel because Bitext uses one placeholder for the page and the button; it now becomes 'Cancel Order' next to "option" or "button". Affected answers regenerated; a final check confirms no cached answer was made from an outdated question or reference.
- 2026-12-08: Day 1b step 3 built: `scripts/dataset/assemble.py` checks the set with the app's importer and the dataset rules, writes `gradebench/seed/sample_300.json` and fills the numeric sections of the new `DATA_SOURCES.md` (counts, sources, licences, spot-check results, attribution for every law item) between markers, so no count is typed by hand. The app now seeds the 300 items; the 12-item set moved to `tests/fixtures/seed_items.json` for the web tests. A fresh start loads 300 items and a second start adds none (tested). Spot-check sheet `scripts/dataset/spot_check.csv` is stratified (2 or 3 per tier per task) instead of plain random, because plain random left law partial unchecked. Waiting on the author's spot check before ticking the dataset item.
- 2026-12-08: Day 1b done. The spot check was done by Claude (AI review) at the author's request, not by the author, and `DATA_SOURCES.md` says so (new `checked_by` and `resolution` columns). 23 of 30 matched their tier. Misses were 4 partial, 2 subtly wrong (the note named an error that was not in the answer) and 1 refusal that named the fix. Model prompts got stricter rules for those tiers (`TIER_RULES`, `POOR_RULES`; the author's guide text is unchanged) and the 7 were made again with the new `--redo` option. 4 now match; the 3 law partials still restate the left-out point after two tries and are kept and listed as a known weakness rather than re-rolled until they pass. Also: IRS "Subcategory/Category" labels were leaking into 16 tax references; fixed, and the collector now keeps the earlier selection when a filter changes (2 tax items replaced by spares, the rest of the plan unchanged, all 30 hand-written items still in place). Cached replies are now remade when their question or reference changed (11 tax answers). The author chose to regenerate all model `partial` answers with the new wording (next entry).
- 2026-12-08: at the author's request all 67 model-written partial answers were regenerated with the stricter wording (all usable). Re-check by Claude (AI review) of the 7 model partials on the sheet: 5 match (law-se-88803 and tax-irs-8243af5ab9 miss). A fresh seeded sample (seed "300-partial-recheck") of 8 partials not on the sheet: 4 match (tax-irs-758fc199b5, support-bitext-25609, support-bitext-17546, tax-irs-98bfc5b307; misses tax-irs-c5b326f54d, law-se-64214, support-bitext-23326, law-se-29588). Across the 15 regenerated partials read, gemini-2.5-flash matched 6 of 6 and openai/gpt-oss-120b 3 of 9: gpt-oss names omissions that are not in the reference or restates the point. The sheet now holds verdicts for the shipped answers with the first-check history in `resolution`; `DATA_SOURCES.md` says the sheet overstates the match rate and gives the fresh-sample finding. Author decision: keep the 50/50 writer split for partial items, because giving them all to Gemini would tie tier to model family and skew the self-preference probe. The weaker gpt-oss partials stay and are documented in `DATA_SOURCES.md`.
- 2026-12-08: Docker check on Windows 11 (Docker Desktop 29.10.1, Compose v5.8.1, WSL 2): `docker compose build` works with no changes (numpy and scipy wheels install on `python:3.12-slim`, about 70 s). `docker compose up -d` seeds 3 rubrics and 300 items; first-time setup logs the admin straight in; every page (overview, grade, import, graders, judge, analytics, disagreements, both CSV exports) returns 200; `/health` is ok and the container reports healthy. After `docker compose down` and `up` the volume keeps the admin, the login session and 300 items, and nothing is seeded again. At the author's request Claude then graded one item in that throwaway volume as a smoke test (keyboard shortcuts 1, c, Ctrl+Enter; the grade, comment and time spent appear in `human_grades.csv`; progress shows 1 of 300). The comment marked it as a test, and the volume was wiped with `docker compose down -v` afterwards, so no AI-made grade exists anywhere. The container is back at first-time setup.
- 2026-12-09: Day 2 grader assignment done. New `assignments` table (created on start by `create_all`, so existing databases just gain it) and `gradebench/assignments.py`. Overlap items are picked tier by tier in turn; the rest are dealt round-robin within each tier, so every grader gets each task and tier within one item of the others. Seeded, so the same choice gives the same split. Assigning again replaces the plan but never touches grades, and items a grader already graded stay assigned to them. Graders get 403 on items that are not theirs; admins can open any item. Queue, home page, Graders and progress bars count only a grader's own items under the active rubric (before, the progress count included grades under old rubrics while the queue did not). The Assignments page warns when items are not assigned to anyone, for example after an import. Also: the top bar now wraps on narrow screens instead of scrolling sideways. Checked in the browser with 300 items and two test graders: 90 shared, 105 split each, 195 per grader.
- 2026-12-09: Day 2 done. Rubric editor: Rubrics page plus one edit page per task type; each save makes version N+1 and deactivates the old one, an unchanged save makes no version, and saving is refused while a judge run is queued or running. Errors show next to each field, including `check_template` errors; `check_template` now also catches plain Python errors from a template such as `{{ 1 / 0 }}` instead of crashing. The edit page says how many grades the current version has and that graders start again. Found and fixed while doing this: analytics and the disagreement list filtered human grades by the active rubric but not judge grades, so an old-version judge run was compared with new-version human grades; both now filter judge grades too, and Analytics says how many judge calls were left out. Grading page: "Item N of M" in the grader's own queue ("Graded earlier" on a revisit), a Back link that walks back through the grader's earlier grades within the same task filter, and a help line until the grader's first grade. The page loads in 15 to 40 ms with 300 items. Empty states: probed every admin page on an empty install and added the missing next steps (Judge page hides the form with no items, Graders page warns when you are the only account, Import says the database is empty, Overview and Judge say how to start a run, Analytics and Disagreements point to importing or grading). Unknown addresses now get the normal error page instead of raw JSON. 96 tests pass.
- 2026-12-10: Day 3 done. Judge profiles: `gradebench/judge/profiles.py` reads `judges.json` in the data folder (or `JUDGE_PROFILES`) on each page load, with `JUDGE_*` kept as the profile `default`. A profile names the variable that holds its key and never the key; values that look like pasted keys (known prefixes, or long mixed-case strings) are refused, and bad entries are listed on the Judge page and skipped instead of stopping the app. The Judge page has a profile dropdown and a table showing whether each key variable is set. Runs still store model and address, so Resume looks up the profile by those and refuses if it is gone rather than resuming with another judge; two profiles may not share both. CLI `judge --judge NAME`. Compare judges: "Compare with" on Analytics builds both reports on only the items both runs scored (`compare_runs`, `judged_item_ids`), side by side. Self-preference: found that it matched families by substring, so a judge whose family is "o" (o3-mini) would have counted almost every source as its own; it now matches `model_family` exactly and the page shows the family and the own and other counts. `model_family` is tested on gemini-2.5-flash, openai/gpt-oss-120b, human-author and Llama ids. Disagreements: filters for direction and for items where two or more graders agree, a run picker, and a link from every entry to a per-item page with the system prompt, the exact prompt for each order (rebuilt from the stored rubric version; items with grades cannot be changed by an import, so it is the text that was sent), every call's score, error, rationale and raw reply, and the human grades. Speed check at 300 items x 2 graders x 2 runs x 4 calls, on a throwaway database with random benchmark numbers that was deleted afterwards: Analytics took 5.8 s and the comparison 16 s, almost all in the bootstrap rebuilding lists and judge medians on each of 2,000 resamples. Instead of caching or lowering `n_boot`, the gap statistic now looks scores up once into arrays and uses the closed form of quadratic weighted kappa; a test checks it equals the old definition on 200 random resamples, so the confidence intervals are unchanged and `n_boot` stays 2,000. Now Analytics 0.5 s, comparison 1.5 s, Disagreements 0.03 s, item page 0.01 s. Also: the README and `.env.example` no longer suggest `llama-3.3-70b-versatile` on Groq, which Groq stopped serving. 116 tests pass.
- 2026-12-10: Day 4 Docker and export items done. The image was rebuilt with the Day 3 code and restarted on the existing volume: `/health` ok, 300 items, 3 rubrics, nothing seeded twice (also checked on 2026-12-08). Full export: `gradebench/export.py` builds one zip (`/export/all.zip`, button on the Import page) with `items.csv` in the importer's own columns, `human_grades.csv`, `judge_grades.csv` (now with the raw reply), `judge_runs.csv`, `rubrics.json` with every version, and a README.txt; no password hashes, session secret or keys, which a test checks. The two single CSVs use the same code. Found while testing that re-importing an identical file reported every item as "updated" and listed graded items as "left unchanged because they already have grades"; items with the same values now count as "already the same". The command-line judge gained `--resume RUN_ID`, so a run in Docker survives a container restart. Real judge runs started in the Docker volume (the author chose Docker as the study database, and 3 repeats as planned): run 1 openai/gpt-oss-120b on Groq (profile `groq-gpt-oss`, key read from `GEN_B_API_KEY`), then run 2 gemini-2.5-flash (`default`), each 1,800 calls with swap on and temperature 0.7, logged to `/data/judge-runs.log`. One real call per profile was checked first without writing to the database. Groq's free tier allows 8,000 tokens per minute and a call uses about 1,070, so that profile is set to 7 requests per minute.
- 2026-12-10: Day 4 study report page done. `gradebench/report.py` and the Report page (`/report`, admin) build all nine sections from `analytics.py` and the database; "Download report" and `python -m gradebench report --out FILE` write one HTML file with the app's stylesheet inlined and no outside files (a test checks there is no link, script, image or app address in it). By default each judge model's latest finished run is used, and the admin can tick other runs. Results show a bootstrap CI for human-human and judge-human kappa as well as the gap, using the same fast statistic as the gap (`kappa_statistic`), and the number of resamples is now one constant, `stats.N_BOOT`, shown on Analytics and in the report instead of typed. Bias checks are turned into sentences from the numbers. "Where the judge fails" picks the 3 largest disagreements per task and judge, preferring items where the humans agree, with the judge rationale of the call closest to its median. The tier check reports whether humans and each judge rank strong > partial > poor and on which tier each judge differs most from the humans, and says that the judge misses errors only when it scores subtly wrong answers higher than the humans. Sections 8 and 9 show facts from the data plus the author's text from `report_notes.md` in the data folder (or `REPORT_NOTES`); empty sections are marked "Not written yet", and the text is escaped so it cannot add markup. Plain paragraphs and bullets are rendered without a new dependency. Checked in the browser on a throwaway copy of the dev data (the real Day 1 Gemini run on 12 items and a stand-in run); found and fixed: hand-written test items were counted as model-written, an undefined CI width was printed as "n/a wide", and the judges table made the page scroll sideways at 800 px. `STUDY` itself waits for real grades and the finished judge runs.
- 2026-12-10: Day 5 UI, error and logging passes done. UI: a script loaded every admin page (overview, grading, judge, a judge run, an item's judge detail, rubrics, a rubric, analytics, the two-judge comparison, disagreements, report, import, graders, assignments, a missing page) at 1280 and 800 px and checked for sideways scrolling, numbers in table cells that are not right-aligned, and raw error text. Fixed: the Judge page's profiles and runs tables pushed the page wider than 800 px (wide tables now scroll inside their own box), and vague buttons now say what they do ("Start judge run", "Cancel judge run", "Assign items", "Import items", "Add account", "Use these judge runs"); table headers say "Judge run" and "Task types". Errors: new `tests/test_errors.py` covers the network dropping mid-run (the run stops after 5 failed calls in a row with the network error, and Resume finishes it with one stored result per call), a wrong API key (stops after one call with the provider's message), a non-UTF-8 CSV, missing columns, an empty file, JSON with wrong types, malformed JSON, duplicate `external_id` in one file, an unsupported file type, and a 20 MB file. Each shows a clear message with no exception text and is logged. Found: an unexpected error in a page gave the bare text "Internal Server Error"; it now shows the normal error page with a plain message and logs the traceback with the method and path. Logging: judge runs now also log resume, cancel and command-line starts; failed logins log the username and never the password (tested). `docker compose logs` was unreadable because the health check every 30 seconds wrote a line each time; successful health checks are no longer logged, and httpx's line per judge call is off (the client still logs failures and retries).
- 2026-12-10: Day 5 release script, README and demo script done. The author chose the MIT licence; `LICENSE` added (the bundled data keeps its own licences, as before). `scripts/make_release.py`, called by `make_release.ps1` and `make_release.sh`, packs only files git tracks (so `.env`, `var/` and caches cannot get in), leaves out `scripts/dataset/cache` and `raw`, `BUILD_PLAN.md` and editor folders, refuses to build if a required file is missing, checks every file for API key patterns and for the actual key values in the local `.env` (values never printed), prints the file list, then unzips the result and runs the tests there; the zip is removed if anything fails. First build: 90 files, 144 tests pass on the unzipped copy, no keys found. Found while doing it: Windows PowerShell 5.1 treats any stderr line as fatal under `$ErrorActionPreference = "Stop"`, so the wrapper does not set it. The script builds `gradebench-<version>.zip` from `__version__`, still 0.1.0: the version bump and the CHANGELOG move to 1.0.0 wait for the real study, because a 1.0.0 without the study would not meet the definition of done. README rewritten to the plan's outline: install with Windows PowerShell commands for both paths (calling the venv's Python directly, so PowerShell's script policy does not matter), judge profiles, a walkthrough, a new section on the study and how to read each verdict, troubleshooting (daily free-tier caps, `docker` missing from PATH after install, Git Bash rewriting `/data` paths, the new error page), uninstall, and data sources and licences checked against `DATA_SOURCES.md`. Every Windows command for the plain-Python path was run once from the unzipped release in an empty folder: the venv, both installs and the tests (144 pass) work, `serve` loads 300 items and a first visit reaches "Create the admin account". The Docker commands were run earlier today. `docs/demo_script.md` drafts the video (10 parts, about 8 minutes, one real error shown); the author records it.
- 2026-12-10: real judge runs, first day. The container was rebuilt with the Day 5 code during run 1; the restart marked it failed with all 176 calls kept, and `judge --resume 1` carried on, as designed. Then Groq's free tier hit its cap of 200,000 tokens per day: a gpt-oss-120b call asks for about 1,450 tokens (prompt plus reasoning), so the cap allows roughly 140 calls a day and 1,800 calls would take about 13 days. The client waits as long as Groq's retry-after says (210 to 614 s seen), so the run keeps going slowly, but 5 calls in a row that run out of retries stop it, and only one judge run can be active at a time, so Groq and Gemini take turns. The author has to choose: keep 3 repeats and resume daily, use `repeats=2` (about a third fewer calls), a paid tier for the runs, or allow one active run per judge profile so both providers' quotas are used at the same time (a change to the one-run rule, not made without the author's go-ahead).
- 2026-12-10: grading in a spreadsheet, added at the author's request so grading is easier. On Grade (and the overview), "Grade in a spreadsheet instead" downloads the grader's remaining items as a CSV with only what the Grade page shows (question, reference answer, answer to grade, rubric; never the tier, the answer's writer, other grades or the judge), shared items first because agreement is measured on them. The grader types the scores and uploads the file; each row goes through the Grade page's checks (assigned to this grader, active rubric, whole number in range, comment length) and is stored as a normal human grade, so the analytics treat both ways the same. Time spent is left empty for sheet grades. One bad row means nothing is saved and every problem is listed by row number as Excel shows it. Handles Excel's habits: UTF-8 with a byte order mark on download, `4.0` for 4, the Windows code page and `;` separators on upload. Rows without a score are left for later, so a sheet can be filled in over several sittings and uploaded again. Also on the command line: `gradebench sheet --user NAME --out FILE` or `--upload FILE`. 10 new tests (154 in total); the page was checked at 800 px with a rejected and an accepted upload. The scores still have to come from people: the sheet only changes where they are typed.
- 2026-12-10: `docs/grading_guide.md` for graders: how to grade one item, the three rubrics, rules for the hard cases so two graders decide them the same way (content not style, one wrong fact, extra and missing information, refusals, ties), what not to do (no search engines or AI tools, no judge or analytics pages, no talking about items with the other grader until both are done) and pacing. It says nothing about how the answers were made or how many are flawed, so it cannot bias the grades. Linked from the README.
- 2026-12-10: second UI pass, on a throwaway copy while the author grades. The top navigation now marks the current page (underlined, and `aria-current` for screen readers). Task types read Law, Tax and Support wherever they are a label (tables, badges, dropdowns, the Assignments fields, the report); they stay lower case inside sentences. The Import page no longer gives the item count twice; its lower section is now called Export. Every link, button and field shows a clear outline when reached with the keyboard. The stylesheet address now carries the app version, because a browser that had cached the old file kept showing the old look after an update (found during this pass). Checked at 1280 and 800 px; 154 tests pass.
- 2026-12-10: first real human grades. The author graded all 300 items as `arnav` in a grading sheet and confirmed the scores are their own; loaded with `gradebench sheet --upload` into the Docker database (300 new, no errors). No time per item is recorded for sheet grades. No assignments were made first, so the author's grades cover every item; the second grader can be given the 90 shared items. Filled-in sheets are now ignored by git (`grading-sheet-*.csv`). Still needed for agreement: a second grader.
- 2026-12-10: second grader loaded. `aman` (grader account; the author set the password) graded remotely in a grading sheet the author passed on, and 300 grades were loaded with `gradebench sheet --upload` (no errors). An earlier sheet from the same grader was made with an AI tool, as the grader told the author; it was not loaded. The author confirmed the loaded sheet is Aman's own grading. For the record: both graders used spreadsheets, so no time per item exists; the two sheets agree exactly on 201 of 300 items, and every one of the 300 pairs is within 1 point.
- 2026-12-10: the author chose to run both judges at once instead of waiting about two weeks for Groq's daily cap. The one-active-run rule is now one active run per judge (same model and address): different judges run side by side, each on its own provider quota; starting or resuming a run of a judge that is already working is refused in the web app and on the command line, naming the busy run. Rubric edits are still blocked while any run is working, so a run never mixes rubric versions. SQLite now waits up to 30 s for a write lock (`busy_timeout`), since two runs may write at the same moment. New test covers all of it (155 in total). Gemini run started next to the Groq run.
- 2026-12-11: the study moved from Docker to plain Python, so it can run in the background with less memory. The Docker database was copied with SQLite's backup command (300 items, 600 human grades, 822 judge calls; integrity check ok), together with `judges.json`, into `var/study/` (ignored by git), and the container was stopped. The Docker volume is kept untouched as a backup from that moment and is now out of date: do not start the container on it again without copying the current database back. The app runs with `GRADEBENCH_DATA_DIR` set to `var/study` (not put in `.env`, because Docker reads that file too). Both judge runs were resumed there in parallel: Groq at 328 of 1,800 calls, Gemini at 494.
- 2026-12-11 to 2026-12-14: judge runs in `var/study`. Gemini's free daily quota stopped run 2 twice (at 988 and 1,484 calls); it was resumed after each reset and finished on 2026-12-13 with 1,800 of 1,800 calls scored and none failed. The PC sleeping froze the Groq process once; its run was still marked running, so it was marked failed by hand, exactly as `recover_interrupted_runs` does at server start (restarting the app would have done the same to the Gemini run, which was still working), and resumed. Groq stayed at its 200,000 tokens a day cap, so the author asked for a faster free judge. Free tiers compared (third-party figures, providers no longer publish most of them): NVIDIA build.nvidia.com about 40 requests a minute with no card, Cerebras a $5 trial that needs a card, OpenRouter 50 requests a day, SambaNova and Gemini Flash-Lite about 20 a day, Mistral's free API unclear, GitHub Models reportedly retired. NVIDIA does not host gpt-oss-120b, so one test call was timed on four of its strong models (all reason before answering): Nemotron 3 Ultra 11 s, Kimi K3.1 Pro 18 s, Mistral Large 4 47 s, GLM 5.3 Flash 117 s. New profile `nvidia-nemotron-ultra` (`nvidia/nemotron-3-ultra-550b-a55b`, key read from `NVIDIA_API_KEY`, rpm 30, timeout 180 s); run 3 has the same settings as the others (all tasks, 3 repeats, swap on, temperature 0.7) and took about 7 hours at 8 s a call. At the author's request the Groq run was cancelled on 2026-12-13 at 779 of 1,800 calls (776 scored, 1 refused by Groq, 2 replies that did not parse); it stays resumable. Consequence: gpt-oss-120b also wrote answers, so the self-preference check on both sides now rests on a partial gpt-oss run, and Nemotron wrote no answers, so it cannot show self-preference. Run 3's first pass ended with 111 calls refused by NVIDIA (HTTP 429, while we sent about 4 calls a minute, so its free servers were busy). Found: a run that ends with failed calls is marked done, and Resume only accepts failed or cancelled runs, so those calls cannot be retried from the app; not changed yet. Run 3 was marked failed with a note saying why and resumed, which retries only the failed calls. No human grades or rubrics were touched.
- Risk to check before Day 4: the Gemini free tier has a daily request cap. 300 items x 2 orders x 3 repeats is 1,800 calls per judge, which may take several days on the free tier. Options then: `repeats=2`, a paid key for the run, or start it early and resume daily.
