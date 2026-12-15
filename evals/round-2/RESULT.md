# Round 2 result: the Dental AI Skills, with and without

**Verdict by the rule of the plan: Not shown.** The full run was made on 12 December 2026. This page was published on 15 December 2026.

The plan, the answer keys and the program are in [`README.md`](README.md). They were public before the full run started. An AI coding assistant (Claude Code) ran the test and wrote this page for the repository owner. The program made the numbers, and a separate script counted the 30 pairs again with 0 differences. No person has checked the judge's sorting of the findings.

## The short answer

- The main question was: do the skills find more of the flaws that human reviewers named? By the rule of the plan the answer is **Not shown**.
- With the skills, the reviews found about 71 of every 100 reviewer flaws. Without the skills they found about 68.
- A gap of this size could be luck. The skills found more on 7 papers, fewer on 2, and the same on 1.
- The skills did change the reviews. They were about two thirds longer, listed 58% more findings, and cost 2.3 times as much.
- One extra number is in favour of the skills: important correct findings that the reviewers did not name (about 21 against 15 per review). Section 5 gives four reasons to read it with care.
- Wrong statements were equal: 11 in 30 reviews with the skills, 11 in 30 without.

## 1. The main number

| | With the skills | Without |
|---|---|---|
| Reviewer flaws found, of every 100 (mean of the 10 papers) | 71 | 68 |
| All flaw checks together (139 flaws x 3 runs = 417) | 291 | 278 |
| Papers where this side found more | 7 | 2 |

**Real or luck?** If the skills made no difference at all, a gap this large would still appear in about 17 of every 100 tests like this one (exact paired test, p = 0.168). The plan fixed the line at 5 of every 100 before the run. So the verdict is "Not shown". This does not say that the skills do nothing. It says that this test cannot tell a gap of 3 from luck.

**What would change the verdict?** More papers. If the same gap held, about 33 papers would be needed to show it. That is a rough estimate from the spread between these 10 papers. It is not part of the plan.

## 2. Paper by paper

Each paper was reviewed 3 times on each side. The numbers are flaws found of every 100, over the 3 runs.

| Paper | Flaws in the key | With the skills | Without | Found more |
|---|---|---|---|---|
| R01 | 15 | 58 | 69 | without |
| R02 | 17 | 57 | 51 | with |
| R03 | 9 | 59 | 48 | with |
| R04 | 14 | 83 | 86 | without |
| R06 | 15 | 51 | 49 | with |
| R07 | 7 | 95 | 95 | same |
| R08 | 13 | 77 | 72 | with |
| R09 | 13 | 85 | 77 | with |
| R10 | 16 | 90 | 79 | with |
| R11 | 20 | 60 | 57 | with |

The papers, all first versions with two public reviewer reports each:

- R01: Targeted Therapy with Chitosan vs. Tetracycline: Exploring New Frontiers in Periodontal Care for Diabetic Patients Undergoing Maintenance Therapy ([10.12688/f1000research.169150.1](https://doi.org/10.12688/f1000research.169150.1))
- R02: Efficacy of oral cryotherapy compared to normal saline mouth wash on reducing alkylating drug induced mucositis among cancer patients at selected tertiary care hospital, Bhubaneswar ([10.12688/f1000research.159833.1](https://doi.org/10.12688/f1000research.159833.1))
- R03: The Impact of Non-Surgical Periodontal Therapy on P. gingivalis Count and DAS-28 Score in Periodontitis Patients with Rheumatoid Arthritis: A Systematic Review and Meta-Analysis ([10.12688/f1000research.170405.1](https://doi.org/10.12688/f1000research.170405.1))
- R04: Assessment of Dental Caries among Adolescents in Private Educational Institutions of Kabul City ([10.12688/f1000research.174734.1](https://doi.org/10.12688/f1000research.174734.1))
- R06: Evaluation of Salivary HLA-DR4 and MMP-8 Levels Along with Porphyromonas gingivalis in Periodontitis Patients with Rheumatoid Arthritis ([10.12688/f1000research.164552.1](https://doi.org/10.12688/f1000research.164552.1))
- R07: Oral Health–Related Quality of Life and Patient-Reported Outcomes After Implant Rehabilitation Using CAS Kit–Assisted Indirect Maxillary Sinus Augmentation: A Cross-Sectional Study ([10.12688/f1000research.179345.1](https://doi.org/10.12688/f1000research.179345.1))
- R08: Could telescreening be an alternative for referring urgent dental cases in children? A before-and-after study. ([10.12688/f1000research.172573.1](https://doi.org/10.12688/f1000research.172573.1))
- R09: Pediatric Dentist Attire as a Behavioral Strategy for Managing Dental Anxiety: A Systematic Review ([10.12688/f1000research.180391.1](https://doi.org/10.12688/f1000research.180391.1))
- R10: Frequency of dentoalveolar trauma in high-performance athletes: a systematic review in multi-sport events in Latin America ([10.12688/f1000research.169394.1](https://doi.org/10.12688/f1000research.169394.1))
- R11: The gut-bone axis: gut microbiota dysbiosis and dental implant failures – Is there a link? - A systematic review ([10.12688/f1000research.169788.1](https://doi.org/10.12688/f1000research.169788.1))

## 3. By type of flaw (a look only, no test)

| Type of flaw | Flaw checks | Found with the skills | Found without | Of every 100: with, without |
|---|---|---|---|---|
| design | 111 | 69 | 59 | 62, 53 |
| measurement | 81 | 52 | 51 | 64, 63 |
| conclusions | 99 | 67 | 66 | 68, 67 |
| statistics | 69 | 52 | 51 | 75, 74 |
| bias | 42 | 36 | 36 | 86, 86 |
| sample size | 15 | 15 | 15 | 100, 100 |

The skills side found 13 more flaws in all. 10 of them are design points. On statistics flaws the two sides are level: 52 and 51 of 69.

## 4. Flaw by flaw

- 74 of the 139 flaws: both sides found them in all 3 runs.
- 26 flaws: no side found them in any run.
- 39 flaws: in between. Only these could tip to one side.

The skills side was clearly ahead (found in at least 2 more runs) on 10 flaws:

- R02 K16 (conclusions; with 2 of 3, without 0 of 3): Other studies are only cited by name, with no detailed comparison of their methods, samples, interventions or intervention duration with the current study.
- R03 K3 (design; with 3 of 3, without 0 of 3): The aims/objective are not formulated using PICO questions.
- R06 K4 (design; with 3 of 3, without 0 of 3): The selection was limited to sites with CAL greater than or equal to 4 mm although the stage of periodontitis was not considered.
- R09 K6 (statistics; with 3 of 3, without 1 of 3): The tables of included studies do not give enough detail on study-level results, such as which comparisons were statistically significant, the direction and magnitude of findings, and p-values or effect estimates.
- R10 K14 (design; with 3 of 3, without 1 of 3): The PIO framework is not ideal as written because dentoalveolar trauma is not an intervention.
- R10 K16 (conclusions; with 2 of 3, without 0 of 3): The claim to be the "first review in Latin America" is not fully supported by the search and eligibility criteria.
- R10 K5 (design; with 3 of 3, without 1 of 3): Complete search strings for each of the 12 databases/sources are not provided, so the methods cannot be replicated.
- R11 K2 (design; with 3 of 3, without 1 of 3): The inclusion and exclusion criteria do not clarify what type of human and animal research was eligible (studies of factors associated with dental implant failure or also bone biology) or which types of experiments were excluded.
- R11 K6 (measurement; with 3 of 3, without 1 of 3): Dysbiosis is not defined or characterised: the paper does not state which bacteria change in abundance or which metabolic changes are observed in the microbiome.
- R11 K7 (conclusions; with 3 of 3, without 1 of 3): The affirmations about the effects of dysbiosis on bone homeostasis are general, and it is not clear whether they apply to the alveolar bone.

The side without the skills was clearly ahead on 3 flaws:

- R01 K8 (measurement; with 1 of 3, without 3 of 3): The microbiological assessment is only qualitative (presence or absence of microorganisms) without evaluating their quantity, which is less accurate.
- R06 K10 (design; with 1 of 3, without 3 of 3): The inclusion criterion of BMI < 25 kg/m² is restrictive and is not justified.
- R11 K13 (conclusions; with 1 of 3, without 3 of 3): In the section on the influence of gut dysbiosis on periodontal health, most of the cases shown are of the effect of the crevicular microbiome on the intestinal microbiome, not the other way around.

The 26 flaws that nobody found, by type: design 9, conclusions 7, measurement 5, statistics 4, bias 1. Many of them are points a clinician raises from outside the paper. Examples: the temperature in the mouth was not measured, the instrument used to take plaque is traumatic, the background does not justify the study.

## 5. The extra number

| | With the skills | Without |
|---|---|---|
| Correct and important findings outside the key, per review | 20.9 | 15.4 |

This number was higher with the skills on all 10 papers. The test calls it real: by luck alone it would appear in about 2 of every 1,000 tests (exact paired test, p = 0.002).

Four reasons to read it with care:

1. **The skills side wrote more of everything.** It listed 135 findings per review against 85. Small points grew most: 77 against 47. Of every 100 findings, 15 were important extras with the skills and 18 without.
2. **The judge could tell the two lists apart.** A separate guess named the right side in 30 of 30 pairs. The reasons it gave: a fixed structure, calculation steps, checks of funding and of retractions. So this count was not blind in practice.
3. **"Important" is the judge's opinion, and it moves.** The list shown first got more of these labels. The gap stayed in favour of the skills in both orders: 24.5 against 16.7 when the skills list came first, and 17.2 against 14.1 when it came second. Pair by pair, the skills list had more in 24 of 30 and fewer in 5.
4. **This number got its test after the pilot round**, before the full run. The plan says so under "Changes". It never changes the verdict word.

## 6. Wrong statements and the first 10 findings

- Wrong statements: 11 in 30 reviews with the skills and 11 in 30 without. No difference (p = 1.000).
- Reviewer flaws found within the first 10 findings, of every 100: 21 with the skills, 20 without. No real difference (p = 0.617). A reader who reads only the top of a review gets the same from both sides.

## 7. What the skills changed in a review

| Per review | With the skills | Without |
|---|---|---|
| Length in characters | 20,569 | 12,359 |
| Findings in the plain list | 135 | 85 |
| of these: findings that name a reviewer flaw | 31 | 18 |
| of these: important, outside the key | 21 | 15 |
| of these: small points | 77 | 47 |
| of these: wrong | 0.4 | 0.4 |
| Steps in the code machine | 4.0 | 0.8 |
| Time | 157 s | 84 s |
| Cost | 0.59 USD | 0.26 USD |

The skills side names each reviewer flaw more often (31 findings for about 10 flaws found per review, against 18 for about 9). In 23 of 30 pairs the judge's summary called the list with the skills repetitive, repeated, restated or padded.

## 8. Which skills and scripts were used

| Skill | Opened in how many of the 30 reviews |
|---|---|
| research-critic | 30 |
| dental-statistical-forensics | 27 |
| dental-author-disclosures | 10 |
| dental-paper-fetch | 3 |
| the other 5 skills | 0 |

- The calculator of the statistics skill: 12 reviews ran it with numbers from the paper, 6 only asked for its help text, 12 did not touch it.
- These counts come from a check of the saved steps by the assistant. The program counted 10 runs and 8 starts for the help text. In 2 reviews it missed a run that was started through a shell variable, a limit that the plan names.
- Number checks in code: with the skills 25 of 30 reviews (the calculator, code of their own, or both), without the skills 24 of 30 (code of their own). So both sides checked numbers about equally often.

## 9. Why is the gap small? One reading

This section is an interpretation. The test was not built to prove it.

1. **The plain model is already strong.** Alone it found 68 of every 100 reviewer flaws, and it ran its own number checks in 24 of 30 reviews.
2. **Most flaws are not in play.** 74 of 139 were found by both sides every time, and 26 by nobody. Only 39 could tip to one side.
3. **The skills add structure and length more than new hits.** The first 10 findings carry the same number of reviewer flaws on both sides.
4. **The special tool was used in 12 of 30 reviews.** The side without the skills checked numbers as often, with code of its own. And reviewer reports rarely name number errors, so this answer key cannot reward the tool much. On statistics flaws the two sides are level.
5. **Of the 9 skills, 2 are built for this job.** The other 7 do other jobs: search, a body of evidence, reports, content, pictures.

## 10. Limits of this test

- 10 papers, all first versions from one journal platform with public peer review (F1000Research).
- The answer key holds what two human reviewers wrote about each paper. It is not the list of all flaws in a paper.
- One review model (`claude-opus-5-5`, thinking setting medium). Other models may gain more or less from the skills.
- One judge model (`claude-fable-5-2`), from the same company as the review model. A check with a second judge is not part of this page.
- The judge could tell the sides apart (30 of 30 guesses right).
- The skills were tested as they are in commit `f4f2b00`. A later version of the skills needs its own test.
- The paper is the unit of the test. Three runs per paper make each paper's number steadier. They do not add papers.

## 11. Cost

| Step | USD |
|---|---|
| Pilot round and the steps before it | 32.84 (of this, 12.84 is a worst-case booking for 5 broken tries) |
| Full run: 60 reviews 25.54, 60 plain lists 17.16, 30 judgments 44.14, 30 guesses 3.09 | 89.92 |
| Counter in all | 122.76 of the cap of 170 |

The sums are token counts at the published prices. The second cap, 170 USD over all starts, was set by the owner on 12 December 2026 before the full run.

## 12. The data

| File | What it holds |
|---|---|
| [`results/scores.json`](results/scores.json) | every score, per pair, per paper and in all, with the judge's short comparison of each pair |
| [`results/judgments.json`](results/judgments.json) | the judge's sorting of every finding, the flaws it counted as found, and the guess, for the 30 pairs |
| [`results/calls.csv`](results/calls.csv) | the 180 calls: model, tokens, cost, time, skills opened and scripts run |

`python3 evals/round-2/test_results.py` rebuilds all scores and the verdict from `judgments.json` and the frozen answer keys.

**Not published yet: the full texts** of the 60 reviews, the 60 plain lists, the steps in the code machine and the judge's reason for each finding. The plan says that they follow. They are kept back for now for one reason. They are machine-written criticism of ten papers with named authors, nobody has checked them line by line, and some passages comment on how plausible a paper's data look. The owner decides about them. The ids of requests, machines and uploaded copies are not published.
