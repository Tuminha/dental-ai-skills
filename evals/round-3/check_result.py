"""Counts the numbers of RESULT.md again from results/grades.csv. Standard library only.

Use: python3 evals/round-3/check_result.py
Inside a paper every writer and every judge weighs the same. Papers weigh the same.
"""
import csv
import itertools
import pathlib
from fractions import Fraction

ROWS = list(csv.DictReader((pathlib.Path(__file__).parent / "results" / "grades.csv").open()))
MEASURES = {
    "important flaws found, of 100": lambda r: Fraction(100 * int(r["important_found"]), int(r["important_flaws"])),
    "the same, a 'wrong' mark takes nothing away": lambda r: Fraction(100 * int(r["important_found_before_wrong_rule"]), int(r["important_flaws"])),
    "all flaws found, of 100": lambda r: Fraction(100 * int(r["found"]), int(r["flaws"])),
    "points called wrong, per review": lambda r: Fraction(int(r["wrong_points"])),
    "extra important correct points, per review": lambda r: Fraction(int(r["extra_important_points"])),
}


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def by_paper(rows, measure):
    """paper -> request -> mean over the writers and judges in rows"""
    papers = dict.fromkeys(r["paper"] for r in rows)
    return {p: {s: mean(measure(r) for r in rows if r["paper"] == p and r["request"] == s) for s in "ABC"} for p in papers}


def chance(gaps):
    """Exact paired test, two-sided: the share of all ways to swap two requests inside papers with a gap at least this large."""
    seen = abs(sum(gaps))
    patterns = itertools.product((1, -1), repeat=len(gaps))
    return sum(abs(sum(s * g for s, g in zip(signs, gaps))) >= seen for signs in patterns) / 2 ** len(gaps)


def main():
    cuts = {"ALL": ROWS}
    for column in ("writer", "judge"):
        for name in dict.fromkeys(r[column] for r in ROWS):
            cuts[f"{column} {name}"] = [r for r in ROWS if r[column] == name]
    for cut, rows in cuts.items():
        print(cut)
        for name, measure in MEASURES.items():
            table = by_paper(rows, measure)
            line = "  ".join(f"{s} {float(mean(t[s] for t in table.values())):.2f}" for s in "ABC")
            for other in "AB":
                gaps = [t["C"] - t[other] for t in table.values()]
                line += (f" | C-{other} {float(mean(gaps)):+.2f}, p {chance(gaps):.3f}, "
                         f"more in {sum(g > 0 for g in gaps)}, fewer in {sum(g < 0 for g in gaps)}")
            print(f"  {name}: {line}")
    print("PAPERS, important flaws found, of 100")
    for paper, t in by_paper(ROWS, MEASURES["important flaws found, of 100"]).items():
        print(" ", paper, *(f"{s} {float(t[s]):.1f}" for s in "ABC"))


if __name__ == "__main__":
    main()
