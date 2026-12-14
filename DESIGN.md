# GradeBench design

GradeBench runs human grading and an LLM judge on the same items, then tells an evaluation lead, per task type, whether the judge agrees with humans well enough to replace them.

## Decision rule (what the study answers)

For each task type, the judge is considered **fit to replace a human grader** when:

1. Judge vs human agreement (quadratic weighted Cohen's kappa, judge against each human, averaged) is not meaningfully below human vs human agreement. Concretely: the upper bound of the 95% bootstrap CI of (human-human kappa minus judge-human kappa) is under 0.10.
2. The judge is stable: the same score across repeats and position swaps on at least 90% of items.
3. No bias probe is significant at p < 0.05 after Holm correction (length, position, self-preference).

If 1 passes but 2 or 3 fail, the verdict is "use with spot checks". If 1 fails, the verdict is "keep humans". The thresholds live in config so a lead can change them, and the report shows the numbers behind each verdict, not only the label.

The reasoning: humans disagree with each other too. A judge only needs to be about as good as a second human, not perfect.

## Entities

| Table | Key fields | Notes |
|---|---|---|
| `items` | id, external_id, task_type, question, reference_answer, candidate_answer, candidate_source, quality_tier | `candidate_source` (which model or person wrote the answer) and `quality_tier` are never shown to graders. `candidate_source` drives the self-preference probe. |
| `rubrics` | id, task_type, name, version, scale_min, scale_max, criteria, judge_prompt | One active rubric per task type. Editing creates a new version, so old grades stay tied to the rubric they used. |
| `users` | id, username, password_hash, role (admin, grader) | scrypt hashes, stdlib only. |
| `human_grades` | item_id, grader_id, rubric_id, score, comment, seconds_spent | Unique on (item, grader, rubric). |
| `judge_runs` | id, model, base_url, rubric_ids, repeats, swap, temperature, status, progress, error | One row per run started from the UI or the CLI. |
| `judge_grades` | run_id, item_id, order, repeat_idx, score, rationale, raw_response, latency_ms, error | `order` is `ref_first` or `cand_first`. A failed parse is stored with `error` set, never silently dropped. |

## Flows

- **Import**: CSV or JSON is validated row by row with pydantic. If any row is invalid, nothing is imported and the page lists every bad row with the reason. Re-importing the same `external_id` updates the item only if it has no grades yet.
- **Blind grading**: each grader gets the items in a fixed shuffled order seeded by their user id, so order effects average out across graders. The grading page query reads only the item and the rubric. Other grades are never loaded, and a test asserts this. Keys: `1` to `5` pick a score, `c` focuses the comment, `Ctrl+Enter` saves and moves on.
- **Judge**: works with any OpenAI-compatible chat endpoint (Gemini, Groq, OpenRouter, Ollama, vLLM on Kaggle). Each item is judged `repeats` times in each order. The final judge score is the median over all calls. The runner throttles to a configured requests per minute and retries 429 and 5xx with backoff, which matters on free tiers.
- **Analytics**: per task type, human-human and judge-human agreement, confusion matrices, a disagreement browser sorted by |judge median - human mean| that shows both rationales, and the bias probes.

## Statistics

- Scores are ordinal (1 to 5), so the headline metric is quadratic weighted kappa.
- Fleiss' kappa (unweighted) covers the items graded by every human grader. With exactly two graders it equals Scott's pi, and it is lower than the weighted kappa because a one-point difference counts as a full disagreement.
- Spearman rho between judge median and human mean.
- 95% CIs from item-level bootstrap (2,000 resamples, fixed seed).
- The kappa and Fleiss implementations are tested against scikit-learn and against the worked example on Wikipedia's Fleiss' kappa page (0.210).

## Bias probes

- **Length**: Spearman between candidate answer length and (judge median - human mean). A positive rho means the judge rewards longer answers more than humans do.
- **Position**: paired Wilcoxon on the score with the reference first vs the candidate first, plus the share of items where the two orders give different scores.
- **Self-preference**: Mann-Whitney U on (judge - human) for answers written by the judge's own model family vs other sources. This needs answers from at least two model families in the dataset.

## Dataset plan (300 items)

100 items each for law, tax and support, from public sources with licences that allow reuse:

- Law: Law Stack Exchange questions (CC BY-SA), accepted answer used as the reference.
- Tax: IRS FAQs and publications (US government work, public domain).
- Support: Bitext customer support dataset (CDLA-Sharing-1.0).

Candidate answers are spread over four quality tiers (strong, partial, subtly wrong, poor), written by two model families (for example Gemini Flash and Llama on Groq or Kaggle) plus about 10% written by hand. Tiers are only a sanity check and are never shown to graders.

Human grades: both graders grade a shared overlap of at least 90 items (30 per task) for human-human agreement. The remaining items are split between them. At about 30 seconds per item, that is roughly 2 to 3 hours each.

## Out of scope

Training a judge, real client data, crowd-sourcing.
