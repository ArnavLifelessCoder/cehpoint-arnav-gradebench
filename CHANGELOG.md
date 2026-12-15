# Changelog

## Unreleased

## 1.0.2 (2026-12-15)

### Changed
- Analytics is much faster: each report is kept and reused until a grade, item, rubric or judge run changes, and the server prepares them in the background when it starts. The numbers are the same as before; tests check that a change to the data or the settings is picked up at once.

### Fixed
- When comparing two judges, a self-preference check that could not be run showed only "n/a". It now says why, for example that no answers in the data were written by that judge's model family.

## 1.0.1 (2026-12-15)

### Added
- `docs/new_data_test/`: the 10 support items from the new-data test, with a note on how to import them and what the author's run found. A test checks that they import with no errors.

### Changed
- README links the live demo, which runs the real study from the `deploy` branch.
- `docs/demo_script.md` rewritten for 1.0.0, with recording and editing instructions.

## 1.0.0 (2026-12-14): first full release

### Added
- `LOAD_SAMPLE_DATA=false` in `.env` starts the app with no items, so a new install can hold only your own data.
- NVIDIA in the README's list of judge providers, with the timeout its reasoning model needs.
- The study report, `study_report.html`, in the repo root: Gemini 2.5 Flash and NVIDIA Nemotron 3 Ultra against two human graders on 300 items.
- A tab icon that matches the logo.
- `docs/grading_guide.md`, the guide every grader reads before starting.
- Grading in a spreadsheet: download your remaining items as a CSV, fill in the scores, upload it back. Also as the `sheet` command.
- MIT licence.
- Release scripts `scripts/make_release.ps1` and `scripts/make_release.sh`: build the zip from committed files only, check it for API keys and run the tests on the unzipped copy.
- `docs/demo_script.md`, a draft script for the demo video.
- An unexpected error shows the normal error page with a plain message, and the full details go to the log.
- Report page for admins with the full study report built from the data, and a download as one HTML file that opens anywhere. `python -m gradebench report --out FILE` writes the same file. The author's own text for limitations and the recommendation comes from `report_notes.md` in the data folder, and the Report page offers a template for it.
- Download everything: one zip from the Import page with the items, all human and judge grades (with the judge's raw replies), judge runs and every rubric version. The items file can be imported again as it is.
- `python -m gradebench judge --resume RUN_ID` continues a failed or cancelled run from the command line.
- Judge profiles: list several judges in `judges.json` in the data folder (or the file named by `JUDGE_PROFILES`) and pick one on the Judge page or with `judge --judge NAME`. A profile holds the name of the variable with its key, never the key. The `JUDGE_*` settings stay as the `default` profile.
- Analytics can compare two judge runs side by side on the items both scored: judge-human kappa and its gap to humans, stability, position flips, bias checks and verdict.
- The self-preference check shows which model family it matched and how many answers came from that family and from others.
- Disagreements can be filtered to items where the judge scored higher or lower, and to items where the human graders agree, and the run can be chosen on the page.
- A page per judged item shows the exact prompts sent in both orders, the raw replies, errors and the human grades. Every disagreement links to it.
- Rubrics page for admins: edit the criteria, score range and judge prompt of each task type. Every save makes a new version, problems are shown next to each field, and editing waits while a judge run is in progress.
- Grading page shows "Item N of M" for your own queue, a Back link to the item you graded before, and a short help line until your first grade.
- Every admin page says what to do next when there are no items, no other graders or no judge runs.
- Assignments page for admins: choose graders and how many items per task type they all share (default 30); the rest are split between them, balanced by task type and quality tier. Grading queues and progress count only a grader's own items. Assigning again never deletes grades.
- Dataset collector `python -m scripts.dataset.collect`: gathers law questions from Law Stack Exchange, tax questions from the IRS FAQ pages and support requests from the Bitext dataset, with source links, licences and a note of every edit. Downloads are cached so reruns give identical files.
- Collected question and reference answer pools in `scripts/dataset/raw/` (100 selected per task type plus spares).
- Candidate answer generator `python -m scripts.dataset.generate`: a seeded plan gives every item a quality tier (strong, partial, subtly wrong, poor), a length and a writer (two model families plus the author). Replies are checked, retried when unusable and cached so a stopped run resumes. Settings `GEN_A_*` and `GEN_B_*` in `.env.example`.
- `scripts/dataset/handwritten.json` lists the 30 answers the author writes by hand.
- The bundled sample dataset is now 300 items (100 law, 100 tax, 100 support) with candidate answers in four quality tiers from two model families and the author, built by `python -m scripts.dataset.assemble`.
- `DATA_SOURCES.md`: sources, licences, how answers were made, known weaknesses and attribution for every law item.
- Spot-check sheet (`scripts/dataset/spot_check.csv`, 30 items covering every tier of every task type) with who checked each item and how misses were resolved. The results are in `DATA_SOURCES.md`.
- `generate --redo SOURCE_ID` makes one answer again even if it is cached.

### Fixed
- The release script refuses to build while a tracked file has uncommitted changes, so the zip always matches a commit.
- Analytics no longer offers to grade a task type that has no items; it points to the Import page instead.
- DESIGN.md described statistics the app does not show (exact agreement, unweighted Cohen's kappa) and said Fleiss' kappa needs three graders.
- The menu no longer wraps onto several lines on mid-size windows.
- The Report page no longer scrolls sideways when it compares three judges.
- Column names and addresses in tables no longer break mid-word, and item names stay on one line in the list of judge calls.
- The spreadsheet page says there is nothing to download once every item is graded, instead of offering an empty sheet.
- Admin pages no longer scroll sideways on a phone: wide tables scroll inside their own box and long file paths wrap.
- Browsers could keep an old stylesheet after a change within the same version; its address now follows the file's contents.
- After an update, browsers could keep the old stylesheet; its address now includes the version.
- The Judge page no longer scrolls sideways on narrow screens.
- Importing a file whose items are already in the database with the same values reports them as "already the same" instead of "updated" or "left unchanged because they already have grades".
- The self-preference check matches the judge's model family exactly. Before, a short family name such as "o" counted any answer source containing that letter as the judge's own.
- Analytics loads several times faster with 300 items, with the same confidence intervals as before.
- Resuming a run whose judge profile was removed says so instead of resuming with a different judge.
- The Groq example model is `openai/gpt-oss-120b`; Groq no longer serves `llama-3.3-70b-versatile`.
- Analytics and the disagreement list no longer compare judge scores made with an older rubric version against human grades made with the current one.
- A judge prompt template that fails with an ordinary Python error, such as dividing by zero, is reported as a template error instead of crashing.
- Unknown addresses show the normal error page instead of raw JSON.
- Grading progress counts only grades under the active rubric, matching the grading queue.
- The top bar wraps on narrow screens instead of scrolling sideways.
- IRS tax references no longer end with "Subcategory" and "Category" labels.
- A cached generated answer is made again when its question or reference text has changed.
- Stricter generator wording for partial, subtly wrong and refusal answers, after the spot check found answers that missed their tier.
- All model-written partial answers were regenerated with the stricter wording.
- The spot-check results in `DATA_SOURCES.md` describe the answers as shipped and list what changed after the first check.
- Judge replies in a ```json fence, as Gemini sends them, are covered by a test using a real reply.
- Generated answers that copy long runs of the reference are rejected and regenerated, so a changed fact cannot be found by comparing text.
- Cancel and change order references name a 'Cancel Order' or 'Change Order' option instead of repeating 'Order History'.
- Support items keep the invoice or order number the customer typed, instead of a different random number in the reference answer.
- Dataset collector no longer copies Stack Exchange tag badges such as "united-states" into reference answers.

### Changed
- The release script also checks for NVIDIA API keys.
- A setting in `.env` that cannot be read now stops the command line with a one-line message instead of a stack trace.
- New look across the app: sticky top bar, card panels, clearer tables, buttons, fields, badges and progress bars, and a centred login page.
- Grading page: the score form stays in view while you scroll a long answer, and the answer being graded stands out from the question and reference.
- The overview's judge card shows how many judge runs finished, are working or stopped.
- The comment hint on the grading page no longer mentions the judge.
- Different judges can run at the same time; only the same judge is limited to one run at a time.
- The navigation marks the current page; task types are capitalised in labels; the Import page's lower section is called Export; clearer keyboard focus outlines.
- README rewritten: Windows commands for every step, how to read the verdict, more troubleshooting, data licences.
- Buttons say what they do, for example "Start judge run" and "Assign items".
- Successful health checks and every judge HTTP request are no longer written to the log, so `docker compose logs` shows what matters. Judge runs log resume and cancel too.
- The Analytics page takes the number of bootstrap resamples from the code instead of fixed text.
- The judge grades CSV includes the judge's raw reply.
- Re-running the dataset collector keeps the earlier selection and fills a dropped item's slot with the next spare (`--reselect` starts over).
- The 12 hand-written sample items are no longer bundled; they remain as a small fixture for the web tests.
- Generator B example in `.env.example` is now `openai/gpt-oss-120b` on Groq, because Groq no longer serves Llama 3.3 70B.
- Line endings are fixed to LF for all files except PowerShell scripts, so checkouts behave the same on Windows, macOS and Linux.

## 0.1.0 (2026-12-08): thin slice

### Added
- Data model for items, rubrics, users, human grades, judge runs and judge grades (SQLite).
- CSV and JSON import with row-level validation. A bad file is rejected as a whole.
- Logins with admin and grader roles; first-run admin setup.
- Blind grading page with rubric, keyboard shortcuts, comments, skip and progress.
- LLM judge for any OpenAI-compatible endpoint, with repeats, position swap, rate limiting, retries, cancel and resume.
- Analytics per task type: weighted Cohen's kappa, Fleiss' kappa, Spearman, bootstrap CI of the human-judge gap, confusion matrix, judge stability, position flip rate, and a verdict.
- Bias checks for length, position and self-preference, with Holm correction.
- Disagreement browser showing human comments and judge rationales side by side.
- CSV export of all grades, a `/health` endpoint, request logging and a Docker setup.
- 12 hand-written sample items and three default rubrics.

### Not yet done
- The 300-item dataset and real grades from two people.
- Rubric editing in the UI.
- Assigning a shared overlap set and split items to graders.
- Study report export.
