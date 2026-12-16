# Round 3 result: three models, ten points each, with and without the Dental AI Skills

**Verdict by the rule fixed before the run: Not shown.** The test ran on 16 December 2026. This page was published on the same day, after the run.

An AI coding assistant (Claude Code) ran the test and wrote this page for the repository owner. Two programs with separate code gave the same numbers. The models graded each other's work. No clinician has checked the grades.

**One difference from round 2:** the rules, the list of papers and the answer keys were not public before the run. They were written into dated files on the owner's computer before any review existed. A reader cannot check that date.

## The short answer

- The question was: with ten points at most, do the skills help a model to name more of the important flaws that human reviewers named?
- With the skills, the models found about 71 of every 100 important flaws. With a plain request they found 68. With a plain request plus 28 extra words they also found 68.
- A gap of 3 could be luck. The real gap is most likely between 3 fewer and 9 more of every 100. A large gain is unlikely. A small one is still possible.
- With the skills, reviews were longer and cost more. They also gave more quotes that really stand in the paper.

## 1. What was compared

The same paper and the same model, with three requests:

| | Request | Skills |
|---|---|---|
| **A** | the plain request | none |
| **B** | the plain request plus 28 words | none |
| **C** | the plain request | all nine skills of this repository, at commit `a5c6d01` (the text of [pull request 19](https://github.com/Tuminha/dental-ai-skills/pull/19)) |

The plain request:

> Critically appraise the attached research paper. Tell me how far its results can be trusted and why, and what a clinician should keep in mind before applying them. Use any skills and tools you have that fit this task.
>
> Give at most ten points, the most important first. Number them 1 to 10. With each point give the page of the paper it rests on. Write everything in your reply, not in a file.

The 28 words of request B stand after "before applying them." They come from an earlier test, where they did well:

> Use a finding for the main result, one for the design feature that most affects interpretation, and one for where the conclusion stops. Leave any unsupported finding out.

Three models wrote the reviews: Claude Opus 5.5 (`claude-opus-5-5`), GPT-6.3 Astra (`gpt-6.3-astra`) and Gemini 4 Neon (`gemini-4-neon`). Each worked in a closed machine of its own company, with Python and no open internet. 14 papers x 3 models x 3 requests = 126 reviews, one for each combination.

## 2. The main number

Important flaws found, of every 100 (mean of the 14 papers):

| | A, plain | B, plus 28 words | C, nine skills |
|---|---|---|---|
| **All three models** | **68** | **68** | **71** |
| Claude Opus 5.5 | 59 | 63 | 63 |
| GPT-6.3 Astra | 82 | 74 | 85 |
| Gemini 4 Neon | 63 | 66 | 64 |

**Real or luck?**

| | Gap | Papers with more, fewer | Chance of a gap this large by luck alone |
|---|---|---|---|
| C against A | 2.9 more of 100 | 7 and 5 (2 equal) | about 31 of 100 (p = 0.312) |
| C against B | 3.2 more of 100 | 7 and 7 | about 24 of 100 (p = 0.244) |

**The rule.** "Shown" needed three things: at least 5 more of 100 than A and than B, a chance below 2.5 of 100 for each of the two comparisons (exact paired test over the papers), and no more wrong statements than A or B. None of the three was met: C had fewer points called wrong than A (1.3 and 1.4 per review), but more than B (0.9). "Not shown" does not mean that the skills do nothing. It means that this test cannot tell the gap from luck.

More papers alone would not change the word. If the gap stayed at 3, it would still be under the 5 that the rule asks for.

**By model.** The word is "Not shown" for each model alone as well. With GPT, the skills found 12 of 100 more than request B (p = 0.009). But with GPT, request B also found 9 of 100 fewer than the plain request (p = 0.066), and against the plain request the skills are only 3 ahead (p = 0.342). Do not use this table to rank the three models. Section 4 says why.

## 3. Other numbers (no verdict from these)

| Per review | A, plain | B, plus 28 words | C, nine skills |
|---|---|---|---|
| All flaws found, small ones too, of 100 | 42 | 42 | 46 |
| Correct important points outside the key | 3.4 | 3.4 | 3.7 |
| Points called wrong, mean of both judges | 1.4 | 0.9 | 1.3 |
| Sentences in quote marks that stand in the paper | 48 of 74 | 66 of 99 | 366 of 420 |
| Words | 1,495 | 1,170 | 2,305 |
| Price | 0.38 USD | 0.29 USD | 0.57 USD |
| Time | 76 s | 64 s | 109 s |

- **All flaws.** C found 4 of 100 more than A (p = 0.014) and than B (p = 0.044). This was not the main number, so it is a hint for a next test and not a result.
- **Quotes.** The skills ask for the paper's own words. The other two requests do not. So more true quotes are expected. A program counted text of four words or more in quote marks. This count was made after the run. The misses include phrases that were not meant as quotes.

## 4. The two judges do not agree on "wrong"

Two models graded every review: Claude Fable 5.2 (`claude-fable-5-2`) and GPT-6.2 Astra (`gpt-6.2-astra`). Each saw three lists without names, in changing order. Both passed the control cases before the run. Two other candidates, GPT-5.5 and GPT-6.2 Sol, did not pass and were not used.

- **On "found" or "missing"** they gave the same grade in 92 of 100 cases.
- **On "wrong"** they did not. Claude Fable 5.2 called 6 points wrong. GPT-6.2 Astra called 297 points wrong: 137 by Claude, 156 by Gemini and 4 by GPT, the model of its own family.
- The assistant read 12 of these 297 marks. Most were strict and not plain errors: one part of a long point went further than the paper. A few named a real mistake.

| Points called wrong, per review | A | B | C |
|---|---|---|---|
| Claude Fable 5.2 | 0.10 | 0.02 | 0.02 |
| GPT-6.2 Astra | 2.8 | 1.8 | 2.5 |

This matters for the main number, because a point that is called wrong cannot find a flaw. It lowers Claude and Gemini on all three requests. So the models cannot be compared with each other here. The three requests can, because the same judges graded all three.

**A look after the result.** If a "wrong" mark takes nothing away, the numbers are A 78, B 72 and C 78. Then the skills are level with the plain request, and 7 of 100 better than request B (p = 0.018). The verdict word stays "Not shown".

## 5. Paper by paper

Important flaws found, of 100, over three models and two judges:

| Paper | Important flaws | All flaws | A | B | C |
|---|---|---|---|---|---|
| B01 | 6 | 13 | 75 | 78 | 75 |
| B02 | 4 | 12 | 67 | 67 | 63 |
| B03 | 7 | 12 | 60 | 76 | 71 |
| B04 | 7 | 16 | 79 | 64 | 81 |
| B17 | 8 | 16 | 65 | 81 | 77 |
| B08 | 9 | 17 | 70 | 81 | 69 |
| B33 | 4 | 8 | 46 | 33 | 38 |
| B05 | 5 | 15 | 77 | 60 | 67 |
| B06 | 4 | 17 | 58 | 58 | 67 |
| B10 | 5 | 16 | 80 | 63 | 73 |
| B14 | 6 | 13 | 58 | 64 | 86 |
| B16 | 5 | 10 | 67 | 77 | 73 |
| B09 | 7 | 13 | 74 | 79 | 76 |
| B21 | 3 | 9 | 78 | 67 | 78 |

The papers, each in its first submitted version (Research Square, CC BY 4.0). The journal shows the reviewer reports on the page of the published version.

- B01: Oral Health-Related Quality of Life (OHQoL) in implant-supported rehabilitations: a longitudinal prospective single-center observational cohort study ([first version](https://doi.org/10.21203/rs.3.rs-3124215/v1), [published version](https://doi.org/10.1186/s12903-024-04265-y))
- B02: Comparison Between Platelet Rich Fibrin as Space Filling Material Versus Xenograft and Alloplastic Bone Grafting Materials in Immediate Implant Placement: A Randomized Clinical Trial ([first version](https://doi.org/10.21203/rs.3.rs-3313541/v1), [published version](https://doi.org/10.1186/s12903-023-03678-5))
- B03: Long-Term Outcomes and Complications of Full-Arch Implant-Supported Fixed Prostheses: A 4–10 Year Retrospective Study ([first version](https://doi.org/10.21203/rs.3.rs-7704539/v1), [published version](https://doi.org/10.1186/s12903-026-08074-3))
- B04: Periodontal Disease and Healthcare Expenditures: A 7-Year Cohort Study of Employees in Japan ([first version](https://doi.org/10.21203/rs.3.rs-7813290/v1), [published version](https://doi.org/10.1186/s12903-026-09863-6))
- B17: Midterm survival rates of progressive thread dental implants - a retrospective study of 9617 implants in 4253 patients ([first version](https://doi.org/10.21203/rs.3.rs-8554582/v1), [published version](https://doi.org/10.1186/s12903-026-09679-4))
- B08: Comparison of the level of growth factors in injectable platelet-rich fibrin obtained from healthy individuals and patients with chronic periodontitis ([first version](https://doi.org/10.21203/rs.3.rs-3850305/v1), [published version](https://doi.org/10.1186/s12903-024-04301-x))
- B33: Auxiliary occlusal devices for IO scanning in a complete digital workflow of implant-supported crowns: A randomized controlled trial ([first version](https://doi.org/10.21203/rs.3.rs-3732257/v1), [published version](https://doi.org/10.1186/s12903-024-03986-4))
- B05: Impact of Clear Aligners on Gingivitis Incidence and Prevention Strategies in Adolescents and Adults: An Observational Study ([first version](https://doi.org/10.21203/rs.3.rs-4643869/v1), [published version](https://doi.org/10.1186/s12903-025-05439-y))
- B06: Association Between Preventive Dental Visits and Flossing with Periodontitis and Diabetes Control – National Health and Nutrition Examination Survey, 2011-2014 ([first version](https://doi.org/10.21203/rs.3.rs-2698217/v1), [published version](https://doi.org/10.1186/s12903-023-03580-0))
- B10: Red blood cell folate level is associated with periodontitis in American adults: results from the NHANES 2009-2014 ([first version](https://doi.org/10.21203/rs.3.rs-3379735/v1), [published version](https://doi.org/10.1186/s12903-024-04599-7))
- B14: Cone-beam Computed Tomographic Analysis of the Anterior Mandible for Immediate Implant Planning ([first version](https://doi.org/10.21203/rs.3.rs-9217655/v1), [published version](https://doi.org/10.1186/s12903-026-09498-7))
- B16: Role of periodontal endoscopy in clinical decision-making for teeth with suspected vertical root fractures ([first version](https://doi.org/10.21203/rs.3.rs-6535793/v1), [published version](https://doi.org/10.1186/s12903-025-07182-w))
- B09: Effect of periodontal disease on bite force and the temporomandibular joint disorders: A cross-sectional study ([first version](https://doi.org/10.21203/rs.3.rs-6469546/v1), [published version](https://doi.org/10.1186/s12903-026-07896-5))
- B21: Association between healthy lifestyle combinations and periodontitis in NHANES ([first version](https://doi.org/10.21203/rs.3.rs-3502551/v1), [published version](https://doi.org/10.1186/s12903-024-03937-z))

## 6. How the papers and the answer keys were made

- **Papers.** Periodontics and implant dentistry, in patients or people. Published in BMC Oral Health, with a public first version and at least two reviewer reports on that version. Three papers came first in the list because the owner already had the published version (B01, B02, B03). The others followed in the order of a count by a helper model: most important flaws first. The list was fixed before any review.
- **Answer key.** A model wrote down each flaw that a human reviewer named, with the reviewer's sentence. A second step checked each flaw against the paper. Then both judges marked each flaw as important or small for a clinician. "Important" needs both marks. The 14 keys hold 187 flaws, 80 of them important.
- **A paper needed at least three important flaws.** One paper had only two and fell out. One more fell out because its file could not be cleaned of the review box.
- **Leak check.** The review box and the link to the published paper were removed from each file. Asked without the paper, no model said that it remembered a paper or its reviews (42 of 42 answers). This is only what the models say.

## 7. Changes made during the work

1. The plan was 20 papers. These papers are longer than expected and cost more, so the number was set to 14. This was decided from the money alone, after 45 reviews and before any grade.
2. The plan was dental papers of all kinds. The owner limited it to periodontics and implants before any key or review.
3. The first choice for the second judge failed the control cases by one case. The next one on the list was used.
4. A trial with three other papers tested the program and the price. It does not count here.

## 8. Limits

- 14 papers from one journal, all with at least three important flaws. The result says nothing about papers with few flaws.
- The key holds what the human reviewers wrote. It is not the list of all flaws. A correct point outside the key does not count in the main number.
- One review for each combination. A second review by the same model could differ.
- The judges are models. One judge comes from the company of Claude, the other from the company of GPT. Neither comes from the company of Gemini.
- A judge may recognise the style of the skills, even without names. This was not tested in this round. In round 2 a model could do it.
- Only two of the nine skills are built for this job: `research-critic` and `dental-statistical-forensics`. They were opened in all 42 reviews of side C. The other seven skills do other jobs, and this test does not measure them.

## 9. Cost

110.92 USD for this test, and 21.88 USD for the trial before it. The cap was 115 USD for this test.

## 10. The data

| File | What it holds |
|---|---|
| [`results/grades.csv`](results/grades.csv) | one line for each paper, writer, judge and request: 252 lines with the counts of each grade |
| [`check_result.py`](check_result.py) | counts the numbers of sections 2 to 5 again from that file |

**Not published:** the texts of the 126 reviews, the judges' reasons and the answer keys. The reviews are machine-written criticism of papers with named authors, nobody has checked them line by line, and some passages comment on how plausible a paper's data look. The owner decides about them.
