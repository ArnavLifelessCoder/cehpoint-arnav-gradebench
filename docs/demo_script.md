# Demo video script (5 to 8 minutes)

A draft for the author to record and change freely. Times are targets. Speed up the waiting parts (Docker build, judge run) in editing, and say so on screen.

Before recording:

- A clean folder with the release zip, Docker Desktop running, no `gradebench-data` volume (`docker compose down -v` from an earlier try).
- `.env` filled in with a real judge key, but do not show the file on screen.
- Two browser profiles (or a normal and a private window): one for the admin, one for the grader.
- A small CSV for the error moment: copy any 3 lines of `items.csv` from an export and change one `task_type` to `medicine`.

## 1. What this is (0:00 to 0:30)

Show the README top on screen.

> "GradeBench answers one question for Cehpoint: for each kind of question, can an LLM judge replace human graders? People and the judge grade the same answers, and the app measures whether the judge agrees with people as well as people agree with each other."

## 2. Install from the README (0:30 to 1:30)

Unzip, open PowerShell in the folder, and follow the README word for word.

```powershell
Copy-Item .env.example .env
```
```powershell
docker compose up -d --build
```

> "Two commands. The build takes a minute or two, so I've sped this up." Then open http://localhost:8000.

## 3. First run (1:30 to 2:15)

- Create the admin account on the setup page.
- Point at the overview: 300 items loaded, 100 per task type.
- Graders page: add a grader account.
- Assignments page: pick both accounts, keep 30 shared items per task type, press "Assign items". Say: "Agreement is measured on the 90 shared items; the rest are split."

## 4. Grading, and nothing leaks (2:15 to 3:30)

In the second browser profile, log in as the grader.

- Grade three items with the keyboard: a number key, `c` for a comment, `Ctrl+Enter` to save.
- Show "Item N of M" and the Back link.
- Say: "The grader never sees the intended quality tier, who wrote the answer, other people's grades or the judge." Try to open `/analytics` as the grader to show the refusal.

## 5. The judge (3:30 to 4:30)

Back as the admin, on the Judge page.

- Show the judge profiles table: each profile names the variable that holds its key; the key itself is never shown.
- Start a judge run on one task type with 1 repeat, swap on, so it finishes on camera. Speed up the wait.
- Open the judge run page: calls done, failures, recent scores with reasons.

## 6. One real error (4:30 to 5:00)

On the Import page, upload the broken CSV.

> "A bad file is refused as a whole, and every problem is listed by row. Nothing half-imported." Show the message naming the row and the bad `task_type`.

## 7. Results (5:00 to 6:30)

- Analytics: the verdict per task type and the reasons under it. Explain the rule in one sentence: "The judge can replace humans only if its agreement with people is within 0.10 kappa of people's agreement with each other, with 95% confidence, and it is stable and shows no bias."
- If two judge runs exist, pick one under "Compare with" and show them side by side, including self-preference.
- Disagreements: filter "Judge scored higher" and "Only items where the humans agree". Open one item and show the exact prompt and the raw reply.

## 8. The report (6:30 to 7:15)

- Report page: scroll through the nine sections. Point out that every number is generated, and that the limitations and the recommendation are marked as written by the author.
- Press "Download report" and open the file: one HTML file that works offline.

## 9. Health and tests (7:15 to 7:45)

- Open http://localhost:8000/health.
- In the terminal, run the tests (sped up):

```powershell
.venv\Scripts\python.exe -m pytest -q
```

> "Every flow you just saw is covered by the tests."

## 10. Close (7:45 to 8:00)

> "The code, the dataset with its sources and licences, the study report and this video are in the Drive folder. Thanks for watching."
