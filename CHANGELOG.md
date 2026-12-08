# Changelog

## Unreleased

### Added
- Dataset collector `python -m scripts.dataset.collect`: gathers law questions from Law Stack Exchange, tax questions from the IRS FAQ pages and support requests from the Bitext dataset, with source links, licences and a note of every edit. Downloads are cached so reruns give identical files.
- Collected question and reference answer pools in `scripts/dataset/raw/` (100 selected per task type plus spares).
- Candidate answer generator `python -m scripts.dataset.generate`: a seeded plan gives every item a quality tier (strong, partial, subtly wrong, poor), a length and a writer (two model families plus the author). Replies are checked, retried when unusable and cached so a stopped run resumes. Settings `GEN_A_*` and `GEN_B_*` in `.env.example`.
- `scripts/dataset/handwritten.json` lists the 30 answers the author writes by hand.

### Fixed
- Judge replies in a ```json fence, as Gemini sends them, are covered by a test using a real reply.
- Generated answers that copy long runs of the reference are rejected and regenerated, so a changed fact cannot be found by comparing text.
- Cancel and change order references name a 'Cancel Order' or 'Change Order' option instead of repeating 'Order History'.
- Support items keep the invoice or order number the customer typed, instead of a different random number in the reference answer.
- Dataset collector no longer copies Stack Exchange tag badges such as "united-states" into reference answers.

### Changed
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
