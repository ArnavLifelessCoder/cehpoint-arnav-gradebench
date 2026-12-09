# GradeBench

Human graders and an LLM judge grade the same answers. GradeBench measures how well they agree and tells you, per task type, whether the judge can replace humans.

> **Status: v0.1, in progress.** Every main flow works end to end on the bundled 300-item sample (see [DATA_SOURCES.md](DATA_SOURCES.md)). The study report comes next (see CHANGELOG).

## Install

### With Docker (recommended)

Needs Docker with Compose v2.

```bash
cp .env.example .env        # then fill in the judge settings, see below
docker compose up -d --build
```

Open http://localhost:8000. On the first visit you create the admin account.

### Without Docker

Needs Python 3.12 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
python -m gradebench serve
```

Data is stored in `./var` (in Docker, in the `gradebench-data` volume).

## Configure the judge

The judge works with any OpenAI-compatible chat endpoint. Set these in `.env` and restart:

| Provider | `JUDGE_BASE_URL` | `JUDGE_MODEL` example |
|---|---|---|
| Gemini (free tier) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| Groq (free tier) | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| Ollama on the same machine | `http://host.docker.internal:11434/v1` (Docker) or `http://localhost:11434/v1` | `llama3.1:8b` |

Put the key in `JUDGE_API_KEY` (Ollama needs none). Keep `JUDGE_RPM` under your provider's per-minute limit. Calls that hit rate limits are retried with backoff.

## Use

1. **Add graders**: Graders page. Each grader gets their own login.
2. **Import items**: Import page, CSV or JSON. The page lists the columns. A bad file is rejected as a whole, with every problem listed by row.
3. **Assign items (optional)**: Assignments page. Pick the graders and how many items per task type they all share (default 30). Agreement between graders is measured on the shared items; the rest are split between the graders, balanced by task type and quality tier. Without assignments every grader sees every item. Assigning again never deletes grades.
4. **Grade**: each grader opens Grade. Keys `1` to `5` pick a score, `c` jumps to the comment, `Ctrl+Enter` saves, and Back returns to the item graded before. Graders never see other grades or the judge's output.
   **Rubrics** (optional): Rubrics page. Each save makes a new version. Grades made with an older version are kept but never mixed into analytics for the new one, so graders start that task type again and the judge needs a new run.
5. **Run the judge**: Judge page. Choose repeats, temperature and position swap. Runs can be cancelled and resumed.
6. **Read the results**: Analytics shows agreement per task type with a verdict. Disagreements lists the items where the judge and humans differ most, with both sides' reasoning.
7. **Export**: CSV of all human and judge grades from the Import page.

Command-line equivalents: `python -m gradebench create-user NAME [--admin]`, `python -m gradebench import FILE`, `python -m gradebench judge --task law --repeats 3`.

How the verdict is reached and why: see [DESIGN.md](DESIGN.md).

## Check that it is healthy

`GET /health` returns the database status, the item count, whether the judge is configured and whether a run is in progress. Logs go to stdout (`docker compose logs -f`).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The agreement statistics are checked against scikit-learn, scipy and the Fleiss' kappa worked example on Wikipedia (`tests/fixtures/`).

## Troubleshooting

- **"The judge is not configured"**: `JUDGE_BASE_URL` or `JUDGE_MODEL` is empty. Edit `.env` and restart.
- **Run fails with HTTP 401 or 403**: the API key is wrong or missing.
- **Run fails with HTTP 404**: the model name or base URL is wrong for that provider.
- **Run stops after 5 failed calls in a row**: usually the rate limit. Lower `JUDGE_RPM`, restart, then press Resume.
- **Port 8000 is in use**: change the left side of `"8000:8000"` in `docker-compose.yml`, or use `serve --port 8080`.

## Uninstall

```bash
docker compose down -v      # -v also deletes all grades
```

Without Docker, delete the project folder (the data is in `./var`).
