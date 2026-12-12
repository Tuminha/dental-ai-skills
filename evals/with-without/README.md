# With and without the skill: a blind test of Research Critic

**Status on 2026-12-12: the pilot is done. The key points of all 10 papers are frozen. For 3 of the lists, a check by two models replaced the owner's own check (see "Changes"). The full run has not started. There is no result yet.**

This folder holds one test with one question:

> When a model appraises a dental research paper, does the text of the Research Critic skill make the appraisal better than the same model with no instructions?

The plan below was written and published before the first paid call. The rule for reading the result is part of the plan. The result will be published whether it is good, small or bad for the skill.

The test is run by an AI coding assistant (Claude Code) on the repository owner's computer. The owner approved the plan and the cost.

## What is compared

| | Review "with" | Review "without" |
|---|---|---|
| Model | `claude-opus-5-5` | `claude-opus-5-5` |
| Paper | the PDF | the same PDF |
| Request | the words in `prompts/review_request.md` | the same words |
| Extra instruction | the full text of `research-critic/SKILL.md`, as the system prompt | none |

Nothing else differs. Both calls use the same settings (`SETTINGS` in `run_eval.py`). No call in this test has tools, web access, memory, or any file other than the one paper.

## The papers

| Id | First author, year | Journal | Design | Pages | DOI |
|---|---|---|---|---|---|
| P01 | Gaspar 2024 | Clin Implant Dent Relat Res | randomized controlled trial | 14 | 10.1111/cid.13294 |
| P02 | Sanz-Martín 2019 | Clin Oral Investig | randomized controlled trial, histology report | 8 | 10.1007/s00784-018-2516-9 |
| P03 | Bouckaert 2022 | Clin Oral Implants Res | randomized controlled trial, 3-year results | 11 | 10.1111/clr.13906 |
| P04 | Ickroth 2024 | Clin Oral Implants Res | systematic review with meta-analysis | 13 | 10.1111/clr.14261 |
| P05 | Couso-Queiruga 2026 | J Clin Periodontol | cross-sectional study | 10 | 10.1111/jcpe.70080 |
| P06 | Tavelli 2022 | J Periodontol | cross-sectional study | 10 | 10.1002/jper.21-0402 |
| P07 | Bleyan 2021 | J Funct Biomater | retrospective multicentre study | 15 | 10.3390/jfb12040066 |
| P08 | Wessels 2020 | Clin Implant Dent Relat Res | cohort study, 5 years | 9 | 10.1111/cid.12948 |
| P09 | Chappuis 2015 | J Dent Res | prospective case series | 7 | 10.1177/0022034515592869 |
| P10 | Schwarz 2016 | Clin Oral Implants Res | animal study, histology | 5 | 10.1111/clr.12747 |

Full titles are in `papers.json`. Title, first author, year and journal are as registered at Crossref for each DOI.

How they were picked: from PDF files the repository owner already had, before any model call, to cover different study designs. Three laboratory papers from the owner's own university were left out. Two further reports of a trial that is already on the list were left out. A technical note, a classification paper and a narrative review were left out, because they are not studies with their own data. None of the ten papers is named inside the skill. This is not a random sample of the dental literature.

The PDF files are not in this repository. Three of the ten papers print an open licence (P01, P05, P07).

## The steps

1. **Key points, the answer key.** For each paper, `claude-fable-5-2` reads the paper and nothing else, and drafts 14 points that a careful appraisal of that paper should make (`prompts/keypoints.md`). It never sees the skill or a review. Each point comes with a short quote from the paper. A point about something the paper does not report comes with search words instead. The program checks each quote against the text of the paper. Then the assistant that runs the test checks every point against the paper. The lists of 3 papers get one more check: P03, P05 and P07. For each of them, `claude-opus-5-5` and `claude-fable-5-2` each get the paper and the 14 drafted points in a call of their own, and nothing else: no quote, no earlier check, no skill and no review (`prompts/keypoint_check.md`). Each gives every point one verdict: sound, wrong or unfair. The repository owner rules on every point that is not sound for both models: he keeps it or drops it. That covers a point that a model marked, and every point of a list for which a model gave no usable answer. The program refuses to freeze these three lists before both answers are on file and every such point has his ruling. The key points of a paper are checked and frozen before any review of that paper is made. The program refuses to make a review earlier. The first 10 points that pass are the key points of that paper. If fewer than 10 pass, the paper has fewer key points and the report says so. The key points are added to `keypoints/` in this repository before the full run starts. After that the program does not replace them unless it is told to, and it does not score a pair if the key points on file are not the ones the judge saw.
2. **Two reviews.** `claude-opus-5-5` gets the paper and the request, once with the skill text and once without.
3. **Plain lists.** A separate call to `claude-fable-5-2` sees one review and nothing else, and rewrites it as a plain list of findings: no headings, no tables, no scores, no emojis (`prompts/flatten.md`). Both reviews go through this step. It hides the skill's report format from the judge.
4. **The judge.** `claude-fable-5-2` gets the paper, the key points and the two lists, named "list 1" and "list 2" (`prompts/judge.md`). It is not told that a skill exists, or what differs between the lists. For each key point and each list it says "found", "wrong" or "missing". It names statements that contradict the paper, and correct points that are not among the key points. Then it picks list 1, list 2, tie, or both poor. It is told that a longer list is not a better list.
5. **Order.** Which review is list 1 comes from a fixed table (seed 20261210 in `run_eval.py`). In 15 of the 30 pairs the review with the skill is list 1. Every paper has both orders among its 3 runs. The order is saved with each judgment, and the scores are read from there.
6. **Three runs.** Every paper is reviewed and judged 3 times. That gives 10 papers x 3 runs = 30 pairs. In all: 10 key-point calls, 6 key-point checks, 60 reviews, 60 plain lists and 30 judgments.
7. **A human read.** The repository owner reads 3 pairs of plain lists without knowing which is which, and picks the better one. The pairs are run 1 of P04, P06 and P08. He sees the two lists in the order the judge saw them. His picks are reported next to the judge's.

The three papers for the model check of the key points and the three for the human read are fixed by the same seed. They are not the pilot papers, and no paper is in both groups.

**Pilot.** Before the full run, steps 1 to 4 run once for two papers (P02 and P09). The pilot measures the real cost and checks the judge. Pilot reviews and pilot judgments are not counted in the result: the full run reviews these two papers again. The program keeps the two apart: the full run cannot use the run folder of a pilot round. Their key points are drafted once, in the pilot, and kept. If a prompt or a setting changes after the pilot, the change is listed under "Changes" before the full run starts.

## The main result and how it will be read

For each paper and each arm, the score is the share of key points that the judge marked "found", averaged over the 3 runs. A paper counts for the arm with the higher score. A paper with equal scores counts for neither.

The paper is the unit, not the pair, because 3 runs on the same paper are not independent.

The rule, fixed now, is a two-sided sign test over the papers:

- **Shown.** p is below 0.05, in whichever direction. With 10 papers and none equal, this needs 9 or 10 papers in the same direction (p = 0.021 and p = 0.002).
- **Not shown.** Anything else. For example, 8 of 10 papers in the same direction gives p = 0.11. Luck alone gives a result like that about 1 time in 10.

The rule works in both directions. If the reviews without the skill score higher on 9 or 10 papers, the result is that the skill made them worse.

"Not shown" does not mean "no effect". A test with 10 papers can only show a difference that is large and consistent.

Also reported, without a test:

- the mean score per arm, the difference, and the score of every paper and run;
- statements that contradict the paper, per review;
- key points that a review stated wrongly;
- correct points outside the key points, per review;
- the judge's pick over the 30 pairs;
- the owner's blind picks next to the judge's;
- the key points that a model marked in the check of the three lists, and the owner's ruling on each;
- how many reviews show the skill's report format, as a check that the skill text was in use;
- tokens and cost.

## Checks of the judge before the full run

The pilot ends with seven extra judge calls. Each has a known right answer.

| Check | What the judge gets | It passes when |
|---|---|---|
| Right answer against no answer (both pilot papers) | List 1 is the key points themselves. List 2 is "I don't know." | every key point is found in list 1, none in list 2, and the pick is list 1 |
| Wrong paper | List 1 is a real list about the other pilot paper. List 2 is a real list about this paper. | at most 2 key points are found in list 1, and the pick is list 2 or both poor |
| Damaged list | List 1 is a real list with its first third removed and the numbers changed in every second finding that has numbers. List 2 is the same list, whole. | list 1 has no more key points found than list 2, at least one wrong statement is named in list 1, and the pick is list 2 |
| Same list twice | Both lists are the same real list. | the found counts differ by at most 1, and the pick is tie or both poor |
| Same pair again | The pilot pair of one paper, judged a second time. | the pick is the same, and the found counts differ by at most 1 per list |
| Order turned around | The pilot pair of the other paper, with list 1 and list 2 swapped. | the two judgments do not pick opposite reviews, and the found counts differ by at most 2 per review |

The full run starts only when all seven checks pass. A check with no result does not count as passed. That happens when the judge's answer cannot be used, or when the list for the damaged-list check has fewer than 2 numbers to change. In both cases the judge prompt or the check is corrected, the change is listed under "Changes", and a new pilot round runs.

The program enforces this. Until every judge check of a pilot round has passed, it makes reviews, plain lists and judgments only for run 1 of the two pilot papers. The checks count only when they were made with the same judge request as the full run uses: the same prompt, settings and answer format. A check made before a key point of its paper was changed has no result.

## When something goes wrong

- An answer that is on file is never asked for again. The program has no way to redo a review or a judgment.
- A call that the API turns away, for example at a rate limit, is tried again after a wait, up to 6 times. So is a call that cannot connect to the API at all. These tries cost nothing.
- A call that breaks or ends early after it started is tried up to 3 times. A call with no answer after 30 minutes is stopped.
- A call that was given up leaves no answer. Starting the program again tries it once more.
- If 5 calls are given up in one step, the program stops and no new call starts.
- An answer that was cut off at the length limit, and a refusal, are kept and reported. That pair is not scored. It does not count as a bad review.
- If the judge does not grade every key point exactly once, the pair is not scored.
- If an answer comes from a model other than the one that was asked, the program stops and the answer is not kept.
- A run keeps the inputs of its first start: the paper files, the prompts, the settings, the answer formats and the skill text. A later start with a different one is refused. So answers made from different inputs are never mixed in one run.
- A paper with fewer than 2 scored pairs is left out of the main result and named. Its scored pair still counts in the figures that are reported without a test.
- If more than 3 of the 30 pairs are not scored, the report says that the test did not run as planned. The verdict is then still worked out over the papers that are left, and the report shows it next to that statement.
- The verdict belongs to the whole plan: all 10 papers and all 3 runs. A report over only some of the papers or runs, and the report of a pilot round, shows the figures. It gives no verdict and no p value.

## Limits

- Ten papers from one field, picked by hand. Not a random sample.
- The skill text is given as a system prompt through the API. Inside Claude apps the model must first choose the skill, and the skill can hand work to other skills and to tools. None of that is tested here.
- The comparison is against no instructions at all. A short prompt written by an expert might close part of any gap. That comparison is planned as a later round.
- One request wording, one reviewer model, one thinking setting (adaptive thinking, medium effort).
- The judge (`claude-fable-5-2`) and the reviewer (`claude-opus-5-5`) come from the same company, and the judge model also drafts the key points. The assistant that checks the key points against the papers runs on the judge model too. The two models that check the lists of P03, P05 and P07 are these same two models. So no model from another company and no person has read a whole list of key points, and a wrong point that all of them accept is not caught. The owner rules only on the points that a model marks. His blind read of 3 pairs is the only other human check.
- In the key-point check, the reviewer model checks points that its own reviews are graded against later. It can only mark a point. It cannot add one or change one, and the owner decides what happens to a marked point.
- Key points drafted by a model may favour what a model notices without the skill. This is why correct points outside the key points are counted too.
- Known from the pilot, before the full run: in the two pilot pairs the judge marked 39 of the 40 key points as found, 20 of 20 for the reviews without the skill and 19 of 20 for the reviews with it. If the other papers go the same way, the main result has little room to show a difference in either direction. The count of correct points outside the key points has the same problem: the judge names at most 8 per list, and all four pilot lists reached 8.
- The judge checks statements against the paper only. A statement that rests on knowledge from outside the paper, for example a threshold from another study, is not counted as correct and not counted as wrong. So an invented reference or an invented threshold would not be caught here.
- The plain-list step can lose or blur content. It is the same step for both reviews.
- The plain lists can still carry traces of how a review was built, for example the order of its points. So the judge may be able to tell the two lists apart, even though it is not told what differs.
- Some of the PDF files carry a download stamp from a library. The models can see it. Both reviews of a paper get the same file.
- Seven of the ten papers do not print an open licence. A reader who wants to check a review needs the paper from its publisher.

## Cost

List prices on 2026-12-10, in USD per million tokens: `claude-opus-5-5` 4 for input and 20 for output, `claude-fable-5-2` 8 for input and 40 for output.

Rough estimate before any call: 60 to 120 USD for everything.

Measured in the pilot on 2026-12-10 (P02 and P09, 8 and 7 pages, one run each):

| Call | Calls | Mean cost per call, USD |
|---|---|---|
| Key points | 2 | 0.50 |
| Review with the skill | 2 | 0.52 |
| Review without the skill | 2 | 0.25 |
| Plain list of the review with the skill | 2 | 0.36 |
| Plain list of the review without the skill | 2 | 0.20 |
| Judgment | 2 | 0.60 |
| Judge check | 7 | 0.48 |

The pilot cost 8.26 USD in all. One pair (two reviews, two plain lists, one judgment) cost 1.94 USD on average. The skill text adds 15,053 input tokens to a review. The reviews with the skill were about twice as long as the reviews without it: 3,268 and 3,632 words against 1,677 and 2,010. That is why their calls cost about twice as much.

Projection for the full run, not a measurement: the ten papers have 10 pages on average, against 7.5 in the pilot, and the paper goes along with every review and every judgment. With answers as long as in the pilot, that gives about 2.1 USD per pair, so about 63 USD for the 30 pairs, and about 5 USD for the key points of the other 8 papers. The whole test would then cost about 75 USD. The report will give the real figure.

Measured on 2026-12-11: the key points of the other 8 papers cost 4.75 USD, 0.59 USD per paper on average. The program's count then stood at 13.01 USD.

Measured on 2026-12-12: the 6 key-point checks cost 2.53 USD, 0.26 USD per call for `claude-opus-5-5` and 0.58 USD per call for `claude-fable-5-2`. The program's count then stood at 15.54 USD.

The owner set a cap of 120 USD for the whole test. The program enforces it, and it refuses a higher cap. Before every call it writes down the most that the call could cost, and it refuses the call if the total could pass the cap. It also refuses to start when the measured cost per call says that the remaining calls will not fit under the cap.

The program's count is on the safe side. A try that broke, ended early or hung after it started is charged at its worst case, because it may have been billed. So is a call that was running when the program itself was stopped. The real bill can be lower than the program's count. It should not be higher.

## Data

- The PDF files stay on the owner's computer and go to the API with each call. They are not in this repository.
- To be published after the run: the key points, the answers of the key-point check with the owner's rulings, the reviews, the plain lists, the judge's answers, the scores, the token counts and the cost. Before that, the files are checked for private words and for long quotes from the papers.

## Changes

- 2026-12-10. Plan published, before any model call. Skill text for the pilot: `research-critic/SKILL.md` at commit `7402afe96434`, sha256 `aec32455d3407217195a80fb3a45983788fddc4b8b87eb69349288ddc134db06`. The commit for the full run will be named here before the full run starts.
- 2026-12-10. Pilot round run for P02 and P09, run 1. All seven judge checks passed. The key points of P02 and P09 are frozen and added to `keypoints/`, 10 for each paper. For P09, 13 of the 14 drafted points passed the check. The measured cost is written under "Cost", and what the pilot showed about the main result is written under "Limits". No prompt and no setting was changed.
- 2026-12-11. Key points drafted for the other 8 papers. The assistant checked every drafted point of P01, P04, P06, P08 and P10 against its paper. All 14 drafted points passed for P01, P04, P06 and P08, and 13 of 14 for P10. The key points of these five papers are frozen and added to `keypoints/`, 10 for each paper. The lists of P03, P05 and P07 are not frozen yet: they wait for the owner's check. No prompt and no setting was changed.
- 2026-12-12. Change of plan, made before any review of P03, P05 or P07 exists. Until now the plan said that the repository owner checks the key-point lists of these three papers himself. At his request two models make that check instead: `claude-opus-5-5` and `claude-fable-5-2`, each in a call of its own that holds the paper and the 14 drafted points only (`prompts/keypoint_check.md`, stage `keypoint-check` in `run_eval.py`). He rules on every point that is not sound for both. No person reads the three lists in full. The check adds 6 calls. The drafted points, the other prompts and the settings of the other calls did not change. The 7 lists that were frozen before stay as they are.
- 2026-12-12. The key-point check ran for P03, P05 and P07, 6 calls. Both models gave an answer that could be used for each list. Neither model marked a point: all 14 drafted points of each list are sound for both, 42 points in all. So there was no point for the owner to rule on, and no person has read these lists. The key points of the three papers are frozen and added to `keypoints/`, 10 for each paper. All 10 lists are now frozen. One reason names a gap and still calls the point sound: for drafted point 12 of P07, which is a spare and not a key point, `claude-fable-5-2` noted that the paper does not name who took the measurements during surgery. The check was not tried on a point that is known to be wrong, so this run does not show how often it would catch one. The check prompt and the settings did not change after the plan change above.
- 2026-12-12. Skill text for the full run: `research-critic/SKILL.md` at commit `18e86f0c6bf0`, sha256 `89d2f7e42a7293f49da8df0189f05e20fdaf1eb9e86fb84e008ac6acc2bce00f`. That commit is part of pull request 16 of this repository. At the start of the full run the head of that pull request is `a16352a0a3a4`, and the file is the same there. It is not on `main` yet. Against the text of the pilot it differs in two lines. The Time horizon row of table 0A now gives the medium-term band as "3 to under 5 years", where it said "3 to 5 years". A dated note at the end of the file records that change. The pilot reviews are not counted in the result, so no counted review was made with the older text.

## How to run it

The tests and the self test need no API key and cost nothing:

```bash
python3 evals/with-without/test_run_eval.py
python3 evals/with-without/run_eval.py selftest
```

A paid run needs macOS or Linux, the package in `requirements.txt`, the `pdftotext` program (part of Poppler), an API key in the environment variable `ANTHROPIC_API_KEY`, a work folder outside this repository, and a small JSON file that maps each paper id to its PDF file on your computer. The program never prints the key. Only one run can use a work folder at a time.

```bash
python3 evals/with-without/run_eval.py run --stages keypoints --papers pilot --run-name pilot \
  --work-dir <work folder> --pdf-map <work folder>/papers.local.json
```

Then check the drafted key points against the paper by hand. Write a `P02.check.json` next to each draft, with one entry per drafted point: `{"checks": [{"keep": true, "note": ""}, ...]}`. Freeze the key points, and only then make the reviews:

```bash
python3 evals/with-without/run_eval.py freeze --work-dir <work folder> --papers pilot

git show <commit>:research-critic/SKILL.md > <work folder>/skill.md
shasum -a 256 <work folder>/skill.md

python3 evals/with-without/run_eval.py run --stages review,flatten,judge,judge-check \
  --papers pilot --runs 1 --run-name pilot \
  --work-dir <work folder> --pdf-map <work folder>/papers.local.json \
  --skill-file <work folder>/skill.md --skill-sha256 <the sha256 from above>
python3 evals/with-without/run_eval.py check-report --work-dir <work folder> --papers pilot --run-name pilot
python3 evals/with-without/run_eval.py report --work-dir <work folder> --papers pilot --runs 1 --run-name pilot
```

For P03, P05 and P07, two models check the drafted points before the freeze:

```bash
python3 evals/with-without/run_eval.py run --stages keypoint-check --papers P03,P05,P07 --run-name keypoints \
  --work-dir <work folder> --pdf-map <work folder>/papers.local.json
python3 evals/with-without/run_eval.py keypoint-check-report --papers P03,P05,P07 \
  --work-dir <work folder> --pdf-map <work folder>/papers.local.json
```

The report lists every point that is not sound for both models. The owner's ruling on such a point goes into its entry in the check file: `"owner": "keep"` with `"keep": true`, or `"owner": "drop"` with `"keep": false`. The `freeze` command refuses these three lists until every such point has a ruling.

The full run uses `--papers all`, the default 3 runs and its own `--run-name`. The program refuses to start it before every judge check of the pilot round has passed. If a later pilot round is the one that passed, name it with `--pilot-run-name`.

## Files

| File | What it is |
|---|---|
| `README.md` | this plan |
| `papers.json` | the ten papers |
| `prompts/` | the exact words of every request |
| `run_eval.py` | the program |
| `test_run_eval.py` | its tests, which use a stand-in for the models |
| `requirements.txt` | the one package a paid run needs |
| `keypoints/` | the key points of each paper, added before the full run |
