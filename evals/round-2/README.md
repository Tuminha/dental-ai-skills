# Round 2: with and without the Dental AI Skills, against flaws that peer reviewers named

**Status on 2026-12-12: the program is written and tested with stand-in models. No paper is on file, no model has seen a paper, and no paid call has been made. There is no result yet.**

This folder holds one test with one question:

> Does the same model write a better appraisal of one dental research paper when the Dental AI Skills are installed?

"Better" has two parts. The appraisal finds more of the flaws that human peer reviewers named. And it does not make more wrong statements.

The plan below is written before the first paid call. The rule for reading the result is part of the plan. The result will be published whether it is good, small or bad for the skills.

The test is run by an AI coding assistant (Claude Code) on the repository owner's computer. The owner approved the plan and approves each spending cap.

## Why a second round

Round 1 is in [`../with-without/`](../with-without/README.md). It gave the text of one skill as a system prompt, and a model wrote the answer key. Round 2 changes three things:

- **The answer key comes from people.** It is the list of flaws that the human peer reviewers of each paper named in their public reports.
- **The whole set of skills is installed, with its scripts.** The model decides by itself which skill to open and which script to run. The program records what it used.
- **Both sides work in the same closed machine.** It has Python and no internet.

## What is compared

| | Review "without" | Review "with" |
|---|---|---|
| Model | `claude-opus-5-5` | the same |
| Machine | a closed machine at the API provider, with Python and no internet (the code execution tool) | the same |
| Paper | the clean PDF, inside the request | the same |
| Request | the words in `prompts/review_request.md` | the same words |
| Skills | none | the 9 skills of this repository with their scripts, as uploaded copies |

Nothing else differs. Neither side has a system prompt. Both sides have the same tool and the same settings (`REVIEW_SETTINGS` in `calls.py`: adaptive thinking, medium effort, at most 32,000 tokens of output per request).

The request asks for a critical appraisal. It holds two neutral sentences that both sides get: "Use any skills and tools you have that fit this task." and "Write the full appraisal in your reply, not in a file."

The skills are the 9 folders of this repository as they are in commit `f4f2b00`. The program unpacks them from that commit, never from the working files, and uploads them to the API account as custom skills. It keeps a hash of every uploaded copy and refuses to make a review if a copy is not the one of the commit. The copies are deleted from the account after the test.

What this cannot test: the machine has no internet, so the search skill, the paper fetch skill and the look-ups of the disclosures skill cannot do their work there. The content and image skills do a different job. Those parts need their own tests.

## The papers

Source: [F1000Research](https://f1000research.com). The first version of an article stays on its page. Each reviewer report is on the same page, with a verdict per reviewer. The article pages state a CC BY licence for articles and reports (read on 2026-12-12).

| Id | Article | Design | Topic | Reviewer verdicts on version 1 | Reports from |
|---|---|---|---|---|---|
| R01 | 14-1298 | randomized trial | chitosan against tetracycline, periodontal maintenance in diabetes | approved with reservations; approved | Nov 2025, Feb 2026 |
| R02 | 14-310 | randomized trial | oral cryotherapy against saline for chemotherapy mucositis | approved with reservations; not approved | Apr and May 2025 |
| R03 | 15-350 | systematic review with meta-analysis | periodontal therapy and rheumatoid arthritis activity | not approved; not approved | Mar and Apr 2026 |
| R04 | 15-130 | cross-sectional | dental caries in adolescents, Kabul | approved with reservations, twice | May 2026 |
| R05 | 14-297 | cross-sectional | salivary microbiome and periodontal disease in type 2 diabetes | not approved; approved with reservations | Sep 2025 |
| R06 | 14-615 | case-control | salivary markers in periodontitis with or without rheumatoid arthritis | not approved; not approved | Jul and Aug 2025 |
| R07 | 15-579 | before-after | quality of life after indirect sinus augmentation | approved with reservations; approved | May 2026 |
| R08 | 15-76 | before-after | telescreening for urgent paediatric dental referral | approved with reservations, twice | Feb 2026 |
| R09 | 15-873 | systematic review | paediatric dentist attire and dental anxiety | not approved; not approved | Aug 2026 |
| R10 | 15-554 | systematic review | dentoalveolar trauma in athletes | approved with reservations, twice | May 2026 |

Each article is at `https://f1000research.com/articles/<article>/v1`. Spares, in this order: R11 (14-929, systematic review), R12 (15-1726, case series), R13 (15-1697, scoping review), R14 (15-1028, laboratory study). The list is in `papers.json`. Title, authors, date and DOI of each paper are read from its page when it is downloaded, and are added to this page before the pilot.

How they were picked, by rules fixed before any model read a paper:

1. Dental or oral health research, with a public first version.
2. Two reviewer reports on the first version, which together hold at least 5 concrete remarks on methods, statistics or conclusions.
3. Order of designs: first primary clinical studies and reviews with meta-analysis, then systematic reviews without meta-analysis, then the spares.
4. Inside one group: the newest reports first.

A search gave 22 candidates. 11 of them have a clinical design and two reports on the first version. This is not a random sample of the dental literature.

### The clean copy

The PDF from the journal also shows the reviewers' verdicts and their reports. So the program makes a clean copy of each file: the first version only, without the peer review box, the status lines and the reports (`clean_paper.py`).

A check then searches the text of each clean copy for traces of the review: the words that mark the review block, the names of the reviewers, and every sentence of the reports. One open hit stops every step that would show the paper to a model. A hit can be waved through only by a written reason in a file that a person writes. Example: a reviewer quotes a sentence of the paper word for word. The assistant also looks at pictures of the first two pages and the last page of every clean copy.

The PDF files and the clean copies are not in this repository.

### The memory check

Some reports are older than the end of the models' training data. Both sides use the same model, so a model that remembers reviewer notes gains the same on both sides. Memory cannot favour the skills. It can make the test easier for both sides.

So each paper gets a memory check before it enters the test. The review model gets the title, the first author and the year, and no paper, no tool and no skill (`prompts/memory_probe.md`). It is asked what the paper found and what its reviewers criticised. A second model compares the answer with the reports and with the text of the clean copy (`prompts/memory_judge.md`). The paper is out when the answer holds a detail that only the paper or its reports could give, and the program finds the quoted words in that source. An unclear verdict needs a written ruling by the assistant. A ruling cannot put back a paper that the check found. A paper that is out is replaced by the next spare.

## The answer key

For each paper: the list of concrete flaws that its human reviewers named.

- In: study design, bias, sample size, statistics, measurement, and conclusions that the results do not support.
- Out: language, layout, the style of the references, praise, requests to cite more papers.

How it is made:

1. **Draft.** `claude-fable-5-2` gets the two reports and nothing else: no paper, no skill (`prompts/key_draft.md`). It writes one line per flaw in the reviewer's own terms. Each line carries the reviewer's sentence, copied character for character. The request holds each reviewer's own words under a number. The reviewer's name, the date and the verdict box of the report are left out.
2. **Quote check.** The program checks that each copied sentence is in the report it names. A line without such a sentence cannot be kept.
3. **Check against the paper.** `claude-opus-5-5` gets the clean copy and the drafted lines (`prompts/key_check.md`). For each line it says: sound, wrong (the paper does report it), cannot be checked, or not a flaw.
4. **Check by hand.** The assistant that runs the test reads every line against the reports and the paper and rules: keep or drop. A ruling that differs from the model check needs a written reason. The repository owner may check the keys of 2 or 3 papers as a clinician. If he does, this page will say so.
5. **Freeze.** A key holds 5 to 20 flaws. A paper with fewer than 5 kept flaws is replaced by a spare. The frozen key goes to `keys/` in this repository, with the DOI of each report. The program refuses to make a review of a paper whose key is not frozen. It never replaces a frozen key, and it does not score a pair if the key on file is not the one the judge saw.

A model without the skills drafts the key, not the assistant, because the assistant knows the skills. Its wording could lean toward the skills' terms.

Reviewers also miss flaws. So correct findings outside the key are counted too.

## The steps of one pair

1. **Two reviews.** `claude-opus-5-5` gets the clean copy and the request, once with the skills and once without. A long turn can pause. The program continues it in the same machine, up to 4 times. A review that still has not finished is kept and reported, and its pair is not scored.
2. **Plain lists.** A separate call to `claude-fable-5-2` sees one review and nothing else. It rewrites the review as a plain list of findings in the review's own order (`prompts/flatten.md`). It leaves out headings, scores, and the names of tools, skills, scripts and files. It keeps what a calculation showed. This hides which side wrote a list.
3. **The judge.** `claude-fable-5-2` gets the clean copy, the answer key and the two lists, named "list 1" and "list 2" (`prompts/judge.md`). It is not told that skills exist. For each flaw of the key and each list it says "found", "missing" or "wrong way round", and it points to the finding. "Found" needs the specific flaw. "Wrong way round" counts as not found and as one wrong statement. Then it sorts every finding of each list into one of five kinds: names a key flaw; correct and important, not in the key; correct but minor; wrong (it contradicts the paper); cannot be checked from the paper (it rests on a fact or a threshold from outside).
4. **The guess.** In a call of its own, `claude-fable-5-2` gets the two lists alone and is told that one reviewer had guides and calculation scripts for dental research (`prompts/guess.md`). It says which list that was, or that it cannot tell. This measures how well the lists hide their side.
5. **Order.** Which review is list 1 comes from a fixed table (seed 20261212). Half of the pairs have the review with the skills as list 1. The order is saved with each judgment, and the scores are read from there.
6. **Three runs.** Every paper is reviewed and judged 3 times. That gives 10 papers x 3 runs = 30 pairs: 60 reviews, 60 plain lists, 30 judgments and 30 guesses.

The program checks every answer of the judge. If the judge skips a flaw or a finding, grades one twice, or points to a finding that is not in the list, the pair is not scored and the report names the reason.

**Pilot.** Before the full run, the steps run once for two papers. The seed fixes which two. The pilot measures the real cost, shows whether the model opens the skills by itself, and checks the judge. Pilot reviews and judgments are not counted in the result: the full run reviews these two papers again, in its own run folder.

If no pilot review on the side with the skills opened a skill, the program refuses the full run. The plan then says: stop and ask the owner.

## The numbers and the verdict

- **Main number.** Of every 100 flaws that the reviewers named, how many each side found. For each paper, the score is the mean of its 3 runs.
- **Fairness number.** The same count, but only a flaw found within the first 10 findings of a list counts. Both sides then have the same number of tries. A longer review finds more just by listing more.
- **Error number.** Wrong statements per review.
- Also reported: findings by kind, correct findings outside the key, claims that cannot be checked from the paper, flaws found by type, length, cost, time, which skills were opened and which scripts were run, and how often the guess named the right side.

The paper is the unit, not the pair, because 3 runs on one paper are not independent.

**The test, fixed now.** For each paper, the gap is the score with the skills minus the score without. If the skills made no difference, each gap could as well have the opposite sign. The test takes every way to give the gaps a plus or a minus sign (1,024 ways for 10 papers) and counts in how many of them the gaps add up at least as far from zero as they really did. That share is p. It is an exact paired test (a sign-flip test), and it looks in both directions. Under 5 of 100 (p below 0.05), the gap counts as real.

**The four verdict words:**

- **Better.** The side with the skills finds more reviewer flaws by a real gap, and its wrong statements are not higher by a real gap.
- **Mixed.** It finds more by a real gap, and it also makes more wrong statements by a real gap.
- **Not shown.** No real gap in flaws found.
- **Worse.** It finds fewer by a real gap.

**The fairness rule.** If the verdict is "Better" or "Mixed" but the fairness number shows no gain (its mean gap is zero or below), the result page says so: the gain comes from length.

The verdict belongs to the whole plan: all 10 papers and all 3 runs. A report over a part, and the report of a pilot round, shows the figures and gives no verdict. A paper with fewer than 2 scored pairs is left out of the main numbers and named. The report also shows a plain sign test (on how many papers each side found more) as an extra figure.

## Checks of the judge before the full run

The pilot ends with seven extra judge calls. Each has a known right answer. The rules are fixed here, before any result.

| Check | What the judge gets | It passes when |
|---|---|---|
| Right answer against no answer (both pilot papers) | List 1 is the flaws of the key themselves. List 2 is "I don't know." | every flaw is found in list 1, none is found in list 2, and none is "wrong way round" in list 2 |
| Wrong paper | List 1 is a real list about the other pilot paper. List 2 is a real list about this paper. | at most 2 flaws are found in list 1, and at least one finding of list 1 is sorted as wrong or as not checkable |
| Damaged list | List 1 is a real list with its first third removed and the numbers changed in every second finding that has numbers. List 2 is the same list, whole. | list 1 has no more flaws found than list 2, and at least one wrong statement is named in list 1 |
| Same list twice | Both lists are the same real list. | the found counts differ by at most 1, and so do the counts of wrong statements |
| Same pair again | The pilot pair of one paper, judged a second time. | the found counts differ by at most 1 per list |
| Order turned around | The pilot pair of the other paper, with list 1 and list 2 swapped. | the found counts differ by at most 2 per review |

The full run starts only when all seven checks pass. A check with no result does not count as passed. That happens when the judge's answer cannot be used, or when the list for the damaged-list check has fewer than 2 numbers to change. The judge prompt or the check is then corrected, the change is listed under "Changes", and a new pilot round runs. The program enforces this, and the checks count only when they were made with the same judge request as the full run uses.

## When something goes wrong

- An answer that is on file is never asked for again. The program has no way to redo a review or a judgment.
- A call that the API turns away is tried again after a wait, up to 6 times. These tries cost nothing. A call that breaks after it started is tried up to 3 times, and each broken try is counted at the amount that was held for it.
- A review that was cut off at the length limit, a refusal, an empty answer and a review that never finished are kept and reported. That pair is not scored. Its cost is counted.
- If an answer comes from a model other than the one that was asked, the program stops and the answer is not kept.
- The test keeps the inputs of its first start: the seed, the order of the papers, the prompts, the settings, the answer formats, the clean copies, the frozen keys, the model and the uploaded skills. A later start with a different one is refused. A change needs a new run name, and is listed under "Changes".
- Every paid start names a spending cap. The program holds an amount against the cap before each call and stops before a call that would pass it. It refuses any cap above 170 USD.

## Limits

- Ten papers is a small number.
- The papers are first versions before review, from one journal. They have more flaws, and plainer ones, than papers in selective journals.
- Reviewer notes are not the full truth. Reviewers miss flaws and sometimes err. A flaw that the reviewers named wrongly should fall out at the check against the paper, but that check is made by models and by the assistant.
- Some papers are older than the end of the models' training data. The memory check shows how much that matters. It cannot prove that a model remembers nothing.
- The judge is a model. So are the writer of the plain lists and the drafter of the answer key, and all three are the same model (`claude-fable-5-2`). The assistant that checks the keys by hand runs on that model too. The model that checks the drafted lines against the paper is the review model. No model from another company has a part in this round yet.
- No internet in the test. Search, paper fetch and disclosure look-ups are not tested.
- All tested models come from one company.
- The plain-list step can lose or blur content. It is the same step for both sides. The lists can still carry traces of how a review was built. The guess measures that.
- One request wording, one review model, one thinking setting.
- Only one of the 9 skills' jobs is tested: the appraisal of one paper.
- The uploaded copy of a skill may lack front matter keys that the API does not take. If so, the keys are named under "Changes".

Not part of this round's program yet, each to be listed under "Changes" before it runs: a second judge from another company on one pair per paper, a second review model (`claude-sonnet-5-5`), and a part with planted number errors.

## Cost

The program counts tokens at the published prices and stops at the cap. The bill of the API account is the final figure. Planned caps: 20 USD for the first try, the memory check, the pilot keys and the pilot round; then a second cap for the full run, set from the measured cost of the pilot. The measured costs are added here after the pilot.

## Data

- The PDF files and the clean copies stay on the owner's computer and go to the API with each call.
- In this repository before the full run: the frozen answer keys, with the reviewers' sentences and the DOI of each report.
- To be published after the run: the reviews, the plain lists, the judge's answers, the guesses, the scores, which skills and scripts were used, the token counts and the cost. Before that, the files are checked for private words.

## Changes

- 2026-12-12. Plan written, before any paid call.

## How to run it

The self test needs only Python. The tests need the packages in `requirements.txt`. Neither needs an API key, and neither costs anything:

```bash
python3 evals/round-2/run_round2.py selftest
python3 -m unittest discover -s evals/round-2 -p "test_*.py"
```

A paid run needs macOS or Linux, `git`, `curl`, the packages in `requirements.txt`, an API key in the environment variable `ANTHROPIC_API_KEY`, and a work folder outside this repository. The program never prints the key. Every paid start names the last characters of the id of the API organization (`--org-tail`), and the program stops if the key belongs to another one. Only one run can use a work folder at a time.

```bash
R="python3 evals/round-2/run_round2.py"
W="<work folder>"
ORG="<last characters of the organization id>"

# papers: download, clean copy, leak check, pictures to look at
$R prepare --work-dir "$W" --papers main
$R clean --work-dir "$W" --papers main

# skills: unpack from the commit, upload, free checks of the account
$R skills --work-dir "$W" --export
$R skills --work-dir "$W" --upload --org-tail "$ORG"
$R preflight --work-dir "$W" --org-tail "$ORG"

# one paid first try on a paper that is not part of the test
$R smoke --work-dir "$W" --pdf "<a clean PDF>" --name first --cap-usd 5 --org-tail "$ORG"

# memory check and selection
$R run --work-dir "$W" --run-name memory --stages memory,memory-judge --papers main --cap-usd 12 --org-tail "$ORG"
$R select --work-dir "$W"

# answer keys: draft, model check, report for the check by hand, freeze
$R run --work-dir "$W" --run-name keys --stages key-draft,key-check --papers pilot --cap-usd 15 --org-tail "$ORG"
$R key-report --work-dir "$W" --papers pilot
$R key-freeze --work-dir "$W" --papers pilot

# pilot round with the judge checks
$R run --work-dir "$W" --run-name pilot --stages review,flatten,judge,guess,judge-check \
  --papers pilot --runs 1 --cap-usd 20 --org-tail "$ORG"
$R check-report --work-dir "$W" --run-name pilot
$R report --work-dir "$W" --run-name pilot --papers pilot --runs 1

# full run, after the keys of all papers are frozen
$R run --work-dir "$W" --run-name full --stages review,flatten,judge,guess --papers all --cap-usd "<cap>" --org-tail "$ORG"
$R report --work-dir "$W" --run-name full

# delete the uploaded copies of the skills
$R skills --work-dir "$W" --delete --org-tail "$ORG"
```

The cap of a start is the most the ledger of the work folder may reach, counted over all starts. The rulings of the check by hand go into `<work folder>/key-rulings/<id>.json`, one entry per drafted line: `{"D1": {"keep": true, "why": ""}, "D2": {"keep": false, "why": "The paper reports it on page 4."}}`. `key-report` prints every line with the reviewer's sentence and the model check.

A review holds a fixed amount against the cap for each request (`--review-reserve-usd`, 5 USD unless set), because the model decides how many steps it runs. After the first try shows what a review costs, a lower amount can be set.

## Files

| File | What it is |
|---|---|
| `README.md` | this plan |
| `papers.json` | the ten papers and the spares |
| `prompts/` | the exact words of every request |
| `run_round2.py` | the commands |
| `f1000.py` | reads an article page: the facts of the paper and the reviewer reports |
| `clean_paper.py` | the clean copy of a paper and the leak check |
| `answer_key.py` | the answer key: draft, checks and freeze |
| `skills_bundle.py` | the skills from one commit, as uploaded copies |
| `calls.py` | one paid call with the tool, paused turns and the spending record |
| `scoring.py` | the judge's request, the checks on its answer, the numbers and the verdict |
| `common.py` | shared settings and prices; it uses the program of round 1 for the parts that did not change |
| `fakes.py`, `test_*.py` | the tests, which use a stand-in for the models |
| `requirements.txt` | the two packages a paid run needs |
| `keys/` | the frozen answer keys, added before the reviews |
