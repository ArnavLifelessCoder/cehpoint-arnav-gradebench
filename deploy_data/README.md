# Live demo data

This folder exists only on the `deploy` branch. It holds the snapshot the live demo on Render starts from:

- `gradebench.db`: a copy of the real study (300 items, 600 human grades, judge runs 1 to 3). The two study accounts keep their names and grades, but their passwords were replaced with random ones nobody knows. The live site is entered with a separate demo admin account.
- `report_notes.md`: the author's limitations and recommendation for the report.
- `judges.json`: the NVIDIA judge profile, so both judges from the study can be run on the live site. It names the setting that holds the key (`NVIDIA_API_KEY`, set on Render), never the key itself. Gemini is the default judge from the `JUDGE_*` settings.

Every restart or redeploy goes back to this snapshot. The `main` branch and the 1.0.0 release do not contain this data.
