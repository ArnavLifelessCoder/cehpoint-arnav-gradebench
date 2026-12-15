# Live demo data

This folder exists only on the `deploy` branch. It holds the snapshot the live demo on Render starts from:

- `gradebench.db`: a copy of the real study (300 items, 600 human grades, judge runs 1 to 3). The two study accounts keep their names and grades, but their passwords were replaced with random ones nobody knows. The live site is entered with a separate demo admin account.
- `report_notes.md`: the author's limitations and recommendation for the report.

Every restart or redeploy goes back to this snapshot. The `main` branch and the 1.0.0 release do not contain this data.
