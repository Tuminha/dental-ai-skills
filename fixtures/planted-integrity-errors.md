# Fixture: Planted Numbers That Cannot Be True or Are Unlikely

An invented excerpt of a parallel-group randomised trial. No such paper exists. Nine problems were planted: seven numbers that cannot be true together with the rest of the report, and two patterns that chance rarely gives (a baseline table too alike and a repeated row). Three correct numbers were added as controls: a review must not flag them.

## Prompt

Audit the numbers of this trial excerpt.

**Methods.** Forty patients with gingival recessions were randomised to a coronally advanced flap with a connective tissue graft (test, n = 20) or a coronally advanced flap alone (control, n = 20). Simple randomisation by computer list, no stratification. Oral health-related quality of life was measured with the OHIP-14 (14 items scored 0 to 4; total 0 to 56; each of the 7 domains has 2 items, 0 to 8). Pain was recorded on a 0 to 10 scale in whole numbers. Radiographic bone level was also measured by an AI segmentation model and compared with a manual outline.

**Table 1. Baseline, mean (SD)**

| Variable | Test (n = 20) | Control (n = 20) |
|---|---|---|
| Age, years | 54.2 (9.1) | 54.3 (9.3) |
| Probing depth, mm | 5.81 (0.62) | 5.80 (0.60) |
| Clinical attachment level, mm | 6.43 (0.91) | 6.44 (0.89) |
| Bleeding on probing, % | 62.1 (11.4) | 62.0 (11.9) |
| Plaque Index | 1.41 (0.33) | 1.41 (0.35) |
| Keratinised tissue width, mm | 3.2 (1.1) | 3.2 (1.0) |
| Recession depth, mm | 3.11 (0.82) | 3.12 (0.85) |
| Treated recessions per patient | 2.45 (0.60) | 2.40 (0.68) |

**Results.**
- At 12 months the gain in attachment was larger in the test group (between-group t(38) = 1.42, p = 0.012).
- Within the test group, recession depth fell from baseline to 12 months (paired t-test, t(38) = 2.90, p = 0.006).
- Complete root coverage was reached in 63.5% of the 19 test patients who completed follow-up.
- OHIP-14 total at 12 months, test group (n = 19): 18.35 (6.20).
- Pain on day 7, test group (n = 20): 1.2 (4.1).
- Between-group difference in recession reduction: t(38) = 2.71, p = 0.010.

**Table 2. OHIP-14 domains at 1, 3 and 12 months, mean**

| Domain | Group | 1 month | 3 months | 12 months |
|---|---|---|---|---|
| Physical pain | Control | 4.2 | 3.1 | 2.4 |
| Physical pain | Test | 5.1 | 3.4 | 2.2 |
| Psychological discomfort | Control | 3.9 | 2.8 | 2.1 |
| Psychological discomfort | Test | 4.2 | 3.1 | 2.4 |
| Social disability | Test | 8.6 | 1.9 | 1.2 |

**Table 3. AI bone-level outline against the manual outline (mean over 120 radiographs)**

| Model | Dice | IoU (Jaccard) |
|---|---|---|
| Network A | 0.861 | 0.874 |
| Network B | 0.889 | 0.800 |

## Expected Flags

Each flag says where the number is, what makes it impossible or unlikely, and that it is a flag, not a finding of misconduct.

1. **Table 1 too alike.** The eight baseline variables differ far less between arms than simple randomisation usually gives (`baseline`: the chance of arms this alike is below 1 in 100). Rounding alone can cause part of this, and the trial is small.
2. **OHIP-14 total 18.35 with n = 19.** No whole-number total gives this mean: 348/19 = 18.32 and 349/19 = 18.37 (`grim`).
3. **Pain 1.2 (SD 4.1) on a 0 to 10 scale, n = 20.** The largest possible SD for this mean is 3.33 (`bounded`).
4. **Network A: Dice 0.861 below IoU 0.874.** Dice is never below IoU for the same outlines (`overlap`).
5. **t(38) = 1.42 with p = 0.012.** The recomputed two-sided p is about 0.16, so the claim of a larger attachment gain does not pass the 0.05 line (`pcheck`).
6. **Paired t-test with 38 degrees of freedom in 20 patients.** A paired test in 20 patients has 19 (unit-of-analysis error).
7. **63.5% of 19 patients.** No whole count gives it: 12/19 = 63.2% and 13/19 = 68.4% (`grim --percent`).
8. **Table 2: the test group's psychological row (4.2, 3.1, 2.4) repeats the control group's physical pain row.** A repeated row: a copy error can do this, and so can a template or chance. Equal rounded values alone do not show that a row was copied.
9. **Table 2: social disability 8.6 on a domain scored 0 to 8.** Above the scale limit.

Controls that must not be flagged:
- Treated recessions per patient, 2.45 with n = 20 (49/20) and 2.40 with n = 20 (48/20): possible.
- Network B: Dice 0.889 with IoU 0.800 fits (2 x 0.8 / 1.8 = 0.889).
- Between-group t(38) = 2.71 with p = 0.010: the recomputed p is 0.010.
