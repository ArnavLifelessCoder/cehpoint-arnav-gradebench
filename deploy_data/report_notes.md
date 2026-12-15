# Report notes

Write these after reading the numbers in the report. Plain paragraphs and "- " bullet lines are supported.
Lines inside HTML comments are ignored. Do not type numbers from the report here: the report shows them. 

## Limitations

- Only Aman and I graded the answers. Neither of us specialises in law or tax, and our spreadsheets did not record grading time.
- AI models and I wrote the sample answers. They may differ from replies customers receive in practice.
- Each task used a small sample. The legal questions and IRS examples cover a limited range of jurisdictions and filing situations.
- We excluded the unfinished gpt-oss run. Only Gemini could be tested for favouring its own model family because NVIDIA wrote none of the sample answers.
- We chose the cutoffs for agreement and consistency. Other teams may accept a different level of risk.

## Recommendation: law

Cehpoint should keep human graders for legal answers. NVIDIA agreed with them more closely than Gemini, but its scores varied more on repeat attempts and it favoured longer answers. Both judges gave full marks to an answer that explained grand theft clearly but got the California threshold wrong.

## Recommendation: tax

Cehpoint should keep tax grading in human hands. NVIDIA came slightly closer to the human grades than Gemini. It flagged a wrong filing deadline in an S corporation answer, then gave the same answer full marks when asked again. Both judges also gave full marks to a childcare credit answer that both graders marked down for overlooking the disability exception.

## Recommendation: support

Cehpoint should have human reviewers check support replies against company policy. NVIDIA matched the human grades more closely than Gemini, but its scores changed more often when the answer order flipped. Both judges gave full marks to a friendly reply that invented a cancellation window and promised automatic refunds for cancelled events.
