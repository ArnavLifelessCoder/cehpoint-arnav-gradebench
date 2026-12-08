# Changelog

## Unreleased

### Added
- Dataset collector `python -m scripts.dataset.collect`: gathers law questions from Law Stack Exchange, tax questions from the IRS FAQ pages and support requests from the Bitext dataset, with source links, licences and a note of every edit. Downloads are cached so reruns give identical files.
- Collected question and reference answer pools in `scripts/dataset/raw/` (100 selected per task type plus spares).

### Changed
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
