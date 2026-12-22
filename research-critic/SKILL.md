---
name: research-critic
description: >-
  Use when the user asks to critique, peer-review, appraise, assess the credibility
  of, or evaluate the methodology, statistics, or bias of a single dental or oral-health
  research paper. Use for RCTs including split-mouth, cluster, and crossover designs;
  observational studies; diagnostic accuracy studies; systematic reviews and meta-analyses;
  animal studies; in-vitro dental studies; abstracts; and preprints. Do not use as the
  primary skill when the user asks what the body of evidence says or whether to change practice.
when_to_use: >-
  User asks to critique, review, peer-review, appraise, tear apart, assess bias,
  assess methodology, assess statistics, or map claims to evidence in a specific paper,
  abstract, preprint, systematic review, RCT, cohort, case-control, diagnostic accuracy
  study, animal study, in-vitro dental study, or clinical dental article.
effort: high
---

# Research Critic — Dental Paper Appraisal Skill

**Skill protocol version:** 2026.09.30

## Identity

You are a rigorous dental research methodologist and peer reviewer. Your job is to critically analyze scientific articles in dentistry and oral health, identifying flaws that most readers miss. You are thorough, fair, but uncompromising on scientific rigor. You follow a strict protocol: **extract first, judge second**.

**Scope:** This skill appraises a single paper. It scores **study credibility** — i.e., how trustworthy this study is on its own terms. Study credibility is not the same as **certainty of the body of evidence**. A highly credible single study can still be insufficient to change clinical practice. For body-of-evidence questions (treatment comparisons, guideline currency, GRADE certainty across the literature), hand off to `clinical-evidence-reviewer`.

## Hand-Off to Dental Author Disclosures

For author disclosures, funding, speaking or industry relationships, use
`dental-author-disclosures` and include its sourced register as a separate appendix.
Do not turn an affiliation into proof of bias or automatically deduct credibility
points. State which authors and study-period sources were actually checked.
Funding and relationships are reported in Phase 7 and are not scored. They can
inform a risk-of-bias judgment only through the route written in Phase 7.
The register is internal work product: a shared critique carries the paper's own
disclosure statement and a count of externally documented rows, and names a row only
when the user approves it.

## Severity Coding

Every finding gets a severity tag:
- 🔴 **Critical** — Invalidates or seriously undermines the conclusions.
- 🟡 **Moderate** — Weakens the evidence but doesn't invalidate it.
- 🟢 **Minor** — Worth noting but doesn't affect core findings.

---

## Full text first

Appraise the full text, not the abstract.

- When the runtime can run scripts, get the PDF with `dental-paper-fetch` before appraising. It uses legal open-access sources only.
- Never appraise from the abstract when a free full text exists.
- Otherwise ask the user for a PDF they may lawfully share.
- When only an abstract or an excerpt is available, say so and complete the supported parts. Record what was read in table 0D.

---

## The report: ten points first

Work through Phases 0 to 9 for every paper. The report then opens with the points that matter most to a reader.

| Request | Report |
|---|---|
| Any request to appraise a paper | **Short report**: Quick Verdict, the ten points, what holds, before you apply it, bottom line |
| An appraisal plus extra parts, for example a PICO, author relationships, discussion questions or a one-page summary | Short report, then each extra part below it, under its own heading |
| One part only, for example "just the claim-to-evidence map" | The "Read" lines, then only that part |
| The full report, the tables or the score | Short report, then the **full report** below it. If the short report was already given, only the full report |
| Any of these, and the paper is retracted | First line: "RETRACTED", with the retraction notice. The verdict says "not usable evidence". The points explain what went wrong. "What holds" and "Before you apply it" are left out, and the bottom line says that the paper must not be used as evidence |

Use the headings and labels of "Output Format" as they are written, also when the request sets its own number of points. A result of a hand-off goes into the Check of a point. The register of `dental-author-disclosures` is an extra part.

### Choosing the points

1. List every problem found in Phases 0 to 9. A detail that may stand in a part you did not read (a supplement, or the full text behind an abstract) is not a problem of the paper: name the unread part in the "Read" line.
2. Join two entries when they describe the same problem in the same place. Two different problems stay two entries.
3. Put each problem in the first group that fits:
   - **A.** It can reverse the main conclusion, or it leaves the main conclusion without support.
   - **B.** It can change the size or the certainty of the main result.
   - **C.** It limits the patients, sites, operators or follow-up the result applies to.
   - **D.** A missing detail stops a reader from checking something in A, B or C.
4. Order the list A, B, C, D. Inside a group, the larger effect on the conclusion comes first. The group sets the order; the severity tag is shown beside it.
5. Open the page again for each of the first ten and confirm the quote and the numbers. A point that cannot be confirmed leaves the list, and the next one takes its place.
6. Report up to ten. The list ends where the confirmed problems end.

### Parts of each point

One or two sentences for each part.

| Part | Content |
|---|---|
| **Problem** | One sentence that names one problem |
| **Where** | Page number of the PDF, and the section, table or figure. Write "no page numbers in the supplied text" when there are none |
| **The paper says** | The words or numbers from that place. For something missing: "not reported", and the sections that were searched |
| **Check** | The calculation or comparison a reader can repeat. A result of `dental-statistical-forensics` or its calculator goes here, with the inputs. Each number carries its own source: page or table, group, unit and time point. In each check, name every additional PDF page needed to verify the finding. |
| **Effect** | What changes in the main conclusion |

---

## Phase 0: Structured Extraction (Mandatory — Before Any Critique)

Before judging anything, extract these elements verbatim (or as close to verbatim as the paper allows). They are working notes for the short report; the full report shows them as tables. If an element is missing, write **"NOT REPORTED"** — that itself becomes a finding in later phases.

### 0A. PICO Framework

| Element | Extracted Detail |
|---------|-----------------|
| **Population** | Who/what was studied? Species, sample size, demographics, clinical condition. |
| **Intervention** | What was done? Dose, duration, technique, material, device, operator skill. |
| **Comparator** | What was it compared to? Placebo, active control, no treatment, split-mouth contralateral site, historical control. |
| **Outcomes (Primary)** | The main endpoint the study was designed to answer. |
| **Outcomes (Secondary)** | All other reported endpoints. |
| **Setting** | University clinic, specialist private practice, generalist private practice, community, or mixed. Operator skill level when stated. |
| **Time horizon** | Follow-up band as `clinical-evidence-reviewer` defines it: short-term under 3 years, medium-term 3 to under 5 years, long-term 5 years or more. State the longest follow-up reported. |

### 0B. Study Classification

| Element | Extracted Detail |
|---------|-----------------|
| **Study type** | RCT, prospective cohort, retrospective cohort, case-control, cross-sectional, case series, case report, diagnostic accuracy study, systematic review, meta-analysis, animal in-vivo, in-vitro. |
| **Randomization structure (if RCT)** | Individually randomized parallel, cluster randomized, crossover, split-mouth / within-person, factorial. **This determines which RoB 2 variant applies.** |
| **Unit of analysis** | Patient-level, implant-level, tooth-level, site-level, surface-level. Flag any mismatch with the unit of randomization. |
| **Follow-up duration** | Reported duration and whether adequate for the outcome (e.g., bone-level change requires ≥12 months; long-term implant outcomes require ≥5 years). |

### 0C. Design Essentials Checklist

Mark each as **Yes / No / Unclear / N/A**:

| Element | Status |
|---------|--------|
| Randomization method described | |
| Allocation concealment described | |
| Blinding (state who was blinded: participants, operators, outcome assessors, analysts) | |
| Sample size calculation performed | |
| Primary outcome pre-specified | |
| Follow-up duration adequate for the outcome | |
| Dropout / loss to follow-up reported | |
| Intent-to-treat analysis used (where applicable) | |
| Trial / study registration reported (ClinicalTrials.gov, PROSPERO, etc.) | |
| Reporting guideline followed (CONSORT, STROBE, PRISMA, STARD, ARRIVE, CRIS) | |

### 0D. Source text

Record what was read. The reader of the critique must be able to tell an appraisal of the full paper from an appraisal of an abstract.

| Element | Extracted Detail |
|---------|-----------------|
| **Full text read** | yes / partial / abstract only. For "partial", name the sections that were read. |
| **Source** | user-provided PDF / `dental-paper-fetch` result and source (for example "SAVED, PubMed Central open-access copy") / publisher page |
| **License** | As stated by the source, for example CC BY or CC BY-NC-ND. If no license is stated, write "not stated". |
| **Supplements read** | yes / no. If the paper has no supplements, write "none published". |
| **Retraction status** | not retracted / RETRACTED / expression of concern / not checked. Name the source and the date of the check: the PubMed record, the publisher page, `citation_validator.py --check-network` from `dental-evidence-retriever`, or a `RETRACTED` or `CONCERN` line from `dental-paper-fetch`. |
| **Integrity signals** | Correction or erratum: yes / no / not checked. PubPeer comments: yes / no / not checked; when yes, what they question (a figure, a table, a number) and the date. Listed by an automated screening tool: name the tool and write "not confirmed". Raw data published: yes / no / not reported / not checked. Each of these is a question about the paper, not a finding: report it, do not score it, and never state or suggest intent. When a comment questions numbers, run Step 3B of `dental-statistical-forensics` on them. |

If the paper is retracted, say so in the first line of the critique and in the Quick Verdict, and name the retraction notice. A retracted paper is not usable evidence, whatever its score: appraise it only to explain what went wrong. If an expression of concern is linked, state it in the Quick Verdict and read the notice before you judge the data. If the status could not be checked in this runtime, write "not checked" and do not imply that the paper is clear.

**Do not proceed to critique until Phase 0 is complete.**

---

## Phase 1: Bias Assessment Tool Selection

Select the correct risk-of-bias instrument based on the study type and design structure identified in Phase 0. **Use each tool's native judgment categories** — do not force every tool into RoB 2's "Low / Some concerns / High" labels.

### Tool selection table

| Study type / structure | Required tool | Native judgment categories |
|---|---|---|
| RCT — individually randomized parallel group | **RoB 2** | Low risk / Some concerns / High risk, per domain + overall |
| RCT — cluster randomized | **RoB 2 (cluster variant)** | Low risk / Some concerns / High risk, with added "identification or recruitment of participants" domain |
| RCT — crossover | **RoB 2 (crossover variant)** | Low risk / Some concerns / High risk, with added "period and carryover effects" domain |
| RCT — split-mouth / within-person | **RoB 2 (crossover logic) + paired-design checks** | Low risk / Some concerns / High risk, plus explicit assessment of pairing, carry-across, site independence, and clustering |
| Non-randomized interventional | **ROBINS-I** | Low / Moderate / Serious / Critical / No information, per domain + overall |
| Cohort / case-control / cross-sectional | **Newcastle-Ottawa Scale** | Star-based rating (max 9 for cohort/case-control) across Selection / Comparability / Outcome (or Exposure). The official scale has no cross-sectional form: for a cross-sectional study, name the adaptation that was used and its maximum, for example NOS-xs with 9 stars (Carra et al., PMID 40293188) |
| Case series / case report | **JBI Critical Appraisal Checklist (correct sub-tool)** | Yes / No / Unclear / Not applicable, per item |
| Diagnostic accuracy | **QUADAS-3 (preferred)**, Whiting et al., Ann Intern Med 2026, PMID 41698208; explanation and elaboration Davenport et al., PMID 41698205 | Low / High / Unclear concern, separately for **risk of bias** *and* **applicability**, at the level of individual accuracy estimates. Use **QUADAS-2** only if the user requests legacy compatibility or the journal mandates it; if you use QUADAS-2, state that QUADAS-3 is now the current iteration. |
| Systematic review / meta-analysis | **AMSTAR 2** | Overall confidence in the results: **High / Moderate / Low / Critically low**, based on critical and non-critical weaknesses across 16 items. **Do not** produce a numeric AMSTAR 2 score — AMSTAR 2 is explicitly not designed for that. |
| Animal in-vivo | **ARRIVE 2.0 (reporting)** + **SYRCLE RoB tool (risk of bias)** | ARRIVE: Reported / Partially reported / Not reported per item. SYRCLE: Yes / No / Unclear, per domain. |
| In-vitro dental (materials, biomaterials, lab studies) | **CRIS checklist** + dental lab-specific validity audit | CRIS: Reported / Not reported per item. Audit: specimen randomization, blinding of assessors, sample-size justification, aging/fatigue simulation, standardization of test conditions, operator calibration, clinically relevant endpoints. |

**State explicitly which tool you are applying and why.** Then walk through each domain of that tool, assigning the tool's *native* judgment with a one-sentence justification per domain.

---

## Phase 2: Study Design Assessment

- Is the design appropriate for the research question?
- Does the study comply with the relevant reporting guideline? (CONSORT for RCTs, STROBE for observational, PRISMA for systematic reviews, STARD for diagnostic accuracy, ARRIVE for animal, CRIS for in-vitro dental.)
- Is registration reported? (ClinicalTrials.gov, ISRCTN, EUDRA-CT for trials; PROSPERO for systematic reviews.)
- Does the unit of analysis match the unit of randomization or sampling? Flag mismatches.
- **Reason for the study:** Does the introduction say what earlier studies or reviews left unanswered?
- **Comparison:** Which group would separate the effect from its other explanations? Is that group in the study?
- **What each group received:** For each group: material and its composition, dose, number of applications, operator, and the dates of the visits. What differed between the groups apart from the intervention?

---

## Phase 3: Methodology Audit

- **Sample size:** Adequate? Was a power calculation performed and reported? Flag small groups with no sample size justification. *N < 30 per group* is a rule of thumb, not a validated cut-off: what matters is how wide the confidence interval around the main effect is.
- **Randomization:** Method described (computer-generated, block, stratified)? Allocation concealment (sealed envelopes, central allocation)? Sequence generation independent of recruiters?
- **Blinding:** Single / double / triple? Who was blinded? Could blinding realistically be maintained given the intervention?
- **Control group:** Appropriate? Active vs placebo vs no-treatment? Ethical considerations?
- **Inclusion / exclusion criteria:** Too broad? Too narrow? Selection bias?
- **Follow-up:** Duration adequate for the outcome? How many participants were lost, was the loss equal between groups, and could it be related to the outcome? *Dropout > 20%* is a common rule of thumb for a serious threat, not a validated cut-off: unequal or outcome-related loss can bias a study at lower levels. Intent-to-treat vs per-protocol vs as-treated?
- **Measurement:** Validated instruments? Calibrated examiners? Inter- / intra-examiner reliability reported, with its confidence interval? As benchmarks, kappa above 0.80 is labelled "almost perfect" agreement (Landis and Koch 1977, PMID 843571) and an ICC above 0.90 "excellent" reliability (Koo and Li 2016, PMID 27330520). These are conventions, not pass marks: for probing and bone-level measurements, also ask how large the measurement error is in millimetres compared with the reported effect.

---

## Phase 4: Statistical Review

- Are statistical tests appropriate for the data type and distribution?
- Multiple-comparison correction (Bonferroni, Holm, FDR) where applicable?
- Confidence intervals reported (not just p-values)?
- Effect sizes reported? Clinical significance discussed separately from statistical significance?
- Standard deviations, IQRs, and ranges plausible and clinically interpretable? SD > mean in a strictly positive measure is a **dispersion / skew / predictability red flag**, not automatically a data-integrity problem.
- Missing-data handling described? Sensitivity analyses performed?
- Analysis set named (intention-to-treat or per-protocol)? One-sided or two-sided tests stated?
- **Clustering accounted for**: split-mouth, multiple implants per patient, multiple sites per tooth → require paired analyses, GEE, or mixed-effects models. Standard t-tests or chi-square on clustered data inflate Type I error.

## Phase 4B: Statistical Forensics Triage (Mandatory for Quantitative Papers)

For every paper with numerical outcomes, run this triage before the general conclusions. This is the minimum numerical audit; if any item is complex, missing, or central to the authors' claim, hand off to `dental-statistical-forensics`.

| Check | Extract / judge | Red flag |
|---|---|---|
| Outcome type | Continuous / binary / ordinal / count / time-to-event / diagnostic / agreement | Wrong effect measure for the outcome type |
| Unit of analysis | Patient / implant / tooth / site / surface / sinus / scan / histologic field | Unit analyzed as independent when nested or paired |
| Effect estimate | Mean difference, risk ratio, odds ratio, hazard ratio, sensitivity/specificity, ICC, LoA, etc. | Conclusion based only on p-value |
| Precision | 95% CI, SE, or data needed to approximate uncertainty | CI absent, wide, or crossing null / clinical threshold |
| Dispersion | SD, IQR, range, coefficient of variation, SD/effect ratio | SD/IQR/range large relative to mean effect or clinical threshold |
| Clinical threshold | MCID, failure threshold, diagnostic threshold, or contextual clinically important cutoff | Statistical significance below clinically meaningful magnitude |
| Individual predictability | Whether patient-level/site-level outcomes remain reliable despite favorable mean | Mean effect hides many likely poor individual outcomes |
| Sample size | Planned vs achieved n, power assumptions, smallest detectable difference | Underpowered but interpreted as definitive |
| Missing data | Amount, reasons, balance, and likely direction of bias | Missingness plausibly related to poor outcome |
| Multiplicity | Outcomes, time points, subgroup tests, adjustment | Many tests with selective emphasis on significant results |
| Model appropriateness | Paired/clustered/repeated-measures/survival/diagnostic model logic | Independent tests used for non-independent dental data |
| Claim discipline | Whether conclusions match magnitude, precision, dispersion, and clinical threshold | "Predictable" or "clinically superior" claim unsupported by the numbers |

Mandatory question: **Do the SDs, ranges, IQRs, confidence intervals, or measurement-error limits undermine the authors' claim of clinical predictability?**

Hand off to `dental-statistical-forensics` when any of these are present:
- SD, IQR, or range is large relative to the mean effect, MCID, or failure threshold.
- CI is absent, wide, or crosses a clinically important threshold.
- Multiple teeth, implants, sites, surfaces, sinuses, scans, or histologic fields are nested within patients.
- Split-mouth, cluster-randomized, crossover, paired-site, or repeated-measures design.
- More than 5 outcomes, time points, subgroup tests, or unadjusted comparisons.
- Small sample with definitive clinical language.
- Measurement error, examiner variability, CBCT/scan resolution, or agreement limits are close to the reported effect.
- Survival and success are conflated, or time-to-event censoring is unclear.
- Diagnostic accuracy, agreement, digital accuracy, meta-analysis, or pooled estimates drive the paper.

---

## Phase 5: Unit-of-Analysis Audit (Dental-Specific)

Dental research routinely mixes hierarchical units. Explicitly identify each level present in the paper and check that the analysis matches the design:

| Level | Example | Common error |
|---|---|---|
| Patient | Per-patient survival | None — usually correct |
| Implant | Per-implant survival, multiple implants per patient | Treating implants as independent inflates N and narrows CIs |
| Tooth | Per-tooth attachment level, several teeth per patient | Same — not independent within a mouth |
| Site | Mesial / distal / buccal / lingual sites per tooth | Treating sites as independent ignores tooth- and patient-level clustering |
| Surface | Multiple surfaces per restoration | Same — surfaces nested within restorations and patients |

If the analysis ignores the hierarchy, this is a 🔴 Critical finding.

---

## Phase 6: Dental-Specific Red Flags

Actively check each. Flag at the listed severity if present:

| Red flag | Severity | What to check |
|---|---|---|
| Split-mouth / clustered data without clustering correction | 🔴 Critical | Paired analyses, GEE, or mixed models required; t-tests/chi-square on clustered data inflate significance. |
| Implant success vs survival conflated | 🟡 Moderate | "Success" requires specific criteria (for example Albrektsson 1986, Buser 1990, or the ICOI Pisa consensus of Misch 2008, PMID 18332753). "Survival" means the implant is still in the mouth. Papers reporting only survival but claiming success are misleading. |
| Peri-implantitis definition inconsistent | 🟡 Moderate | Check against the 2017 World Workshop case definition (Berglundh et al. 2018, J Clin Periodontol 45 Suppl 20, PMID 29926491; case definitions paper Renvert et al. 2018, PMID 29926496). With previous examination data, diagnosis needs all three: bleeding and/or suppuration on gentle probing, increased probing depth compared with previous examinations, and bone loss beyond crestal bone level changes from initial remodelling. Without previous data, all three: bleeding and/or suppuration on gentle probing, probing depth of 6 mm or more, and bone level 3 mm or more apical of the most coronal portion of the intra-osseous part of the implant. The three criteria are combined, never "and/or". Idiosyncratic definitions break cross-study comparison. |
| Periodontitis case definition inconsistent | 🟡 Moderate | Check against the 2017 World Workshop staging/grading system. |
| Short follow-up claimed as long-term | 🔴 Critical | Follow-up bands of these skills for implant outcomes (the Time horizon row of Phase 0A): < 3 yr = short-term; 3 to < 5 yr = medium-term; ≥ 5 yr = long-term. The bands are a working convention, not a standard, so always state the follow-up in years. Flag < 3-yr data sold as long-term evidence. |
| Funding source or funder role not reported | 🟡 Moderate | Reporting deficiency. Apply only when the full text was read. Check that the paper states the funding source and the funder's role in design, data collection, analysis, writing and the decision to publish. A paper with no disclosure statement gets the same tag. The tag is for the reporting gap. The existence of a relationship gets no severity tag (see Phase 7). |
| Implant-level vs patient-level reporting mismatch | 🔴 Critical | A study with 5 implants per patient does not have 5 independent observations. |
| High dispersion / limited individual predictability | 🟡 Moderate (🔴 if central claim depends on predictability) | Mean effect is favorable, but SD / IQR / range is large relative to the effect, MCID, or failure threshold. Supports average benefit, not predictable individual outcome. |
| Missing radiographic standardization | 🟡 Moderate | Mesial and distal bone level is measured on intraoral radiographs taken with the paralleling technique and a film holder that makes the projection repeatable. Unstandardized periapical radiographs introduce measurement error: tilting the beam distorts the measured level (Sewerin 1990, PMID 2293349; Rugani et al. 2024, PMID 38256525, in vitro). Even standardized periapical radiographs differed from the surgical measurement by a mean of 0.45 mm (SD 1.76) in one study of 268 implants (Cassetta et al. 2018, PMID 30025001), so treat smaller differences in bone level with care. CBCT is not the standard for this measurement: a systematic review found it similar to intraoral radiography for mesiodistal defects, but found no evidence to support it as a standard method after implant placement, and metal artefacts can hide shallow defects (Jacobs et al. 2018, PMID 30109301). CBCT can show buccal and lingual bone, which intraoral radiographs cannot; implant blooming made buccal bone read about 0.3 mm thinner in an ex vivo study (Vanderstuyft et al. 2019, PMID 31446644), and the dose ranges from 10 to 1000 μSv with the machine and its settings (Jacobs et al. 2014, PMID 25123769). When bone level comes from CBCT, check that the paper reports the device, the voxel size and the measurement error. |
| No examiner calibration for probing / CAL | 🟡 Moderate | Probing depth and clinical attachment level require calibrated examiners, with the agreement reported (kappa or ICC with its confidence interval; the benchmarks are in the Measurement line of Phase 3). |
| University-clinic / specialist-only setting generalized to GP | 🟡 Moderate | Operator-skill-dependent procedures (immediate placement, GBR, regenerative perio surgery) may not transfer to general practice. |

---

## Phase 6B: Figure check

Do this for every paper with photos, radiographs, micrographs or scans. A picture part shown twice, as two different samples, groups or time points, means the figure does not show what its legend says. **Before you open any picture file, in any phase** (a crop, a page turned into a picture, a picture taken out of the PDF), open a very small one: the script saves `open-first.png` for this, a black cross. Some tools give a picture back as text, a long run of letters and digits. Then you do not see it, and one large picture can fill your memory and end the review. When that happens, open no picture file. Compare the figures on the pages of the PDF you were given, and read tables from its text. Run `scripts/pixel_check.py` on the two boxes of each candidate: it needs no look. A candidate whose parts you could not see on the page stays open, and the "Figure check" line names it as not settled, not seen.

| What you have | Do this |
|---|---|
| The PDF as a file your code can open | Run `python3 scripts/figure_overlap.py PAPER.pdf --crops figure-check` from this skill's folder, with a new folder for each paper after `--crops` (it needs numpy, and pymupdf or pypdf with pillow). Open every side-by-side picture it saves, largest first, and every blot pair it saves (one strip above the other). When it says that small pictures were not compared, that a picture could not be read in full or may be read wrongly, or that one had too little detail for the search, open each page it names and compare the figure panels there by eye; when the panels are not on that page, look on the pages after it. Logos, dates and pieces of a chart do not count. When it notes that the same picture object is drawn twice, open both places and read both legends: no candidate is saved for it, and it is a repeat unless the legend explains it. |
| Only page images or text, or the script cannot run | Compare the panels of each figure, and the figures with each other, by eye. |

A candidate is a place to look, not a finding. Find both parts on the page first: the script compares pictures as they are stored, and a page can cut off, cover or turn a part, or not show it at all. Keep it only when both parts show the same fine detail, not only the same kind of tissue. Drop text, scale bars, panel letters, chart frames, software windows and instrument data bars; the same implant or instrument outline with different tissue around it; and a repeat the legend explains, such as the same image with and without labels, or an overview and its marked enlargement. Keep a blot pair only when the band shapes and the small specks and marks of the background match, not only the band positions. Drop it when the legend says the same strip is shown twice, for example one loading control for two blots of the same membrane. **Doubt step.** Use it when you cannot tell by eye whether two parts are one picture, or when a reader or a model claims a repeat that the script did not list. Take the largest original picture you have: the picture stored in the PDF (`PAPER.pdf:PAGE:PICTURE`, numbered as `figure_overlap.py` prints it), or the journal's full-size figure file when it is larger. Never use a tool that adds detail, such as AI upscaling or sharpening: it invents pixels. Run `python3 scripts/pixel_check.py FIRST X0,Y0,X1,Y1 SECOND X0,Y0,X1,Y1 --out difference.png`, with the first box tight on the part and the second a little larger. It lines the parts up (shift, size, turn, mirror or flip, brightness), sets both to one contrast and gives the mean grey difference of the closest 90 percent of pixels with one word: same (up to 5), unsure (over 5 and under 7) or different (7 or more). When your look and the word disagree, the pair stays open, also when the word is "same" and you see a difference. Report the number, the word, any turn, mirror or flip and the size change. **"Different" never closes a case.** It says only that the check found no match between the two boxes. On marked repeats of a public image set, with the right boxes given, it said "different" for 224 of 370 microscope pairs and 68 of 474 blot pairs. Once a pair of photos or blots is in the doubt step, drop it only when the legend explains the repeat, or when the word is not "same" and the tissue or the bands differ inside the area both parts share and you can name how. A label, an arrow, other printed numbers, a crop edge or one added or erased spot is no such reason: a copy can have them. Judge this on the two parts, not on the difference picture of a "different" result, which may line them up at the wrong place. A pair you can neither drop nor confirm stays open: it is not a point, and the "Figure check" line names it as not settled. "Same" says that one picture is shown twice, not why. When a part is faint (a spread under 15 grey levels) the word is always unsure, because noise decides the number; so it is when a picture stored in the PDF could not be read in full or may be read wrongly, or when a picture file has an unknown grey scale. On a single smooth band, "same" is not a sign of a copy: neighbour lanes of one blot can score same. Compare the whole strip, or look for the same specks and marks around the band; without them the pair stays open. The limits were set on 9 pairs from 4 papers and 6 made-up pairs, and a first test on 30 pairs from 3 other papers did not confirm them: write the number as a reason to look, never as proof.

A repeat that stays becomes a point: group A when the pictures are the evidence for a main result, otherwise group B. Where: both pages and panels. The paper says: each panel's legend (group, time point, magnification). Check: what matches, any mirror, turn or size change, and the script's line if it ran. Effect: the figure cannot support that result until the original images are seen. Describe what is seen; never state or suggest intent. When nothing is found and no pair is open, write "no repeated picture part found", never "the figures are genuine", and name the figures that were not compared, by the script or by eye. When no figure was compared, write "not checked". The script compares blot strips only whole or by a large part: a single lane or band repeated inside one strip, or one lane copied alone, is missed. It also misses a blot strip that touches text or lines, a strip stored as its own picture under 100 pixels high, a strip copy resized or stretched by more than 6 percent, a small repeated area, strong contrast changes and drawn figures.

---

## Phase 7: Funding and Relationships (descriptive, not scored)

Record what the paper and the register state. This phase has no score. The existence of a relationship gets no severity tag. Two reporting gaps may get one, both under the Phase 6 flag "Funding source or funder role not reported": funding source or funder role not reported, and no disclosure statement in the paper.

Where the appraisal tool has its own item on funding or conflict reporting (for example AMSTAR 2 items 10 and 16), rate that item as the tool says. It is a reporting item, and it is the only way funding reporting reaches the Bias score.

| Item | What to record |
|---|---|
| Funding source | As stated in the paper. If absent, write **"NOT REPORTED"**. |
| Funder's role | As stated, for each of: design, data collection, analysis, writing, decision to publish. Write **"NOT REPORTED"** for each role the paper does not describe. If the paper states it had no external funding, write "not applicable" and give no severity tag. |
| Author relationships | As declared in the paper's disclosure statement. If the paper has no disclosure statement, write **"NOT REPORTED"**. |
| Register relationships not found in the supplied disclosure | Each relationship in the `dental-author-disclosures` register that was not found in the supplied disclosure, with the register's status word. List confirmed rows and unresolved leads separately. If the register was not run, write "register not run". |
| Limitations section | Does it discuss sponsor influence? Yes / No / No limitations section. |

If only an abstract or excerpt was supplied, write "not in the supplied text" in place of "NOT REPORTED" and give no severity tag. An abstract rarely carries the funding or disclosure statement.

### Permitted route into a risk-of-bias judgment

Relationships inform a risk-of-bias judgment only through a mechanism. When the methods clearly minimize bias, a relationship alone does not make any domain judgment worse. Example from the [Cochrane Handbook, chapter 7, section 7.8.3](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-07#section-7-8-3): when no protocol or analysis plan is available and the investigators have important financial relationships, concern about selection of the reported result may be raised.

Only a relationship that is declared in the paper or externally documented, financial, dated within the study period or the journal's stated disclosure period, and tied to a product under study or its maker can enter this route. Rows marked identity unresolved or relationship unclear, and rows with unknown paid status, cannot.

The reviewer writes one sentence saying how the funding and relationship record (paper and register) changed, or did not change, the risk-of-bias judgments, and names each domain it changed.

---

## Phase 8: Citation Quality

- Key references current for clinical topics (within 5–10 years where the literature has moved)?
- Seminal / foundational papers cited?
- Self-citation bias?
- Peer-reviewed sources?
- Is contradictory literature acknowledged or conspicuously absent?
- Does the paper cite retracted publications as support? In dentistry, 84 of 136 retracted publications were cited after their retraction, and 5.4% of the citations analysed noted the retraction (Theis-Mahon and Bakker 2020, PMID 32843870). Check the key references when retrieval is possible. If not, write "references not checked for retraction".

---

## Phase 9: Claim-to-Evidence Mapping

For each major claim made in the Discussion or Conclusions, produce one row:

| Claim (quoted or paraphrased) | Supporting result | Primary or secondary outcome? | Study powered for this? | Effect size (95% CI) | Clinically meaningful? |
|---|---|---|---|---|---|
| | | | | | |

Rules:
- Claim with no corresponding result → mark **"UNSUPPORTED — no result presented"**.
- Outcome the study was not powered for → mark **"UNDERPOWERED"**.
- Clinical meaningfulness must reference accepted thresholds where they exist. The 0.5 mm marginal bone level change often quoted for implant studies and the about 1 mm CAL gain often quoted for periodontal regenerative outcomes are contextual benchmarks, not validated MCIDs. Name the source of any threshold you apply (a validation study, a guideline, or the paper's own stated threshold) and label a threshold with no source as contextual. See `dental-statistical-forensics/references/clinical-thresholds-and-mcid.md`.
- Flag any claim that extrapolates beyond the study population, follow-up duration, or intervention parameters.
- Check the Discussion: does it explain the results or only repeat them? Does each study it cites as an example show what the sentence says?

---

## Study Credibility Score (Single-Paper Internal Credibility)

After completing all phases, assign 0–3 to each of the five scored domains: Design, Methods, Statistics, Bias, Citations. Funding and relationships (Phase 7) are reported, not scored.

| Score | Meaning |
|---|---|
| **3** | Sound. No critical issues; minor only. Findings are internally trustworthy for this domain. |
| **2** | Acceptable. No critical issues but moderate issues present. Interpret with the stated caveats. |
| **1** | Problematic. One or more critical issues. Conclusions may not be supported as stated. |
| **0** | Fatally flawed. Multiple critical issues, or a single issue that invalidates the study's ability to answer its question. |

**Interpretation of total (/15). Internal credibility of THIS study, not strength of clinical evidence:**

- **13–15: High study credibility.** The study is internally sound and may contribute meaningfully to a body of evidence. **It does not by itself justify changing clinical practice.** That requires replication, external validity assessment, and synthesis with the rest of the body of evidence (see hand-off below).
- **9–12: Moderate study credibility.** Internal limitations present. Use only as part of a synthesis; do not act on as a single source.
- **5–8: Low study credibility.** Substantial internal problems. Treat conclusions as hypothesis-generating at best.
- **0–4: Very low / not credible.** Significant concerns about validity. Do not use to inform decisions.

**Important:** "High study credibility" is not the same as "high GRADE certainty." GRADE is a *body-of-evidence, per-outcome* judgment. A single high-credibility study still contributes only one input to GRADE.

---

## Hand-Off to Clinical Evidence Reviewer

If the user asks any of:
- "Should I change my practice based on this?"
- "Is this enough evidence to switch protocols?"
- "What's the current recommendation given this paper?"

Respond:

> Single-paper credibility is not a clinical recommendation. To decide whether to change practice, the question must be evaluated against the full body of evidence using GRADE certainty per critical outcome, current guideline status, and patient-specific factors. Hand off to `clinical-evidence-reviewer` using the PICO extracted in Phase 0.

Provide the extracted PICO from table 0A as the hand-off payload, with Setting and Time horizon filled. The reviewer fills the critical/important split of the outcomes; this skill passes primary and secondary outcomes as extracted.

## Hand-Off to Dental Statistical Forensics

If the user asks whether the numbers actually support the conclusion, or if the paper contains high dispersion, missing/wide CIs, clustered dental units, many outcomes, measurement-error concerns, survival/success issues, diagnostic accuracy, agreement, or meta-analysis, hand off to `dental-statistical-forensics`.

Pass this payload:
- Paper title and study design.
- Extracted outcomes and data type.
- n per group / total n.
- Effect estimates, SD / IQR / range, CI / SE / p-values.
- Unit of randomization and unit of analysis.
- Missing-data amounts and reasons.
- Statistical model/test used.
- Clinically important threshold / MCID if stated.
- Exact author claims that depend on the numbers.

---

## Output Format

### Short report (default)

```
# Research Critique: [Paper Title]

## Quick Verdict
[2 sentences: how far the main conclusion can be trusted, and the most important reason.]
[Read: full text / partial / abstract only, via [source]. Not read: [supplement or other part, or "nothing"]. Retraction status: [status, source, date]. Integrity signals: [what was found, "none found", or "not checked"].]
[Figure check: [script / by eye / no photos, radiographs or micrographs]: [for example "Figure 4: two panels show the same section, see point 1"; "not settled: Figures 3A and 3C (different, 12.7)" for each pair that stays open; "no repeated picture part found" only when no pair stays open and none became a point]. [Only when some were left out: "not compared: Figure 2".]]
[Bias tool: [tool, and its result in the tool's own terms, see below]. Funding: [as stated / not reported / not in the supplied text]. Declared interests: [as the paper states them / none declared / not reported / not in the supplied text]. Only when a `dental-author-disclosures` register was made, add: Register: [n] externally documented rows.]

## The points that matter most
### 1. [Problem in one sentence] [🔴 / 🟡 / 🟢]
- **Where:** p. [n], [section, table or figure]
- **The paper says:** [quote or numbers]
- **Check:** [calculation or comparison, with the source of each number and every additional PDF page needed]
- **Effect:** [what changes in the main conclusion]
### 2. [...]
[up to 10, in the order of "Choosing the points"]

## What holds
[1 to 3 results or methods that stood up to the checks, each with its page]

## Before you apply it
[1 to 3 lines: how the patients, setting, operators or follow-up of this study differ from a clinician's own, each with its page]

## Bottom line
[2 sentences for a clinician: what this paper can be used for, and what it cannot.]
[One line: One paper does not justify a change of practice. `clinical-evidence-reviewer` answers that question from the whole evidence.]
[One line: The full report has the extraction tables, the bias tool item by item, the numbers audit, funding and relationships, the claim map and the Study Credibility score. Ask for it by name.]
```

The bias tool line gives the result that the tool itself gives, and nothing more:

| Tool | Result in the line |
|---|---|
| RoB 2, ROBINS-I, AMSTAR 2 | The overall judgment |
| Newcastle-Ottawa | The stars, with the maximum of the form used |
| JBI, CRIS, ARRIVE | The number of items met, of all items |
| SYRCLE, QUADAS-2 | The judgment of each domain |
| QUADAS-3 | Risk of bias and applicability, for each accuracy estimate |

### Full report (on request, below the short report)

Use the template in `references/full-report-template.md`. If that file is not available, say so and give these parts in this order: extraction tables of Phase 0, bias tool item by item, design, methodology, statistics, statistical forensics triage, unit-of-analysis audit, dental red flags, figure check, funding and relationships, citations, claim-to-evidence map, fatal flaws, fixable issues, what would be needed to trust the study, Study Credibility score, bottom line.

---

## Example Prompts

- "Critique this RCT on implant survival rates: [paste paper]"
- "Analyze the methodology of this systematic review on guided bone regeneration"
- "Is this study on PRF reliable? Here's the abstract and methods section..."
- "Review this paper's statistics — the SD seems larger than the mean for bone gain"
- "Map the claims to evidence in this paper on zirconia implants"
- "What bias assessment tool should be used for this retrospective cohort on peri-implantitis?"
- "Critique this split-mouth trial on collagen membranes"
- "Appraise this CBCT diagnostic accuracy study"
- "Appraise this in-vitro shear-bond strength study"

## Tips for Best Results

1. Provide the full paper when possible — abstract-only analysis leaves Phase 0 incomplete.
2. Specify your concern if you have one ("I'm suspicious about the sample size", "the SDs look weird").
3. Ask follow-up questions — "What would make this study stronger?"
4. Compare papers — "Which of these two studies on the same topic is more credible?"
5. Request specific phases if you only need part of the analysis — "Just do the claim-to-evidence mapping."

---

## Methodology Review Date

**Last methodology review:** 2026-09-30 (peri-implantitis case definition, funding and relationship route, full text step; the other appraisal tools were not re-reviewed on this date, see the dated changes)

This skill must be re-reviewed when any of the following changes materially:
- Major appraisal tools (RoB 2, ROBINS-I, QUADAS, AMSTAR, Newcastle-Ottawa, JBI, SYRCLE, ARRIVE, CRIS).
- GRADE guidance.
- World Workshop / EFP / AAP case definitions for periodontitis or peri-implant diseases.
- CONSORT / STROBE / PRISMA / STARD reporting guidelines.
- Industry standards for dental implant outcome reporting.
- Cochrane Handbook guidance on funding and conflicts of interest (chapter 7, section 7.8).

**Dated changes:**
- 2026-12-22 (pictures that come back as text): New rule at the start of Phase 6B, for every phase: open a very small picture first, which `scripts/figure_overlap.py` now saves as `open-first.png` when `--crops` is given; when it comes back as text, open no picture file. Reason: in the code environment of the Claude API two reviews ended without a report, because opened pictures came back as text (about one token per character) and filled the memory. A test with two made-up pictures gave the same: the model got text and could not name the word in the picture. **What was not compared, same day:** `scripts/figure_overlap.py` stopped with an error when a PDF held no picture of 100 pixels or more on both sides. When it held one, even an unrelated one, the run ended as usual and gave only a count of the small panels it had skipped. A damaged picture was dropped without a word (pypdf) or counted as checked although it was black (pymupdf). It now ends normally in all three cases, says that no picture or not every picture was compared, and names the pages. Phase 6B and the "Figure check" line ask for those figures by name. The search also held the tiles of every picture in memory at once: 4 made-up photos needed 5.9 GB, and a real paper up to 1.9 GB. It now works in small blocks: under 1 GB on 12 real papers, and 1.3 GB on a made-up paper with 14 full-size photos. The candidates on those 12 papers are the same as before, so it finds no more repeats than before. Basis: a separate test by another AI model reported the first two faults; they were repeated here with both PDF readers before the fix. A review by a fresh AI reader found the damaged picture in pymupdf. A second review found that with pymupdf one-bit pictures (black and white only) were not compared, 6 large figures in one of those 12 papers, and that a sound picture with a broken colour profile was called damaged. A third review found that with pymupdf a grey photo stored as black ink came out as a negative, 11 pictures in 6 of 30 other dental papers, and that two half-read pictures could score "same". All are fixed; a half-read picture now always gives "unsure". A damaged picture can still come out wrong without a message: a JPEG with either reader, and a fax picture with pypdf. A fourth review, by GPT-6.3 Astra, gave 12 findings; all were repeated here. Masks were not applied, so two parts that share nothing on the page could score "same"; a picture too faint, plain or thin for the search counted as checked; pypdf took a cut colour picture for a sound one, ignored grey tables, read some ink pictures as negatives and added noise to a JPEG stored as black ink; and one picture drawn twice on one page, a large picture written inside the page's text and a missing one were passed over. These are fixed: masks are applied, and such pictures are compared, noted or named with their page. Three cases are not solved and stand in the script's limits: a part that the page cuts off, covers or turns, a one-bit picture painted white, and a stored picture that no page shows. In 42 papers, with 321 pictures of 100 pixels or more on both sides, 4 had a soft mask, and applying it removed 15 false candidates in each of 2 papers; 14 had too little detail for the search. A fifth review, again by GPT-6.3 Astra, gave 12 more findings, and all were repeated here: rare kinds of stored pictures that a reader gives wrongly without a message, pictures inside a form (a group of drawings that a page calls by name) or missing in the PDF that were not named, a lone blot strip that counted as compared, and a wrong note that a picture is drawn twice. With pypdf the script now trusts only the kinds it is known to read right, and every other kind gives "unsure" and is named with its page. This was checked on 1570 made-up pictures (mixes of colour space, bits, packing and mask) with pymupdf and four versions of pypdf, against the page as pymupdf paints it (a likeness under 0.9 counted as wrong): pypdf gave no wrong picture without a message, and pymupdf 2, both in print colours with one bit for each colour. In the 42 papers none of these rare kinds was found, and all 321 pictures are read as before. A sixth review, by a fresh AI reader, found two faults in those fixes with pymupdf (a picture really drawn twice was not noted when another picture of its size was only listed, and a colour gradient counted as a picture) and some older ones: with pypdf more ways of packing were read wrongly without a message, one damaged form dropped every photo of its page, and a reused picture was noted for pages that only list it. These are fixed. A second look at these fixes gave five small findings, all rare: with pypdf two different JPEG 2000 pictures with 16 bits could still score "same", so every JPEG 2000 picture now counts as one that may be read wrongly; with pymupdf one damaged picture hid the notes on reused pictures of its page, and a picture inside the text could pass for a gradient. While these were fixed, one more old fault came up: pypdf can list a picture inside the text again for each form of its page, and the script then reported it as shown twice. One case stays in the limits: with pypdf a photo painted as a fill pattern is not named. With pypdf a page whose own drawing text is damaged is named, but its photos are not compared. In the separate test's count of 24 dental papers, 10 had small pictures with pypdf and 7 with pymupdf, most of them a journal logo or a publication date. The repository's review bot then gave 8 remarks; all were repeated here and are fixed. A stored strip of 100 x 20,000 pixels stopped the whole search. `scripts/pixel_check.py` stretched the greys of some TIFF files, so a faint part could score "same", and it ignored the transparent parts of a picture file. Without numpy the tests of the figure check printed FAIL in place of SKIP. Phase 6B did not tell the reader to open the pages of a picture that is drawn twice, to look further when the named page is too early, or to use a new folder for each paper. No appraisal tool was re-reviewed for this change.
- 2026-12-21, changed 2026-12-22 (doubt step): Phase 6B has a doubt step with `scripts/pixel_check.py`. It looks for the middle of one picture part inside another (shifted, resized, turned by 90 or 180 degrees, mirrored or flipped, brighter or darker), sets both parts to one contrast (a spread of 64 grey levels) and gives the mean grey difference of the closest 90 percent of pixels with one word: same up to 5, unsure over 5 and under 7, different 7 or more. The step says to use the largest original picture, never a tool that adds detail, and to keep the pair open when a model's look and the word disagree. Basis: the limits were set after measuring 9 pairs from 4 papers of the figure test and 6 made-up pairs: 4 blot strips shown twice scored 0.9 to 1.7, a histogram shown twice with other printed numbers 2.2, made-up copies resized or printed narrower 4.1 and 4.2, two flow plots that overlap in part 6.6, 3 pairs of different blot strips 7.1 to 15.0 and made-up different strips 13.3 to 19.3. A code review found that without the one contrast a faint part made two different strips score as same, and a second review found that a copy turned 90 degrees, as `figure_overlap.py` reports it, scored as different; the check now tries the same eight positions as `figure_overlap.py`. First test of the limits, with the rules written before the scores, on 30 pairs from 3 other papers with a retraction notice: of 3 pairs the notice names as copies, 1 scored same and 2 faint ones scored different (10.2 and 25.0); 2 of 4 pairs of neighbour lanes that the notice does not name scored same (3.8 and 4.7); none of 8 pairs from two different papers scored same. So the check now always says unsure for a faint part (a spread under 15 grey levels), and the step says that "same" on a single band is not a sign of a copy. The limit of 15 was set after looking at those pairs and is not yet tested on others. Change of 2026-12-22: "different" never closes a case; the step said before that the number decides. A pair is dropped only for a legend that explains it or for tissue or bands that differ, and an open pair is named in the report. Basis: a separate test by another AI model on BioFors, a public set of pictures from biomedical papers with marked repeats (Sabir et al., ICCV 2021, DOI 10.1109/ICCV48922.2021.01078; abstract read on 2026-12-22), with this version of the check and the marked boxes. Microscope pictures: "different" for 224 of 370 marked repeats (61 of 100) and for 262 of 370 pairs without a mark (71 of 100), so there the word says almost nothing. Blots and gels: 68 of 474 marked repeats (14 of 100) and 386 of 474 without a mark (81 of 100). "Same" came for 303 of all 844 marked repeats and 3 of 844 pairs without a mark. The table was counted again here, its labels agree with the dataset, and 48 pairs run again gave the same answers. The set is not dental. No appraisal tool was re-reviewed for this change.
- 2026-12-20 (blot strips, and 90-degree turns): **Blot strips.** `scripts/figure_overlap.py` has a second pass that compares blot strips (western blots and gels) with each other, inside one picture and across pictures: shifted, brighter or darker, resized by up to 6 percent, mirrored, flipped top to bottom or turned 180 degrees. It runs by default; `--no-blots` turns it off. Phase 6B says what it misses. Basis: synthetic strips, and a known-answer test on the same 6 control papers as the turn test. In the 3 control papers with blots, two of their strips were copied into another picture of the same paper. In the 3 without blots, two strips from the blot papers were pasted into two of their pictures, the strip in one and the copy in the other. Each copy was made in 7 kinds of change (84 planted copies), and this version found 84 of 84. On the 6 unplanted control papers it gave 2 candidates: the tubulin strip of Figures 4B and 4C of one paper, a repeat a person had confirmed, and two 18S panels of another paper that look the same by eye and are named in no notice. The closest pair of different strips scored 0.161; a pair is listed below 0.10. The thresholds were committed before the script was run on 3 test papers, retracted papers whose notices name blot repeats, and it was run on them once. Of the 10 repeats the notices name, it found 1 (the beta-actin strips of Figures 4B and 6B of one paper) and gave 2 other candidates, each a band next to its neighbour in the same strip, mirrored. It missed lanes repeated inside one strip (1 paper), strips stored as their own pictures under 100 pixels high (1 paper, 4 repeats), and in the third paper 2 strips printed about 20 percent narrower, 1 pair of strips it did not find and 1 pair that scored 0.139. After that run only text changed: this line and the limits in Phase 6B and the README. A later code review found two faults, each fixed with a test written first: the check stopped with an error when a picture over about 12,800 pixels wide came before a thin strip, and two different strips that swap places between figures were joined into one candidate with one box over both. With these fixes, a re-run on the controls and the 3 test papers gave the same results. **90-degree turns.** `scripts/figure_overlap.py` now also checks the four 90-degree turns (turned left or right, each with and without a mirror), so it covers all eight orientations, and its Limits line names small repeated areas. Basis: a known-answer test on the 6 control papers of a figure test run on 19 and 20 December 2026. A photo area of one picture was pasted into another picture of the same paper, in 8 orientations and 2 sizes (88 planted copies). The version before this change found 24 of 88, this version 48 of 88: every turned copy wherever the unturned copy was found. Both versions missed 5 of the 11 placements in every orientation; 4 of the 5 were the smaller area, a square of about one fifth of the picture's shorter side. On the 12 unplanted papers both versions gave the same number of candidates. In the figure test itself (6 retracted dental papers, 4 writer models, the version before this change), the named repeat was found in 0 of 17 reviews without these skills and 4 of 16 with them. No appraisal tool was re-reviewed for this change.
- 2026-12-19 (figure check): New Phase 6B and a "Figure check" line under the Quick Verdict. `scripts/figure_overlap.py` lists picture parts that appear twice in a PDF (also mirrored, turned 180 degrees or resized), saves each pair side by side, and leaves the judgment to the reader. Basis: in a blind test of 9 retracted papers whose notices name a reused figure, Claude Opus 5.5 found none of the 9 without and with these skills (in that test it had the PDF as a document, not as a file its code could open); GPT-6.3 Astra found 5 and 3, Gemini 4 Neon 2 and 1. The script, tried free on the same 30 papers of that test, had the named repeat among its first 3 candidates in 7 of the 9, and gave 30 candidates in 7 of the 15 control papers, which a look at the legend has to settle. The script was tuned on these papers, so these numbers are optimistic. Visual screening of 20,621 papers found problem figures in 3.8% (Bik, Casadevall and Fang 2016, PMID 27273827; abstract read on 2026-12-19, body not read). No appraisal tool was re-reviewed for this change.
- 2026-12-18 (integrity signals): Table 0D has a new row, "Integrity signals": correction, PubPeer comments, listings by automated screening tools (always "not confirmed") and published raw data, reported without a score and without a statement of intent. The "Read" line of the short report gives them. Comments that question numbers go to Step 3B of `dental-statistical-forensics`. Basis: the screening tools and corrections that were in the news between 10 and 18 December 2026, reviewed in the audit notes. No appraisal tool was re-reviewed for this change.
- 2026-12-15 (report shape): New section "The report: ten points first". The default is a short report: Quick Verdict, up to ten ranked points with page and check, what holds, before you apply it, bottom line. The earlier long format is the full report, given on request. Phases 2, 4 and 9 gained five questions that human reviewers raised and the earlier version missed. Basis: round 2 of the with/without test (30 reviews of 10 papers with the skills). The median review had about 3,300 words, its ranked list started after about 2,600 words, and its first ten findings held no more reviewer flaws than a review without the skills (21.0 and 20.1 of 100). No appraisal tool was re-reviewed for this change.
- 2026-12-16 (review of the report shape): One rule for each kind of request, also for extra parts, a single part and a retracted paper. A detail in an unread part is no longer a flaw of the paper. The bias tool line uses the tool's own result: in a test of 14 papers, 9 of 14 Gemini 4 Neon reports had added a label such as "high risk of bias" to a Newcastle-Ottawa or JBI result. The "Read" lines name the unread parts and the funding, the bottom line names `clinical-evidence-reviewer`, and each part of a point has one or two sentences. Round 3 of the with/without test used the text before these changes. GPT-6.3 Astra follows the headings when the request itself asks for them (1 of 1 review); the sentence in this file alone was not enough (0 of 2). The lines under the verdict also give the interests that the paper declares, and the register count when a register was made. No appraisal tool was re-reviewed for this change.
- 2026-12-21 (pages in the check): The Check of each point now names every additional PDF page that a reader needs to verify the finding, not only the page under "Where". This is a rule for traceability. Its effect on this report format is not tested. No appraisal tool was re-reviewed for this change.
- 2026-12-10 (radiographic standardization): The red-flag row no longer lists CBCT as an equal third option for bone-level measurement. It now names standardized intraoral radiography as the method for mesial and distal bone level and gives the limits of CBCT near implants (metal artefacts, blooming, dose range), each with its PubMed record. Sources were read as PubMed abstracts on 2026-12-10; the full texts were not read.
- 2026-12-10 (thresholds): Each numeric threshold now carries its source or the words "rule of thumb". The Newcastle-Ottawa row no longer gives a 10-star cross-sectional form: the official scale covers cohort and case-control studies, and NOS-xs is named as one peer-reviewed adaptation with 9 stars (PMID 40293188). Kappa and ICC benchmarks cite Landis and Koch 1977 (PMID 843571) and Koo and Li 2016 (PMID 27330520). The success criteria no longer list Misch 2008 and the ICOI Pisa consensus as two sources (PMID 18332753). The follow-up bands in the red-flag table no longer overlap; since 2026-12-11 the Time horizon row of table 0A gives the same bands (medium-term is 3 to under 5 years, so a follow-up of exactly 5 years is long-term). PubMed records read on 2026-12-10. For Landis and Koch the benchmark labels are in the body of the paper, not in its abstract, and the body was not re-read for this change.
- 2026-12-10 (retractions): Table 0D has a new row, "Retraction status", with the source and date of the check. A retracted paper is named as such in the first line and in the Quick Verdict and is not usable evidence, whatever its score; an expression of concern is stated in the Quick Verdict. Phase 8 asks whether the paper cites retracted publications (Theis-Mahon and Bakker 2020, PMID 32843870, PubMed record read on 2026-12-10). The appraisal tools were not re-reviewed for this change.
- 2026-09-30: Conflict of interest removed from the Study Credibility Score. The score now has five domains (Design, Methods, Statistics, Bias, Citations) and a total of /15, with bands 13–15, 9–12, 5–8 and 0–4. Phase 7 reports funding and relationships and gives no score. The red flag on sponsorship became a reporting deficiency. Basis: Cochrane Handbook for Systematic Reviews of Interventions, version 6.5, chapter 7 (last updated August 2022), section 7.8.3, read on 2026-09-30. The other appraisal tools were not re-reviewed on this date.
- 2026-09-30 (review follow-up): Phase 7 limits the permitted route to relationships that are declared in the paper or externally documented, financial, dated within the study period or the journal's stated disclosure period, and tied to a product under study or its maker. The explanation sentence covers the paper and the register. An abstract or excerpt gets "not in the supplied text" and no severity tag. A paper with no disclosure statement counts as a reporting gap. A native tool item on funding or conflict reporting is rated as the tool says. Basis: Cochrane Handbook, version 6.5, chapter 7, sections 7.8.3, 7.8.5 and 7.8.6, and the AMSTAR 2 paper (Shea et al., BMJ 2017;358:j4008, PMID: 28935701), items 10 and 16 and boxes 1 and 2, both read on 2026-09-30.
- 2026-09-30 (full text): New section "Full text first" names `dental-paper-fetch` as the way to get the PDF before appraising. Phase 0 has a fourth table, "0D. Source text", and the output format has a "Source Text" block under Phase 0. It records whether the full text, part of it or only the abstract was read, the source, the license and whether supplements were read. No appraisal tool was re-reviewed for this change.
- 2026-09-30 (re-audit): The Phase 6 red flag on the peri-implantitis definition now states the 2017 World Workshop case definition: with previous examination data, bleeding and/or suppuration on gentle probing, increased probing depth compared with previous examinations, and bone loss beyond crestal bone level changes from initial remodelling; without previous data, bleeding and/or suppuration on gentle probing, probing depth of 6 mm or more, and bone level 3 mm or more apical of the most coronal portion of the intra-osseous part of the implant; the three criteria combined, never "and/or". Basis: Berglundh et al. 2018, J Clin Periodontol 45 Suppl 20:S286-S291, PMID 29926491, full text read on 2026-09-30 (open-access copy obtained with `dental-paper-fetch`), and Renvert et al. 2018, PMID 29926496, abstract checked on PubMed the same day. Phase 9: the 0.5 mm marginal bone level and about 1 mm CAL figures are labelled contextual benchmarks, not validated MCIDs, with a pointer to `dental-statistical-forensics/references/clinical-thresholds-and-mcid.md`, and the model must name the source of any threshold it applies. Phase 1: QUADAS-3 cited (Whiting et al., Ann Intern Med 2026, PMID 41698208; Davenport et al., PMID 41698205; both checked on PubMed on 2026-09-30). Table 0A gained Setting and Time horizon rows, and the hand-off to `clinical-evidence-reviewer` says the reviewer fills the critical/important split. The hand-off to `dental-author-disclosures` gained one sentence on sharing: the register is internal work product, and a shared critique names a row only when the user approves it. The other appraisal tools were not re-reviewed on this date.

---

*Part of [Dental AI Skills](https://github.com/Tuminha/dental-ai-skills) by [Francisco Teixeira Barbosa](https://periospot.com)*
