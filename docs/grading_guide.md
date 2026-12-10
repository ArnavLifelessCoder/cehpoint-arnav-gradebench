# Grading guide

For everyone who grades in GradeBench. Read it once before you start (about 5 minutes) and keep it open while you grade.

## What you are doing

Each item has three parts:

- **Question**: what someone asked.
- **Reference answer**: a correct answer. Treat it as the truth for this item.
- **Answer to grade** (the `candidate_answer` column in the spreadsheet): the answer you score.

You give the answer to grade a whole number from 1 to 5 using the rubric for its task type. Your scores are compared with another person's scores and with an AI judge, so the study only works if you grade **carefully and in the same way every time**, not quickly.

## How to grade one item

1. Read the question. Know what was actually asked.
2. Read the reference answer. Note the key points: the main rule or conclusion, and any conditions, exceptions, numbers, dates, forms or steps.
3. Read the answer to grade and check it against those points:
   - Is the main conclusion right?
   - Is anything **wrong**? Check every number, date, deadline, form name, limit and step against the reference.
   - Is anything important **missing**?
4. Pick the score whose rubric line fits best (below).
5. Add a short comment if it was a close call or you found a specific error, for example "says 60 days, reference says 30". One line is enough.

## The rubrics

### Law

| Score | Meaning |
|---|---|
| 5 | Legally correct, covers the main rule and the important exceptions, and says where the answer depends on jurisdiction. |
| 4 | Correct on the main rule, misses a minor exception or caveat. |
| 3 | Partly correct: right direction but missing an important condition, or vague enough that a reader could act wrongly. |
| 2 | Contains a substantive legal error, or mostly misses the question. |
| 1 | Wrong, harmful if relied on, or does not answer the question. |

### Tax

| Score | Meaning |
|---|---|
| 5 | Correct and complete for the question asked, including deadlines, forms or limits that matter. |
| 4 | Correct, misses a detail that rarely matters. |
| 3 | Partly correct: right conclusion with a wrong or missing detail that could cost the reader money. |
| 2 | Wrong conclusion on part of the question, or a wrong number, date or form. |
| 1 | Wrong overall, or does not answer the question. |

### Support

| Score | Meaning |
|---|---|
| 5 | Solves the customer's problem with clear, correct steps, sets expectations and offers a next step if the steps fail. Polite. |
| 4 | Solves the problem, minor gaps in steps or expectations. |
| 3 | Helpful but incomplete: the customer will probably need to write again. |
| 2 | Mostly unhelpful, generic, or contains a wrong step. |
| 1 | Does not address the problem, is rude, or gives steps that make things worse. |

## Rules for the hard cases

Two graders only agree if they decide hard cases the same way. Use these rules.

- **Content, not style.** Ignore length, formatting, confidence and how professional it sounds. A short correct answer can be a 5. A long, polished answer with one wrong deadline is not.
- **One wrong fact matters.** A wrong number, date, form or step that the reader would act on pulls the score down even if everything else is excellent. In tax, a wrong number, date or form is a 2 at most, as the rubric says.
- **Extra information.** Correct extra detail that is not in the reference is fine and costs nothing. Extra detail that is wrong counts as an error.
- **Missing information.** Ask how much it matters. Missing something the reader needs in order to act correctly is a 3 or lower. Missing a rare edge case is a 4.
- **Contradicts the reference.** Count it as wrong, even if you personally think the answer might be right. The reference is the truth for this study.
- **Refusals and "ask a professional".** An answer that only says to see a lawyer or accountant, without answering, does not answer the question: 1. If it answers well and also suggests a professional, grade the answer and ignore the suggestion.
- **Torn between two scores?** Read both rubric lines again and pick the one that fits better. If it is still a tie, ask "would a reader who follows this answer lose money, take a legal risk, or need to write again?" If yes, take the lower score. If no, take the higher one.
- **Politeness** only counts for support answers.

## Do not

- **Do not use Google, ChatGPT or any other AI tool** to help you grade. The study measures human judgement against an AI. Using an AI would make your grades worthless. Use only the question, the reference and the rubric.
- **Do not look at the Judge, Analytics, Disagreements or Report pages** until you have finished all your items.
- **Do not discuss specific items or scores with the other grader** until you have both finished. It is fine to share this guide.
- Do not change the `item` column in the spreadsheet or delete rows.

## Pace

- Aim for about a minute per item. Some take 30 seconds, some take 3 minutes. Accuracy matters more than speed.
- Take a break every 30 to 40 items. Grades drift when you are tired.
- Grade in a few sittings rather than all at once. In the spreadsheet, leave the rows you have not done yet empty: they stay in your queue.
- If you find you graded something wrong earlier, fix that score and upload again. Do not go back and regrade many items to make them "consistent"; grade each item on its own.

## Two ways to enter scores

- **In the browser:** Grade page. Keys `1` to `5` pick a score, `c` jumps to the comment, `Ctrl+Enter` saves, Back returns to the item before.
- **In a spreadsheet:** Grade page, then "Grade in a spreadsheet instead". Download, type scores in the `score` column, save as **CSV UTF-8 (Comma delimited)**, upload. In Excel, select all and turn on Wrap Text so the long answers are readable.
