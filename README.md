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
| Groq (free tier) | `https://api.groq.com/openai/v1` | `openai/gpt-oss-120b` |
| Ollama on the same machine | `http://host.docker.internal:11434/v1` (Docker) or `http://localhost:11434/v1` | `llama3.1:8b` |

Put the key in `JUDGE_API_KEY` (Ollama needs none). Keep `JUDGE_RPM` under your provider's per-minute limit. Calls that hit rate limits are retried with backoff.

### More than one judge

To compare judges, list them in `judges.json` in the data folder (`./var` without Docker, `/data` in the container), or in any file named by `JUDGE_PROFILES`. The `JUDGE_*` settings stay as the profile called `default`.

```json
[
  {"name": "groq-gpt-oss", "base_url": "https://api.groq.com/openai/v1",
   "model": "openai/gpt-oss-120b", "api_key_env": "GROQ_API_KEY", "rpm": 30},
  {"name": "local-llama", "base_url": "http://localhost:11434/v1", "model": "llama3.1:8b", "rpm": 0}
]
```

| Field | Meaning |
|---|---|
| `name` | Shown in the Judge page dropdown. Letters, digits, `.`, `-`, `_`. |
| `base_url`, `model` | The OpenAI-compatible endpoint and model, as for `JUDGE_*`. |
| `api_key_env` | The **name** of the environment variable that holds the key, such as `GROQ_API_KEY`. Put the key itself in `.env`. A value that looks like a real key is refused. Leave it out if the endpoint needs no key. |
| `rpm` | Requests per minute, default 15. `0` means no limit. |
| `timeout_s` | Seconds to wait for a reply, default 60. |

The Judge page lists every profile and whether its key variable is set (never the key), and shows any problem in the file. Changes to the file show on the next page load; a new key in `.env` needs a restart. From the command line: `python -m gradebench judge --judge groq-gpt-oss`.

With Docker, copy the file into the volume and add the key to `.env`:

```powershell
docker compose cp judges.json gradebench:/data/judges.json
```
```powershell
docker compose up -d --force-recreate
```

A run remembers its model and address, so a run can only be resumed while a profile with that model and address exists. Two profiles may not share both.

## Use

1. **Add graders**: Graders page. Each grader gets their own login.
2. **Import items**: Import page, CSV or JSON. The page lists the columns. A bad file is rejected as a whole, with every problem listed by row.
3. **Assign items (optional)**: Assignments page. Pick the graders and how many items per task type they all share (default 30). Agreement between graders is measured on the shared items; the rest are split between the graders, balanced by task type and quality tier. Without assignments every grader sees every item. Assigning again never deletes grades.
4. **Grade**: each grader opens Grade. Keys `1` to `5` pick a score, `c` jumps to the comment, `Ctrl+Enter` saves, and Back returns to the item graded before. Graders never see other grades or the judge's output.
   **Rubrics** (optional): Rubrics page. Each save makes a new version. Grades made with an older version are kept but never mixed into analytics for the new one, so graders start that task type again and the judge needs a new run.
5. **Run the judge**: Judge page. Choose the judge profile, repeats, temperature and position swap. Runs can be cancelled and resumed.
6. **Read the results**: Analytics shows agreement per task type with a verdict. Pick a second run under "Compare with" to see two judges side by side on the items both scored, including each judge's self-preference on answers from its own model family. Disagreements lists the items where the judge and humans differ most, with both sides' reasoning; filter by direction or to items where the humans agree, and open any item to see the exact prompts and the judge's raw replies.
7. **Study report**: Report page. All nine sections of the study, built from the data: summary of verdicts per judge, data, method, results per task type with confidence intervals, bias checks in plain words, the worst disagreements, a check by intended quality tier, limitations and the recommendation. Tick the judge runs to include (by default each model's latest finished run). "Download report" saves one HTML file that opens anywhere. The limitations and the recommendation also need your own words: download the notes template from the Report page, fill it in, and save it as `report_notes.md` in the data folder. The report shows your text marked as yours and never types a number for you. From the command line: `python -m gradebench report --out study_report.html`.
8. **Export**: Import page. "Download everything" gives one zip with the items (importable again as they are), all human and judge grades with the judge's raw replies, the judge runs and every rubric version. The two grade CSVs are also there on their own.

Command-line equivalents: `python -m gradebench create-user NAME [--admin]`, `python -m gradebench import FILE`, `python -m gradebench judge --judge NAME --repeats 3` and `python -m gradebench judge --resume RUN_ID` to continue a stopped run. In Docker, put `docker compose exec gradebench` in front.

How the verdict is reached and why: see [DESIGN.md](DESIGN.md).

### The study report with Docker

The data folder is the `gradebench-data` volume, so copy your notes in and the report out:

```powershell
docker compose cp report_notes.md gradebench:/data/report_notes.md
```
```powershell
docker compose exec gradebench python -m gradebench report --out /data/study_report.html
```
```powershell
docker compose cp gradebench:/data/study_report.html study_report.html
```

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
