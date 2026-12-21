#!/usr/bin/env python3
"""Small deterministic calculations for dental statistical forensics.

This helper intentionally uses only Python's standard library. It is not a
replacement for a full biostatistical analysis package; it provides transparent
screening calculations that reduce arithmetic drift during paper critique.

Methods:
- Mean difference of two independent groups: Welch's t interval (unequal
  variances, Welch-Satterthwaite degrees of freedom). In small groups it is
  wider than mean difference +/- 1.96 standard errors.
- One new patient: 95% prediction interval, mean +/- t(n-1) x SD x sqrt(1 + 1/n).
- Risk difference: Newcombe's hybrid score interval (Newcombe 1998, Stat Med
  17:873-90, PMID 9595617, method 10). It keeps a sensible width when a group
  has zero events.

Consistency checks (numbers that cannot all be true; each result is a flag,
never a finding about why):
- grim: a mean or percentage from whole numbers (GRIM, Brown and Heathers 2017,
  doi 10.1177/1948550616673876), and its SD (GRIMMER, Anaya 2016,
  doi 10.7287/peerj.preprints.2400v1).
- bounded: a mean inside its scale, and an SD no larger than the scale allows.
- overlap: Dice and IoU (Jaccard) of the same outlines.
- pcheck: p recomputed from the test value and df (statcheck, Nuijten et al.
  2016, PMID 26497820).
- baseline: randomised arms too alike or too different at baseline (Carlisle
  2017, PMID 28580651; rounding caveat, Bolland et al. 2019, PMID 30858019).
- datafile: repeated rows and constant ratios between columns of a CSV.

Groups are treated as independent. Split-mouth, crossover and clustered data
need the SD of the paired differences or a model that handles the clustering.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any


Z_95 = 1.959963984540054


@dataclass
class ContinuousResult:
    outcome_type: str
    mean_difference: float
    standard_error: float
    ci95: list[float]
    ci_method: str
    degrees_of_freedom: float | None
    group_a_individual_interval_approx: list[float]
    group_b_individual_interval_approx: list[float]
    sd_to_effect_ratio_a: float | None
    sd_to_effect_ratio_b: float | None
    max_sd_to_between_group_effect_ratio: float | None
    clinical_threshold: float | None
    crosses_clinical_threshold: bool | None
    flags: list[str]
    assumptions: list[str]


@dataclass
class BinaryResult:
    outcome_type: str
    risk_a: float
    risk_b: float
    absolute_risk_difference: float
    risk_ratio: float | None
    odds_ratio: float | None
    nnt_or_nnh: float | None
    ci95_risk_difference: list[float]
    ci_method: str
    flags: list[str]
    assumptions: list[str]


@dataclass
class DiagnosticResult:
    outcome_type: str
    sensitivity: float
    specificity: float
    false_positive_rate: float
    false_negative_rate: float
    positive_likelihood_ratio: float | None
    negative_likelihood_ratio: float | None
    diagnostic_odds_ratio: float | None
    accuracy_consistent: bool | None
    implied_prevalence: float | None
    flags: list[str]
    assumptions: list[str]


def rounded(value: float | None) -> float | None:
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    return round(value, 4)


def interval(center: float, spread: float, factor: float = Z_95) -> list[float]:
    return [round(center - factor * spread, 4), round(center + factor * spread, 4)]


def beta_continued_fraction(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz method)."""
    tiny = 1e-300
    c = 1.0
    d = 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 20001):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                          -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * beta_continued_fraction(a, b, x) / a
    return 1.0 - front * beta_continued_fraction(b, a, 1.0 - x) / b


def t_two_sided_tail(t_value: float, df: float) -> float:
    """Chance that Student's t with df degrees of freedom falls beyond +/- t_value."""
    return regularized_incomplete_beta(df / 2.0, 0.5, df / (df + t_value * t_value))


def t_critical_95(df: float) -> float:
    """Two-sided 95% critical value of Student's t. df may be a fraction, as Welch's method gives."""
    if df > 1_000_000:
        return Z_95
    low, high = Z_95, 13.0  # the value for df = 1 is 12.71; it falls towards 1.96 as df grows
    for _ in range(100):
        middle = (low + high) / 2.0
        if t_two_sided_tail(middle, df) > 0.05:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def wilson_interval(events: int, n: int) -> tuple[float, float]:
    risk = events / n
    centre = (risk + Z_95**2 / (2 * n)) / (1 + Z_95**2 / n)
    half = Z_95 * math.sqrt(risk * (1 - risk) / n + Z_95**2 / (4 * n * n)) / (1 + Z_95**2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe_interval(events_a: int, n_a: int, events_b: int, n_b: int) -> list[float]:
    """Hybrid score interval for the difference of two independent proportions (Newcombe 1998, method 10)."""
    risk_a, risk_b = events_a / n_a, events_b / n_b
    low_a, high_a = wilson_interval(events_a, n_a)
    low_b, high_b = wilson_interval(events_b, n_b)
    lower = risk_a - risk_b - math.sqrt((risk_a - low_a) ** 2 + (high_b - risk_b) ** 2)
    upper = risk_a - risk_b + math.sqrt((high_a - risk_a) ** 2 + (risk_b - low_b) ** 2)
    return [round(max(-1.0, lower), 4), round(min(1.0, upper), 4)]


def safe_div(num: float, den: float) -> float | None:
    if den == 0:
        return None
    return num / den


def continuous(args: argparse.Namespace) -> dict[str, Any]:
    effect = args.mean_a - args.mean_b
    variance_a = args.sd_a**2 / args.n_a
    variance_b = args.sd_b**2 / args.n_b
    se = math.sqrt(variance_a + variance_b)
    abs_effect = abs(effect)
    threshold = args.clinical_threshold
    max_sd = max(args.sd_a, args.sd_b)
    flags: list[str] = []

    if se == 0:
        df = None
        ci = [round(effect, 4), round(effect, 4)]
        flags.append("Both SDs are zero, so no interval can be computed; check the reported values.")
    else:
        # Welch-Satterthwaite needs only the ratio of the two terms. Divided by the larger one
        # first, their squares cannot become 0 (very small SDs) or overflow (very large SDs).
        largest = max(variance_a, variance_b)
        share_a, share_b = variance_a / largest, variance_b / largest
        df = (share_a + share_b) ** 2 / (share_a**2 / (args.n_a - 1) + share_b**2 / (args.n_b - 1))
        ci = interval(effect, se, t_critical_95(df))

    if abs_effect == 0:
        ratio_a = None
        ratio_b = None
        max_ratio = None
        flags.append("Mean difference is zero; SD/effect ratios are undefined.")
    else:
        ratio_a = args.sd_a / abs_effect
        ratio_b = args.sd_b / abs_effect
        max_ratio = max_sd / abs_effect
        if max_ratio >= 1:
            flags.append("At least one SD is as large as or larger than the between-group effect; individual predictability needs caution.")
        elif max_ratio >= 0.5:
            flags.append("SD is substantial relative to the between-group effect; inspect ranges or individual data.")

    if se > 0 and ci[0] <= 0 <= ci[1]:
        flags.append("Approximate 95% CI crosses the null.")

    crosses_threshold = None
    if threshold is not None:
        crosses_threshold = ci[0] <= threshold <= ci[1] or ci[0] <= -threshold <= ci[1]
        if abs_effect < threshold:
            flags.append("Point estimate is smaller than the supplied clinical threshold.")
        if crosses_threshold:
            flags.append("Approximate 95% CI crosses the supplied clinical threshold.")

    result = ContinuousResult(
        outcome_type="continuous",
        mean_difference=rounded(effect) or 0.0,
        standard_error=rounded(se) or 0.0,
        ci95=ci,
        ci_method="Welch t interval for two independent groups (unequal variances)",
        degrees_of_freedom=None if df is None else round(df, 2),
        group_a_individual_interval_approx=prediction_interval(args.mean_a, args.sd_a, args.n_a),
        group_b_individual_interval_approx=prediction_interval(args.mean_b, args.sd_b, args.n_b),
        sd_to_effect_ratio_a=rounded(ratio_a),
        sd_to_effect_ratio_b=rounded(ratio_b),
        max_sd_to_between_group_effect_ratio=rounded(max_ratio),
        clinical_threshold=threshold,
        crosses_clinical_threshold=crosses_threshold,
        flags=flags,
        assumptions=[
            "Approximate normal-theory calculations.",
            "Groups are treated as independent. Split-mouth, crossover and clustered data need the SD of the paired "
            "differences or a model that handles the clustering.",
            "CI is Welch's t interval with Welch-Satterthwaite degrees of freedom; it does not assume equal variances.",
            "Individual intervals are 95% prediction intervals for one new patient, mean +/- t(n-1) x SD x sqrt(1 + 1/n), "
            "and assume approximate normality.",
        ],
    )
    return asdict(result)


def prediction_interval(mean: float, sd: float, n: int) -> list[float]:
    return interval(mean, sd * math.sqrt(1 + 1 / n), t_critical_95(n - 1))


def binary(args: argparse.Namespace) -> dict[str, Any]:
    risk_a = args.events_a / args.n_a
    risk_b = args.events_b / args.n_b
    rd = risk_a - risk_b
    ci = newcombe_interval(args.events_a, args.n_a, args.events_b, args.n_b)
    rr = safe_div(risk_a, risk_b)
    odds_a = safe_div(args.events_a, args.n_a - args.events_a)
    odds_b = safe_div(args.events_b, args.n_b - args.events_b)
    or_value = None if odds_a is None or odds_b is None else safe_div(odds_a, odds_b)
    nnt = None if rd == 0 else 1 / abs(rd)
    flags: list[str] = []

    if min(args.events_a, args.events_b, args.n_a - args.events_a, args.n_b - args.events_b) < 5:
        flags.append("Sparse cells present; exact methods or continuity correction may be needed.")
    if ci[0] <= 0 <= ci[1]:
        flags.append("Approximate 95% CI for risk difference crosses the null.")

    result = BinaryResult(
        outcome_type="binary",
        risk_a=rounded(risk_a) or 0.0,
        risk_b=rounded(risk_b) or 0.0,
        absolute_risk_difference=rounded(rd) or 0.0,
        risk_ratio=rounded(rr),
        odds_ratio=rounded(or_value),
        nnt_or_nnh=rounded(nnt),
        ci95_risk_difference=ci,
        ci_method="Newcombe hybrid score interval (method 10) for two independent proportions",
        flags=flags,
        assumptions=[
            "Groups are treated as independent; paired or clustered sites need another method.",
            "CI for the risk difference is Newcombe's hybrid score interval (Newcombe 1998, PMID 9595617), built from "
            "the Wilson score interval of each group. It stays usable with zero events.",
            "NNT/NNH is reported as absolute 1/risk difference magnitude and needs clinical direction from outcome desirability.",
        ],
    )
    return asdict(result)


def diagnostic(args: argparse.Namespace) -> dict[str, Any]:
    fpr = 1 - args.specificity
    fnr = 1 - args.sensitivity
    lr_pos = safe_div(args.sensitivity, fpr)
    lr_neg = safe_div(fnr, args.specificity)
    dor = None if lr_pos is None or lr_neg is None else safe_div(lr_pos, lr_neg)
    flags: list[str] = []

    # A ratio shown as null has no finite value. Say which kind: no upper limit, or 0/0.
    if fpr == 0 and args.sensitivity == 0:
        flags.append("Sensitivity is 0 and specificity is 1, so LR+ and the diagnostic odds ratio are 0/0 and have no value; they are shown as null.")
    elif fpr == 0:
        flags.append("Specificity is 1, so LR+ and the diagnostic odds ratio have no upper limit (division by zero); they are shown as null.")
    if args.specificity == 0 and fnr == 0:
        flags.append("Sensitivity is 1 and specificity is 0, so LR- and the diagnostic odds ratio are 0/0 and have no value; they are shown as null.")
    elif args.specificity == 0:
        flags.append("Specificity is 0, so LR- has no upper limit (division by zero); it and the diagnostic odds ratio are shown as null.")
    elif fnr == 0 and fpr != 0:
        flags.append("Sensitivity is 1, so LR- is 0 and the diagnostic odds ratio has no upper limit (division by zero); it is shown as null.")

    if args.sensitivity < 0.8 or args.specificity < 0.8:
        flags.append("Sensitivity or specificity below 0.80; clinical role depends heavily on context and consequences.")
    if lr_pos is not None and lr_pos < 5:
        flags.append("LR+ below 5; positive tests may not strongly rule in disease.")
    if lr_neg is not None and lr_neg > 0.2:
        flags.append("LR- above 0.2; negative tests may not strongly rule out disease.")

    # Accuracy = prevalence x sensitivity + (1 - prevalence) x specificity, so it lies between the two.
    accuracy_consistent = None
    prevalence = None
    if args.accuracy is not None:
        acc, sens_p, spec_p = args.accuracy, args.sensitivity_printed, args.specificity_printed
        lowest = min(sens_p.value - sens_p.half_unit, spec_p.value - spec_p.half_unit)
        highest = max(sens_p.value + sens_p.half_unit, spec_p.value + spec_p.half_unit)
        accuracy_consistent = lowest - 1e-9 <= acc.value + acc.half_unit and acc.value - acc.half_unit <= highest + 1e-9
        acc = acc.value
        if args.sensitivity != args.specificity:
            share = (acc - args.specificity) / (args.sensitivity - args.specificity)
            prevalence = rounded(share) if 0 <= share <= 1 else None
        if not accuracy_consistent:
            flags.append(f"Accuracy {args.accuracy.text} lies outside sensitivity {args.sensitivity:g} and specificity "
                         f"{args.specificity:g}. If all three come from one 2x2 table, accuracy is a weighted mean of "
                         f"the two, so it cannot. Averages over folds, readers or subgroups need not fit. {NOT_A_FINDING}")

    result = DiagnosticResult(
        outcome_type="diagnostic_accuracy",
        sensitivity=rounded(args.sensitivity) or 0.0,
        specificity=rounded(args.specificity) or 0.0,
        false_positive_rate=rounded(fpr) or 0.0,
        false_negative_rate=rounded(fnr) or 0.0,
        positive_likelihood_ratio=rounded(lr_pos),
        negative_likelihood_ratio=rounded(lr_neg),
        diagnostic_odds_ratio=rounded(dor),
        accuracy_consistent=accuracy_consistent,
        implied_prevalence=prevalence,
        flags=flags,
        assumptions=[
            "Inputs are proportions from 0 to 1.",
            "No confidence intervals are computed unless raw 2x2 counts are available.",
            "PPV/NPV require prevalence and are not derived here.",
        ],
    )
    return asdict(result)


# ---------------------------------------------------------------------------
# Consistency checks: numbers that cannot be true together.
# Each check returns flags, never a verdict on intent. A typo, a swapped column,
# a wrong n or a copy error can all produce an impossible number.
# ---------------------------------------------------------------------------

NOT_A_FINDING = "This is a flag, not a finding: it shows that the printed numbers cannot all be right, not why."
RARE_NOT_A_FINDING = "This is a flag, not a finding: it shows a pattern that chance rarely gives, not why."


@dataclass(frozen=True)
class Printed:
    """A number as the paper prints it: its value and how many decimals it shows."""

    text: str
    value: float
    decimals: int

    @property
    def half_unit(self) -> float:
        """Half of the last printed digit: the most that rounding can have moved the value."""
        return 0.5 * 10 ** -self.decimals


def printed_number(value: str) -> Printed:
    text = value.strip().lstrip("+")
    if any(mark in text.lower() for mark in ("e", "n", "i")):
        raise argparse.ArgumentTypeError("write the number as the paper prints it, without an exponent")
    try:
        parsed = float(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not math.isfinite(parsed):
        raise argparse.ArgumentTypeError("must be a finite number")
    decimals = len(text.split(".", 1)[1]) if "." in text else 0
    return Printed(text, parsed, decimals)


def printed_sd(value: str) -> Printed:
    parsed = printed_number(value)
    if parsed.value < 0:
        raise argparse.ArgumentTypeError("an SD cannot be negative")
    return parsed


def printed_proportion(value: str) -> Printed:
    parsed = printed_number(value)
    if not 0 <= parsed.value <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return parsed


def round_half_up(value: float, decimals: int) -> float:
    return float(Decimal(repr(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP))


def whole_numbers_exist(n: int, total: int, square_sum: int) -> bool:
    """Whether some n whole numbers (n of 2 or more) have this total and this sum of squares."""
    if (square_sum - total) % 2:  # x and x squared are both odd or both even
        return False
    share, extra = divmod(total, n)  # the most even split: values share and share + 1
    if square_sum < n * share * share + extra * (2 * share + 1):
        return False
    if n == 2:  # the two values differ by the root of this number
        gap = 2 * square_sum - total * total
        return math.isqrt(gap) ** 2 == gap
    if n == 3:  # try each first value; the other two must then exist
        reach = math.isqrt(square_sum - total * total // 3) + 1
        return any(2 * (square_sum - x * x) >= (total - x) ** 2 and whole_numbers_exist(2, total - x, square_sum - x * x)
                   for x in range(share - reach, share + reach + 2))
    if n == 4 and total % 2 == 0:  # possible when this rest is a sum of three squares (Legendre)
        rest = square_sum - (total // 2) ** 2
        while rest and rest % 4 == 0:
            rest //= 4
        return rest % 8 != 7
    return True  # 4 values with an odd total, and 5 values or more: parity and the most even split are enough


def grim(args: argparse.Namespace) -> dict[str, Any]:
    is_percent = args.percent is not None
    target: Printed = args.percent if is_percent else args.mean
    units = args.n if is_percent else args.n * args.items  # how many whole numbers the value is built from
    scale = 100.0 if is_percent else 1.0
    step = scale / units
    unit = 10.0 ** -target.decimals
    testable = step > unit * (1 + 1e-9)
    centre = target.value * units / scale
    tolerance = target.half_unit + 1e-9

    def value_of(k: int) -> float:
        return scale * k / units

    candidates = range(math.floor(centre) - 2, math.ceil(centre) + 3)
    if is_percent:
        candidates = [k for k in candidates if 0 <= k <= args.n]
    totals = [k for k in candidates if abs(value_of(k) - target.value) <= tolerance]

    flags: list[str] = []
    nearest = None
    consistent: bool | None = None
    what = f"{target.text}% of {args.n}" if is_percent else f"a mean of {target.text} from {units} whole numbers"
    if testable:
        consistent = bool(totals)
        if not consistent:
            shown = sorted({round_half_up(value_of(k), target.decimals) for k in candidates})
            below = [v for v in shown if v < target.value]
            above = [v for v in shown if v > target.value]
            nearest = [below[-1] if below else None, above[0] if above else None]
            flags.append(
                f"No whole {'count' if is_percent else 'total'} gives {what}: the nearest possible values are "
                f"{nearest[0]} and {nearest[1]}. A typo, a different n (dropouts, missing data) or values that are "
                f"not whole numbers can explain it. {NOT_A_FINDING}"
            )

    sd_consistent: bool | None = None
    if args.sd is not None and not is_percent and args.items == 1 and totals:
        s, hs = args.sd.value, args.sd.half_unit
        window = range(math.ceil((target.value - tolerance) * units), math.floor((target.value + tolerance) * units) + 1)
        sd_consistent = False
        for total in window:
            low = (units - 1) * max(s - hs, 0.0) ** 2 + total * total / units
            high = (units - 1) * (s + hs) ** 2 + total * total / units
            if any(whole_numbers_exist(units, total, square_sum)
                   for square_sum in range(math.ceil(low - 1e-9), math.floor(high + 1e-9) + 1)):
                sd_consistent = True
                break
        if not sd_consistent:
            flags.append(
                f"No set of {units} whole numbers with this mean has an SD of {args.sd.text} (GRIMMER). {NOT_A_FINDING}"
            )

    assumptions = [
        "Each patient contributes whole numbers: a count, a whole-number score or a yes/no." if not is_percent
        else "The percentage is a whole count of patients divided by n.",
        "Rounding to the printed decimals is allowed in both directions.",
        "Not for averages of averages: a patient's mean probing depth over many sites is not a whole number, so a "
        "group mean of patient means cannot be tested. A site-level mean can, with n = the number of sites.",
    ]
    if not testable:
        assumptions.append(f"With {units} values and {target.decimals} decimals every value is possible, so the test "
                           "cannot judge this number.")
    if args.sd is not None and sd_consistent is None:
        assumptions.append("The SD was not tested: the test needs one whole number per patient (--items 1) and a "
                           "possible mean.")
    return {
        "test": "GRIM for a percentage" if is_percent else "GRIM",
        "value": target.value,
        "n": args.n,
        "items": None if is_percent else args.items,
        "testable": testable,
        "consistent": consistent,
        "nearest_possible": nearest,
        "sd_consistent": sd_consistent,
        "flags": flags,
        "assumptions": assumptions,
    }


def bounded(args: argparse.Namespace) -> dict[str, Any]:
    low, high, n = args.min.value, args.max.value, args.n
    mean, sd = args.mean, args.sd
    within = low - mean.half_unit <= mean.value <= high + mean.half_unit
    middle = (low + high) / 2
    closest = min(max(middle, mean.value - mean.half_unit), mean.value + mean.half_unit)  # rounding moves the mean
    closest = min(max(closest, low), high)
    widest = math.sqrt(max((high - closest) * (closest - low), 0.0) * n / (n - 1))
    at_mean = min(max(mean.value, low), high)
    printed_ceiling = math.sqrt(max((high - at_mean) * (at_mean - low), 0.0) * n / (n - 1))
    sd_possible = sd.value - sd.half_unit <= widest + 1e-12
    flags: list[str] = []
    if not within:
        flags.append(f"The mean {mean.text} lies outside the limits {args.min.text} to {args.max.text}. {NOT_A_FINDING}")
    elif not sd_possible:
        flags.append(
            f"An SD of {sd.text} is impossible for a mean of {mean.text} between {args.min.text} and {args.max.text} "
            f"with n = {n}: the largest possible SD is {printed_ceiling:.3f}, with every value at one of the two "
            f"limits. An SE printed as SD, a wrong scale or a typo can explain it. {NOT_A_FINDING}"
        )
    return {
        "consistent": within and sd_possible,
        "mean_within_limits": within,
        "max_possible_sd": rounded(printed_ceiling),
        "flags": flags,
        "assumptions": [
            "The limits are the ends of the scale, taken as exact. For the smallest and largest values a paper reports, "
            "widen them by half of their last digit first (a range of 1.0 to 4.0 becomes 0.95 to 4.05).",
            "Largest variance = (max - mean)(mean - min) x n/(n - 1) (the Bhatia-Davis bound for a sample).",
            "The verdict allows for the rounding of the printed mean and SD; max_possible_sd is for the printed mean.",
        ],
    }


def overlap(args: argparse.Namespace) -> dict[str, Any]:
    dice, jaccard = args.dice, args.jaccard

    def dice_of(j: float) -> float:
        return 2 * j / (1 + j)

    below = dice.value + dice.half_unit < jaccard.value - jaccard.half_unit - 1e-12
    above = dice.value - dice.half_unit > dice_of(min(jaccard.value + jaccard.half_unit, 1.0)) + 1e-12
    flags: list[str] = []
    if below:
        flags.append(f"Dice {dice.text} is below IoU {jaccard.text}. For the same outlines Dice is never below IoU. "
                     f"Swapped columns can explain it. {NOT_A_FINDING}")
    if above:
        flags.append(f"Dice {dice.text} is above {dice_of(jaccard.value):.4f}, the most an IoU of {jaccard.text} allows "
                     f"(Dice = 2 IoU / (1 + IoU) for one image, and at most that for a mean). {NOT_A_FINDING}")
    return {
        "consistent": not (below or above),
        "dice_from_jaccard": rounded(dice_of(jaccard.value)),
        "jaccard_from_dice": rounded(dice.value / (2 - dice.value)),
        "flags": flags,
        "assumptions": [
            "Both values describe the same outlines: per image, or averaged over the same images.",
            "For one image Dice = 2 IoU / (1 + IoU). Averaged over images, IoU <= mean Dice <= 2 x mean IoU / (1 + mean IoU).",
        ],
    }


def normal_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2))


def normal_quantile(p: float) -> float:
    low, high = -40.0, 40.0
    for _ in range(200):
        middle = (low + high) / 2
        if normal_cdf(middle) < p:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def upper_incomplete_gamma(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x): series below a + 1, continued fraction above."""
    if x <= 0:
        return 1.0
    front = math.exp(-x + a * math.log(x) - math.lgamma(a))
    if x < a + 1:
        term = total = 1.0 / a
        step = a
        for _ in range(100000):
            step += 1
            term *= x / step
            total += term
            if abs(term) < abs(total) * 1e-16:
                break
        return max(0.0, 1.0 - front * total)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 100000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = d if abs(d) > tiny else tiny
        c = b + an / c
        c = c if abs(c) > tiny else tiny
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-16:
            break
    return front * h


def p_of(stat: str, value: float, df: list[float]) -> float:
    """p as papers report it: two-sided for t, z and r; upper tail for F and chi-square."""
    if stat == "z":
        return math.erfc(abs(value) / math.sqrt(2))
    if stat == "t":
        return t_two_sided_tail(abs(value), df[0])
    if stat == "r":
        r = abs(value)
        if r >= 1:
            return 0.0  # a perfect correlation: p is 0
        return t_two_sided_tail(r * math.sqrt(df[0] / (1 - r * r)), df[0])
    if stat == "F":
        if value <= 0:
            return 1.0
        return regularized_incomplete_beta(df[1] / 2, df[0] / 2, df[1] / (df[1] + df[0] * value))
    return upper_incomplete_gamma(df[0] / 2, value / 2)  # chi2


def printed_p(value: str) -> tuple[str, Printed]:
    text = value.strip().lower().replace(" ", "").replace("p", "", 1).replace("≤", "<=").replace("≥", ">=")
    for sign in ("<=", ">=", "<", ">", "="):
        if text.startswith(sign):
            number = printed_number(text[len(sign):])
            break
    else:
        sign, number = "=", printed_number(text)
    if not 0 <= number.value <= 1:
        raise argparse.ArgumentTypeError("a p value lies between 0 and 1")
    return sign, number


def pcheck(args: argparse.Namespace) -> dict[str, Any]:
    stat, value, df = args.stat, args.value, args.df_values
    sign, reported = args.p
    centre = p_of(stat, value.value, df)
    size = abs(value.value) if stat in ("t", "z", "r") else value.value
    # A df printed with decimals (Welch) is rounded too. p need not change in one direction across that range,
    # so try 11 points across it, not only its two ends.
    corners = [[]]
    for d, half in zip(df, args.df_halves):
        points = [d + half * k / 5 for k in range(-5, 6)] if half else [d]
        corners = [c + [x] for c in corners for x in points if x > 0]
    p_high = max(p_of(stat, max(size - value.half_unit, 0.0), c) for c in corners)  # a smaller test value gives a larger p
    p_low = min(p_of(stat, size + value.half_unit, c) for c in corners)
    if sign == "=":
        consistent = reported.value - reported.half_unit <= p_high + 1e-12 and reported.value + reported.half_unit >= p_low - 1e-12
        reported_significant = reported.value <= 0.05
    elif sign in ("<", "<="):
        consistent = p_low < reported.value + 1e-12
        reported_significant = reported.value <= 0.05
    else:
        consistent = p_high > reported.value - 1e-12
        reported_significant = False if reported.value >= 0.05 else None
    beyond = (sign == "<" and reported.value == 0) or (sign == ">" and reported.value == 1)  # below 0 or above 1
    if beyond:
        consistent = False
    one_tailed = (sign == "=" and stat in ("t", "z", "r") and not consistent
                  and reported.value - reported.half_unit <= p_high / 2 + 1e-12
                  and reported.value + reported.half_unit >= p_low / 2 - 1e-12)
    decision_error = (not consistent and reported_significant is not None
                      and ((reported_significant and p_low > 0.05) or (not reported_significant and p_high <= 0.05)))
    df_text = ",".join(f"{x:g}" for x in df) if df else "none"
    flags: list[str] = []
    recomputed = f"the recomputed p is {centre:.4f} ({p_low:.4f} to {p_high:.4f} for the rounding of the test value)"
    if beyond:
        flags.append(f"No test gives p {sign} {reported.text}: a p value lies between 0 and 1. For {stat} = {value.text} with "
                     f"df {df_text} {recomputed}. Software prints a very small p as .000, and p < 0.001 is then meant. "
                     f"{NOT_A_FINDING}")
    elif one_tailed:
        flags.append(f"The printed p ({sign} {reported.text}) does not fit a two-sided test of {stat} = {value.text} with df "
                     f"{df_text}: {recomputed}. It is half of that, so it matches a one-tailed test, and then every printed "
                     f"number can be right. Check whether the paper says the test was one-tailed and why. This is a flag, "
                     f"not a finding.")
    elif not consistent:
        flags.append(f"The printed p ({sign} {reported.text}) cannot come from {stat} = {value.text} with df {df_text}: "
                     f"{recomputed}. A typo in the test value, the df or the p, a one-tailed test or a corrected p can "
                     f"explain it. {NOT_A_FINDING}")
    if decision_error:
        flags.append("The printed p and the recomputed p fall on different sides of 0.05, so the conclusion drawn from "
                     "this test changes." if not one_tailed else
                     "The one-tailed and the two-sided p fall on different sides of 0.05, so the conclusion depends on that "
                     "choice.")
    return {
        "recomputed_p": round(centre, 6),
        "p_range": [round(p_low, 6), round(p_high, 6)],
        "consistent": consistent,
        "decision_error": decision_error,
        "flags": flags,
        "assumptions": [
            "p is two-sided for t, z and r, and the upper tail for F and chi-square, as papers usually report them.",
            "The range allows for the rounding of the printed test value, and of a df printed with decimals (Welch).",
            "A p corrected for multiple tests (Bonferroni, Holm) or from a different test (Welch, a mixed model, a "
            "non-parametric test) will not match; read the methods before calling it an error.",
            "Also check the degrees of freedom against the patients: a paired t-test in n patients has n - 1, two "
            "independent groups have n1 + n2 - 2. More df than that often means teeth or sites were counted as patients.",
        ],
    }


def parse_row(text: str) -> tuple[float, float, int, float, float, int]:
    parts = [part.strip() for part in text.split(",")]
    if len(parts) != 6:
        raise argparse.ArgumentTypeError("a row needs six numbers: mean A, SD A, n A, mean B, SD B, n B")
    mean_a, sd_a, mean_b, sd_b = (finite_number(parts[i]) for i in (0, 1, 3, 4))
    n_a, n_b = group_size(parts[2]), group_size(parts[5])
    if sd_a < 0 or sd_b < 0:
        raise argparse.ArgumentTypeError("an SD cannot be negative")
    return mean_a, sd_a, n_a, mean_b, sd_b, n_b


def baseline(args: argparse.Namespace) -> dict[str, Any]:
    rows = [parse_row(text) for text in args.row]
    p_values: list[float | None] = []  # None: the same constant in both arms (SD 0), which allocation cannot change
    equal_means = 0
    for mean_a, sd_a, n_a, mean_b, sd_b, n_b in rows:
        df = n_a + n_b - 2
        pooled = ((n_a - 1) * sd_a ** 2 + (n_b - 1) * sd_b ** 2) / df
        se = math.sqrt(pooled * (1 / n_a + 1 / n_b))
        if se == 0 and mean_a == mean_b:
            p_values.append(None)
            continue
        if mean_a == mean_b:
            equal_means += 1
        p_values.append(0.0 if se == 0 else t_two_sided_tail(abs(mean_a - mean_b) / se, df))
    tested = [(p, row) for p, row in zip(p_values, rows) if p is not None]

    def combined(ps: list[float]) -> tuple[float | None, float | None]:
        if not ps:
            return None, None
        z = sum(normal_quantile(min(max(p, 1e-4), 1 - 1e-4)) for p in ps) / math.sqrt(len(ps))
        return 1 - normal_cdf(z), normal_cdf(z)

    too_similar, too_different = combined([p for p, _ in tested])
    unequal = [p for p, row in tested if row[0] != row[3]]
    similar_without_equal, _ = combined(unequal)
    flags: list[str] = []
    enough = len(tested) >= 5
    if enough and too_similar is not None and too_similar < 0.01:
        flags.append(f"The baseline means are more alike between the arms than chance usually gives (chance of arms "
                     f"this alike, if the rows were unrelated: {too_similar:.2g}). Rounding of the printed means, stratified or minimised "
                     f"randomisation, few or related variables can cause it (Bolland 2019). {RARE_NOT_A_FINDING}")
    if enough and too_different is not None and too_different < 0.01:
        flags.append(f"The baseline means differ between the arms more than chance usually gives (chance of arms this "
                     f"different, if the rows were unrelated: {too_different:.2g}). Check the randomisation and allocation concealment. {RARE_NOT_A_FINDING}")
    assumptions = [
        "Two independent randomised arms. Not for split-mouth, crossover or cluster designs, where the arms are not "
        "separate groups of patients, and not for non-randomised studies.",
        "Continuous variables, each compared with Student's t-test; p values combined with Stouffer's method "
        "(Carlisle 2017). p values of 0 or 1 are counted as 0.0001 or 0.9999.",
        "The rows are taken as independent. Related rows (probing depth and attachment level, age and years of smoking) "
        "tend to agree, so a small combined p is then more common than it says. Report this limit and do not read the "
        "combined p as an exact chance.",
        "Rows with equal rounded means give p = 1; rounding alone can make arms look too alike (Bolland 2019), so "
        "p_too_similar_without_equal_rows leaves those rows out.",
    ]
    if len(p_values) > len(tested):
        assumptions.append("Rows with the same constant in both arms (SD 0, equal means) cannot be tested: they get no p "
                           "and are left out of the combination and of the 5-row minimum.")
    if not enough:
        assumptions.append("Fewer than 5 testable rows: too few to judge, so no flag is raised.")
    return {
        "row_p_values": [None if p is None else round(p, 4) for p in p_values],
        "untestable_rows": len(p_values) - len(tested),
        "p_too_similar": None if too_similar is None else round(too_similar, 6),
        "p_too_different": None if too_different is None else round(too_different, 6),
        "p_too_similar_without_equal_rows": None if similar_without_equal is None else round(similar_without_equal, 6),
        "rows_with_equal_means": equal_means,
        "flags": flags,
        "assumptions": assumptions,
    }


def significant_digits(text: str) -> int:
    significand = text.lower().split("e", 1)[0]  # the exponent of 1.2e-04 is not a digit of precision
    digits = "".join(ch for ch in significand if ch.isdigit()).lstrip("0")
    return len(digits)


MISSING_MARKERS = {"", "na", "n/a", "nan", ".", "-", "nd", "missing"}
IDENTIFIER_NAME = re.compile(r"^(|id|#|no\.?|nr|number|code|index|level_0|row|rownames|obs|unnamed(:\s*\d+)?|\.\.\.\d+|"
                             r"(patient|subject|animal|case|record|sample|specimen)"
                             r"([ _-]?(id|no\.?|nr|number|code))?|.*[ _-]id)$", re.IGNORECASE)


def datafile(args: argparse.Namespace) -> dict[str, Any]:
    with open(args.csv, newline="", encoding="utf-8-sig") as handle:
        table = [row for row in csv.reader(handle)]
    if not table:
        raise ValueError("the file is empty")
    header, body = table[0], table[1:]
    width = len(header)

    def cell(row: list[str], col: int) -> str:
        text = row[col].strip() if col < len(row) else ""
        return "" if text.lower() in MISSING_MARKERS else text

    def number(text: str) -> float | None:
        try:
            value = float(text)
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    def censored(text: str) -> bool:  # a value below or above a limit, such as <0.1 or >= 60
        return re.match(r"^(<=|>=|<|>|≤|≥)\s*[-+]?(\d|\.\d)", text) is not None

    def summary(text: str) -> bool:  # a results-table cell such as 4.20 (1.10), 4.20 [3.1-5.0] or 4.20 ± 1.10
        return re.match(r"^[-+]?(\d|\.\d)[\d.]*\s*(\(|\[|±|\+/-)", text) is not None

    # A column counts when at least half of its filled cells are numbers, censored values or table cells such as
    # 4.20 (1.10). Those other cells stay in the comparison as text, so "<0.1" and "<0.2" still tell rows apart.
    numeric: list[int] = []
    for col in range(width):
        cells = [cell(row, col) for row in body if cell(row, col)]
        if cells and 2 * sum(number(text) is not None or censored(text) or summary(text) for text in cells) >= len(cells):
            numeric.append(col)
    def row_numbers(col: int) -> bool:  # 0, 1, 2, ... or 1, 2, 3, ... down every row: a number added when saving
        cells = [cell(row, col) for row in body]
        if len(cells) < 3 or not all(re.fullmatch(r"\d+", text) for text in cells):
            return False
        return int(cells[0]) in (0, 1) and all(int(b) == int(a) + 1 for a, b in zip(cells, cells[1:]))

    identifiers = [col for col in numeric if IDENTIFIER_NAME.match(header[col].strip())]
    measures = [col for col in numeric if col not in identifiers]

    token = r"(?<![\d.])[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?"  # a sign only where it starts a number: 3.1-5.0 is a range

    def step_of(values: list[str]) -> float:
        """The real step of a column: the coarsest printed step, or a coarser one that every distance from the
        lowest value is a multiple of. A 0-10 score written as 3.00 moves in whole points, not hundredths, and so
        does one that starts at 0.50."""
        printed = max(10.0 ** Decimal(text).as_tuple().exponent for text in values)
        lowest = min(Decimal(text) for text in values)
        distances = [Decimal(text) - lowest for text in values]
        largest = max(distances)
        if largest == 0:
            return printed
        for power in range(math.floor(math.log10(largest)), -13, -1):
            for step in (Decimal(10) ** power, 5 * Decimal(10) ** (power - 1)):
                if float(step) < printed * (1 - 1e-9):
                    return printed
                if all(x % step == 0 for x in distances):
                    return float(step)
        return printed

    def compared(text: str) -> str:  # numbers by value, inside table cells too: 4.20 (1.10) = 4.2 (1.1)
        value = number(text)
        if value is not None:
            return repr(value)
        return re.sub(token, lambda found: repr(float(found.group())), "".join(text.split()))  # spacing ignored

    # How likely two rows are to match by chance in one column: how often two of its cells are equal, counted over
    # the pairs of rows that are not whole copies of each other, so the copies under test do not raise their own
    # chance. A cell is one value, so a count and its percentage (9 (45%)) count once. This follows the real shape
    # of the data (yes/no, a short scale, bell-shaped ages). A floor comes from spread and precision: a number with
    # step u in a range r matches another about u / (r + u) of the time, and a cell with several numbers matches at
    # most as often as its least likely number (a count and its percentage move together, a mean and its SD may),
    # so a small file with all-different values is not taken to never match.
    def match_part(col: int) -> tuple[float, float]:
        position = measures.index(col)
        cells = [compared(cell(row, col)) for row in body if cell(row, col)]
        tokens = [re.findall(token, cell(row, col)) for row in body]
        floors = []
        places = list(range(max((len(found) for found in tokens), default=0)))
        # A percentage follows from the count beside it, and its printed decimals add no information: leave it out.
        shares = {place for text in (cell(row, col) for row in body)
                  for place, found in enumerate(re.finditer(token, text)) if re.match(r"\s*%", text[found.end():])}
        if not shares and len(places) == 2 and re.search(r"\b(n|no\.?|number|count)\b[^%]*%", header[col], re.IGNORECASE):
            shares = {1}  # "n (%)" in the column name, and cells such as 9 (45)
        for place in [place for place in places if place not in shares] or places:
            values = [found[place] for found in tokens if len(found) > place]
            unit = step_of(values)
            spread = max(float(text) for text in values) - min(float(text) for text in values)
            floors.append(unit / (spread + unit))
        counts: dict[str, int] = {}
        for text in cells:
            counts[text] = counts.get(text, 0) + 1
        copies = sum(times * (times - 1) for key, times in key_count.items() if key[position])
        pairs = len(cells) * (len(cells) - 1) - copies
        same = sum(count * (count - 1) for count in counts.values()) - copies
        return (min(floors) if floors else 0.0), (same / pairs if pairs > 0 else 0.0)

    seen: dict[tuple[str, ...], int] = {}
    key_count: dict[tuple[str, ...], int] = {}  # how many rows share each whole row of numbers
    duplicates: list[dict[str, int]] = []
    patterns: dict[tuple[int, ...], int] = {}  # which columns a row filled: rows match only within one pattern
    comparable = 0  # rows with at least two numbers to compare
    for index, row in enumerate(body, start=2):  # line 1 is the header
        key = tuple(compared(cell(row, col)) for col in measures)
        if sum(1 for part in key if part) < 2:
            continue
        comparable += 1
        filled = tuple(col for col, part in zip(measures, key) if part)
        patterns[filled] = patterns.get(filled, 0) + 1
        key_count[key] = key_count.get(key, 0) + 1
        if key in seen:
            duplicates.append({"row": index, "same_as": seen[key]})
        else:
            seen[key] = index

    ratios: list[dict[str, Any]] = []
    for i, first in enumerate(measures):
        for second in measures[i + 1:]:
            matches: dict[float, list[float]] = {}
            usable = 0
            for row in body:
                a, b = cell(row, first), cell(row, second)
                if number(a) is None or number(b) is None or significant_digits(a) < 4 or significant_digits(b) < 4 \
                        or float(a) == 0:
                    continue
                usable += 1
                key = float(f"{float(b) / float(a):.9g}")
                matches.setdefault(key, []).append(float(a))
            if not matches:
                continue
            ratio, values = max(matches.items(), key=lambda item: len(item[1]))
            rows = len(values)
            # The rows must hold many different values: ten rows of 1.0000 and 1.0000 are not a rescaled copy.
            if rows >= 5 and rows >= 0.5 * usable and 2 * len(set(values)) >= rows:
                ratios.append({"columns": [header[first], header[second]], "ratio": ratio, "rows": rows, "of": usable})

    flags: list[str] = []
    notes: list[str] = []
    for col in measures:
        if row_numbers(col):
            notes.append(f"Column {header[col]} reads 0 or 1, then 2, 3 ... down every row, like a row number added when "
                         f"the file was saved. It was kept because its name does not say so; if it is a row number, "
                         f"rename it index and run again, since row numbers make every row look different.")
    checked = len(measures) >= 2 and comparable >= 2
    if not checked:
        notes.append("Fewer than two rows hold two or more numbers this check can compare, so it could not check this "
                     "file for repeated rows or rescaled columns. Report it as not checked.")
    # Columns that move almost exactly together (|r| of 0.9 or more over 10 or more rows) count as one column,
    # since a match in one brings a match in the other.
    def correlation(first: int, second: int) -> float:
        paired = [(number(cell(row, first)), number(cell(row, second))) for row in body]
        paired = [(a, b) for a, b in paired if a is not None and b is not None]
        if len(paired) < 10:
            return 0.0
        mean_a = sum(a for a, _ in paired) / len(paired)
        mean_b = sum(b for _, b in paired) / len(paired)
        spread_a = sum((a - mean_a) ** 2 for a, _ in paired)
        spread_b = sum((b - mean_b) ** 2 for _, b in paired)
        if spread_a == 0 or spread_b == 0:
            return 0.0
        return sum((a - mean_a) * (b - mean_b) for a, b in paired) / math.sqrt(spread_a * spread_b)

    groups: list[list[int]] = []
    for col in measures:
        home = next((group for group in groups if any(abs(correlation(col, other)) >= 0.9 for other in group)), None)
        if home is None:
            groups.append([col])
        else:
            home.append(col)
    # Rows can only match when they filled the same columns, and they match by chance only in those columns.
    # Leaving out whole copies also leaves out pairs that matched everywhere by chance. Put that share back: a
    # column's chance is its share s plus full * (1 - s), where full is the chance of a whole-row match, worked out
    # again until it settles. It matters only with few columns of few values, such as two yes/no columns.
    parts = {col: match_part(col) for col in measures}  # once per column, not once per pattern
    full = 0.0
    for _ in range(200):
        chance_of = {col: max(parts[col][0], parts[col][1] + full * (1 - parts[col][1])) for col in measures}
        settled = math.prod(min(chance_of[col] for col in group) for group in groups) if groups else 0.0
        if abs(settled - full) <= 1e-12 * max(settled, 1e-300):
            break
        full = settled

    def chance_repeats(count: int, chance: float) -> float:
        """Rows expected to repeat an earlier row by chance alone, among `count` rows that match with `chance`:
        count minus the expected number of different rows, with 1 / chance possible rows."""
        if chance <= 0:
            return 0.0
        if chance >= 1:
            return float(count - 1)
        return count + math.expm1(count * math.log1p(-chance)) / chance

    expected = sum(chance_repeats(count, math.prod(min(chance_of[col] for col in group if col in filled)
                                                   for group in groups if any(col in filled for col in group)))
                   for filled, count in patterns.items() if count >= 2) if groups else float("inf")
    if duplicates:
        listed = ", ".join(f"line {d['row']} = line {d['same_as']}" for d in duplicates[:10])
        count = "1 row repeats" if len(duplicates) == 1 else f"{len(duplicates)} rows repeat"
        # How likely chance gives this many repeats or more (Poisson with the expected number of matches)
        repeats = len(duplicates)
        if math.isinf(expected):
            tail = 1.0
        elif expected <= 0:
            tail = 0.0
        else:  # in logs, so a large expected count does not round to zero
            logs = [k * math.log(expected) - expected - math.lgamma(k + 1) for k in range(repeats)]
            top = max(logs)
            tail = max(0.0, 1.0 - math.exp(top) * sum(math.exp(value - top) for value in logs))
        if tail < 0.05:
            flags.append(f"{count} an earlier row in every number ({listed}). A repeated measurement or a template can "
                         f"do this; so can a copy error. Check these rows against the paper. {RARE_NOT_A_FINDING}")
        else:
            notes.append(f"{count} an earlier row in every number ({listed}). The file has too few different values "
                         f"to say whether chance explains this, so it is not flagged. Check these rows against the "
                         f"paper if they should differ.")
    for item in ratios:
        flags.append(f"In {item['rows']} of {item['of']} rows, {item['columns'][1]} is exactly {item['columns'][0]} x "
                     f"{item['ratio']:g}. Values copied and then rescaled look like this; a derived column (a unit "
                     f"change, a normalised copy) does it on purpose. Check what the two columns are. {RARE_NOT_A_FINDING}")
    return {
        "rows": len(body),
        "numeric_columns": [header[col] for col in measures],
        "identifier_columns": [header[col] for col in sorted(identifiers)],
        "checked": checked,
        "duplicate_rows": duplicates,
        "constant_ratios": ratios,
        "flags": flags,
        "notes": notes,
        "assumptions": [
            "The first line holds the column names. Text columns (group names), identifier columns (named like id, "
            "patient or patient_id) and row numbers added when a file is saved (a column named index, row or obs, or "
            "an unnamed column) are left out of the comparison; other numeric columns stay in it. A column that reads "
            "1, 2, 3 ... under another name is kept, with a note.",
            "Numbers are compared by value, so 4.2 and 4.20 are the same. Empty cells and NA count as missing; two "
            "rows match only if they are missing in the same places.",
            "Repeated rows are flagged only when chance would give that many repeats less than 1 time in 20. Chance is judged "
            "from how often each column's own cells repeat between rows that are not whole copies, so yes/no columns, "
            "short scales and bell-shaped values repeat as often as they really do. A cell such as 9 (45%) counts as "
            "one value. A floor comes from the column's spread and printed precision. Columns are taken as "
            "independent, except that columns that "
            "move almost exactly together count as one. Columns that move together more loosely (one outcome at "
            "several times) still make repeats more common than this estimate, so a flag is a reason to check.",
            "A ratio counts only when both values have at least 4 significant digits, so short rounded numbers do not "
            "match by chance; it must hold in at least 5 rows and half of the usable rows.",
            "The file is not compared with random-number generators, and images are not checked.",
        ],
    }


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be > 0")
    return parsed


def group_size(value: str) -> int:
    parsed = int(value)
    if parsed < 2:
        raise argparse.ArgumentTypeError("must be at least 2: one patient has no SD")
    return parsed


def event_count(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return parsed


def finite_number(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise argparse.ArgumentTypeError("must be a finite number")
    return parsed


def standard_deviation(value: str) -> float:
    parsed = finite_number(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("an SD cannot be negative")
    return parsed


def positive_number(value: str) -> float:
    parsed = finite_number(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be > 0")
    return parsed


def proportion(value: str) -> float:
    parsed = float(value)
    if not 0 <= parsed <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    cont = sub.add_parser("continuous", help="Mean difference of two independent groups, Welch t CI, dispersion flags")
    cont.add_argument("--mean-a", type=finite_number, required=True)
    cont.add_argument("--sd-a", type=standard_deviation, required=True)
    cont.add_argument("--n-a", type=group_size, required=True)
    cont.add_argument("--mean-b", type=finite_number, required=True)
    cont.add_argument("--sd-b", type=standard_deviation, required=True)
    cont.add_argument("--n-b", type=group_size, required=True)
    cont.add_argument("--clinical-threshold", type=positive_number,
                      help="Smallest difference that matters clinically, as a positive number in the outcome's unit")
    cont.set_defaults(func=continuous)

    binp = sub.add_parser("binary", help="Risk difference, RR, OR, NNT/NNH screening calculations")
    binp.add_argument("--events-a", type=event_count, required=True)
    binp.add_argument("--n-a", type=positive_int, required=True)
    binp.add_argument("--events-b", type=event_count, required=True)
    binp.add_argument("--n-b", type=positive_int, required=True)
    binp.set_defaults(func=binary)

    diag = sub.add_parser("diagnostic", help="Likelihood ratios from sensitivity and specificity")
    diag.add_argument("--sensitivity", type=printed_proportion, required=True)
    diag.add_argument("--specificity", type=printed_proportion, required=True)
    diag.add_argument("--accuracy", type=printed_proportion,
                      help="Overall accuracy as printed, from 0 to 1: it must lie between sensitivity and specificity")
    diag.set_defaults(func=diagnostic)

    grimp = sub.add_parser("grim", help="GRIM and GRIMMER: is a mean, SD or percentage possible from whole numbers?")
    grimp.add_argument("--mean", type=printed_number, help="Mean as printed, of whole-number values")
    grimp.add_argument("--percent", type=printed_number, help="Percentage of n patients, as printed")
    grimp.add_argument("--n", type=positive_int, required=True, help="Patients (or sites, teeth) behind the value")
    grimp.add_argument("--items", type=positive_int, default=1,
                       help="Whole-number items averaged per patient, for a mean of a multi-item score")
    grimp.add_argument("--sd", type=printed_sd, help="SD as printed, to test with the mean (GRIMMER)")
    grimp.set_defaults(func=grim)

    boundp = sub.add_parser("bounded", help="Is the mean inside the scale, and is the SD possible on that scale?")
    boundp.add_argument("--mean", type=printed_number, required=True)
    boundp.add_argument("--sd", type=printed_sd, required=True)
    boundp.add_argument("--n", type=group_size, required=True)
    boundp.add_argument("--min", type=printed_number, required=True,
                        help="Lowest value of the scale; for a reported smallest value, subtract half of its last digit")
    boundp.add_argument("--max", type=printed_number, required=True,
                        help="Highest value of the scale; for a reported largest value, add half of its last digit")
    boundp.set_defaults(func=bounded)

    overp = sub.add_parser("overlap", help="Can these Dice and IoU (Jaccard) values describe the same outlines?")
    overp.add_argument("--dice", type=printed_proportion, required=True)
    overp.add_argument("--jaccard", type=printed_proportion, required=True, help="IoU, also called Jaccard index")
    overp.set_defaults(func=overlap)

    pchk = sub.add_parser("pcheck", help="Recompute p from a t, z, r, F or chi-square value and its df (statcheck)")
    pchk.add_argument("--stat", choices=["t", "z", "r", "F", "chi2"], required=True)
    pchk.add_argument("--value", type=printed_number, required=True, help="Test value as printed")
    pchk.add_argument("--df", help="Degrees of freedom: one number, or two as 2,20 for F; none for z")
    pchk.add_argument("--p", type=printed_p, required=True, help="p as printed: 0.012, <0.05, <.001, >0.05")
    pchk.set_defaults(func=pcheck)

    basep = sub.add_parser("baseline", help="Are randomised arms more alike, or more different, at baseline than chance gives?")
    basep.add_argument("--row", action="append", required=True,
                       help="One baseline variable: meanA,sdA,nA,meanB,sdB,nB. Repeat for each variable")
    basep.set_defaults(func=baseline)

    filep = sub.add_parser("datafile", help="Repeated rows and columns that are another column times a constant, in a CSV")
    filep.add_argument("--csv", required=True, help="Path to the data file, saved as CSV with a header line")
    filep.set_defaults(func=datafile)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "binary" and (args.events_a > args.n_a or args.events_b > args.n_b):
        parser.error("events cannot exceed n")
    if args.command == "diagnostic":
        args.sensitivity_printed, args.specificity_printed = args.sensitivity, args.specificity
        args.sensitivity, args.specificity = args.sensitivity.value, args.specificity.value
    if args.command == "grim":
        if (args.mean is None) == (args.percent is None):
            parser.error("give either --mean or --percent")
        if args.percent is not None and not 0 <= args.percent.value <= 100:
            parser.error("a percentage lies between 0 and 100")
        if args.percent is not None and (args.sd is not None or args.items != 1):
            parser.error("--sd and --items go with --mean, not with --percent")
        if args.sd is not None and args.n < 2:
            parser.error("an SD needs n of at least 2")
    if args.command == "bounded" and args.min.value >= args.max.value:
        parser.error("--min must be below --max")
    if args.command == "pcheck":
        needed = {"z": 0, "t": 1, "r": 1, "chi2": 1, "F": 2}[args.stat]
        parts = [part.strip() for part in args.df.split(",")] if args.df else []
        try:
            df = [float(part) for part in parts]
        except ValueError:
            parser.error("--df must be numbers, as 38 or 2,20")
        args.df_halves = [0.5 * 10 ** -len(part.split(".", 1)[1]) if "." in part else 0.0 for part in parts]
        if len(df) != needed or any(not math.isfinite(x) or x <= 0 for x in df):
            parser.error(f"{args.stat} needs {needed} positive degrees of freedom")
        if args.stat == "r" and abs(args.value.value) > 1:
            parser.error("a correlation lies between -1 and 1")
        if args.stat in ("F", "chi2") and args.value.value < 0:
            parser.error(f"{args.stat} cannot be negative")
        args.df_values = df
    if args.command == "baseline":
        try:
            for row in args.row:
                parse_row(row)
        except (argparse.ArgumentTypeError, ValueError) as error:
            parser.error(f"--row: {error}")
    if args.command == "datafile":
        try:
            print(json.dumps(args.func(args), indent=2, sort_keys=True))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            parser.error(f"--csv: cannot read the file: {error}")
        return 0
    print(json.dumps(args.func(args), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
