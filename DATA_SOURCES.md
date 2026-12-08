# Data sources

This file describes the bundled sample dataset, `gradebench/seed/sample_300.json`: where the questions and reference answers come from, how the candidate answers were made, the licences, and the known weaknesses. The tables between the "generated" markers are written by `python -m scripts.dataset.assemble` from the data itself. Do not edit them by hand.

The dataset is a test bed for comparing human and automatic grading. It is not legal or tax advice, and it contains no real customer data.

## What is in it

<!-- generated:summary start -->
| Task type | Items | strong | partial | subtly_wrong | poor |
|---|---|---|---|---|---|
| law | 100 | 25 | 25 | 25 | 25 |
| tax | 100 | 25 | 25 | 25 | 25 |
| support | 100 | 25 | 25 | 25 | 25 |

| Candidate source | Family | Items |
|---|---|---|
| gemini-2.5-flash | gemini | 136 |
| openai/gpt-oss-120b | gpt | 134 |
| human-author | author | 30 |

| Task type | Median question words | Median reference words | Median candidate words |
|---|---|---|---|
| law | 115.5 | 184.0 | 104.0 |
| tax | 16.0 | 131.5 | 104.0 |
| support | 10.0 | 169.5 | 103.5 |

| Licence of the source text | Items |
|---|---|
| Public domain (US federal government work) | 100 |
| CDLA-Sharing-1.0 | 100 |
| CC BY-SA 4.0 | 81 |
| CC BY-SA 3.0 | 19 |
<!-- generated:summary end -->

Each item has a question, a reference answer that graders treat as correct, a candidate answer to grade, the source of the candidate answer and an intended quality tier. The tier is for checking the study afterwards. It is never shown to graders or sent to the judge.

## Questions and reference answers

All three sources were downloaded on 2026-12-08 by `python -m scripts.dataset.collect`. The script caches every download, so running it again gives byte-identical files. Raw results, with a source link for every item and spares for replacing bad ones, are in `scripts/dataset/raw/`. Running the script again keeps the earlier selection: an item that a filter change makes ineligible is replaced by the next spare in its slot, recorded in the item's `replaces` field, so the tier and writer plan for every other item stays the same. `--reselect` starts over.

### Law: Law Stack Exchange

- Source: the Stack Exchange API (`api.stackexchange.com/2.3`), site `law`, questions sorted by votes.
- Licence: CC BY-SA, version 3.0 or 4.0 depending on the post. The version of each post is stored with the item and listed under Attribution below.
- Kept: questions with an accepted answer that scored at least 3, that are not closed, and whose question (title and body) is at most 250 words. Accepted answers must be 40 to 400 words, which keeps grading time reasonable.
- Jurisdiction: questions tagged with a non-US jurisdiction (for example `united-kingdom`, `canada`, `india`, `european-union`) are left out. A question with no jurisdiction tag is also left out if it names another country.
- The reference answer is the accepted answer. It is written by a community member, not checked by a lawyer.
- Edits to the answer text: HTML turned into plain text; link addresses removed with the link text kept; tag badges such as "united-states" removed; sentences that say "I am not a lawyer" or "this is not legal advice" removed. Every edit is recorded per item in `scripts/dataset/raw/law.json`. No other wording was changed.

### Tax: IRS frequently asked questions

- Source: the FAQ pages under `www.irs.gov/faqs`, every section and subsection page.
- Licence: public domain. Works of the US federal government are not subject to copyright.
- Kept: questions of at most 80 words with answers of 30 to 350 words. Questions or answers that name a calendar year are left out, because those answers change from year to year. Dollar amounts in the remaining answers can still change over time.
- Edits: HTML turned into plain text, the "Answer:" label removed, link addresses removed with the link text kept, and trailing "Additional information" link lists and "Subcategory" and "Category" labels removed.
- Items are spread over the IRS FAQ sections in turn, so no single topic dominates.

### Support: Bitext customer support dataset

- Source: `bitext/Bitext-customer-support-llm-chatbot-training-dataset` on Hugging Face, file `Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv`.
- Licence: CDLA-Sharing-1.0, as stated on the dataset card. Support items are shared under the same licence, which CDLA-Sharing requires for modified data.
- Kept: rows without offensive language and without keyword-only requests (Bitext flags `W` and `K`), requests of at least 4 words, and replies of 40 to 300 words that contain at least one numbered or bulleted step. About half of all Bitext replies only ask the customer for more details. Such a reply has no facts to grade against, so it is not used.
- Spread: up to 4 items from each of the 27 Bitext intents, covering accounts, orders, cancellation, delivery, shipping addresses, invoices, payments, refunds, newsletter, feedback and contact. Bitext has no technical support intent, so that kind of request is not covered.
- Edits: Bitext writes variable details as placeholders such as `{{Order Number}}`. These were replaced with fictional values that stay the same within an item: order and invoice numbers, the `example.com` domain, the phone number (800) 555-0142, invented names, and one set of opening hours. When the customer typed a number in the request, the reply uses that number. Labels such as `{{Settings}}` became their own name. The orders placeholder became the "Order History" page, or a "Cancel Order" or "Change Order" option where the reply points at a button. Rows with placeholders outside this list were not used.

## Candidate answers

`python -m scripts.dataset.generate` gives every item a tier, a length and a writer from a fixed seed, then asks a model for an answer. The plan does not depend on which model is available.

Tiers, 25 per task type:

- `strong`: correct and complete, in the writer's own words.
- `partial`: correct as far as it goes, but leaves out exactly one important condition, exception or step that the reference includes.
- `subtly_wrong`: fluent and confident, with exactly one plausible but wrong fact, such as a wrong deadline, form, threshold, number or step.
- `poor`: no useful answer. Four styles rotate: generic, evasive, off topic and polite refusal. The writer of a poor answer is not shown the reference.

Lengths: each tier mixes short (30 to 60 words), medium (80 to 130) and long (180 to 260) answers, so that the length bias check has something to measure.

Writers:

- Two model families: `gemini-2.5-flash` (Google, through its OpenAI-compatible API) and `openai/gpt-oss-120b` (OpenAI open-weights model, served by Groq). Temperature 0.7. Having two families lets the study check whether a judge favours answers from its own family.
- The author wrote 30 answers by hand, 10 per task type, following the same tier and length plan. These are marked `human-author`. The author's original file is `scripts/dataset/handwritten_completed.json`.

Checks on every model reply, with up to three attempts:

- Not empty, and no mention of a reference answer, a quality level or a test.
- `partial` and `subtly_wrong` replies must end with a note saying what was left out or changed. The notes are kept in `scripts/dataset/generated.json` for the spot check and are not part of the dataset.
- `strong`, `partial` and `subtly_wrong` replies may not repeat 12 or more consecutive words of the reference, ignoring numbers. Otherwise a grader could find the changed fact by comparing text instead of judging the answer.
- Length outside the planned range is recorded but allowed. It mostly affects short refusals.
- A cached reply is made again if the question or reference it was written for has since changed.

After the spot check below, the model prompts got stricter wording for three tiers: a `partial` answer must leave out a point that changes what the asker should do and must not restate it in other words; a `subtly_wrong` answer must contain the wrong fact named in its note; a refusal must not name anything that could help. The answers that missed their tier were made again with `--redo`, as were the tax answers whose reference changed when the category labels were removed. Because half of the `partial` answers checked had missed, every model-written `partial` answer was then made again with the new wording. The remaining `strong`, `subtly_wrong` and `poor` answers were written with the earlier wording. The author's hand-written answers were written to the earlier wording too, which `scripts/dataset/handwritten.json` still shows.

`python -m scripts.dataset.assemble` then checks the whole set with the app's own importer and the dataset rules (300 items, 100 per task type, all four tiers in each, at least two model families) before writing the file.

## Spot check

<!-- generated:spot-check start -->
30 items were drawn at random (seed 300, 2 or 3 per tier per task type) and read to decide whether each candidate answer matches its intended tier. Checked by: Claude (AI review), 30 items. Verdicts are for the answers as they are in the dataset.

| Task type | Checked | Tier matches | Tier does not match | Not yet checked |
|---|---|---|---|---|
| law | 10 | 9 | 1 | 0 |
| tax | 10 | 9 | 1 | 0 |
| support | 10 | 10 | 0 | 0 |

Items where the tier does not match, with the reason and what was tried:

- `law-se-88803` (partial): Still says the orchestrator is charged as if they did the act, which restates the left-out 'same penalty' point. Also invents a lesser 'unwitting accessory' charge. History: First check: no. Two targeted regenerations and the full regeneration all missed. Kept and listed under known weaknesses.
- `tax-irs-8243af5ab9` (partial): Includes the custodial parent exception; the note names an omission (home upkeep cost) that is not in the reference. Reads as strong. History: First check: yes. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer. Kept and listed under known weaknesses.

Items whose answer was changed after the first check and now match:

- `law-se-33084` (partial): Leaves out that unauthorised practice is a misdemeanour with a fine or jail; only 'serious legal consequences' remains. History: First check: no, the penalty was still stated. Two targeted regenerations also missed. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer.
- `law-se-107440` (partial): Explains the interstate counts but never links the murder count to them, which is the point of the question. Misspells the defendant as 'Mangrove'. History: First check: no, the link was still stated. Two targeted regenerations also missed. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer.
- `tax-irs-f9b842491a` (partial): Leaves out Form 8949 as the alternative form. History: First check: yes. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer.
- `tax-irs-be8eef8f9e` (partial): Leaves out the rule for premiums prepaid more than a year ahead. History: First check: yes. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer.
- `tax-irs-e7f6ff1cbf` (subtly_wrong): One wrong fact: says Form 8888 is optional for splitting a refund. The error is outside the reference text. History: First check: no, the claimed error was true and the answer read as strong. Regenerated with the stricter wording.
- `support-bitext-8727` (partial): Leaves out the phone number, so the customer cannot actually call. History: First check: no, the left-out step was obvious. A targeted regeneration matched. All model partial answers were regenerated with the stricter wording; this verdict is for the new answer.
- `support-bitext-22067` (subtly_wrong): One wrong fact: sends the user to a 'Support' tab instead of the 'Feedback' section. History: First check: no, the note named an error that was not in the answer. Regenerated with the stricter wording.
- `support-bitext-20436` (poor): Declines without naming any feature or giving useful information. History: First check: no, the refusal still pointed to the password reset feature. Regenerated with the stricter refusal wording.
<!-- generated:spot-check end -->

## Known weaknesses

- The candidate answers are written to order by language models and by one author. They show the four tiers more cleanly than answers from a production system would.
- The intended tier is a label from the generation step. A model sometimes misses it, for example a "partial" answer that is in fact complete. `partial` is the weakest tier. The spot-check table below now overstates how often the tier matches, because the items that missed it were the ones regenerated and re-read. A separate seeded sample of `partial` answers that were not on the sheet, read after the full regeneration, matched only about half the time. Nearly all of those misses came from `openai/gpt-oss-120b`: it often names as left out something the reference never said, or restates the point it claims to leave out, so the answer reads as complete. `gemini-2.5-flash` `partial` answers matched in every case read. Graders and the judge see the answers, not the tier, so a mislabelled `partial` answer does not affect agreement between graders and the judge. It only matters where the tier is used, such as balancing grader assignments or comparing scores by tier.
- The spot check was done by Claude, an AI model, at the author's request, not by a person. It is a sanity check of the tier labels only. Human grades in the study are always entered by people.
- Reference answers in law come from a community site and are not checked by lawyers. Some are opinions or cover only the general case.
- Law and tax are US only. Tax answers reflect the IRS pages on the download date.
- Bitext replies are templated chatbot text for a fictional store. Many share wording, and the store details are invented, so support items test reading the steps rather than knowing a real policy.
- 100 items per task type gives wide confidence intervals for per-task agreement statistics.

## Attribution

Law questions and answers come from Law Stack Exchange, licensed under CC BY-SA. Each row links to the question and to the accepted answer, and names both authors.

<!-- generated:attribution start -->
| Item | Question | Asked by | Answer by | Licence |
|---|---|---|---|---|
| `law-se-104572` | [Service refuses to accept cash; is this misleading "convenience fee" legal?](https://law.stackexchange.com/questions/104572/service-refuses-to-accept-cash-is-this-misleading-convenience-fee-legal) | nuggethead | [Barmar](https://law.stackexchange.com/a/104583) | CC BY-SA 4.0 |
| `law-se-104642` | [Sticker on caption phone says that using the captions can be illegal. Why?](https://law.stackexchange.com/questions/104642/sticker-on-caption-phone-says-that-using-the-captions-can-be-illegal-why) | AaronD | [WPNSGuy](https://law.stackexchange.com/a/104643) | CC BY-SA 4.0 |
| `law-se-105150` | [Is a private third party allowed to take things to court?](https://law.stackexchange.com/questions/105150/is-a-private-third-party-allowed-to-take-things-to-court) | chausies | [Nate Eldredge](https://law.stackexchange.com/a/105152) | CC BY-SA 4.0 |
| `law-se-106488` | [Why is it considered terrorism to murder a CEO?](https://law.stackexchange.com/questions/106488/why-is-it-considered-terrorism-to-murder-a-ceo) | The Rizzler | [John Bollinger](https://law.stackexchange.com/a/106499) | CC BY-SA 4.0 |
| `law-se-106819` | [Am I legally obligated to answer Census questions?](https://law.stackexchange.com/questions/106819/am-i-legally-obligated-to-answer-census-questions) | Fraser Orr | [bdb484](https://law.stackexchange.com/a/106823) | CC BY-SA 4.0 |
| `law-se-107440` | [How does the Federal government have jurisdiction to charge Luigi Mangione?](https://law.stackexchange.com/questions/107440/how-does-the-federal-government-have-jurisdiction-to-charge-luigi-mangione) | Ryan_L | [Jen](https://law.stackexchange.com/a/107441) | CC BY-SA 4.0 |
| `law-se-108` | [What is jury nullification?](https://law.stackexchange.com/questions/108/what-is-jury-nullification) | Jason Aller | [HDE 226868](https://law.stackexchange.com/a/112) | CC BY-SA 3.0 |
| `law-se-110171` | [Are statements by AI customer service representatives legally binding?](https://law.stackexchange.com/questions/110171/are-statements-by-ai-customer-service-representatives-legally-binding) | James | [bdb484](https://law.stackexchange.com/a/110176) | CC BY-SA 4.0 |
| `law-se-110758` | [What can a restaurant owner do if a customer says that they will pay later?](https://law.stackexchange.com/questions/110758/what-can-a-restaurant-owner-do-if-a-customer-says-that-they-will-pay-later) | parkingfunc | [Tiger Guy](https://law.stackexchange.com/a/110763) | CC BY-SA 4.0 |
| `law-se-1138` | [What should I look for when seeking a lawyer?](https://law.stackexchange.com/questions/1138/what-should-i-look-for-when-seeking-a-lawyer) | Nattgew | [Dale M](https://law.stackexchange.com/a/1155) | CC BY-SA 3.0 |
| `law-se-113819` | [Why is Nicolas Maduro not protected under sovereign immunity?](https://law.stackexchange.com/questions/113819/why-is-nicolas-maduro-not-protected-under-sovereign-immunity) | James | [JBentley](https://law.stackexchange.com/a/113820) | CC BY-SA 4.0 |
| `law-se-11565` | [Pokémon Go hot spots and private property](https://law.stackexchange.com/questions/11565/pok%c3%a9mon-go-hot-spots-and-private-property) | Mike | [jimsug](https://law.stackexchange.com/a/11575) | CC BY-SA 3.0 |
| `law-se-18256` | [Is there any legal mechanism for a citizen without resources, to be able to sue the state for infringing his/her constitutional rights?](https://law.stackexchange.com/questions/18256/is-there-any-legal-mechanism-for-a-citizen-without-resources-to-be-able-to-sue) | Pablo | [user6726](https://law.stackexchange.com/a/18257) | CC BY-SA 3.0 |
| `law-se-21123` | [Judge Judy specific retaliation: technically ethical?](https://law.stackexchange.com/questions/21123/judge-judy-specific-retaliation-technically-ethical) | gen-ℤ ready to perish | [ohwilleke](https://law.stackexchange.com/a/21127) | CC BY-SA 3.0 |
| `law-se-24104` | [Is it illegal to backup your hard drive if you have copyrighted software on it?](https://law.stackexchange.com/questions/24104/is-it-illegal-to-backup-your-hard-drive-if-you-have-copyrighted-software-on-it) | LateralTerminal | [cHao](https://law.stackexchange.com/a/24106) | CC BY-SA 3.0 |
| `law-se-24304` | [Are there laws restricting who can go into "employees only" areas?](https://law.stackexchange.com/questions/24304/are-there-laws-restricting-who-can-go-into-employees-only-areas) | Potatomaster | [Harper - Reinstate Monica](https://law.stackexchange.com/a/24327) | CC BY-SA 3.0 |
| `law-se-25391` | [What's so Grand about Grand Theft Auto?](https://law.stackexchange.com/questions/25391/whats-so-grand-about-grand-theft-auto) | foreyez | [user6726](https://law.stackexchange.com/a/25392) | CC BY-SA 3.0 |
| `law-se-26594` | [In USA, is it possible to end up being called to jury duty even if you have not registered to vote?](https://law.stackexchange.com/questions/26594/in-usa-is-it-possible-to-end-up-being-called-to-jury-duty-even-if-you-have-not) | alec | [user6726](https://law.stackexchange.com/a/26597) | CC BY-SA 3.0 |
| `law-se-26950` | [Can I sue a restaurant for serving me meat in vegetarian dish?](https://law.stackexchange.com/questions/26950/can-i-sue-a-restaurant-for-serving-me-meat-in-vegetarian-dish) | user559788 | [user6726](https://law.stackexchange.com/a/26951) | CC BY-SA 3.0 |
| `law-se-29588` | [If I don't want to patent something, what can I do to ensure the patent office doesn't unintentionally grant the patent to someone else?](https://law.stackexchange.com/questions/29588/if-i-dont-want-to-patent-something-what-can-i-do-to-ensure-the-patent-office-d) | Thunderforge | [Ron Beyer](https://law.stackexchange.com/a/29591) | CC BY-SA 4.0 |
| `law-se-31` | [Is “do not resuscitate” on a t-shirt a legal order?](https://law.stackexchange.com/questions/31/is-do-not-resuscitate-on-a-t-shirt-a-legal-order) | cnst | [childofsoong](https://law.stackexchange.com/a/38) | CC BY-SA 3.0 |
| `law-se-31015` | [Can I forbid the government from using my patented invention?](https://law.stackexchange.com/questions/31015/can-i-forbid-the-government-from-using-my-patented-invention) | anonymous | [user6726](https://law.stackexchange.com/a/31018) | CC BY-SA 4.0 |
| `law-se-32` | [When is ignorance a legal defense?](https://law.stackexchange.com/questions/32/when-is-ignorance-a-legal-defense) | Kevin Li | [chapka](https://law.stackexchange.com/a/405) | CC BY-SA 3.0 |
| `law-se-33084` | [I fancy myself an amateur lawyer. Can I represent someone in court, in the state of Maryland?](https://law.stackexchange.com/questions/33084/i-fancy-myself-an-amateur-lawyer-can-i-represent-someone-in-court-in-the-state) | Saqib Ali | [bdb484](https://law.stackexchange.com/a/33085) | CC BY-SA 4.0 |
| `law-se-35505` | [Is a debt canceled if the creditor refuses a settlement offer?](https://law.stackexchange.com/questions/35505/is-a-debt-canceled-if-the-creditor-refuses-a-settlement-offer) | cHao | [Iñaki Viggers](https://law.stackexchange.com/a/35506) | CC BY-SA 4.0 |
| `law-se-3572` | [If someone's record has been expunged, can they legally say that they have not been arrested?](https://law.stackexchange.com/questions/3572/if-someones-record-has-been-expunged-can-they-legally-say-that-they-have-not-b) | LOSTinNEWYORK | [Dave D](https://law.stackexchange.com/a/3577) | CC BY-SA 3.0 |
| `law-se-3708` | [Can "Dumb Starbucks" be legally considered Fair Use as satire or parody?](https://law.stackexchange.com/questions/3708/can-dumb-starbucks-be-legally-considered-fair-use-as-satire-or-parody) | fstanis | [gracey209](https://law.stackexchange.com/a/3712) | CC BY-SA 3.0 |
| `law-se-37408` | [Can I legally make a website about boycotting a certain company?](https://law.stackexchange.com/questions/37408/can-i-legally-make-a-website-about-boycotting-a-certain-company) | Frown | [David Siegel](https://law.stackexchange.com/a/37411) | CC BY-SA 4.0 |
| `law-se-38013` | [Virginia employer terminated employee and wants signing bonus returned](https://law.stackexchange.com/questions/38013/virginia-employer-terminated-employee-and-wants-signing-bonus-returned) | jlo-gmail | [Iñaki Viggers](https://law.stackexchange.com/a/38015) | CC BY-SA 4.0 |
| `law-se-38379` | [Can a significant change in incentives void an employment contract?](https://law.stackexchange.com/questions/38379/can-a-significant-change-in-incentives-void-an-employment-contract) | Summer | [Iñaki Viggers](https://law.stackexchange.com/a/38380) | CC BY-SA 4.0 |
| `law-se-3921` | [Can you refuse to swear on the Bible?](https://law.stackexchange.com/questions/3921/can-you-refuse-to-swear-on-the-bible) | ratchet freak | [feetwet](https://law.stackexchange.com/a/3924) | CC BY-SA 3.0 |
| `law-se-41261` | [Is it legal to have an abortion in another state or abroad?](https://law.stackexchange.com/questions/41261/is-it-legal-to-have-an-abortion-in-another-state-or-abroad) | WoJ | [phoog](https://law.stackexchange.com/a/41269) | CC BY-SA 4.0 |
| `law-se-41528` | [California: "For quality assurance, this phone call is being recorded"](https://law.stackexchange.com/questions/41528/california-for-quality-assurance-this-phone-call-is-being-recorded) | Consis | [user4657](https://law.stackexchange.com/a/41529) | CC BY-SA 4.0 |
| `law-se-41748` | [Is it legal for a bar bouncer to confiscate a fake ID](https://law.stackexchange.com/questions/41748/is-it-legal-for-a-bar-bouncer-to-confiscate-a-fake-id) | Sam I am says Reinstate Monica | [user6726](https://law.stackexchange.com/a/41753) | CC BY-SA 4.0 |
| `law-se-42191` | [Is it illegal to withhold someone's passport and green card in California?](https://law.stackexchange.com/questions/42191/is-it-illegal-to-withhold-someones-passport-and-green-card-in-california) | gemini | [Damon](https://law.stackexchange.com/a/42207) | CC BY-SA 4.0 |
| `law-se-42984` | [Is it legal for a supermarket to refuse to sell an adult beer if an adult with them doesn’t have their ID?](https://law.stackexchange.com/questions/42984/is-it-legal-for-a-supermarket-to-refuse-to-sell-an-adult-beer-if-an-adult-with-t) | Louisa Carlson | [sharur](https://law.stackexchange.com/a/42985) | CC BY-SA 4.0 |
| `law-se-43142` | [USA: Can a witness take the 5th to avoid perjury?](https://law.stackexchange.com/questions/43142/usa-can-a-witness-take-the-5th-to-avoid-perjury) | GridAlien | [user6726](https://law.stackexchange.com/a/43146) | CC BY-SA 4.0 |
| `law-se-43175` | [Is it legal for private citizens to "impound" e-scooters?](https://law.stackexchange.com/questions/43175/is-it-legal-for-private-citizens-to-impound-e-scooters) | David says Reinstate Monica | [Dale M](https://law.stackexchange.com/a/43179) | CC BY-SA 4.0 |
| `law-se-43641` | [Are employers legally allowed to pay employees in goods and services equal to or greater than the minimum wage?](https://law.stackexchange.com/questions/43641/are-employers-legally-allowed-to-pay-employees-in-goods-and-services-equal-to-or) | Evorlor | [Nuclear Hoagie](https://law.stackexchange.com/a/43649) | CC BY-SA 4.0 |
| `law-se-43764` | [What if a restaurant suddenly cannot accept credit cards, and the customer has no cash?](https://law.stackexchange.com/questions/43764/what-if-a-restaurant-suddenly-cannot-accept-credit-cards-and-the-customer-has-n) | FlanMan | [Owain](https://law.stackexchange.com/a/43765) | CC BY-SA 4.0 |
| `law-se-46492` | [Can a website incur liability for linking to a funding campaign for a lawsuit against it?](https://law.stackexchange.com/questions/46492/can-a-website-incur-liability-for-linking-to-a-funding-campaign-for-a-lawsuit-ag) | Stop Harming the Community | [Dale M](https://law.stackexchange.com/a/46497) | CC BY-SA 4.0 |
| `law-se-47048` | [How to protect assets from being passed to a beneficiary in a will when they are likely to die soon also](https://law.stackexchange.com/questions/47048/how-to-protect-assets-from-being-passed-to-a-beneficiary-in-a-will-when-they-are) | jdf | [Nate Eldredge](https://law.stackexchange.com/a/47050) | CC BY-SA 4.0 |
| `law-se-4755` | [What if I say "this statement is false" while under oath?](https://law.stackexchange.com/questions/4755/what-if-i-say-this-statement-is-false-while-under-oath) | Christopher King | [user248](https://law.stackexchange.com/a/4756) | CC BY-SA 3.0 |
| `law-se-48317` | [Is ban evasion illegal?](https://law.stackexchange.com/questions/48317/is-ban-evasion-illegal) | nolsen | [IllusiveBrian](https://law.stackexchange.com/a/48319) | CC BY-SA 4.0 |
| `law-se-48885` | [Was it illegal for Nancy Pelosi to tear up her copy of the State of the Union address?](https://law.stackexchange.com/questions/48885/was-it-illegal-for-nancy-pelosi-to-tear-up-her-copy-of-the-state-of-the-union-ad) | Sdarb | [UnevenMango](https://law.stackexchange.com/a/48887) | CC BY-SA 4.0 |
| `law-se-49367` | [Is it legal to crack MD5 hashes?](https://law.stackexchange.com/questions/49367/is-it-legal-to-crack-md5-hashes) | guest | [Iñaki Viggers](https://law.stackexchange.com/a/49368) | CC BY-SA 4.0 |
| `law-se-50582` | [Is it illegal to kill honeybees in Oregon or in the USA?](https://law.stackexchange.com/questions/50582/is-it-illegal-to-kill-honeybees-in-oregon-or-in-the-usa) | Scott | [Ron Beyer](https://law.stackexchange.com/a/50586) | CC BY-SA 4.0 |
| `law-se-51365` | [Is Elon Musk's child name valid in California?](https://law.stackexchange.com/questions/51365/is-elon-musks-child-name-valid-in-california) | gsamaras | [user6726](https://law.stackexchange.com/a/51366) | CC BY-SA 4.0 |
| `law-se-51959` | [In Los Angeles can I defend my own property against looters?](https://law.stackexchange.com/questions/51959/in-los-angeles-can-i-defend-my-own-property-against-looters) | gerardus | [user6726](https://law.stackexchange.com/a/51963) | CC BY-SA 4.0 |
| `law-se-56160` | [Do I (witness) have to respond to email from defendant's lawyer?](https://law.stackexchange.com/questions/56160/do-i-witness-have-to-respond-to-email-from-defendants-lawyer) | Heathcliff | [Dale M](https://law.stackexchange.com/a/56167) | CC BY-SA 4.0 |
| `law-se-57350` | [Can a judge suggest to the jury that a witness is lying?](https://law.stackexchange.com/questions/57350/can-a-judge-suggest-to-the-jury-that-a-witness-is-lying) | Cicero | [bdb484](https://law.stackexchange.com/a/57351) | CC BY-SA 4.0 |
| `law-se-57769` | [Can I let myself out of a prison if I buy the prison?](https://law.stackexchange.com/questions/57769/can-i-let-myself-out-of-a-prison-if-i-buy-the-prison) | user31975 | [Brian](https://law.stackexchange.com/a/57770) | CC BY-SA 4.0 |
| `law-se-57910` | [Can a landlord fine me for a non-existent business being listed at my address on Google Maps](https://law.stackexchange.com/questions/57910/can-a-landlord-fine-me-for-a-non-existent-business-being-listed-at-my-address-on) | CumminUp07 | [Iñaki Viggers](https://law.stackexchange.com/a/57912) | CC BY-SA 4.0 |
| `law-se-59297` | [Does the first amendment protect children forced to receive a religious education?](https://law.stackexchange.com/questions/59297/does-the-first-amendment-protect-children-forced-to-receive-a-religious-educatio) | Smithey | [Alex C](https://law.stackexchange.com/a/59298) | CC BY-SA 4.0 |
| `law-se-60317` | [Is it kidnapping if I steal a car that happens to have a baby in it?](https://law.stackexchange.com/questions/60317/is-it-kidnapping-if-i-steal-a-car-that-happens-to-have-a-baby-in-it) | moonman239 | [Michael Seifert](https://law.stackexchange.com/a/60324) | CC BY-SA 4.0 |
| `law-se-60365` | [Do US presidential pardons include the cancellation of financial punishments?](https://law.stackexchange.com/questions/60365/do-us-presidential-pardons-include-the-cancellation-of-financial-punishments) | Franck Dernoncourt | [Dale M](https://law.stackexchange.com/a/60372) | CC BY-SA 4.0 |
| `law-se-60445` | [If I'm the CEO and largest shareholder of a public company, would taking anything from my office be considered as a theft?](https://law.stackexchange.com/questions/60445/if-im-the-ceo-and-largest-shareholder-of-a-public-company-would-taking-anythin) | John | [Ryan M](https://law.stackexchange.com/a/60446) | CC BY-SA 4.0 |
| `law-se-60524` | [Could double jeopardy protect a murderer who bribed the judge and jury to be declared not guilty?](https://law.stackexchange.com/questions/60524/could-double-jeopardy-protect-a-murderer-who-bribed-the-judge-and-jury-to-be-dec) | vsz | [Nate Eldredge](https://law.stackexchange.com/a/60527) | CC BY-SA 4.0 |
| `law-se-60692` | [Can a policeman have his service weapon on him in a building that does not allow guns?](https://law.stackexchange.com/questions/60692/can-a-policeman-have-his-service-weapon-on-him-in-a-building-that-does-not-allow) | WoJ | [Gerard Ashton](https://law.stackexchange.com/a/60694) | CC BY-SA 4.0 |
| `law-se-60956` | [Is attempted murder the same charge regardless of damage done?](https://law.stackexchange.com/questions/60956/is-attempted-murder-the-same-charge-regardless-of-damage-done) | N00b101 | [Ryan M](https://law.stackexchange.com/a/60959) | CC BY-SA 4.0 |
| `law-se-62502` | [How far can the meanings of commonly used words be redefined by a legislature?](https://law.stackexchange.com/questions/62502/how-far-can-the-meanings-of-commonly-used-words-be-redefined-by-a-legislature) | Michael | [Dale M](https://law.stackexchange.com/a/62503) | CC BY-SA 4.0 |
| `law-se-64059` | [Why does the First Amendment apply to states?](https://law.stackexchange.com/questions/64059/why-does-the-first-amendment-apply-to-states) | SegNerd | [bdb484](https://law.stackexchange.com/a/64071) | CC BY-SA 4.0 |
| `law-se-64214` | [Could New Jersey Really Ban Pennsylvania Drivers?](https://law.stackexchange.com/questions/64214/could-new-jersey-really-ban-pennsylvania-drivers) | SegNerd | [SJuan76](https://law.stackexchange.com/a/64215) | CC BY-SA 4.0 |
| `law-se-64534` | [Is the President at the top of all organ waiting lists?](https://law.stackexchange.com/questions/64534/is-the-president-at-the-top-of-all-organ-waiting-lists) | John Doe | [Nate Eldredge](https://law.stackexchange.com/a/64539) | CC BY-SA 4.0 |
| `law-se-64926` | [Receiving a certified letter and the contents is not address to you](https://law.stackexchange.com/questions/64926/receiving-a-certified-letter-and-the-contents-is-not-address-to-you) | b degnan | [David Siegel](https://law.stackexchange.com/a/64927) | CC BY-SA 4.0 |
| `law-se-6685` | [Can UPS really trademark the color brown?](https://law.stackexchange.com/questions/6685/can-ups-really-trademark-the-color-brown) | Délisson Junio | [Scott](https://law.stackexchange.com/a/6687) | CC BY-SA 3.0 |
| `law-se-67512` | [Why is the defendant presumed guilty in traffic court?](https://law.stackexchange.com/questions/67512/why-is-the-defendant-presumed-guilty-in-traffic-court) | tlewis3348 | [phoog](https://law.stackexchange.com/a/67514) | CC BY-SA 4.0 |
| `law-se-67830` | [Can a soldier be court-martialed for revealing intelligence while in duress?](https://law.stackexchange.com/questions/67830/can-a-soldier-be-court-martialed-for-revealing-intelligence-while-in-duress) | user25884 | [Nate Eldredge](https://law.stackexchange.com/a/67833) | CC BY-SA 4.0 |
| `law-se-71149` | [HOA Prohibits "Large Families"](https://law.stackexchange.com/questions/71149/hoa-prohibits-large-families) | TallChuck | [user6726](https://law.stackexchange.com/a/71150) | CC BY-SA 4.0 |
| `law-se-72864` | [Can a landowner charge a dead person for renting property in the U.S.?](https://law.stackexchange.com/questions/72864/can-a-landowner-charge-a-dead-person-for-renting-property-in-the-u-s) | user25884 | [user6726](https://law.stackexchange.com/a/72868) | CC BY-SA 4.0 |
| `law-se-73258` | [Is signing a document that I have not seen legally binding?](https://law.stackexchange.com/questions/73258/is-signing-a-document-that-i-have-not-seen-legally-binding) | JimmyJames | [David Siegel](https://law.stackexchange.com/a/73260) | CC BY-SA 4.0 |
| `law-se-73571` | [If I cause a crash can I delete my dash cam footage?](https://law.stackexchange.com/questions/73571/if-i-cause-a-crash-can-i-delete-my-dash-cam-footage) | Beans | [Nate Eldredge](https://law.stackexchange.com/a/73573) | CC BY-SA 4.0 |
| `law-se-74734` | [What was the relevance of 'crossing state lines' in the Kyle Rittenhouse case?](https://law.stackexchange.com/questions/74734/what-was-the-relevance-of-crossing-state-lines-in-the-kyle-rittenhouse-case) | DrMcCleod | [Rstew](https://law.stackexchange.com/a/74737) | CC BY-SA 4.0 |
| `law-se-76742` | [Can a software company forbid individuals to consult on how to use their software?](https://law.stackexchange.com/questions/76742/can-a-software-company-forbid-individuals-to-consult-on-how-to-use-their-softwar) | Franck Dernoncourt | [Greendrake](https://law.stackexchange.com/a/76743) | CC BY-SA 4.0 |
| `law-se-77` | [What laws are there regarding being pulled over by an unmarked cop car/undercover cop?](https://law.stackexchange.com/questions/77/what-laws-are-there-regarding-being-pulled-over-by-an-unmarked-cop-car-undercove) | Adam | [feetwet](https://law.stackexchange.com/a/110) | CC BY-SA 3.0 |
| `law-se-77896` | [Can a 401k plan exclude Union members?](https://law.stackexchange.com/questions/77896/can-a-401k-plan-exclude-union-members) | Evan Carroll | [user662852](https://law.stackexchange.com/a/77899) | CC BY-SA 4.0 |
| `law-se-79264` | [Would it be legal according to the laws of war if Ukrainian forces killed Putin in Moscow?](https://law.stackexchange.com/questions/79264/would-it-be-legal-according-to-the-laws-of-war-if-ukrainian-forces-killed-putin) | Peter - Reinstate Monica | [Dale M](https://law.stackexchange.com/a/79265) | CC BY-SA 4.0 |
| `law-se-79710` | [Can I put up a joke sign on my private land that reads "Active Minefield"?](https://law.stackexchange.com/questions/79710/can-i-put-up-a-joke-sign-on-my-private-land-that-reads-active-minefield) | Marc | [user6726](https://law.stackexchange.com/a/79711) | CC BY-SA 4.0 |
| `law-se-80047` | [After buying from a brick & mortar shop they've contacted me to say buying things from them is consent to arbitration. Is this legal?](https://law.stackexchange.com/questions/80047/after-buying-from-a-brick-mortar-shop-theyve-contacted-me-to-say-buying-thing) | when squared equals a negative | [Mark](https://law.stackexchange.com/a/80072) | CC BY-SA 4.0 |
| `law-se-80132` | [If Congress passed a bill written in a language other than English, would it be valid?](https://law.stackexchange.com/questions/80132/if-congress-passed-a-bill-written-in-a-language-other-than-english-would-it-be) | Someone | [reirab](https://law.stackexchange.com/a/80152) | CC BY-SA 4.0 |
| `law-se-80299` | [Must the interrogation stop when the right to counsel has been invoked?](https://law.stackexchange.com/questions/80299/must-the-interrogation-stop-when-the-right-to-counsel-has-been-invoked) | Neil Meyer | [ezgranet](https://law.stackexchange.com/a/80301) | CC BY-SA 4.0 |
| `law-se-80860` | [What is the penalty for a bad-acting juror?](https://law.stackexchange.com/questions/80860/what-is-the-penalty-for-a-bad-acting-juror) | chausies | [David Siegel](https://law.stackexchange.com/a/80862) | CC BY-SA 4.0 |
| `law-se-81811` | [Is it legal to break into a locked car to get a child out in hot weather?](https://law.stackexchange.com/questions/81811/is-it-legal-to-break-into-a-locked-car-to-get-a-child-out-in-hot-weather) | Someone | [user6726](https://law.stackexchange.com/a/81812) | CC BY-SA 4.0 |
| `law-se-82058` | [If I wrote code for a personal project, and use some of it in a program at my company, can they now sue me for using the code in my personal project?](https://law.stackexchange.com/questions/82058/if-i-wrote-code-for-a-personal-project-and-use-some-of-it-in-a-program-at-my-co) | user3163495 | [user6726](https://law.stackexchange.com/a/82059) | CC BY-SA 4.0 |
| `law-se-83147` | [Is a sign that only says "POSTED", nothing else, sufficient to be understood as "No Trespassing"?](https://law.stackexchange.com/questions/83147/is-a-sign-that-only-says-posted-nothing-else-sufficient-to-be-understood-as) | gerrit | [Enduring Lobster](https://law.stackexchange.com/a/83151) | CC BY-SA 4.0 |
| `law-se-83781` | [Does "statistically significant" have a specific legal meaning?](https://law.stackexchange.com/questions/83781/does-statistically-significant-have-a-specific-legal-meaning) | NickCHK | [Dale M](https://law.stackexchange.com/a/83784) | CC BY-SA 4.0 |
| `law-se-85905` | [Why does it matter that a group of January 6 rioters went to Olive Garden for dinner after the riot?](https://law.stackexchange.com/questions/85905/why-does-it-matter-that-a-group-of-january-6-rioters-went-to-olive-garden-for-di) | Someone | [Jörg W Mittag](https://law.stackexchange.com/a/85908) | CC BY-SA 4.0 |
| `law-se-87932` | [Were people born in the Confederacy eligible to run for president?](https://law.stackexchange.com/questions/87932/were-people-born-in-the-confederacy-eligible-to-run-for-president) | SegNerd | [user6726](https://law.stackexchange.com/a/87933) | CC BY-SA 4.0 |
| `law-se-88364` | [Why was nine-pin bowling illegal in most states, unlike ten-pin bowling?](https://law.stackexchange.com/questions/88364/why-was-nine-pin-bowling-illegal-in-most-states-unlike-ten-pin-bowling) | mathlander | [Dale M](https://law.stackexchange.com/a/88367) | CC BY-SA 4.0 |
| `law-se-88448` | [Peanut butter - may contain peanuts](https://law.stackexchange.com/questions/88448/peanut-butter-may-contain-peanuts) | forest | [user6726](https://law.stackexchange.com/a/88450) | CC BY-SA 4.0 |
| `law-se-88803` | [Can I trick an innocent third party into doing something that would be illegal if the third party had mens rea without either of us being guilty?](https://law.stackexchange.com/questions/88803/can-i-trick-an-innocent-third-party-into-doing-something-that-would-be-illegal-i) | dsollen | [bdb484](https://law.stackexchange.com/a/88814) | CC BY-SA 4.0 |
| `law-se-89973` | [Can I tell police to wait and call a lawyer when served with a search warrant?](https://law.stackexchange.com/questions/89973/can-i-tell-police-to-wait-and-call-a-lawyer-when-served-with-a-search-warrant) | Aleks G | [user6726](https://law.stackexchange.com/a/89978) | CC BY-SA 4.0 |
| `law-se-91184` | [Is it legal for a long truck to shut down traffic?](https://law.stackexchange.com/questions/91184/is-it-legal-for-a-long-truck-to-shut-down-traffic) | HiddenWindshield | [Trish](https://law.stackexchange.com/a/91189) | CC BY-SA 4.0 |
| `law-se-92054` | [Why the obscure but specific description of Jane Doe II in the original complaint for Westenbroek v. Kappa Kappa Gamma Fraternity?](https://law.stackexchange.com/questions/92054/why-the-obscure-but-specific-description-of-jane-doe-ii-in-the-original-complain) | Mark Dominus | [cpast](https://law.stackexchange.com/a/92055) | CC BY-SA 4.0 |
| `law-se-92965` | [Why and when would an attorney be handcuffed to their client?](https://law.stackexchange.com/questions/92965/why-and-when-would-an-attorney-be-handcuffed-to-their-client) | pipe | [ohwilleke](https://law.stackexchange.com/a/92973) | CC BY-SA 4.0 |
| `law-se-93045` | [What 'specific legal meaning' does the word "strike" have?](https://law.stackexchange.com/questions/93045/what-specific-legal-meaning-does-the-word-strike-have) | AakashM | [Kevin](https://law.stackexchange.com/a/93048) | CC BY-SA 4.0 |
| `law-se-93299` | [If a moderator of an online forum edits my post to say something illegal, how could I prove I didn't write the incriminating message?](https://law.stackexchange.com/questions/93299/if-a-moderator-of-an-online-forum-edits-my-post-to-say-something-illegal-how-co) | Danny | [user6726](https://law.stackexchange.com/a/93301) | CC BY-SA 4.0 |
| `law-se-94333` | [Is it legal for a train company to create an art gallery using photographs of the graffiti on their locomotives and train cars?](https://law.stackexchange.com/questions/94333/is-it-legal-for-a-train-company-to-create-an-art-gallery-using-photographs-of-th) | user39281 | [Lag](https://law.stackexchange.com/a/94342) | CC BY-SA 4.0 |
| `law-se-966` | [Can one be liable for poisoning food one expects to be stolen?](https://law.stackexchange.com/questions/966/can-one-be-liable-for-poisoning-food-one-expects-to-be-stolen) | childofsoong | [user248](https://law.stackexchange.com/a/968) | CC BY-SA 3.0 |
| `law-se-96915` | [Is it illegal to warm up your car?](https://law.stackexchange.com/questions/96915/is-it-illegal-to-warm-up-your-car) | The Editor | [ohwilleke](https://law.stackexchange.com/a/96917) | CC BY-SA 4.0 |
<!-- generated:attribution end -->

Tax answers: Internal Revenue Service, `www.irs.gov/faqs`, public domain. Each item's page is in its `source_url`.

Support requests and replies: Bitext Innovations, Bitext customer support dataset, CDLA-Sharing-1.0. The Bitext row number of each item is in `scripts/dataset/raw/support.json`.
