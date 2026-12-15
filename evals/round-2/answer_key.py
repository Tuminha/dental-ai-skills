"""The answer key of round 2: the concrete flaws that the human reviewers named.

A model that has no skills writes the candidate lines from the reviewer reports alone. Each line
carries the reviewer's exact sentence, and the program checks that this sentence is in the report.
A second model checks each line against the first version of the paper. A person then rules on
every line, and the kept lines are frozen before any review is made.
"""
from __future__ import annotations

from common import JUDGE_MODEL, REVIEW_MODEL, document_block, plain_request, r1

FLAW_TYPES = ("design", "bias", "sample_size", "statistics", "measurement", "conclusions")
CHECK_VERDICTS = ("sound", "wrong", "not_checkable", "not_a_flaw")
MIN_KEY_FLAWS = 5  # a paper with fewer kept flaws is replaced by a spare
MAX_KEY_FLAWS = 20
MIN_QUOTE_CHARS = 25  # letters and digits; a shorter piece could sit in a report by chance
DRAFT_SETTINGS = {"model": JUDGE_MODEL, "max_tokens": 32000, "effort": "high"}
CHECK_SETTINGS = {"model": REVIEW_MODEL, "max_tokens": 32000, "effort": "high"}

_TEXT = {"type": "string"}
KEY_DRAFT_SCHEMA = {
    "type": "object",
    "properties": {"flaws": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "flaw": _TEXT,
            "type": {"type": "string", "enum": list(FLAW_TYPES)},
            "quotes": {"type": "array", "items": {
                "type": "object",
                "properties": {"report": {"type": "integer"}, "sentence": _TEXT},
                "required": ["report", "sentence"],
                "additionalProperties": False,
            }},
        },
        "required": ["flaw", "type", "quotes"],
        "additionalProperties": False,
    }}},
    "required": ["flaws"],
    "additionalProperties": False,
}
KEY_CHECK_SCHEMA = {
    "type": "object",
    "properties": {"checks": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": _TEXT,
            "verdict": {"type": "string", "enum": list(CHECK_VERDICTS)},
            "quote": _TEXT,
            "page": {"type": "integer"},
            "why": _TEXT,
        },
        "required": ["id", "verdict", "quote", "page", "why"],
        "additionalProperties": False,
    }}},
    "required": ["checks"],
    "additionalProperties": False,
}


def _one_line(text) -> str:
    return " ".join(str(text).split())


def reports_block(reports: list) -> str:
    """The reports as the drafter gets them: the reviewers' words under a number. No name, date or link."""
    return "\n\n".join(f"<report_{number}>\n{report['text']}\n</report_{number}>"
                       for number, report in enumerate(reports, 1))


def draft_block(flaws: list) -> str:
    """The drafted lines as the checker gets them, each with the words of the reviewer it comes from."""
    lines = []
    for number, flaw in enumerate(flaws, 1):
        lines.append(f"D{number}. {_one_line(flaw['flaw'])}")
        lines += [f"    Reviewer {quote['report']} wrote: \"{_one_line(quote['sentence'])}\"" for quote in flaw["quotes"]]
    return "<candidate_flaws>\n" + "\n".join(lines) + "\n</candidate_flaws>"


def key_block(key_flaws: list) -> str:
    """The frozen key exactly as the judge gets it: the id and the sentence of each flaw, nothing else."""
    lines = "\n".join(f"{flaw['id']}. {_one_line(flaw['flaw'])}" for flaw in key_flaws)
    return f"<key_flaws>\n{lines}\n</key_flaws>"


def key_draft_request(reports: list, instructions: str) -> dict:
    """The drafter sees the reports only. It never sees the paper, a skill or a reviewer's name."""
    return plain_request(DRAFT_SETTINGS["model"], f"{instructions}\n\n{reports_block(reports)}",
                         max_tokens=DRAFT_SETTINGS["max_tokens"], effort=DRAFT_SETTINGS["effort"],
                         schema=KEY_DRAFT_SCHEMA)


def key_check_request(pdf_b64: str, flaws: list, instructions: str) -> dict:
    """The checker sees the clean copy of the paper and the drafted lines."""
    content = [document_block(pdf_b64), {"type": "text", "text": f"{instructions}\n\n{draft_block(flaws)}"}]
    return plain_request(CHECK_SETTINGS["model"], content, max_tokens=CHECK_SETTINGS["max_tokens"],
                         effort=CHECK_SETTINGS["effort"], schema=KEY_CHECK_SCHEMA)


def _quote_found(quote: dict, reports: list) -> bool:
    number = quote.get("report")
    if not isinstance(number, int) or not 1 <= number <= len(reports):
        return False
    wanted = r1.squash(str(quote.get("sentence", "")))
    return len(wanted) >= MIN_QUOTE_CHARS and wanted in r1.squash(reports[number - 1]["text"])


def mark_draft(flaws: list, reports: list) -> list:
    """Add to every quote whether its sentence really is in the report it names."""
    return [{**flaw, "quotes": [{**quote, "quote_found": _quote_found(quote, reports)} for quote in flaw["quotes"]]}
            for flaw in flaws]


def draft_problems(answer) -> list:
    """Why a drafter's answer cannot be used. Empty when every line has a sentence, a known type and a quote."""
    flaws = answer.get("flaws") if isinstance(answer, dict) else None
    if not isinstance(flaws, list) or not all(isinstance(flaw, dict) for flaw in flaws):
        return ["the list of flaws is missing"]
    problems = []
    for number, flaw in enumerate(flaws, 1):
        quotes = flaw.get("quotes")
        if not _one_line(flaw.get("flaw", "")):
            problems.append(f"D{number} has no sentence for the flaw")
        elif flaw.get("type") not in FLAW_TYPES:
            problems.append(f"D{number} has the unknown type {flaw.get('type')!r}")
        elif not isinstance(quotes, list) or not quotes or not all(isinstance(quote, dict) for quote in quotes):
            problems.append(f"D{number} carries no sentence of a reviewer")
    return problems


def check_problems(answer, ids: list) -> list:
    """Why a checker's answer cannot be used. Empty when every drafted line has one known verdict."""
    rows = answer.get("checks") if isinstance(answer, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return ["the list of checks is missing"]
    problems = []
    judged = [r1.point_id(row.get("id")) for row in rows]
    if sorted(judged) != sorted(ids):
        problems.append(f"lines judged {judged}, expected each of {list(ids)} once")
    if any(row.get("verdict") not in CHECK_VERDICTS for row in rows):
        problems.append("an unknown verdict")
    return problems


def freeze_key(paper: str, draft: list, checks: list, hand: list, *, drafted_by: str, checked_by: str,
               report_dois=()) -> dict:
    """The key of one paper. `hand` is the person's ruling on every drafted line: {"keep": bool, "why": str}.

    A line is kept only with an exact sentence of a reviewer. A ruling that differs from the model
    check (keep a line it did not call sound, or drop one it did) needs a written reason.
    """
    ids = [f"D{number}" for number in range(1, len(draft) + 1)]
    if len(hand) != len(draft):
        raise ValueError(f"{len(draft)} drafted lines but {len(hand)} rulings")
    problems = check_problems({"checks": checks}, ids)
    if problems:
        raise ValueError("the model check cannot be used: " + "; ".join(problems))
    check_of = {r1.point_id(row["id"]): row for row in checks}
    kept, dropped = [], []
    for line, flaw, ruling in zip(ids, draft, hand):
        check, why = check_of[line], _one_line(ruling.get("why", ""))
        keep = bool(ruling.get("keep"))
        if keep != (check["verdict"] == "sound") and not why:
            raise ValueError(f"{line}: the ruling differs from the model check ({check['verdict']}) and gives no reason")
        quotes = [{"report": quote["report"], "sentence": quote["sentence"]}
                  for quote in flaw["quotes"] if quote.get("quote_found")]
        if not keep:
            dropped.append({"flaw": flaw["flaw"],
                            "why": why or f"model check: {check['verdict']} ({_one_line(check.get('why', ''))})"})
        elif not quotes:
            raise ValueError(f"{line}: no sentence of a reviewer that is word for word in the report")
        else:
            kept.append({"flaw": flaw["flaw"], "type": flaw["type"], "quotes": quotes})
    if len(kept) < MIN_KEY_FLAWS:
        raise ValueError(f"{len(kept)} lines kept for {paper}; a key needs at least {MIN_KEY_FLAWS}")
    dropped += [{"flaw": flaw["flaw"], "why": f"over the limit of {MAX_KEY_FLAWS} flaws"}
                for flaw in kept[MAX_KEY_FLAWS:]]
    key_flaws = [{"id": f"K{number}", **flaw} for number, flaw in enumerate(kept[:MAX_KEY_FLAWS], 1)]
    return {"paper": paper, "drafted_by": drafted_by, "checked_by": checked_by, "candidates": len(draft),
            "kept": len(key_flaws),
            "reports": [{"report": number, "doi": doi} for number, doi in enumerate(report_dois, 1)],
            "key_flaws": key_flaws, "dropped": dropped}
