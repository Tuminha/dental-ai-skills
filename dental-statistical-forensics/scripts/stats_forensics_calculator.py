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

Groups are treated as independent. Split-mouth, crossover and clustered data
need the SD of the paired differences or a model that handles the clustering.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass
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

    result = DiagnosticResult(
        outcome_type="diagnostic_accuracy",
        sensitivity=rounded(args.sensitivity) or 0.0,
        specificity=rounded(args.specificity) or 0.0,
        false_positive_rate=rounded(fpr) or 0.0,
        false_negative_rate=rounded(fnr) or 0.0,
        positive_likelihood_ratio=rounded(lr_pos),
        negative_likelihood_ratio=rounded(lr_neg),
        diagnostic_odds_ratio=rounded(dor),
        flags=flags,
        assumptions=[
            "Inputs are proportions from 0 to 1.",
            "No confidence intervals are computed unless raw 2x2 counts are available.",
            "PPV/NPV require prevalence and are not derived here.",
        ],
    )
    return asdict(result)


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
    diag.add_argument("--sensitivity", type=proportion, required=True)
    diag.add_argument("--specificity", type=proportion, required=True)
    diag.set_defaults(func=diagnostic)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "binary" and (args.events_a > args.n_a or args.events_b > args.n_b):
        parser.error("events cannot exceed n")
    print(json.dumps(args.func(args), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
