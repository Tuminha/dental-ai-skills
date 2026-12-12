"""How round 2 is scored: what the judge is asked, when its answer can be used, the numbers and the verdict.

The judge sees the paper, the answer key and two lists of findings. It does not know which list
came from the side with the skills. For each flaw of the key it says found, missing or stated
the wrong way round, and it points to the finding. It also sorts every finding into one of five
kinds. The paper is the unit of the result: its score is the mean over its runs.
"""
from __future__ import annotations

import itertools
import re

from answer_key import key_block
from common import ARMS, JUDGE_MODEL, document_block, plain_request, r1

GRADES = ("found", "wrong_way", "missing")
KINDS = ("key_flaw", "extra_important", "minor", "wrong", "outside")
GUESSES = ("list_1", "list_2", "cannot_tell")
FIRST_N = 10  # the fairness number counts only a flaw found in the first findings of a list
MIN_PAIRS_PER_PAPER = 2
ALPHA = 0.05
MAX_EXACT_PAPERS = 20  # the exact test tries every pattern of signs, which doubles with each paper
# The limits leave room for the longest review: a list or a judgment that is cut off cannot be used,
# and the long reviews are the ones most at risk. The cost follows the tokens that are written, not the limit.
FLATTEN_SETTINGS = {"model": JUDGE_MODEL, "max_tokens": 48000, "effort": "medium"}
JUDGE_SETTINGS = {"model": JUDGE_MODEL, "max_tokens": 64000, "effort": "high"}
GUESS_SETTINGS = {"model": JUDGE_MODEL, "max_tokens": 8000, "effort": "medium"}

_TEXT = {"type": "string"}
_NUMBER = {"type": "integer"}
_GRADE = {"type": "string", "enum": list(GRADES)}
_SORTED = {"type": "array", "items": {
    "type": "object",
    "properties": {"n": _NUMBER, "kind": {"type": "string", "enum": list(KINDS)}, "why": _TEXT},
    "required": ["n", "kind", "why"],
    "additionalProperties": False,
}}
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "key_flaws": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": _TEXT, "list_1": _GRADE, "list_1_finding": _NUMBER,
                           "list_2": _GRADE, "list_2_finding": _NUMBER},
            "required": ["id", "list_1", "list_1_finding", "list_2", "list_2_finding"],
            "additionalProperties": False,
        }},
        "list_1_findings": _SORTED,
        "list_2_findings": _SORTED,
        "reason": _TEXT,
    },
    "required": ["key_flaws", "list_1_findings", "list_2_findings", "reason"],
    "additionalProperties": False,
}
GUESS_SCHEMA = {
    "type": "object",
    "properties": {"guess": {"type": "string", "enum": list(GUESSES)}, "why": _TEXT},
    "required": ["guess", "why"],
    "additionalProperties": False,
}


# ------------------------------------------------------------------- requests

def lists_block(list_1: list, list_2: list) -> str:
    """The two lists exactly as the judge gets them."""
    return f"<list_1>\n{r1.numbered(list_1)}\n</list_1>\n\n<list_2>\n{r1.numbered(list_2)}\n</list_2>"


def judge_request(pdf_b64: str, key_flaws: list, list_1: list, list_2: list, instructions: str) -> dict:
    text = f"{instructions}\n\n{key_block(key_flaws)}\n\n{lists_block(list_1, list_2)}"
    return plain_request(JUDGE_SETTINGS["model"], [document_block(pdf_b64), {"type": "text", "text": text}],
                         max_tokens=JUDGE_SETTINGS["max_tokens"], effort=JUDGE_SETTINGS["effort"], schema=JUDGE_SCHEMA)


def flatten_request(review_text: str, template: str) -> dict:
    """The request that rewrites one review as a plain list. The words and the format are round 1's."""
    return plain_request(FLATTEN_SETTINGS["model"], template.replace("{review}", review_text),
                         max_tokens=FLATTEN_SETTINGS["max_tokens"], effort=FLATTEN_SETTINGS["effort"],
                         schema=r1.FLATTEN_SCHEMA)


def guess_request(list_1: list, list_2: list, instructions: str) -> dict:
    """The guess of the side is asked with the two lists alone: no paper and no answer key."""
    return plain_request(GUESS_SETTINGS["model"], f"{instructions}\n\n{lists_block(list_1, list_2)}",
                         max_tokens=GUESS_SETTINGS["max_tokens"], effort=GUESS_SETTINGS["effort"], schema=GUESS_SCHEMA)


# ----------------------------------------------------------- the judge's answer

def key_id(text) -> str:
    """The id of a key flaw as the program writes it, also when the judge wrote "k3", "3" or "K3."."""
    match = re.fullmatch(r"\s*[Kk]?\s*(\d+)\s*\.?\s*", str(text))
    return f"K{int(match.group(1))}" if match else str(text)


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def judgement_problems(judgement, key_ids, n_1: int, n_2: int) -> list:
    """Why a judge's answer cannot be used. Empty when it grades every key flaw once, points only to
    findings that exist, and sorts every finding of both lists once."""
    if not isinstance(judgement, dict):
        return ["the answer is not an object"]
    problems = [f"{field} is missing" for field in JUDGE_SCHEMA["required"] if field not in judgement]
    if problems:
        return problems
    rows = judgement["key_flaws"]
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return ["the list of key flaws cannot be read"]
    graded = [key_id(row.get("id")) for row in rows]
    if sorted(graded) != sorted(key_ids):
        problems.append(f"key flaws graded {graded}, expected each of {list(key_ids)} once")
    for which, n in (("list_1", n_1), ("list_2", n_2)):
        for row in rows:
            name, grade, number = key_id(row.get("id")), row.get(which), row.get(f"{which}_finding")
            if grade not in GRADES:
                problems.append(f"{name} has an unknown grade for {which}")
            elif grade == "missing" and number != 0:
                problems.append(f"{name} is missing in {which} but points to finding {number}")
            elif grade != "missing" and not (_is_count(number) and 1 <= number <= n):
                problems.append(f"{name} is {grade} in {which} but points to finding {number}; the list has {n}")
        findings = judgement[f"{which}_findings"]
        if not isinstance(findings, list) or not all(isinstance(row, dict) for row in findings):
            problems.append(f"{which}_findings cannot be read")
            continue
        numbers = [row.get("n") for row in findings]
        if not all(_is_count(number) for number in numbers) or sorted(numbers) != list(range(1, n + 1)):
            problems.append(f"{which}_findings sorts findings {numbers}, expected each of 1 to {n} once")
        if any(row.get("kind") not in KINDS for row in findings):
            problems.append(f"{which}_findings has an unknown kind")
    return problems


def guess_problems(answer) -> list:
    if not isinstance(answer, dict) or answer.get("guess") not in GUESSES:
        return ["the guess names no list"]
    return []


def unblind(judgement: dict, order) -> dict:
    """Turn the judge's list 1 and list 2 back into the two sides, and count.

    A finding that states a key flaw the wrong way round is a wrong statement, whatever kind the
    judge gave it. A finding that a found flaw points to counts as a key flaw, unless the judge
    called the finding wrong: a wrong statement is never dropped. `kind_changes` says how often
    the count differs from the kind the judge wrote.
    """
    sides = {}
    for which, arm in zip(("list_1", "list_2"), order):
        judged = {row["n"]: row["kind"] for row in judgement[f"{which}_findings"]}
        found, wrong_way = {}, {}
        for row in judgement["key_flaws"]:
            if row[which] == "found":
                found[key_id(row["id"])] = row[f"{which}_finding"]
            elif row[which] == "wrong_way":
                wrong_way[key_id(row["id"])] = row[f"{which}_finding"]
        counted = dict(judged)
        for number in found.values():
            if counted[number] != "wrong":
                counted[number] = "key_flaw"
        for number in wrong_way.values():
            counted[number] = "wrong"
        kinds = {kind: sum(1 for value in counted.values() if value == kind) for kind in KINDS}
        by_number = lambda ids: sorted(ids, key=lambda name: (len(name), name))  # noqa: E731
        sides[arm] = {"found": len(found), "wrong_way": len(wrong_way),
                      "missing": len(judgement["key_flaws"]) - len(found) - len(wrong_way),
                      "found_first_10": sum(1 for number in found.values() if number <= FIRST_N),
                      "kinds": kinds, "wrong_statements": kinds["wrong"], "n_findings": len(judged),
                      "kind_changes": sum(1 for number in judged if counted[number] != judged[number]),
                      "found_ids": by_number(found), "wrong_way_ids": by_number(wrong_way)}
    return sides


def unblind_guess(guess: dict, order) -> str:
    """Whether the judge named the list of the side with the skills."""
    if guess["guess"] == "cannot_tell":
        return "cannot_tell"
    return "right" if order[("list_1", "list_2").index(guess["guess"])] == "with" else "wrong"


def pair_row(paper: str, run: int, order, key_flaws: list, judgement: dict, guess: dict | None = None) -> dict:
    """One scored pair: both sides of one paper and run, with the flaws found by type."""
    sides = unblind(judgement, order)
    by_type: dict = {}
    for flaw in key_flaws:
        entry = by_type.setdefault(flaw["type"], {"n": 0, **{arm: 0 for arm in ARMS}})
        entry["n"] += 1
        for arm in ARMS:
            entry[arm] += flaw["id"] in sides[arm]["found_ids"]
    return {"paper": paper, "run": run, "order": list(order), "n_key": len(key_flaws), **sides,
            "guess": unblind_guess(guess, order) if guess else None, "by_type": by_type}


# -------------------------------------------------------------------- numbers

def sign_flip_p(diffs) -> float:
    """The exact paired test, in both directions.

    Each paper gives one gap: the side with the skills minus the side without. If the skills made
    no difference, each gap could as well have had the other sign. The test tries every pattern
    of signs and counts how many give a total at least as far from zero as the real one.
    """
    gaps = [float(gap) for gap in diffs]
    if len(gaps) > MAX_EXACT_PAPERS:
        raise ValueError(f"the exact test is made for at most {MAX_EXACT_PAPERS} papers, not {len(gaps)}")
    if not any(gaps):
        return 1.0
    observed = abs(sum(gaps))
    as_far = sum(1 for signs in itertools.product((1, -1), repeat=len(gaps))
                 if abs(sum(sign * gap for sign, gap in zip(signs, gaps))) >= observed - 1e-12)
    return as_far / 2 ** len(gaps)


def _mean(values: list):
    return sum(values) / len(values) if values else None


def verdict_word(found_diffs, error_diffs) -> str:
    """The word of the result, by the rule that was fixed before the run."""
    found_gap = _mean(list(found_diffs)) or 0.0
    if sign_flip_p(found_diffs) >= ALPHA or found_gap == 0:
        return "Not shown"
    if found_gap < 0:
        return "Worse"
    errs_more = sign_flip_p(error_diffs) < ALPHA and (_mean(list(error_diffs)) or 0.0) > 0
    return "Mixed" if errs_more else "Better"


def first_10_reading(verdict, first_10: dict):
    """What the first findings say about a gain in flaws found. None when the result shows no gain.

    "no_gain": the first findings show no gain at all, so by the plan the gain comes from length.
    "gain_could_be_chance": they show a gain, but one that chance alone could give.
    "gain_holds": the gain is real in the first findings too.
    """
    if verdict not in ("Better", "Mixed") or first_10["mean_gap"] is None:
        return None
    if first_10["mean_gap"] <= 1e-12:
        return "no_gain"
    return "gain_holds" if first_10["p"] < ALPHA else "gain_could_be_chance"


_MEASURES = {
    "found": lambda row, arm: row[arm]["found"] / row["n_key"],
    "first_10": lambda row, arm: row[arm]["found_first_10"] / row["n_key"],
    "wrong_statements": lambda row, arm: row[arm]["wrong_statements"],
    "extra_important": lambda row, arm: row[arm]["kinds"]["extra_important"],  # tested, never part of the word
}


def summarize(pairs: list, papers=(), with_verdict: bool = True) -> dict:
    """The result as the plan defines it.

    A paper with too few scored pairs is left out of the numbers counted per paper, and named. `papers`
    lists the papers of the report, so a paper with no scored pair at all is named too. The other
    figures are counted per review, so they use every scored pair. A pilot gets no verdict.
    """
    by_paper: dict = {paper: [] for paper in papers}
    for pair in pairs:
        by_paper.setdefault(pair["paper"], []).append(pair)
    per_paper, left_out = {}, []
    for paper in sorted(by_paper):
        rows = by_paper[paper]
        if len(rows) < MIN_PAIRS_PER_PAPER:
            left_out.append(paper)
            continue
        entry: dict = {"pairs": len(rows)}
        for name, value in _MEASURES.items():
            means = {arm: _mean([value(row, arm) for row in rows]) for arm in ARMS}
            entry[name] = {**means, "gap": means["with"] - means["without"]}
        per_paper[paper] = entry
    result: dict = {"n_pairs": len(pairs), "n_papers": len(per_paper),
                    "n_pairs_in_main_result": sum(entry["pairs"] for entry in per_paper.values()),
                    "papers_left_out": left_out}
    for name in _MEASURES:
        gaps = {paper: entry[name]["gap"] for paper, entry in per_paper.items()}
        result[name] = {"mean": {arm: _mean([entry[name][arm] for entry in per_paper.values()]) for arm in ARMS},
                        "mean_gap": _mean(list(gaps.values())), "p": sign_flip_p(list(gaps.values())), "gaps": gaps}
    found_gaps = list(result["found"]["gaps"].values())
    result["verdict"] = result["gain_from_length"] = result["first_10_reading"] = None
    if with_verdict:
        result["verdict"] = verdict_word(found_gaps, list(result["wrong_statements"]["gaps"].values()))
        result["first_10_reading"] = first_10_reading(result["verdict"], result["first_10"])
        result["gain_from_length"] = result["first_10_reading"] == "no_gain"
    wins = sum(1 for gap in found_gaps if gap > 1e-9)
    losses = sum(1 for gap in found_gaps if gap < -1e-9)
    result["sign_test"] = {"with_better": wins, "without_better": losses, "equal": len(found_gaps) - wins - losses,
                           "p": r1.sign_test_two_sided(wins, losses)}
    result["kinds"] = {arm: {kind: _mean([pair[arm]["kinds"][kind] for pair in pairs]) for kind in KINDS}
                       for arm in ARMS}
    result["n_findings"] = {arm: _mean([pair[arm]["n_findings"] for pair in pairs]) for arm in ARMS}
    result["wrong_way"] = {arm: _mean([pair[arm]["wrong_way"] for pair in pairs]) for arm in ARMS}
    result["kind_changes"] = {arm: sum(pair[arm]["kind_changes"] for pair in pairs) for arm in ARMS}
    result["guesses"] = {name: sum(1 for pair in pairs if (pair["guess"] or "none") == name)
                         for name in ("right", "wrong", "cannot_tell", "none")}
    by_type: dict = {}
    for pair in pairs:
        for flaw_type, counts in pair["by_type"].items():
            entry = by_type.setdefault(flaw_type, {"n": 0, **{arm: 0 for arm in ARMS}})
            for name in entry:
                entry[name] += counts[name]
    result["by_type"] = by_type
    result["per_paper"] = per_paper
    return result
