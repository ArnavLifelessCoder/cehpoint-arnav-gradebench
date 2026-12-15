# GradeBench

Human graders and an LLM judge grade the same answers. GradeBench measures how well they agree and tells you, per task type, whether the judge can replace humans, should be used with spot checks, or should not be used.

It ships with 300 items (100 law questions, 100 tax questions, 100 customer support requests) whose answers were written at four intended quality levels, so you can run the whole study without bringing data. Your own items import from CSV or JSON.

> **Status: feature complete.** Every flow works end to end and is covered by tests. The study report fills in as real human grades and judge runs come in; see [CHANGELOG.md](CHANGELOG.md).

**Live demo:** https://cehpoint-arnav-gradebench.onrender.com runs the real study (300 items, 600 human grades, the judge runs). The login is shared with reviewers directly. It runs on a free plan, so the first visit after a quiet spell takes about a minute to wake up, and every restart goes back to the study snapshot. The setup is on the `deploy` branch (`render.yaml` and `deploy_data/`).

## Install

### With Docker (recommended)

Needs Docker Desktop (Windows, macOS) or Docker Engine with Compose v2 (Linux). In the unzipped folder:

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```
```powershell
docker compose up -d --build
```

Linux or macOS:

```bash
cp .env.example .env
docker compose up -d --build
```

The first build takes a minute or two. Open http://localhost:8000. On the first visit you create the admin account. The 300 sample items load on the first start, and only then (to start without them, see step 2 under Use).

Fill in the judge settings in `.env` (next section), then run `docker compose up -d` again so the container picks them up.

### Without Docker

Needs Python 3.12 or newer.

Windows PowerShell (no activation needed, so PowerShell's script policy does not matter):

```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
```powershell
Copy-Item .env.example .env
```
```powershell
.venv\Scripts\python.exe -m gradebench serve
```

Linux or macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m gradebench serve
```

Open http://localhost:8000. Data is stored in `./var`; in Docker it is in the `gradebench-data` volume, mounted at `/data`.

## Configure the judge

The judge works with any OpenAI-compatible chat endpoint. Set these in `.env` and restart:

| Provider | `JUDGE_BASE_URL` | `JUDGE_MODEL` example |
|---|---|---|
| Gemini (free tier) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| Groq (free tier) | `https://api.groq.com/openai/v1` | `openai/gpt-oss-120b` |
| NVIDIA (free API key from build.nvidia.com) | `https://integrate.api.nvidia.com/v1` | `nvidia/nemotron-3-ultra-550b-a55b` (a reasoning model: set `JUDGE_TIMEOUT_S=180`, or `timeout_s` in a profile) |
| Ollama on the same machine | `http://host.docker.internal:11434/v1` (Docker) or `http://localhost:11434/v1` | `llama3.1:8b` |

Put the key in `JUDGE_API_KEY` (Ollama needs none). Keep `JUDGE_RPM` under your provider's per-minute limit. Calls that hit rate limits are retried with backoff.

### More than one judge

To compare judges, list them in `judges.json` in the data folder (`./var` without Docker, `/data` in the container), or in any file named by `JUDGE_PROFILES`. The `JUDGE_*` settings stay as the profile called `default`.

```json
[
  {"name": "groq-gpt-oss", "base_url": "https://api.groq.com/openai/v1",
   "model": "openai/gpt-oss-120b", "api_key_env": "GROQ_API_KEY", "rpm": 7},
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

The Judge page lists every profile and whether its key variable is set (never the key), and shows any problem in the file. Changes to the file show on the next page load; a new key in `.env` needs a restart.

With Docker, copy the file into the volume, add the key to `.env`, and recreate the container:

```powershell
docker compose cp judges.json gradebench:/data/judges.json
```
```powershell
docker compose up -d --force-recreate
```

A judge run remembers its model and address, so it can only be resumed while a profile with that model and address exists. Two profiles may not share both.

Different judges can run at the same time, which uses each provider's free quota in parallel. The same judge cannot run twice at once, because two runs would share one rate limit; the Judge page names the run it is busy with. Rubrics cannot be edited while any judge run is working.

## Use

A typical study, start to finish:

1. **Add graders** on the Graders page. Each grader gets their own login and sees only the grading pages.
2. **Import items** on the Import page (CSV or JSON; the page lists the columns), or use the 300 bundled items. A bad file is rejected as a whole, with every problem listed by row.
   To work only with your own items, put `LOAD_SAMPLE_DATA=false` in `.env` **before the first start**. The app then starts with no items, ready for your import. The sample items only ever load into a database that has no items, so the setting changes nothing once items are there; to start over, use a new data folder (`GRADEBENCH_DATA_DIR`) or, with Docker, remove the volume (see Uninstall).
   For a ready-made example of new data, `docs/new_data_test/new_items.csv` holds the 10 support items from the author's new-data test; see the README in that folder.
3. **Assign items** on the Assignments page (optional). Pick the graders and how many items per task type they all share (default 30). Agreement between graders is measured on the shared items; the rest are split between them, balanced by task type and quality tier. Without assignments every grader sees every item. Assigning again never deletes grades.
4. **Grade.** Each grader opens Grade. Keys `1` to `5` pick a score, `c` jumps to the comment, `Ctrl+Enter` saves, and Back returns to the item graded before. Graders never see other grades or the judge's output. Give every grader [docs/grading_guide.md](docs/grading_guide.md) before they start.
   Prefer a spreadsheet? On Grade, choose **Grade in a spreadsheet instead**: download your remaining items as a CSV (question, reference answer, answer to grade, rubric; nothing a grader should not see), type a score in each row in Excel, LibreOffice or Google Sheets, save as CSV and upload it. Rows without a score stay in your queue; one bad row means nothing is saved and every problem is listed. With Docker the same works from the command line for any account:

   ```powershell
   docker compose exec gradebench python -m gradebench sheet --user NAME --out /data/sheet.csv
   ```
5. **Run the judge** on the Judge page: choose the judge profile, repeats, temperature and position swap. Judge runs can be cancelled and resumed.
6. **Read the results.** Analytics shows agreement per task type with a verdict; pick a second judge run under "Compare with" to see two judges side by side on the items both scored. Disagreements lists the items where the judge and the humans differ most, with both sides' reasoning; filter by direction or to items where the humans agree, and open any item to see the exact prompts and the judge's raw replies.
7. **Write up** on the Report page (next section).
8. **Export** from the Import page: "Download everything" gives one zip with the items (importable again as they are), all human and judge grades with the judge's raw replies, the judge runs and every rubric version.

Rubrics (optional): the Rubrics page edits the criteria, score range and judge prompt per task type. Each save makes a new version. Grades made with an older version are kept but never mixed into analytics for the new one, so graders start that task type again and the judge needs a new run.

Command line, for scripting or long judge runs: `python -m gradebench create-user NAME [--admin]`, `python -m gradebench import FILE`, `python -m gradebench judge --judge NAME --repeats 3`, `python -m gradebench judge --resume RUN_ID` and `python -m gradebench report --out study_report.html`. In Docker, put `docker compose exec gradebench` in front.

## The study and how to read the verdict

For each task type and each judge, GradeBench compares two numbers on the same items: how well the human graders agree with each other (human-human kappa), and how well the judge agrees with them (judge-human kappa). Kappa is quadratic weighted because scores are ordinal: being off by one counts less than being off by three.

| Verdict | Meaning |
|---|---|
| **judge can replace humans** | The upper end of the 95% confidence interval of (human-human minus judge-human kappa) is below 0.10, the judge gives the same score on every call for at least 90% of items, and no bias check is significant after Holm correction. The judge agrees with people about as well as people agree with each other. |
| **use judge with spot checks** | The agreement gap is small enough, but the judge is unstable or a bias check is significant. Use it, and have a person review a sample. |
| **keep humans** | The judge agrees with people clearly less than people agree with each other. |
| **not enough data** | Fewer than 10 items with grades from two or more people and a judge score. |

The bias checks ask whether the judge rewards longer answers, changes its score when the candidate answer is shown before the reference (position), or favours answers written by its own model family (self-preference). The reasons and the thresholds are in [DESIGN.md](DESIGN.md).

The **Report page** puts the whole study on one page: summary, data, method, results with confidence intervals, bias checks in plain words, the worst disagreements, a check by intended quality tier, limitations and a recommendation per task type. Every number comes from the data. The limitations and the recommendation also need the author's own words: download the notes template from the Report page, fill it in, and save it as `report_notes.md` in the data folder. "Download report" saves one HTML file that opens anywhere.

With Docker, copy the notes in and the report out:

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

http://localhost:8000/health returns the database status, the item count, whether the judge is configured and whether a judge run is in progress. Logs go to stdout: `docker compose logs -f`.

## Tests

Windows PowerShell:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```
```powershell
.venv\Scripts\python.exe -m pytest -q
```

Linux or macOS: `.venv/bin/python -m pip install -r requirements-dev.txt` then `.venv/bin/python -m pytest -q`.

The agreement statistics are checked against scikit-learn, scipy and the Fleiss' kappa worked example on Wikipedia (`tests/fixtures/`).

To build the release zip (tests run on the unzipped copy, and the zip is checked for API keys): `.\scripts\make_release.ps1` on Windows, `sh scripts/make_release.sh` elsewhere. The zip goes to `dist/`.

## Troubleshooting

- **"The judge is not configured"**: `JUDGE_BASE_URL` or `JUDGE_MODEL` is empty. Edit `.env` and restart (with Docker, `docker compose up -d`).
- **Judge run fails with HTTP 401 or 403**: the API key is wrong or missing. The run page shows the provider's message.
- **Judge run fails with HTTP 404**: the model name or base URL is wrong for that provider.
- **Judge run stops after 5 failed calls in a row**: usually a rate limit. Free tiers also cap requests or tokens per day; then wait until the next day. Lower the requests per minute, restart, then press Resume (or `judge --resume RUN_ID`). Nothing already judged is lost.
- **Port 8000 is in use**: change the left side of `"8000:8000"` in `docker-compose.yml`, or use `serve --port 8080`.
- **`docker` is not found right after installing Docker Desktop**: open a new terminal so it picks up the new PATH, and make sure Docker Desktop is running.
- **Git Bash on Windows turns `/data/...` into `C:/Program Files/Git/data/...`** in `docker compose exec` or `cp` commands: run them in PowerShell, or put `MSYS_NO_PATHCONV=1` in front.
- **Something went wrong on our side**: an unexpected error. The page shows no details on purpose; the traceback is in `docker compose logs`.

## Uninstall

With Docker (`-v` also deletes the volume with all grades, so export first):

```powershell
docker compose down -v
```
```powershell
docker image rm gradebench:1.0.1
```

Without Docker, delete the project folder. The data is in `./var` inside it.

## Data sources and licences

The code is under the MIT licence ([LICENSE](LICENSE)). The bundled items keep the licences of their sources: law questions and reference answers from Law Stack Exchange (CC BY-SA 3.0 or 4.0 per post, with attribution for every item), tax questions from IRS FAQ pages (public domain, US government work), and support requests from the Bitext customer support dataset (CDLA-Sharing-1.0, which the support items keep). Candidate answers were written by gemini-2.5-flash, openai/gpt-oss-120b and the author. [DATA_SOURCES.md](DATA_SOURCES.md) has the details, the licences per source, the spot-check results and the known weaknesses. The dataset is a test bed for comparing graders; it is not legal or tax advice.
