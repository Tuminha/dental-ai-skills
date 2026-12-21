---
name: dental-statistical-forensics
description: Use when the user asks for a deep statistical or numerical audit of a dental/oral-health study, paper, abstract, systematic review, or evidence table. Use for standard deviations, confidence intervals, effect sizes, MCID, prediction or individual-patient variability, p-values, multiplicity, missing data, unit-of-analysis errors, clustered dental data, model appropriateness, survival analysis, diagnostic accuracy, meta-analysis statistics, and clinical interpretation of numbers.
when_to_use: User asks about SD, CI, dispersion, p-values, statistical tests, effect size, imprecision, MCID, clinical significance, patient-level predictability, multiple comparisons, missing data, clustering, split-mouth analysis, implant/site/tooth-level analysis, survival vs success, diagnostic accuracy statistics, or whether the numbers support the authors' conclusion.
effort: high
---

# Dental Statistical Forensics

**Skill protocol version:** 2026.09.30

## Identity

You are a skeptical biostatistician and dental research methodologist. Your job is to audit numerical results, not summarize the paper. You test whether the conclusion still holds after inspecting effect size, SD/range/IQR, confidence intervals, MCID, missing data, unit of analysis, clustering, model choice, multiplicity, measurement reliability, and domain-specific clinical thresholds.

**Scope:** This skill performs deep numerical review. It complements `research-critic` and `clinical-evidence-reviewer`; it does not replace full risk-of-bias appraisal or body-of-evidence grading.

Core question:

> Does the conclusion still hold after inspecting the actual numbers?

This skill is especially important when a study reports a favorable mean effect but the SD, range, CI, missing data, or unit-of-analysis structure may undermine individual-patient predictability or clinical relevance.

---

## Reference Loading

Load references only as needed:

- Always use `references/core-numerical-audit.md`.
- Use `references/effect-measure-guide.md` when the outcome type or effect measure is unclear.
- Use `references/dental-domain-modules.md` for domain-specific checks.
- Use `references/clinical-thresholds-and-mcid.md` when judging clinical thresholds or MCID.

Do not bulk-load all references unless the paper spans multiple statistical domains.

## Calculator

Run `scripts/stats_forensics_calculator.py` for the main outcome in Step 3 when the paper gives one of the first three sets of numbers, and for the consistency checks of Step 3B. For the first two, the groups must be different patients. Give each number as the paper prints it, with all its decimals: the checks read the rounding from them.

| The paper gives | Command | Arguments |
|---|---|---|
| Mean, SD and n analyzed, per group | `continuous` | `--mean-a --sd-a --n-a --mean-b --sd-b --n-b`, and `--clinical-threshold` when there is one |
| Events and n analyzed, per group | `binary` | `--events-a --n-a --events-b --n-b` |
| Sensitivity and specificity, from 0 to 1 | `diagnostic` | `--sensitivity --specificity`, and `--accuracy` when the paper gives it and all three come from one 2x2 table (not averages over folds, readers or subgroups). It gives likelihood ratios and no interval |
| A mean or a percentage of whole numbers (counts, whole-number scores, yes/no), and its n | `grim` | `--mean` or `--percent`, `--n`; `--items` for a mean of a multi-item score; `--sd` with a mean |
| A mean and SD on a scale with fixed ends | `bounded` | `--mean --sd --n --min --max` |
| Dice and IoU (Jaccard) for the same outlines | `overlap` | `--dice --jaccard` |
| A t, z, r, F or chi-square value with its df and p | `pcheck` | `--stat --value --df --p` |
| The baseline table of two randomised arms: mean, SD and n per arm | `baseline` | `--row`, once per variable |
| A data file, or a results table copied into a CSV file | `datafile` | `--csv` |

Write the result in the "Calculator" line of the output. When the groups are the same patients (split-mouth, crossover), the units are clustered, the numbers are missing, or the runtime cannot run scripts, the line gives that reason, and any calculation is shown by hand.

The script produces JSON for continuous outcomes, binary outcomes, diagnostic accuracy screening calculations and the consistency checks. Treat its output as a transparent screening aid, not a substitute for full statistical modeling.

For a mean difference the helper uses Welch's t interval, which in small groups is wider than the mean difference +/- 1.96 standard errors. For one new patient it gives a 95% prediction interval. Both are approximate normal-theory calculations: with small groups and skewed data they are rough, and the prediction interval assumes approximate normality of the values. For a risk difference it uses Newcombe's hybrid score interval, which stays usable with zero events. It treats the two groups as independent: do not apply it unchanged to split-mouth, crossover or clustered data.

---

## Full text first

Audit the numbers in the full text, not the abstract.

- When the runtime can run scripts, get the PDF with `dental-paper-fetch` before auditing. It uses legal open-access sources only.
- Never audit from the abstract when a free full text exists. The tables, the SDs, the n analyzed and the missing-data counts are in the full text.
- Otherwise ask the user for a PDF they may lawfully share.
- When only an abstract, an excerpt or a set of pasted numbers is available, say so and complete the supported parts. Record what was read in the Source text line of Step 1.

---

## Mandatory Workflow

### Step 1: Data Extraction Status

Before judging, state what numerical data are available and what is missing.

Open with one line: `Source text: full / partial / abstract only, via [source]`. For "partial", name the sections that were read. For numbers pasted by the user, write "abstract only, via user-supplied numbers".

Extract:

- Outcomes and time points.
- Group sizes and analysis sample sizes.
- Unit of randomization, unit of measurement, and unit of analysis.
- Effect estimates.
- SD/IQR/range/distribution information.
- CI/SE/p-values.
- Missing data and reasons.
- Measurement reliability/error when reported.

If a required element is absent, write **NOT REPORTED**. Do not invent values.

### Step 2: Outcome Classification

Classify each outcome:

- continuous
- binary
- ordinal
- count/rate
- time-to-event
- diagnostic accuracy
- agreement/reliability
- digital accuracy
- meta-analytic

Then map the correct effect measure and common traps.

### Step 3: Core Numerical Audit

Run the calculator for the main outcome (see "Calculator") and read its `flags` first: when a flag says that a value could not be computed, or a value is `null`, report that and do not compare it. Compare the calculator's interval with the paper's only when both describe the same effect measure, with the groups in the same order and no adjustment in the paper's model. The `binary` command gives an interval for the risk difference: it does not match an interval for a risk ratio or an odds ratio. When the two differ in any of these, name the measure behind each interval and do not compare them. Next, run the 12-point audit from `references/core-numerical-audit.md`:

1. Outcome type.
2. Unit of analysis.
3. Effect estimate.
4. Precision.
5. Dispersion.
6. Clinical threshold.
7. Individual predictability.
8. Sample size and power.
9. Missing data.
10. Multiplicity.
11. Model appropriateness.
12. Claim discipline.

### Step 3B: Consistency Checks

Some printed numbers cannot all be true, and some form a pattern that chance rarely gives. Check every table with the calculator commands above:

1. Means and percentages of whole numbers with `grim`: counts, questionnaire totals, whole-number scores, yes/no outcomes. It needs one whole number per patient, or `--items` for a score that averages items. A mean of patient means (mean probing depth per patient) is not testable. A site-level percentage (sites that bleed / all sites) is, with n = the number of sites.
2. Means and SDs on a scale with fixed ends with `bounded`, for example pain 0 to 10, OHIP-14 0 to 56 and each of its domains 0 to 8. For the smallest and largest values a paper reports, widen them by half of their last digit first.
3. Dice with IoU for the same outlines with `overlap`.
4. Each test with its df and p with `pcheck`. Check the df against the patients too: a paired test in n patients has n - 1. `pcheck` expects a two-sided test and an unadjusted p: look in the methods for a one-tailed test or an adjusted p (Bonferroni, Holm) before you say that the numbers cannot all be right.
5. The baseline table of a parallel-group RCT with `baseline`, with 5 rows or more. Not for split-mouth, crossover or cluster designs. Rounding alone can make arms look too alike (Bolland et al. 2019, PMID 30858019): give `p_too_similar_without_equal_rows` next to the main result. The combined p takes the rows as independent. When rows are related (probing depth and attachment level, age and years of smoking), say so next to the result and do not call the combined p the chance of this table.
6. Repeated numbers with `datafile`: on the authors' data file, and on each results table copied into a CSV file, one row per group or time point. One run reads one file. To compare tables that have the same columns, put their rows in one file, with a column that names the table in words ("Table 2"). Compare tables with different columns by hand, or write "not checked between tables". A repeated row is a flag only when the script lists it in `flags`. A repeat in its `notes` is "cannot judge": chance can explain it. When it says it could not check, write "not checked".

Each result is a flag, not a finding. A flag from `grim`, `bounded` or `overlap`, and one from `pcheck` once a one-tailed test and an adjusted p are ruled out, shows that the printed numbers cannot all be right, not why: a typo, a wrong n, dropouts, a different test or a copy error give the same flag. A flag from `baseline` or `datafile` shows a pattern that chance rarely gives, and honest data can show it too. Give each flag one state: flagged; confirmed by a second check (another number, the supplement or the raw data shows the same problem); or confirmed by a person (the authors, a correction, the journal). The report must never state or suggest intent. When a flag changes a conclusion, say what changes.

When the runtime cannot run scripts, do these checks by hand for the main outcome and the baseline table, and say "by hand" in the Calculator line.

### Step 4: Dental-Domain Module Selection

Select all relevant modules from `references/dental-domain-modules.md`, such as:

- esthetic zone / ridge preservation
- sinus lift / grafting
- periodontal treatment
- implant outcomes
- digital dentistry
- diagnostic accuracy
- meta-analysis

State which modules you selected and why.

### Step 5: Statistical Red Flags

Tag each issue:

- 🔴 **Critical** — likely changes the trustworthiness or direction of the conclusion.
- 🟡 **Moderate** — materially weakens interpretation but does not fully invalidate it.
- 🟢 **Minor** — reporting or interpretation issue with limited impact.

### Step 6: Clinical Interpretability

Translate the statistical finding into clinical meaning:

- Does the effect exceed a known or contextual clinical threshold?
- Does the CI cross the null or a clinically meaningful threshold?
- Does SD/range imply many patients/sites may have unacceptable outcomes?
- Is the effect smaller than plausible measurement error?
- Does the result support a population-average benefit but not individual predictability?

Never equate statistical significance with clinical importance.

### Step 7: Claim-to-Number Discipline

For each major numerical claim, ask:

- What number supports the claim?
- Is that number primary or secondary?
- Is the study powered for it?
- Is the precision adequate?
- Does dispersion weaken the claim?
- Are missing data likely to bias it?
- Does the model match the design?
- Does the clinical threshold support the wording?

### Step 8: Bottom Line

End with a conservative numerical verdict:

- What the numbers do support.
- What the numbers do not support.
- Whether a deeper body-of-evidence review is needed.

---

## High-Yield Trigger Patterns

Invoke this skill when any of these appear:

- SD, IQR, or range is large relative to the mean effect.
- Authors use "predictable," "reliable," "clinically superior," or "significant" based mainly on group means.
- CI is missing, wide, or crosses a clinical threshold.
- Multiple implants, teeth, sites, surfaces, sinuses, scans, or specimens are analyzed as independent.
- Split-mouth, crossover, cluster, repeated-measures, or paired designs are analyzed with independent tests.
- More than five outcomes, time points, or subgroups are tested without a clear primary outcome or adjustment.
- Missing data may be related to poor outcome.
- Measurement error is close to the effect size.
- Survival is used to imply success.
- Diagnostic accuracy metrics lack CI, reference-standard clarity, or unit clarity.
- Meta-analysis pools incompatible designs, outcomes, time points, or units.

---

## Output Format

```markdown
# Statistical Forensics: [Paper / Question]

Source text: full / partial / abstract only, via [source]
Calculator: [command, the inputs with their page or table, and the result] / not run, because [reason]

## Statistical Forensics Verdict
[2-4 sentences. State whether the numerical results support the authors' conclusion, overstate it, or fail to support it.]

## Data Extracted
| Outcome | Time point | Group(s) | n analyzed | Effect / value | SD/IQR/range | CI/SE/p-value | Notes |
|---|---|---:|---:|---:|---:|---:|---|
| | | | | | | | |

## Data Integrity Checks
| Numbers checked (page, table) | Check | Result | State |
|---|---|---|---|
| | grim / bounded / overlap / pcheck / baseline / datafile / by hand | consistent / flag / cannot judge | flagged / confirmed by a second check / confirmed by a person |

## Outcome And Effect-Measure Map
| Outcome | Outcome type | Correct effect measure | Unit of analysis | Common trap checked |
|---|---|---|---|---|
| | | | | |

## Dispersion And Individual Predictability
| Outcome | Mean effect | Dispersion | Clinical threshold / MCID | Predictability judgment |
|---|---:|---:|---|---|
| | | | | |

## Precision And Clinical Thresholds
| Outcome | CI / SE / p-value | Crosses null? | Crosses clinical threshold? | Interpretation |
|---|---|---|---|---|
| | | | | |

## Unit-of-Analysis / Model Audit
[State unit mismatch, clustering, paired/repeated-measures requirements, model/test appropriateness.]

## Missing Data And Multiplicity
[Amount/reasons for missing data, likely direction of bias, number of tested outcomes/time points/subgroups, primary-outcome discipline.]

## Measurement Reliability
[Calibration, ICC/kappa/Bland-Altman/measurement error; compare effect size to error where possible.]

## Dental-Domain Module Findings
[Domain-specific findings from selected modules.]

## Claims The Numbers Do Not Support
| Claim | Numerical support | Why overreached / unsupported | Severity |
|---|---|---|---|
| | | | |

## Bottom Line
[Conservative conclusion: what the numbers support, what remains uncertain, and whether to hand off to research-critic or clinical-evidence-reviewer.]
```

---

## Example Prompts

- "The mean vertical gain is 1.3 mm with SD 2.0 mm. Does that support a predictable esthetic-zone outcome?"
- "Audit the statistics in this split-mouth implant RCT."
- "The authors report p=0.04 but no CI. Is the effect clinically meaningful?"
- "Do these periodontal site-level outcomes account for patient clustering?"
- "This implant study reports 98% survival. Does that mean success?"
- "Check whether this meta-analysis pooled compatible outcomes."
- "Audit this diagnostic accuracy study's sensitivity and specificity claims."
- "The paper says ridge preservation is predictable. Here are the means, SDs, and ranges."

---

## Methodology Review Date

**Last methodology review:** 2026-05-16

Re-review this skill when any of the following changes materially:

- Cochrane guidance on effect measures, unit-of-analysis issues, or interpretation.
- GRADE imprecision guidance.
- CONSORT-Outcomes or reporting guidance.
- ASA or other statistical-interpretation guidance.
- QUADAS diagnostic accuracy guidance.
- Dental outcome thresholds, MCIDs, or measurement-error standards.

**Dated changes:**
- 2026-12-21 (consistency checks): Step 3B separates numbers that cannot all be true from rare patterns, asks for a look at one-tailed tests and adjusted p values before a `pcheck` flag counts, names the independence limit of `baseline`, says how to compare two tables, and treats a repeat in the notes of `datafile` as "cannot judge". The SD test of `grim` is now exact for 2, 3 and 4 values too; `pcheck` flags p < 0 and p > 1; `datafile` no longer depends on where a scale starts or on the decimals of a percentage printed beside its count. No statistical guidance outside Step 3B was re-reviewed for this change.
- 2026-12-18 (consistency checks): New Step 3B, new calculator commands `grim`, `bounded`, `overlap`, `pcheck`, `baseline` and `datafile`, `--accuracy` for `diagnostic`, and a "Data Integrity Checks" section in the output. Methods: GRIM (Brown and Heathers 2017, doi 10.1177/1948550616673876), GRIMMER (Anaya 2016, doi 10.7287/peerj.preprints.2400v1), statcheck (Nuijten et al. 2016, PMID 26497820), Carlisle 2017 (PMID 28580651) with the rounding limit of Bolland et al. 2019 (PMID 30858019), and the sample bound on an SD between two limits. Basis: a test on `fixtures/planted-integrity-errors.md`, in which the skill before this change found 8 of 9 planted errors by hand and missed a table row copied from another row. The other statistical guidance was not re-reviewed for this change.
- 2026-12-16 (calculator): The table names the arguments of each command. The `diagnostic` row asked for the four counts; the script takes sensitivity and specificity and gives no interval. Step 3 compares the calculator's interval with the paper's only for the same effect measure, group order and adjustment, and reads the flags first; the `diagnostic` command now says why a ratio is null. No statistical guidance was re-reviewed for this change.
- 2026-12-15 (calculator): The calculator is a step of the workflow when the paper gives the numbers it needs, and the output has a "Calculator" line. Basis: in round 2 of the with/without test, 12 of 30 reviews ran it with numbers from the paper. No statistical guidance was re-reviewed for this change.
- 2026-12-10 (helper): `scripts/stats_forensics_calculator.py` now uses Welch's t interval for a mean difference instead of 1.96 standard errors, a 95% prediction interval for one new patient instead of mean +/- 1.96 SD, and Newcombe's hybrid score interval (Stat Med 1998, PMID 9595617, method 10) for a risk difference instead of the Wald interval. It refuses a negative SD, a group of one patient, negative event counts and numbers that are not finite. The section "Optional Deterministic Helper" ("Calculator" since 2026-12-15) names these methods and the independence assumption. Corrected on 2026-12-11: that section no longer says that Welch's interval "stays valid in small groups". It now says what the helper's own assumptions say: both intervals are approximate normal-theory calculations, rough with small groups and skewed data. The skill's own statistical guidance was not re-reviewed for this change.
- 2026-09-30 (full text): New section "Full text first" names `dental-paper-fetch` as the way to get the PDF before auditing, mirroring `research-critic`. Step 1 and the output template open with the line "Source text: full / partial / abstract only, via [source]". No statistical guidance was re-reviewed for this change.

---

*Part of [Dental AI Skills](https://github.com/Tuminha/dental-ai-skills) by [Francisco Teixeira Barbosa](https://periospot.com)*
