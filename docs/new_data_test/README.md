# New-data test: 10 support items

`new_items.csv` holds the 10 items used to check that GradeBench works on data it has never seen (acceptance test 2 in the build plan). They are customer support questions about one made-up shop policy, each with a reference answer and an answer to grade, written at four quality levels: three strong, three partial, two subtly wrong (for example a refund time of 14 business days where the policy says 5) and two poor. They were written by Claude (claude-opus-5-5) at the author's request and were not in the 300 sample items.

The file holds items only, with no grades.

## Try it

1. To see only these 10 items, set `LOAD_SAMPLE_DATA=false` in `.env` before the first start. Otherwise they are added next to the 300 sample items.
2. Start the app, log in as admin and open Import. Upload `docs/new_data_test/new_items.csv`. Or, from the command line:

   ```powershell
   .venv\Scripts\python.exe -m gradebench import docs\new_data_test\new_items.csv
   ```

3. Grade them with two or more accounts, start a judge run on Support, then open Analytics and Disagreements.

## What happened in the author's run

Two people graded all 10 items and Gemini 2.5 Flash judged them (1 repeat, both orders). The verdict for support was keep humans, the same as in the main study. The judge's biggest miss was the refund answer with the wrong number of days: both graders gave 2, the judge gave 4 on both calls although its own reasoning names the wrong number.
