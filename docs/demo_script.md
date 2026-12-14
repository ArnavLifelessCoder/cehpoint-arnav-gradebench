# Demo video script (5 to 8 minutes)

The plan for the GradeBench 1.0.0 demo video: what to prepare, how to record, and what to show and say in each scene. Times are targets. Change the words so they sound like you; keep the order and the honesty.

The video has two parts:

- **Part A, a reviewer's first hour** (about 4.5 minutes): install the release zip from the README on a clean folder, set up, grade as a grader, start a judge run, hit a real error, check health and the tests.
- **Part B, the real study** (about 3 minutes): the author's study app with the 600 real human grades and the two finished judge runs. This is where the verdicts, the disagreements and the report are.

## Before you record

**Folders and apps**

1. Unzip the release into a new folder outside the project, for example `C:\Users\arnav\gb-demo`. Do not reuse a folder from an earlier try: Part A must start from nothing.
2. Stop every GradeBench app that is running (press Ctrl+C in its terminal), so port 8000 is free for Part A.
3. Have your Gemini key ready to paste into the new folder's `.env` before recording. **Never show `.env`, a key or a password on screen.**
4. Make the broken file for the error scene. Save this as `broken_items.csv` on the Desktop (in Notepad, "Save as type: All files", encoding UTF-8):

   ```text
   external_id,task_type,question,reference_answer,candidate_answer
   demo-1,support,Where is my order?,It ships within 5 days.,It ships soon.
   demo-2,medicine,Is aspirin safe for children?,Ask a doctor first.,Yes.
   demo-1,tax,When is the filing deadline?,April 15.,April 15.
   ```

   The app will refuse it and list two problems: the second item's task type is not law, tax or support, and the third item repeats `demo-1`.

**Screen**

- Record at 1920 x 1080. Set the browser zoom to 110% or 125% so text is readable in the video.
- Hide the bookmarks bar, close other tabs and windows, and turn on Do not disturb (Windows: Settings, System, Notifications) so no message pops up.
- Use two browser windows side by side or one after another: a normal window for the admin, and a **private window** (Ctrl+Shift+N in Chrome or Edge) for the grader. They need separate logins, and a private window keeps them apart.
- Make the PowerShell font bigger (Ctrl and the mouse wheel).

**Recording tools**

- **Clipchamp** comes with Windows 11 and is enough: open it and use its screen recorder (in a new video, "Record & create"; button names can differ a little between versions). Pick the whole screen and your microphone. Record one scene at a time; every scene below is one clip.
- Or **OBS Studio** (free) if you already use it: one "Display capture" source and your microphone.
- Edit in Clipchamp: put the clips in order, cut the mistakes, and **speed up the waiting** (installs, judge calls, tests) with the Speed button. Put a small "sped up" text on those parts, because the brief asks for an honest demo.
- Export as MP4, 1080p. Name it `gradebench-1.0.0-demo.mp4`.

**Your voice**

- Speak slowly and plainly. Short sentences. It is fine to read the lines below.
- Record a 10-second test first and listen to it: no fan noise, not too quiet.

## Part A: a reviewer's first hour

### 1. What this is (0:00 to 0:30)

**Do:** show the top of `README.md` (on GitHub, or opened in the browser).

**Say:** "GradeBench answers one question for Cehpoint: for each kind of question, can an AI judge replace human graders? People and an AI judge grade the same answers, and the app measures whether the judge agrees with people as well as people agree with each other. I'll install it from the release zip, use it the way a reviewer would, and then show the study I ran with it."

### 2. Install from the README (0:30 to 1:45)

**Do:** open PowerShell in `C:\Users\arnav\gb-demo\gradebench-1.0.0` and run the README's "Without Docker" commands one by one, copied from the README:

```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```
```powershell
Copy-Item .env.example .env
```

Then, **with the recording paused**, open `.env` and fill in `JUDGE_BASE_URL`, `JUDGE_MODEL` and `JUDGE_API_KEY` for Gemini as the README's "Configure the judge" table shows. Save and close it, and resume recording.

```powershell
.venv\Scripts\python.exe -m gradebench serve
```

(`requirements-dev.txt` installs the app's requirements plus the test tools, so the tests can run in scene 7. The README's own install uses `requirements.txt`; both work.)

**Say:** "Three commands and a settings file. The install takes a minute, so I've sped it up. I put my judge key in the settings file off camera. It is never shown in the app either." Then open http://localhost:8000.

**Mention once:** "There's also a Docker route in the README with one command, `docker compose up -d --build`."

### 3. First run (1:45 to 2:30)

**Do:**

- The setup page opens. Create the admin account (type the password; it stays hidden).
- Show the Overview: 300 items, 100 law, 100 tax, 100 support.
- Graders page: add a grader account, for example `reviewer`, and press "Add account".

**Say:** "On the first visit you create the admin. The 300 sample items load by themselves: law questions, tax questions and customer support messages, each with a reference answer and an answer to grade, written at four quality levels. If you only want your own data, one setting starts it empty."

### 4. Grading, and nothing leaks (2:30 to 3:30)

**Do:** in the **private window**, open http://localhost:8000 and log in as the grader.

- Open Grade. Point at "Item 1 of 300", the question, the reference answer, the answer to grade and the rubric.
- Grade three items with the keyboard: a number key for the score, `c` to jump to the comment, `Ctrl+Enter` to save. Use Back once.
- Type http://localhost:8000/analytics in the address bar and press Enter.

**Say:** "Graders see only the question, the reference, the answer and the rubric. Not who wrote the answer, not its intended quality, not anyone else's grade and not the judge's score. If a grader tries to open the results..." (the page says "Only admins can open this page") "...they can't. Graders who prefer Excel can download their items as a spreadsheet and upload it back."

### 5. The judge (3:30 to 4:05)

**Do:** back in the admin window, open Judge.

- Point at the "Judge profiles" table: the API key column says whether the key is set, never the key.
- Start a run: task type Support, 1 repeat, position swap on, temperature as it is. Press "Start judge run".
- On the run page, let a few calls come in (speed up), point at the progress bar and the latest calls with their scores and reasons.
- Press "Cancel judge run".

**Say:** "Any OpenAI-compatible model works: Gemini, Groq, NVIDIA or a local model. Each answer is judged in both orders, reference first and answer first, to catch position bias, and can be repeated to measure how stable the judge is. Free tiers are slow, so I'll cancel it here. A cancelled or failed run can be resumed later, and it only redoes the calls that are missing. The finished runs are in the study I'll show next."

### 6. One real error (4:05 to 4:30)

**Do:** open Import and upload `broken_items.csv` from the Desktop.

**Say:** "A file with mistakes is refused as a whole, and every problem is listed: here an unknown task type and a duplicated ID. Nothing gets half-imported." Point at the two lines of the message.

### 7. Health and tests (4:30 to 4:50)

**Do:**

- Open http://localhost:8000/health and point at `"status": "ok"`, the item count and `judge_configured`.
- Stop the app in PowerShell with Ctrl+C and run the tests (speed up):

```powershell
.venv\Scripts\python.exe -m pytest -q
```

**Say:** "A health check for monitoring, and 161 tests that cover every flow you've seen, including the statistics, which are checked against scikit-learn and scipy." Point at "161 passed".

## Part B: the real study

**Do, with the recording paused:** start your study app from the project folder (`C:\Users\arnav\Downloads\gradebench`), open http://localhost:8000 in the admin window and log in as yourself:

```powershell
$env:GRADEBENCH_DATA_DIR = 'C:\Users\arnav\Downloads\gradebench\var\study'; .venv\Scripts\python.exe -m gradebench serve
```

### 8. The verdicts (4:50 to 5:50)

**Do:** open Analytics. Choose Judge run "#2 gemini-2.5-flash" and Compare with "#3 nvidia/nemotron-3-ultra-550b-a55b".

**Say:** "This is the real study: 300 items, each graded by two people, Aman and me, so 600 human grades, and two judges with 1,800 calls each. The rule: the judge can replace humans only if its agreement with people is, with 95% confidence, within 0.1 kappa of how well people agree with each other, it gives the same score when asked again at least 90% of the time, and it shows no bias." Scroll to Law and read the two kappa numbers on screen, the human one and the judge one. "Neither judge comes close, on any of the three task types. The verdict is keep humans everywhere. NVIDIA agrees with us a bit more than Gemini, but it changes its score more often when asked again, and it favours longer law answers."

### 9. Where the judge fails (5:50 to 6:40)

**Do:** open Disagreements for run #3 (NVIDIA). Filter Direction "Judge scored higher" and tick "Only items where the humans agree". Find `law-se-25391` (the grand theft question; it is at or near the top) and open "Exact prompts and raw judge replies" on it.

**Say:** "These are the answers where the judge and both humans disagree most. Here, the answer explains grand theft well but gets the California dollar threshold wrong. We both gave it 2; the judge gave it full marks on all six calls. That's the typical failure: a fluent answer with one wrong fact. You can open any item and see the exact prompt the judge received, in both orders, and its raw reply."

### 10. The report (6:40 to 7:30)

**Do:** open Report. Tick only #2 and #3 and press "Use these judge runs". Scroll through the sections slowly: summary, data, method, results, bias checks, where the judge fails, sanity check, limitations, recommendation. Then press "Download report (HTML)" and open the file.

**Say:** "Every number in the report is computed by the app from the data. Only the limitations and the recommendation are written by me, and they're marked that way. I left out a third judge run that I stopped early. The download is one HTML file that opens anywhere, offline. The same report is in the zip as `study_report.html`."

### 11. Close (7:30 to 7:50)

**Say:** "So for Cehpoint: keep human graders for law, tax and support for now, and use the judge only with people checking it. The zip has the code, the 300-item dataset with its sources and licences, the study report and the README. Thanks for watching."

## After recording

- Watch the whole video once. Check that no key, password or `.env` is visible anywhere, and that every sped-up part is marked.
- It must be between 5 and 8 minutes.
- Upload `gradebench-1.0.0-demo.mp4` and `gradebench-1.0.0.zip` to one Google Drive folder, set "Anyone with the link can view", and open the link in a private window to check that both files open.
- Delete the `gb-demo` folder when you no longer need it.
