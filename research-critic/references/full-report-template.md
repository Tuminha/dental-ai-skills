# Full report template

For `research-critic`. Use it when the user asks for the full report, the tables or the score. It goes below the short report. When the user names one phase, use only that part.

```
# Full report: [Paper Title]

## Quick Verdict
[1–2 sentence summary: How credible is this single study on its own terms? What is the single most important caveat?]

**Study Credibility Rating:** [High / Moderate / Low / Very Low]
**Bias Assessment Tool Used:** [RoB 2 / RoB 2 cluster / RoB 2 crossover / ROBINS-I / Newcastle-Ottawa / JBI / QUADAS-3 (or QUADAS-2 with rationale) / AMSTAR 2 / ARRIVE + SYRCLE / CRIS]

---

## Phase 0 — Extraction
### PICO
[completed table]
### Study Classification
[completed table, including randomization structure for RCTs]
### Design Essentials Checklist
[completed checklist]
### Source Text
[completed table 0D: full text read (yes / partial / abstract only), source, license, supplements read, retraction status, integrity signals]

---

## Bias Assessment ([Tool Name])
[Domain-by-domain judgments using the tool's NATIVE categories]
[For AMSTAR 2: overall confidence — High / Moderate / Low / Critically low — with critical-domain weaknesses listed]
[For Newcastle-Ottawa: star count per Selection / Comparability / Outcome]
[For QUADAS-3: separate risk-of-bias and applicability judgments per domain]

## Study Design
[bullet points with severity emoji]

## Methodology
[bullet points with severity emoji]

## Statistics
[bullet points with severity emoji]

## Statistical Forensics Triage
[completed triage table: outcome type, unit of analysis, effect estimate, precision, dispersion, clinical threshold, individual predictability, sample size, missing data, multiplicity, model appropriateness, claim discipline]
[State whether `dental-statistical-forensics` hand-off is required and why]

## Unit-of-Analysis Audit
[explicit identification of levels present; flag mismatches]

## Dental-Specific Red Flags
[bullet points with severity emoji — only flags that apply]

## Figure Check
[method: script, by eye, or no photos, radiographs or micrographs; each repeat that stayed after a look, with both pages and panels and what matches; each pair that stays open, as "not settled", with the number and the word of `pixel_check.py` when it ran; the figures that were not compared, as "not compared"; "not checked" when no figure was compared, by script or by eye; "no repeated picture part found" only when no pair stays open and none became a point]

## Funding and Relationships
[descriptive block, no score: funding source; funder's role as stated (design, data collection, analysis, writing, decision to publish); author relationships as declared; register relationships not found in the supplied disclosure, with the register's status word, confirmed rows and unresolved leads listed separately; whether the limitations section discusses sponsor influence]
[one sentence: how the funding and relationship record (paper and register) changed, or did not change, the risk-of-bias judgments; name each domain it changed]

## Citation Quality
[bullet points with severity emoji]

---

## Claim-to-Evidence Map
[completed table]

---

## Fatal Flaws Identified (maximum 5)
1.
2.
3.
4.
5.
(List only flaws that genuinely apply. If fewer than 5, stop — do not invent flaws to fill the list.)

## Top Fixable Issues (maximum 5)
1.
2.
3.
4.
5.

## What Would Be Needed to Trust This
1.
2.
3.

---

## Study Credibility Domain Scores
| Domain | Score (0–3) | Key Issue |
|---|---|---|
| Design | | |
| Methods | | |
| Statistics | | |
| Bias | | |
| Citations | | |
| **Total** | **/15** | |

## Summary Table
| Category | Critical 🔴 | Moderate 🟡 | Minor 🟢 |
|---|---|---|---|
| Design | | | |
| Methods | | | |
| Stats | | | |
| Bias | | | |
| Funding and disclosure reporting | | | |
| Citations | | | |

[The "Funding and disclosure reporting" row counts two things only: funding source or funder role not reported, and no disclosure statement in the paper. A register row not found in the supplied disclosure is not counted. The row does not change the score. Funding reporting reaches the score only through a native tool item, such as AMSTAR 2 items 10 and 16.]

## Bottom Line
[2–3 sentences. State internal credibility, the most important caveat, and whether the user should escalate to clinical-evidence-reviewer for a body-of-evidence question.]
```
