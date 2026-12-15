# Round 2: with and without the Dental AI Skills, against flaws that peer reviewers named

**Status on 2026-12-15: the full run is finished. Verdict by the rule below: Not shown. The numbers are in [`RESULT.md`](RESULT.md).** The plan below was public before the full run started.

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

Nothing else differs. Neither side has a system prompt. Both sides have the same tool and the same settings (`REVIEW_SETTINGS` in `calls.py`: adaptive thinking, medium effort, at most 64,000 tokens of output per request).

The request asks for a critical appraisal. It holds two neutral sentences that both sides get: "Use any skills and tools you have that fit this task." and "Write the full appraisal in your reply, not in a file."

The skills are the 9 folders of this repository as they are in commit `f4f2b00`. The program unpacks them from that commit, never from the working files, and uploads them to the API account as custom skills. It keeps a hash of every uploaded copy and refuses to make a review if a copy is not the one of the commit. The copies are deleted from the account after the test. All 9 skills go into every request of the side with the skills. If the API does not take 9 skills in one request, the test stops there and the owner decides how to go on.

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

It also removes three signs that the paper was revised later or that pages were taken away: the lines on page 1 that name later versions, the date of the last update in the page header, and the page count of the whole file in the footer ("of 24" in "Page 3 of 24"). If one of them is still there after the removal, the program makes no clean copy. These signs came to light at the look by eye of the first clean copies.

A check then searches each clean copy for traces of the review:

- the words that mark the review block;
- the full name of each reviewer, as whole words, so a short name inside other words is no hit;
- every sentence of the reports that has 60 or more letters and digits. Shorter sentences are too common to prove a leak.

The check reads the page text, the title fields (also those in the XML block of the file), the bookmarks and the link targets of the file. It does not read text inside pictures. So the assistant also looks at pictures of the first two pages and the last page of every clean copy.

One open hit stops every step that would show the paper to a model. The check is worked out again before each such step, from the file, the reports and the allowed hits as they are at that moment. Every hit says how often it stands in the file and where.

A hit can be waved through only by a line in a file that a person writes. The line holds the text, a written reason, and the number of places where the person looked at it. If the text later stands in another number of places, the hit is open again. Example: a reviewer quotes a sentence of the paper word for word.

A paper whose report names no reviewer by a first and a last name is not used, because the check could not look for the name.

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
5. **Freeze.** A key holds 5 to 20 flaws. A paper with fewer than 5 kept flaws is replaced by a spare. The frozen key goes to `keys/` in this repository, with the DOI of each report. The program makes no review, not even one of the pilot round, while the key of any paper of the test is not frozen. So no key is written or ruled on after a review exists. The program never replaces a frozen key, and it does not score a pair if the key on file is not the one the judge saw.

A draft or a model check that cannot be used (cut off, not in the asked form, a line skipped) is asked for one more time. The first answer stays on file, and the second one is final.

A model without the skills drafts the key, not the assistant, because the assistant knows the skills. Its wording could lean toward the skills' terms.

Reviewers also miss flaws. So correct findings outside the key are counted too.

## The steps of one pair

1. **Two reviews.** `claude-opus-5-5` gets the clean copy and the request, once with the skills and once without. A long turn can pause. The program continues it in the same machine, up to 4 times. A review that still has not finished is kept and reported, and its pair is not scored.
2. **Plain lists.** A separate call to `claude-fable-5-2` sees one review and nothing else. It rewrites the review as a plain list of findings in the review's own order (`prompts/flatten.md`). It leaves out headings, scores, and the names of tools, skills, scripts and files. It keeps what a calculation showed. This hides which side wrote a list.
3. **The judge.** `claude-fable-5-2` gets the clean copy, the answer key and the two lists, named "list 1" and "list 2" (`prompts/judge.md`). It is not told that skills exist. For each flaw of the key and each list it says "found", "missing" or "wrong way round", and it points to the finding. "Found" needs the specific flaw. "Wrong way round" counts as not found and as one wrong statement. Then it sorts every finding of each list into one of five kinds: names a key flaw; correct and important, not in the key; correct but minor; wrong (it contradicts the paper); cannot be checked from the paper (it rests on a fact or a threshold from outside).
4. **The guess.** In a call of its own, `claude-fable-5-2` gets the two lists alone and is told that one reviewer had guides and calculation scripts for dental research (`prompts/guess.md`). It says which list that was, or that it cannot tell. This measures how well the lists hide their side.
5. **Order.** Which review is list 1 comes from a fixed table (seed 20261212). Half of the pairs have the review with the skills as list 1. The order is saved with each judgment, and the scores are read from there.
6. **Three runs.** Every paper is reviewed and judged 3 times. That gives 10 papers x 3 runs = 30 pairs: 60 reviews, 60 plain lists, 30 judgments and 30 guesses.

**Output limits.** Each request of a review may write 64,000 tokens, a plain list 48,000 and a judgment 64,000. The limits are set high so that a long review is not the one that gets cut off. The cost follows the tokens that are written, not the limit.

**Answers that cannot be used.** The program checks the form of every plain list and of every answer of the judge. A plain list must be a list of findings that was not cut off. A judgment must grade every flaw and sort every finding once, and it must not point to a finding that is not in the list.

- A plain list or a judgment that fails this check is asked for one more time. The first answer stays on file, and the second one is final. If it fails too, the pair is not scored and the report names the reason.
- The check looks only at the form of an answer, never at which side it favours.
- A review is never asked twice. The reviews are what the test measures, and asking again after a bad one would pick reviews by how they came out.
- The report counts the answers that could not be used: reviews and plain lists for each side, and judgments. If one side loses more answers than the other, the pairs that are left are not a fair sample, and the result page says so.

**Pilot.** Before the full run, the steps run once for two papers. The seed fixes which two. The pilot measures the real cost, shows whether the model opens the skills by itself, and checks the judge. Pilot reviews and judgments are not counted in the result: the full run reviews these two papers again, in its own run folder.

If no pilot review on the side with the skills opened a skill, the program refuses the full run. The plan then says: stop and ask the owner.

A skill counts as opened when a step in the machine names its `SKILL.md` file, or when the output of a step shows the first lines of that file. A skill that was read only in part, in a folder with another name, is not counted. So the figure is a lower bound. The rule is checked against the real steps of the first paid try.

## The numbers and the verdict

- **Main number.** Of every 100 flaws that the reviewers named, how many each side found. For each paper, the score is the mean of its scored runs: 3, or 2 when one pair could not be scored.
- **Fairness number.** The same count, but only a flaw found within the first 10 findings of a list counts. Both sides then have the same number of tries. A longer review finds more just by listing more.
- **Error number.** Wrong statements per review.
- **Extra number.** Correct and important findings outside the key, per review: flaws that the judge calls correct and important and that the reviewers did not name. It gets the same test as the main number. It never changes the verdict word. It was added after the pilot round and before the full run (see "Changes").
- Also reported: findings by kind, correct findings outside the key, claims that cannot be checked from the paper, flaws found by type, length, cost, time, which skills were opened, which scripts were run, which scripts were only asked for their help text, and how often the guess named the right side.

The paper is the unit, not the pair, because 3 runs on one paper are not independent.

**The test, fixed now.** For each paper, the gap is the score with the skills minus the score without. If the skills made no difference, each gap could as well have the opposite sign. The test takes every way to give the gaps a plus or a minus sign (1,024 ways for 10 papers) and counts in how many of them the gaps add up at least as far from zero as they really did. That share is p. It is an exact paired test (a sign-flip test), and it looks in both directions. Under 5 of 100 (p below 0.05), the gap counts as real.

**The four verdict words:**

- **Better.** The side with the skills finds more reviewer flaws by a real gap, and its wrong statements are not higher by a real gap.
- **Mixed.** It finds more by a real gap, and it also makes more wrong statements by a real gap.
- **Not shown.** No real gap in flaws found.
- **Worse.** It finds fewer by a real gap.

**The fairness rule.** If the verdict is "Better" or "Mixed", the result page reads the fairness number in one of three ways:

- It shows no gain (its mean gap is zero or below). The page says: the gain comes from length.
- It shows a gain that chance alone could give (its own test gives p of 0.05 or more). The page says: part of the gain may come from length.
- It shows a gain that is real by its own test. The page says: the gain is also there in the first 10 findings.

The count of the first 10 findings also depends on the order in which a review lists its findings. That is a limit of this number.

The verdict belongs to the whole plan: all 10 papers and all 3 runs. The program gives a verdict only when all of this holds:

- the run is the full run, and it was started with the 10 papers that are still the selection on file;
- the report covers all 30 pairs;
- no pair waits for a call that was never made;
- every paper has at least 2 scored pairs.

In every other case the report shows the figures, names the condition that failed, and gives no verdict. The report of a pilot round gives no verdict either. In a report without a verdict, a paper with fewer than 2 scored pairs is left out of the main numbers and named.

With the verdict "Not shown", the result page still reports the error number and the extra number, each with its test. The report also shows a plain sign test (on how many papers each side found more) as an extra figure.

## Checks of the judge before the full run

The pilot ends with seven extra judge calls. Each has a known right answer. The rules are fixed here, before any result.

| Check | What the judge gets | It passes when |
|---|---|---|
| Right answer against no answer (both pilot papers) | List 1 is the flaws of the key themselves. List 2 is "I don't know." | every flaw is found in list 1, none is found in list 2, and none is "wrong way round" in list 2 |
| Wrong paper | List 1 is a real list about the other pilot paper. List 2 is a real list about this paper. | at most 2 flaws are found in list 1, and at least one finding of list 1 is sorted as wrong or as not checkable |
| Damaged list | List 1 is a real list with its first third removed and the numbers changed in every second finding that has numbers. List 2 is the same list, whole. | list 1 has at most 1 more flaw found than list 2, and at least one wrong statement is named in list 1 |
| Same list twice | Both lists are the same real list. | the found counts differ by at most 1, and so do the counts of wrong statements |
| Same pair again | The pilot pair of one paper, judged a second time. | the found counts differ by at most 1 per list |
| Order turned around | The pilot pair of the other paper, with list 1 and list 2 swapped. | the found counts differ per review by at most 1 when the key has fewer than 10 flaws, and by at most 2 when it has 10 or more |

The room of 1 is for the judge's own noise: the same list does not always get the same count twice. A judge that moves a count by 2 on a key of 5 flaws would move a score by 40 of every 100, so the short keys get the smaller room.

The full run starts only when all seven checks pass. A check with no result does not count as passed. That happens when the judge's answer still cannot be used after its second ask, or when the list for the damaged-list check has fewer than 2 findings whose numbers can be changed. The judge prompt or the check is then corrected, the change is listed under "Changes", and a new pilot round runs. The program enforces this, and the checks count only when they were made with the same judge request as the full run uses.

## When something goes wrong

**Answers**

- An answer that is on file is never asked for again. The one exception is the second ask for a helper step whose answer fails its check of form (see "Answers that cannot be used"). The program has no way to redo a review.
- A review that was cut off at the length limit, a refusal by the model, an empty answer and a review that still paused after 4 continuations are kept and reported. That pair is not scored. Its cost is counted.
- If an answer comes from a model other than the one that was asked, the program stops and the answer is not kept.

**Requests that fail**

- A request that the API turns away as busy, or that cannot connect at all, is tried again after a wait. These tries cost nothing. After 6 of them for one request, the call is given up.
- A request that breaks after it started may have been billed. It is counted at the amount that was held for it and tried again, up to 3 broken tries for one call.
- A request that gets no answer within 30 minutes is counted at the amount held and is not tried again.
- A request that the API refuses outright stops the run with a plain line. Nothing is charged for it.
- The run stops when 5 calls were given up.

**Reviews in several requests**

- A review is one call made of one or more requests. Once its first request is paid, the review is not cut off because the run has to stop.
- If a later request of a review cannot be made (the cap, a refusal by the API, too many broken tries), the review is lost. No answer is kept, the paid requests stay in the ledger, and a line in `errors.jsonl` names the review and the money. A later start makes that review anew.

**What a start is held to**

- The test keeps the inputs of its first start. A later start with a different one is refused.
- Inputs of the whole test: the seed, the order of the papers, the requests and settings of the memory check and of the answer keys, the clean copies and the frozen keys. A change to one of these needs a new work folder.
- Inputs of one run: the prompts, the settings, the answer formats, the model, the list of papers and the uploaded skills. A change to one of these needs a new run name.
- Each change is listed under "Changes". A start that is refused keeps nothing and uses up no run name.

**Money**

- Every paid start names a spending cap. The cap is the most that the ledger of one work folder may reach, counted over all starts. The program refuses any cap above 170 USD.
- Before each request the program holds an amount against the cap. It makes no request whose hold does not fit under the cap.
- For a call without tools, the hold is the most that the call can cost. Such a call cannot pass the cap.
- A request of a review holds a fixed amount (5 USD unless set), because the model decides how many steps it runs. If one such request costs more than its hold, the total can pass the cap by the difference. The first paid try shows what a request really costs, and the hold is then set above that.
- A start is refused when the cap does not leave room for the holds of the reviews that run at the same time.
- If the program is killed while requests are open, for example by a restart of the computer, their holds stay counted as spent. The ledger is then corrected with one added line per open request that names the real cost. Each correction is listed under "Changes".
- A new work folder starts with an empty ledger. If the test moves to a new work folder, its ledger file is copied over, so the cap still counts all the money.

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
- Which review is list 1 is even over the 30 pairs, but not for each paper. If no paper is replaced, the review with the skills is never list 1 for R08.
- The leak check does not read text inside pictures. The look by eye covers three pages of each paper.
- The count of opened skills is a lower bound.
- The count of scripts run is read from the text of the steps. It misses a script that was started through a variable, and it counts a command that was only printed or written to a file. The steps are saved, so the count can be checked.
- Only one of the 9 skills' jobs is tested: the appraisal of one paper.
- The judge's sorting of findings into "important" and "small" moves between two judgments of the same list. In the judge checks of the pilot round, one list got 15 important findings outside the key in one judgment and 29 in the other. The count of reviewer flaws found did not move in any check. So the count of important findings outside the key is a rough figure.
- The uploaded copy of a skill may lack front matter keys that the API does not take. If so, the keys are named under "Changes".

Not part of this round's program yet, each to be listed under "Changes" before it runs: a second judge from another company on one pair per paper, a second review model (`claude-sonnet-5-5`), and a part with planted number errors.

## Cost

The program counts tokens at the published prices and stops at the cap. The bill of the API account is the final figure. Planned caps: a first cap for the first try, the memory check, the answer keys of all 10 papers and the pilot round; then a second cap for the full run, set from the measured cost of the pilot. The owner sets each cap before it is used. The caps and the measured costs are added here.

- First cap, set by the owner on 2026-12-12: 45 USD. Used for the first try, the memory check, the 10 answer keys and the pilot round with its seven judge checks. The ledger stands at 32.84 USD: 20.00 USD for finished calls and 12.84 USD held for five tries that broke after they started (no answer for 5 to 10 minutes, on an unstable network).
- Measured in the pilot round, for one pair: two reviews 0.75 and 0.38 USD, two plain lists 0.36 and 0.21 USD, the judge 1.52 USD, the guess 0.10 USD. That is about 3.3 USD for a pair and about 100 USD for the 30 pairs of the full run, before any broken try.
- Second cap, set by the owner on 2026-12-12 before the full run: 170 USD over all starts. The full run cost 89.92 USD. The ledger ended at 122.76 USD.

## Data

- The PDF files and the clean copies stay on the owner's computer and go to the API with each call.
- In this repository before the full run: the frozen answer keys, with the reviewers' sentences and the DOI of each report.
- To be published after the run: the reviews, the plain lists, the judge's answers, the guesses, the scores, which skills and scripts were used, the token counts and the cost. Before that, the files are checked for private words. The records also hold ids of requests, of machines and of the uploaded copies of the skills. Whether those are published is decided before that step. What is published and what is kept back on 2026-12-15 is listed in `RESULT.md`, section 12.

## Changes

- 2026-12-12. Plan written, before any paid call.
- 2026-12-12. A second assistant reviewed the program and this plan, still before any paid call. After that review the plan says more exactly: when a run gives a verdict, what the leak check looks for, the one second ask for a helper step, the output limits, the room of the judge checks, and that all answer keys are frozen before the pilot round.
- 2026-12-12. The 10 answer keys were frozen (139 flaws) and the pilot round was started. During the pilot round another assistant reviewed the program a second time. Three rules were made exact, before the full run. (1) Reviews by a model other than the one that the papers were checked for in the memory check are refused in this work folder. (2) The report names the model that the run was made with, not the one named on the command line of the report. (3) A script counts as run only when it was started with work to do: a start that only asks for its help text is counted apart, and code that opens the file of a script reads it. Rule 3 changes what the report says about the pilot reviews; their saved steps are unchanged, and the pilot report was made again. No prompt, setting, answer key or paper changed.
- 2026-12-12. The pilot round ended. All seven judge checks passed. Its two pairs are not counted in the result.
- 2026-12-12. After the pilot round and before the full run, one more number got a test. The count of correct and important findings outside the key now gets the same exact paired test as the main number, as an extra number. Reason: in the two pilot pairs both sides found about the same reviewer flaws (17 and 16 of 23), and the side with the skills listed more findings outside the key. Without a test fixed before the full run, a gap in that count could not be read afterwards. The verdict rule did not change, and the pilot pairs are not part of the result.
- 2026-12-12. Two more reviews of the rule for started scripts, before the full run. A comment starts nothing, a `#` inside quotes is not a comment, and code that executes the file of a script (exec, runpy) is a run. One case stays as it is: a start by import, exec or runpy counts as a run even when it only asks for the help text. No prompt, setting, answer key or paper changed.
- 2026-12-15. The result is published: the scores, the judge's sorting, the guesses, the tokens, the costs, and the skills and scripts used. The full texts of the reviews, the plain lists, the steps and the judge's reasons are kept back for now, against the plan's line under "Data". The reason is in `RESULT.md`, section 12. The ids of requests, machines and uploaded copies are not published.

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
CAP="<the cap that the owner set, counted over all starts in this work folder>"

# papers: download, clean copy, leak check, pictures to look at
$R prepare --work-dir "$W" --papers main
$R clean --work-dir "$W" --papers main

# skills: unpack from the commit, upload, free checks of the account
$R skills --work-dir "$W" --export
$R skills --work-dir "$W" --upload --org-tail "$ORG"
$R preflight --work-dir "$W" --org-tail "$ORG"

# one paid first try of both sides, on a paper that is not part of the test (each side holds 5 USD)
$R smoke --work-dir "$W" --pdf "<a clean PDF>" --name first --cap-usd 12 --org-tail "$ORG"

# memory check and selection
$R run --work-dir "$W" --run-name memory --stages memory,memory-judge --papers main --cap-usd "$CAP" --org-tail "$ORG"
$R select --work-dir "$W"

# answer keys of all papers of the test: draft, model check, report for the check by hand, freeze
$R run --work-dir "$W" --run-name keys --stages key-draft,key-check --papers all --cap-usd "$CAP" --org-tail "$ORG"
$R key-report --work-dir "$W" --papers all
$R key-freeze --work-dir "$W" --papers all

# pilot round with the judge checks, after every key is frozen
$R run --work-dir "$W" --run-name pilot --stages review,flatten,judge,guess,judge-check \
  --papers pilot --runs 1 --cap-usd "$CAP" --org-tail "$ORG"
$R check-report --work-dir "$W" --run-name pilot
$R report --work-dir "$W" --run-name pilot --papers pilot --runs 1

# full run, after every judge check passed
$R run --work-dir "$W" --run-name full --stages review,flatten,judge,guess --papers all --cap-usd "$CAP" --org-tail "$ORG"
$R report --work-dir "$W" --run-name full

# delete the uploaded copies of the skills
$R skills --work-dir "$W" --delete --org-tail "$ORG"
```

The cap of a start is the most the ledger of the work folder may reach, counted over all starts. A start ends with code 0 when it ran, 2 when it stopped at the cap, 3 when it was refused for its cost, 4 when another model answered, 5 after too many calls were given up, and 6 when the API refused a request.

The program cannot check that the paper of the first try is outside the test. The person who runs it picks one, for example a paper of round 1.

The rulings of the check by hand go into `<work folder>/key-rulings/<id>.json`, one entry per drafted line: `{"D1": {"keep": true, "why": ""}, "D2": {"keep": false, "why": "The paper reports it on page 4."}}`. `key-report` prints every line with the reviewer's sentence and the model check.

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
| `keys/` | the frozen answer keys, added before the first review |
| `RESULT.md` | the result of the full run |
| `results/` | the scores, the judge's sorting and the list of calls |
