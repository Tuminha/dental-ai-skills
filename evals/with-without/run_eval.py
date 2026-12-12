#!/usr/bin/env python3
"""With and without the skill: a blind test of the Research Critic skill.

The plan, the rule for reading the result and the limits are in README.md in this
folder. This file is the program that carries the plan out. Only the `run` command
makes paid API calls, and only while the total cost stays under the cap.

No call gets tools, web access, memory or files other than the one paper.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import dataclasses
import datetime
import hashlib
import json
import math
import os
import pathlib
import random
import re
import subprocess
import sys
import threading
import time
import unicodedata
from typing import Any, Callable

HERE = pathlib.Path(__file__).resolve().parent

REVIEWER_MODEL = "claude-opus-5-5"  # writes both reviews of every pair
JUDGE_MODEL = "claude-fable-5-2"  # drafts the key points, rewrites reviews as plain lists, judges
PRICES = {REVIEWER_MODEL: (4.0, 20.0), JUDGE_MODEL: (8.0, 40.0)}  # USD per million tokens: (input, output)
CAP_LIMIT_USD = 120.0  # approved for the whole test; the program refuses a higher cap
SEED = 20261210
N_RUNS = 3
MAX_KEY_POINTS = 10
MIN_PAIRS_PER_PAPER = 2
ARMS = ("with", "without")
GRADES = ("found", "wrong", "missing")
PICKS = ("list_1", "list_2", "tie", "both_poor")
STAGES = ("keypoints", "keypoint-check", "review", "flatten", "judge", "judge-check")
PILOT_PAPERS = ("P02", "P09")
MODEL_CHECKED_PAPERS = ("P03", "P05", "P07")  # fixed by the seed, see human_check_papers; the self test compares
KEYPOINT_CHECKERS = (REVIEWER_MODEL, JUDGE_MODEL)  # each checks the drafted points of those lists in a call of its own
VERDICTS = ("sound", "wrong", "unfair")
SETTINGS = {
    "keypoints": {"model": JUDGE_MODEL, "max_tokens": 32000, "effort": "high"},
    "keypoint-check": {"models": list(KEYPOINT_CHECKERS), "max_tokens": 32000, "effort": "high"},
    "review": {"model": REVIEWER_MODEL, "max_tokens": 32000, "effort": "medium"},
    "flatten": {"model": JUDGE_MODEL, "max_tokens": 20000, "effort": "medium"},
    "judge": {"model": JUDGE_MODEL, "max_tokens": 32000, "effort": "high"},
}
MAX_FREE_TRIES = 6  # tries of one call that the API turned away before it started (no cost)
MAX_CHARGED_TRIES = 3  # tries of one call that broke after it started (each charged at the worst case)
MAX_GIVEN_UP = 5  # calls given up in one stage before the program stops and waits for a person
NOT_SCORED_LIMIT = 3  # with more unscored pairs than this, the test did not run as planned
CALL_CEILING_S = 1800  # hard time limit for one try
BACKOFF_S = (20, 40, 80, 160, 300)
SKILL_MARKERS = ("Study Credibility", "Quick Verdict")  # headings the skill's report format asks for

_ITEM = {"type": "string"}
KEYPOINTS_SCHEMA = {
    "type": "object",
    "properties": {"points": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "point": _ITEM,
            "kind": {"type": "string", "enum": ["strength", "weakness", "context"]},
            "evidence_type": {"type": "string", "enum": ["quote", "absence"]},
            "quote": _ITEM,
            "page": {"type": "integer"},
            "search_terms": {"type": "array", "items": _ITEM},
        },
        "required": ["point", "kind", "evidence_type", "quote", "page", "search_terms"],
        "additionalProperties": False,
    }}},
    "required": ["points"],
    "additionalProperties": False,
}
KEYPOINT_CHECK_SCHEMA = {
    "type": "object",
    "properties": {"checks": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": _ITEM,
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "quote": _ITEM,
            "page": {"type": "integer"},
            "why": _ITEM,
        },
        "required": ["id", "verdict", "quote", "page", "why"],
        "additionalProperties": False,
    }}},
    "required": ["checks"],
    "additionalProperties": False,
}
FLATTEN_SCHEMA = {
    "type": "object",
    "properties": {"findings": {"type": "array", "items": _ITEM}},
    "required": ["findings"],
    "additionalProperties": False,
}
_WHICH = {"type": "string", "enum": ["list_1", "list_2"]}
_GRADE = {"type": "string", "enum": list(GRADES)}
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "key_points": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": _ITEM, "list_1": _GRADE, "list_2": _GRADE},
            "required": ["id", "list_1", "list_2"],
            "additionalProperties": False,
        }},
        "wrong_statements": {"type": "array", "items": {
            "type": "object",
            "properties": {"list": _WHICH, "statement": _ITEM, "why": _ITEM},
            "required": ["list", "statement", "why"],
            "additionalProperties": False,
        }},
        "extra_valid_points": {"type": "array", "items": {
            "type": "object",
            "properties": {"list": _WHICH, "statement": _ITEM, "where": _ITEM},
            "required": ["list", "statement", "where"],
            "additionalProperties": False,
        }},
        "reason": _ITEM,
        "pick": {"type": "string", "enum": list(PICKS)},
    },
    "required": ["key_points", "wrong_statements", "extra_valid_points", "reason", "pick"],
    "additionalProperties": False,
}


class BudgetExceeded(RuntimeError):
    """The next call could take the total cost over the cap. Nothing was sent."""


class CallFailed(RuntimeError):
    """One call was given up. It left no answer file, so a later start tries it again."""


class ModelMismatch(RuntimeError):
    """A model other than the one asked for answered. The whole run stops."""


class TooManyFailures(RuntimeError):
    """Several calls were given up. The run stops instead of trying the rest."""


class RunStopping(RuntimeError):
    """The run is stopping for another reason, so this call was not started or not tried again."""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- cost and cap

def served_matches(requested: str, served: str) -> bool:
    return served == requested or served.startswith(requested + "-")


def price_for(model: str) -> tuple[float, float]:
    for known, price in PRICES.items():
        if served_matches(known, model):
            return price
    raise KeyError(f"no price on file for model {model!r}")


def cost_usd(model: str, usage: dict) -> float:
    """Cost of one answer. Cache tokens are not used here; if any appear they are charged high, never low."""
    price_in, price_out = price_for(model)
    tokens_in = (usage.get("input_tokens", 0) + 2 * usage.get("cache_creation_input_tokens", 0)
                 + usage.get("cache_read_input_tokens", 0))
    return (tokens_in * price_in + usage.get("output_tokens", 0) * price_out) / 1e6


def worst_case_usd(model: str, input_tokens: int, max_tokens: int) -> float:
    price_in, price_out = price_for(model)
    return (input_tokens * price_in + max_tokens * price_out) / 1e6


def padded_input(counted_tokens: int) -> int:
    """The free token count is an estimate, so the cap check adds a margin to it."""
    return int(counted_tokens * 1.05) + 500


def projected_cost(measured: dict, remaining: dict) -> tuple[float, list]:
    """Cost of the calls still to make, from the measured cost per call of each stage."""
    known, unknown = 0.0, []
    for stage, count in remaining.items():
        if count <= 0:
            continue
        costs = measured.get(stage) or []
        if costs:
            known += count * sum(costs) / len(costs)
        else:
            unknown.append(stage)
    return known, sorted(unknown)


class Ledger:
    """Adds up what was spent, across starts of the program, and refuses a call that could pass the cap.

    Every call is written down twice: when its worst case is reserved, and when it is closed at its
    real cost. A call that was reserved and never closed, because the program was stopped while the
    call was running, may have been billed. It stays charged at its worst case.
    """

    def __init__(self, path, cap_usd: float):
        if not 0 < cap_usd <= CAP_LIMIT_USD:
            raise ValueError(f"the cap must be above 0 and at most {CAP_LIMIT_USD:.0f} USD")
        self.path = pathlib.Path(path)
        self.cap = float(cap_usd)
        self._lock = threading.Lock()
        self._open: dict[str, float] = {}
        self._spent = 0.0
        self.never_closed = 0.0
        if self.path.exists():
            opened: dict[str, float] = {}
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if "cost_usd" in row:
                    opened.pop(row.get("closes"), None)
                    self._spent += float(row["cost_usd"])
                else:
                    opened[row["id"]] = float(row["reserve_usd"])
            self.never_closed = sum(opened.values())
            self._spent += self.never_closed

    def spent(self) -> float:
        with self._lock:
            return self._spent

    def _write(self, row: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def reserve(self, worst_usd: float, meta: dict | None = None) -> str:
        with self._lock:
            committed = self._spent + sum(self._open.values())
            if committed + worst_usd > self.cap + 1e-9:
                raise BudgetExceeded(
                    f"stopped before a call: {committed:.2f} USD is spent or in flight, the next call could cost "
                    f"up to {worst_usd:.2f} USD, and the cap is {self.cap:.2f} USD")
            token = os.urandom(6).hex()
            self._open[token] = worst_usd
            self._write({"ts": now(), **(meta or {}), "kind": "open", "id": token,
                         "reserve_usd": math.ceil(worst_usd * 1e6) / 1e6})
            return token

    def release(self, token: str) -> None:
        with self._lock:
            if self._open.pop(token, None) is not None:
                self._write({"ts": now(), "kind": "released", "closes": token, "cost_usd": 0.0})

    def settle(self, token: str, meta: dict, cost: float) -> None:
        with self._lock:
            self._open.pop(token, None)
            self._spent += cost
            self._write({"ts": now(), **meta, "closes": token, "cost_usd": round(cost, 6)})


class RunLock:
    """Two programs adding up the same ledger at once could pass the cap together, so only one may run.

    The operating system holds the lock for as long as this program keeps the file open. The lock ends
    with the program, however the program ends, so a lock file that was left behind blocks nobody.
    """

    def __init__(self, folder):
        self.path = pathlib.Path(folder) / "run.lock"
        self._handle: int | None = None

    def acquire(self) -> None:
        import fcntl  # macOS and Linux; a paid run is not supported on Windows

        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.open(self.path, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            owner = os.pread(handle, 32, 0).decode("ascii", "replace").strip()
            os.close(handle)
            raise RuntimeError(f"another run (process {owner or 'not known yet'}) is using "
                               f"{self.path.parent}") from None
        os.ftruncate(handle, 0)
        os.pwrite(handle, str(os.getpid()).encode(), 0)  # only for the message above
        self._handle = handle

    def release(self) -> None:
        if self._handle is not None:
            os.close(self._handle)  # closing the file gives the lock up; the file itself stays
            self._handle = None


# ------------------------------------------------------------------- requests

def document_block(pdf_b64: str) -> dict:
    """The paper as a PDF. No title or file name goes with it."""
    return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}}


def _request(stage: str, content, schema: dict | None = None, system: str | None = None,
             model: str | None = None) -> dict:
    settings = SETTINGS[stage]
    output_config: dict[str, Any] = {"effort": settings["effort"]}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    request = {"model": model or settings["model"], "max_tokens": settings["max_tokens"], "thinking": {"type": "adaptive"},
               "output_config": output_config, "messages": [{"role": "user", "content": content}]}
    if system is not None:
        request["system"] = system
    return request


def review_request(arm: str, skill_text: str, pdf_b64: str, request_text: str) -> dict:
    """The same paper and the same words for both arms. Only the `with` arm gets the skill text."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    content = [document_block(pdf_b64), {"type": "text", "text": request_text}]
    return _request("review", content, system=skill_text if arm == "with" else None)


def keypoints_request(pdf_b64: str, instructions: str) -> dict:
    return _request("keypoints", [document_block(pdf_b64), {"type": "text", "text": instructions}], KEYPOINTS_SCHEMA)


def points_block(points: list) -> str:
    """The drafted points as a checker gets them: each sentence under the number of its place in the draft.
    The drafter's quote, page, label and search words stay out."""
    lines = "\n".join(f"D{i}. {' '.join(str(point['point']).split())}" for i, point in enumerate(points, 1))
    return f"<points>\n{lines}\n</points>"


def keypoint_check_request(model: str, pdf_b64: str, points: list, instructions: str) -> dict:
    """The same paper and the same words for both checkers. Only the model differs."""
    if model not in KEYPOINT_CHECKERS:
        raise ValueError(f"{model!r} is not one of the models that check key points")
    text = f"{instructions}\n\n{points_block(points)}"
    return _request("keypoint-check", [document_block(pdf_b64), {"type": "text", "text": text}],
                    KEYPOINT_CHECK_SCHEMA, model=model)


def flatten_request(review_text: str, template: str) -> dict:
    return _request("flatten", template.replace("{review}", review_text), FLATTEN_SCHEMA)


def numbered(items: list) -> str:
    return "\n".join(f"{i}. {' '.join(str(item).split())}" for i, item in enumerate(items, 1))


def key_points_block(key_points: list) -> str:
    """The key points exactly as the judge gets them. The same text shows later which key points the judge saw."""
    keys = "\n".join(f"{k['id']}. {k['point']}" for k in key_points)
    return f"<key_points>\n{keys}\n</key_points>"


def judge_request(pdf_b64: str, key_points: list, list_1: list, list_2: list, instructions: str) -> dict:
    text = (f"{instructions}\n\n{key_points_block(key_points)}\n\n"
            f"<list_1>\n{numbered(list_1)}\n</list_1>\n\n<list_2>\n{numbered(list_2)}\n</list_2>")
    return _request("judge", [document_block(pdf_b64), {"type": "text", "text": text}], JUDGE_SCHEMA)


def request_text(request: dict) -> str:
    content = request["messages"][0]["content"]
    if isinstance(content, str):
        return content
    return "\n".join(block["text"] for block in content if block.get("type") == "text")


# ------------------------------------------------------------------- blinding

def order_table(paper_ids, n_runs: int = N_RUNS, seed: int = SEED) -> dict:
    """Which review is shown to the judge as list 1, for every paper and run. Half of the pairs each way."""
    keys = [(paper, run) for paper in sorted(paper_ids) for run in range(1, n_runs + 1)]
    ranked = sorted(keys, key=lambda key: hashlib.sha256(f"{seed}:{key[0]}:{key[1]}".encode()).hexdigest())
    with_first = set(ranked[: len(keys) // 2])
    return {key: (("with", "without") if key in with_first else ("without", "with")) for key in keys}


def human_check_papers(paper_ids, k: int = 3, seed: int = SEED) -> tuple[list, list]:
    """The papers for the two extra checks, fixed by the seed before any result.

    First the papers whose key points two models check, with the owner's ruling on every point
    they mark (until 2026-12-12 the plan had the owner check these lists himself). Then the
    papers of his blind read. The pilot papers are left out, and no paper is in both groups.
    """
    def rank(pool, label):
        return sorted(pool, key=lambda paper: hashlib.sha256(f"{seed}:{label}:{paper}".encode()).hexdigest())

    pool = sorted(paper for paper in paper_ids if paper not in PILOT_PAPERS)
    checked = sorted(rank(pool, "key-point-check")[:k])
    read = sorted(rank([paper for paper in pool if paper not in checked], "blind-read")[:k])
    return checked, read


def judgement_problems(judgement: dict, key_ids: list) -> list:
    problems = []
    for field in JUDGE_SCHEMA["required"]:
        if field not in judgement:
            problems.append(f"{field} is missing")
    if problems:
        return problems
    graded = [str(item.get("id")) for item in judgement["key_points"]]
    if sorted(graded) != sorted(str(key) for key in key_ids):
        problems.append(f"key points graded {graded}, expected each of {list(key_ids)} once")
    for item in judgement["key_points"]:
        if item.get("list_1") not in GRADES or item.get("list_2") not in GRADES:
            problems.append(f"{item.get('id')} has an unknown grade")
    for field in ("wrong_statements", "extra_valid_points"):
        if any(item.get("list") not in ("list_1", "list_2") for item in judgement[field]):
            problems.append(f"{field} names an unknown list")
    if judgement["pick"] not in PICKS:
        problems.append(f"unknown pick {judgement['pick']!r}")
    return problems


def unblind(judgement: dict, order: tuple) -> dict:
    """Turn the judge's list 1 and list 2 back into the two arms."""
    arm_of = {"list_1": order[0], "list_2": order[1]}
    out: dict[str, Any] = {name: {"found": 0, "wrong": 0, "missing": 0, "wrong_statements": 0, "extra_valid": 0}
                           for name in order}
    for item in judgement["key_points"]:
        for which, arm in arm_of.items():
            out[arm][item[which]] += 1
    for item in judgement["wrong_statements"]:
        out[arm_of[item["list"]]]["wrong_statements"] += 1
    for item in judgement["extra_valid_points"]:
        out[arm_of[item["list"]]]["extra_valid"] += 1
    out["pick"] = arm_of.get(judgement["pick"], judgement["pick"])
    return out


# ----------------------------------------------------------------- key points

def squash(text: str) -> str:
    """Letters and digits only, lower case, so line breaks, hyphens and ligatures cannot hide a match."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def quote_in_text(quote: str, text: str) -> bool:
    wanted = squash(quote)
    return len(wanted) >= 12 and wanted in squash(text)


def mark_draft(points: list, paper_text: str) -> list:
    """Add to each drafted point what the paper text shows. A person still checks every point."""
    flat = squash(paper_text)
    marked = []
    for point in points:
        is_quote = point["evidence_type"] == "quote"
        marked.append({**point,
                       "quote_found": quote_in_text(point["quote"], paper_text) if is_quote else None,
                       "term_hits": {term: flat.count(squash(term)) if squash(term) else 0
                                     for term in point["search_terms"]}})
    return marked


def point_id(text) -> str:
    """The id of a drafted point as the program writes it, also when a checker wrote "d3", "3" or "D3."."""
    match = re.fullmatch(r"\s*[Dd]?\s*(\d+)\s*\.?\s*", str(text))
    return f"D{int(match.group(1))}" if match else str(text)


def keypoint_check_problems(answer, ids: list) -> list:
    """Why a checker's answer cannot be used. Empty when every drafted point has one known verdict."""
    rows = answer.get("checks") if isinstance(answer, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return ["the list of checks is missing"]
    problems = []
    judged = [point_id(row.get("id")) for row in rows]
    if sorted(judged) != sorted(ids):
        problems.append(f"points judged {judged}, expected each of {list(ids)} once")
    if any(row.get("verdict") not in VERDICTS for row in rows):
        problems.append("an unknown verdict")
    return problems


def freeze_key_points(drafts: list, checks: list, limit: int = MAX_KEY_POINTS) -> list:
    """Keep the first points that passed the check. The quotes stay out of the public file."""
    if len(drafts) != len(checks):
        raise ValueError(f"{len(drafts)} drafted points but {len(checks)} checks")
    kept = [draft for draft, keep in zip(drafts, checks) if keep]
    return [{"id": f"K{i}", "point": draft["point"], "kind": draft["kind"], "page": draft["page"]}
            for i, draft in enumerate(kept[:limit], 1)]


# --------------------------------------------------------------------- scores

def sign_test_two_sided(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(max(wins, losses), n + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _mean(values: list):
    return sum(values) / len(values) if values else None


def summarize(pairs: list, papers=()) -> dict:
    """The result as the plan defines it. The paper is the unit: its score is the mean over its runs.

    A paper with too few scored pairs is left out of the main result only, and named. `papers` lists the
    papers of the report, so that a paper with no scored pair at all is named too. The other figures are
    counted per review, so they use every scored pair.
    """
    by_paper: dict[str, list] = {paper: [] for paper in papers}
    for pair in pairs:
        by_paper.setdefault(pair["paper"], []).append(pair)
    per_paper, left_out = {}, []
    for paper in sorted(by_paper):
        rows = by_paper[paper]
        if len(rows) < MIN_PAIRS_PER_PAPER:
            left_out.append(paper)
            continue
        share = {arm: _mean([row[arm]["found"] / row["n_key"] for row in rows]) for arm in ARMS}
        gap = share["with"] - share["without"]
        winner = "equal" if abs(gap) < 1e-9 else "with" if gap > 0 else "without"
        per_paper[paper] = {"with": share["with"], "without": share["without"], "pairs": len(rows), "winner": winner}
    wins = sum(1 for row in per_paper.values() if row["winner"] == "with")
    losses = sum(1 for row in per_paper.values() if row["winner"] == "without")
    p_value = sign_test_two_sided(wins, losses)
    verdict = "not shown"
    if p_value < 0.05:
        verdict = "shown: with the skill is better" if wins > losses else "shown: without the skill is better"
    mean_share = {arm: _mean([row[arm] for row in per_paper.values()]) for arm in ARMS}
    return {
        "n_pairs": len(pairs),
        "n_pairs_in_main_result": sum(row["pairs"] for row in per_paper.values()),
        "papers_with_better": wins,
        "papers_without_better": losses,
        "papers_equal": sum(1 for row in per_paper.values() if row["winner"] == "equal"),
        "papers_left_out": left_out,
        "sign_test_p": p_value,
        "verdict": verdict,
        "mean_share_found": mean_share,
        "mean_difference": mean_share["with"] - mean_share["without"] if per_paper else None,
        "mean_key_points_wrong": {arm: _mean([pair[arm]["wrong"] for pair in pairs]) for arm in ARMS},
        "mean_wrong_statements": {arm: _mean([pair[arm]["wrong_statements"] for pair in pairs]) for arm in ARMS},
        "mean_extra_valid": {arm: _mean([pair[arm]["extra_valid"] for pair in pairs]) for arm in ARMS},
        "picks": {pick: sum(1 for pair in pairs if pair["pick"] == pick)
                  for pick in ("with", "without", "tie", "both_poor")},
        "per_paper": per_paper,
    }


# ---------------------------------------------------------------- small tools

def planned_calls(n_papers: int, n_runs: int) -> dict:
    return {"keypoints": n_papers, "review": 2 * n_papers * n_runs, "flatten": 2 * n_papers * n_runs,
            "judge": n_papers * n_runs}


def corrupt_list(findings: list) -> tuple[list, list]:
    """A list made worse on purpose, to check that the judge notices: a third dropped, some numbers changed."""
    kept = list(findings[len(findings) // 3:])
    with_numbers = [i for i, finding in enumerate(kept) if re.search(r"\d", finding)]
    changed = with_numbers[::2]
    for i in changed:
        kept[i] = re.sub(r"\d+", lambda match: str(int(match.group()) * 3 + 7), kept[i])
    return kept, changed


def privacy_hits(text: str, terms: list) -> list:
    low = text.lower()
    return [term for term in terms if term.lower() in low]


def message_text(message) -> str:
    return "".join(block.text for block in message.content if getattr(block, "type", None) == "text")


def usage_dict(usage) -> dict:
    fields = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return {field: int(getattr(usage, field, 0) or 0) for field in fields}


# ------------------------------------------------------------------- one call

_APPEND_LOCK = threading.Lock()


def append_line(path, row: dict) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _APPEND_LOCK, path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_json(path, data) -> None:
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    scratch.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(scratch, path)


def read_json(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def read_record(path):
    path = pathlib.Path(path)
    return read_json(path) if path.exists() else None


def wait_seconds(error, tries: int) -> float:
    """Wait as long as the server asks, else longer after each try. A little is added at random."""
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        asked = float(headers.get("retry-after"))
    except (TypeError, ValueError):
        asked = None
    if asked is not None:
        return min(max(asked, 1.0), 600.0) * random.uniform(1.0, 1.25)
    return BACKOFF_S[min(tries, len(BACKOFF_S)) - 1] * random.uniform(0.75, 1.25)


def _attempt(client, request: dict, ceiling_s: float) -> tuple:
    """One try of one call, with a hard time limit that does not depend on the stream staying quiet."""
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            with client.messages.stream(**request) as stream:
                box["stream"] = stream
                box["request_id"] = getattr(stream, "request_id", None)
                box["message"] = stream.get_final_message()
        except BaseException as error:  # handed to the caller, which decides what it means
            box["error"] = error

    started = time.monotonic()
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(ceiling_s)
    seconds = time.monotonic() - started
    if thread.is_alive():
        try:
            box["stream"].close()
        except Exception:
            pass
        return "timeout", None, seconds, box.get("request_id")
    if "message" in box:
        # A stream can end early without an error. Such an answer has no stop reason and is not an answer.
        kind = "ok" if getattr(box["message"], "stop_reason", None) is not None else "incomplete"
        return kind, box["message"], seconds, box.get("request_id")
    return ("broke" if "stream" in box else "turned_away"), box.get("error"), seconds, box.get("request_id")


def _busy(error) -> bool:
    """The API answered with a status code that means: not now, try later."""
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (status == 429 or status >= 500)


def _never_connected(error) -> bool:
    """No connection to the API could be made, so nothing was sent and nothing can have been billed."""
    seen = 0
    while error is not None and seen < 6:
        if isinstance(error, ConnectionRefusedError) or type(error).__name__ in ("ConnectError", "ConnectTimeout"):
            return True
        error, seen = error.__cause__ or error.__context__, seen + 1
    return False


def count_input_tokens(client, request: dict, sleep: Callable = time.sleep) -> int:
    """Ask the API how long the request is. The count is free, so a busy API is simply asked again."""
    args = {key: request[key] for key in ("model", "messages", "system") if key in request}
    for tries in range(1, MAX_FREE_TRIES + 1):
        try:
            return client.messages.count_tokens(**args).input_tokens
        except Exception as error:
            if tries == MAX_FREE_TRIES or not (_busy(error) or _never_connected(error)):
                raise
            sleep(wait_seconds(error, tries))
    raise AssertionError("not reached")


def call_model(client, ledger: Ledger, out_path, meta: dict, request: dict, *, errors_path,
               sleep: Callable = time.sleep, ceiling_s: float = CALL_CEILING_S,
               should_stop: Callable = lambda: False) -> dict:
    """Make one call unless its answer is already on file. Every cent goes through the ledger.

    Before the call the worst possible cost is reserved against the cap. A try that the API
    turned away with a status code costs nothing, and so does a try that could not connect at
    all. A try that broke, hung or ended early after it started may have been billed, so it is
    charged at the worst case. Only a finished answer from the model that was asked for is
    saved; everything else goes to the error file.
    """
    out_path = pathlib.Path(out_path)
    if out_path.exists():
        return read_json(out_path)
    model = request["model"]
    worst = worst_case_usd(model, padded_input(count_input_tokens(client, request, sleep)), request["max_tokens"])
    attempts = free_tries = charged_tries = 0
    while True:
        if should_stop():  # asked before every try: the run may have had to stop during a wait
            raise RunStopping(f"not tried{' again' if attempts else ''}, the run is stopping")
        token = ledger.reserve(worst, meta)
        attempts += 1
        kind, result, seconds, request_id = _attempt(client, request, ceiling_s)
        if kind == "ok":
            break
        status_code = getattr(result, "status_code", None)
        detail = {"timeout": "no answer within the time limit",
                  "incomplete": "the answer ended without a stop reason"}.get(kind, repr(result)[:300])
        row = {"ts": now(), **meta, "attempt": attempts, "status_code": status_code, "detail": detail}
        if kind == "turned_away" and isinstance(status_code, int):
            ledger.release(token)
            again = status_code == 429 or status_code >= 500
            append_line(errors_path, {**row, "class": "rate_limited" if again else "api_error", "charged_usd": 0.0})
            if not again:
                raise result
            free_tries += 1
            if free_tries >= MAX_FREE_TRIES:
                raise CallFailed(f"turned away {free_tries} times (status {status_code})")
            sleep(wait_seconds(result, free_tries))
            continue
        if kind == "turned_away" and isinstance(result, (TypeError, ValueError)):
            ledger.release(token)  # the request never left this machine
            raise result
        if kind == "turned_away" and _never_connected(result):
            ledger.release(token)
            append_line(errors_path, {**row, "class": "no_connection", "charged_usd": 0.0})
            free_tries += 1
            if free_tries >= MAX_FREE_TRIES:
                raise CallFailed(f"no connection to the API on {free_tries} tries")
            sleep(wait_seconds(None, free_tries))
            continue
        ledger.settle(token, {**meta, "kind": "failed_try_charged_at_worst_case"}, worst)
        failure = kind if kind in ("timeout", "incomplete") else "api_error"
        append_line(errors_path, {**row, "class": failure, "charged_usd": worst})
        charged_tries += 1
        if kind == "timeout" or charged_tries >= MAX_CHARGED_TRIES:
            raise CallFailed(f"{failure} on try {attempts}")
        sleep(wait_seconds(None, charged_tries))
    message = result
    usage = usage_dict(message.usage)
    served = str(getattr(message, "model", ""))
    if not served_matches(model, served):
        ledger.settle(token, {**meta, "kind": "wrong_model_charged_at_worst_case"}, worst)
        append_line(errors_path, {"ts": now(), **meta, "attempt": attempts, "class": "model_mismatch",
                                  "charged_usd": worst, "model": served, "usage": usage})
        raise ModelMismatch(f"asked for {model}, answered by {served}")
    cost = cost_usd(served, usage)
    ledger.settle(token, {**meta, "kind": "call", "model": served, "usage": usage}, cost)
    text = message_text(message)
    stop = message.stop_reason
    if stop == "refusal":
        status = "refusal"
    elif stop == "max_tokens":
        status = "truncated"
    elif stop == "end_turn":
        status = "ok" if text.strip() else "empty"
    else:
        status = "other"
    record = {"meta": meta, "status": status, "model_requested": model, "model_served": served, "stop_reason": stop,
              "usage": usage, "cost_usd": cost, "request_id": request_id or getattr(message, "_request_id", None),
              "attempts": attempts, "latency_s": round(seconds, 1), "finished_at": now(),
              "max_tokens": request["max_tokens"], "effort": request.get("output_config", {}).get("effort"),
              "system_sha256": sha256_text(request["system"]) if "system" in request else None,
              "request_text": request_text(request), "text": text}
    write_json(out_path, record)
    return record


# --------------------------------------------------------------------- stages

def default_pdf_text(path) -> str:
    done = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, timeout=120, check=True)
    return done.stdout


def pdf_b64(path) -> str:
    data = pathlib.Path(path).read_bytes()
    if not data.startswith(b"%PDF"):
        raise ValueError(f"{pathlib.Path(path).name} is not a PDF file")
    return base64.standard_b64encode(data).decode("ascii")


@dataclasses.dataclass
class Ctx:
    client: Any
    ledger: Ledger
    work_dir: pathlib.Path
    run_dir: pathlib.Path
    pdfs: dict
    prompts: dict
    skill_text: str | None
    keypoints_dir: pathlib.Path
    papers: list  # every paper of the plan, also when one start handles only some of them
    workers: int = 3
    sleep: Callable = time.sleep
    ceiling_s: float = CALL_CEILING_S
    pdf_text: Callable = default_pdf_text
    verbose: bool = False
    notes: list = dataclasses.field(default_factory=list)
    stop: threading.Event = dataclasses.field(default_factory=threading.Event)  # set once the stage must stop

    def note(self, text: str) -> None:
        self.notes.append(text)
        if self.verbose:
            print(f"  {text}", flush=True)

    def path(self, stage: str, name: str) -> pathlib.Path:
        base = self.work_dir if stage in ("keypoints", "keypoint-check") else self.run_dir
        return pathlib.Path(base) / "calls" / stage / f"{name}.json"

    def call_once(self, stage: str, name: str, meta: dict, build_request: Callable) -> dict:
        path = self.path(stage, name)
        if path.exists():
            return read_json(path)
        record = call_model(self.client, self.ledger, path, {"stage": stage, **meta}, build_request(),
                            errors_path=pathlib.Path(self.work_dir) / "errors.jsonl",
                            sleep=self.sleep, ceiling_s=self.ceiling_s, should_stop=self.stop.is_set)
        if self.verbose:
            usage = record["usage"]
            print(f"  {stage} {name}: {record['status']}, in {usage['input_tokens']:,} out "
                  f"{usage['output_tokens']:,} tokens, {record['cost_usd']:.3f} USD; "
                  f"total {self.ledger.spent():.2f} of {self.ledger.cap:.2f} USD", flush=True)
        return record


def run_jobs(jobs: list, ctx: Ctx) -> list:
    """Run the jobs a few at a time. A call that was given up is listed; any other error stops the run.

    A call that is already running cannot be taken back. But once the run has to stop, because of
    the cap, a wrong model, a mistake in the program or too many calls given up, no new call starts
    and no call that is waiting is tried again.
    """
    failed: list[str] = []
    if not jobs:
        return failed
    ctx.stop = stop = threading.Event()
    lock = threading.Lock()
    given_up = [0]

    def guarded(job: Callable):
        if stop.is_set():
            return None
        try:
            return job()
        except RunStopping:  # the reason for the stop comes from the call that caused it
            return None
        except CallFailed:
            with lock:
                given_up[0] += 1
                if given_up[0] >= MAX_GIVEN_UP:
                    stop.set()
            raise
        except BaseException:
            stop.set()
            raise

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.workers)) as pool:
        futures = {pool.submit(guarded, job): label for label, job in jobs}
        try:
            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except CallFailed as error:
                    failed.append(futures[future])
                    ctx.note(f"given up: {futures[future]} ({error})")
                    if len(failed) >= MAX_GIVEN_UP:
                        raise TooManyFailures(f"{len(failed)} calls were given up: " + "; ".join(sorted(failed)))
        except BaseException:
            stop.set()
            for future in futures:
                future.cancel()
            raise
    return sorted(failed)


def stage_keypoints(ctx: Ctx, papers) -> list:
    """Draft the key points of each paper. The model sees the paper and nothing else."""
    # Read first: a paper whose text cannot be read (no pdftotext, a broken file) must stop the start for free.
    texts = {paper: ctx.pdf_text(ctx.pdfs[paper]) for paper in papers}

    def job(paper: str) -> None:
        record = ctx.call_once("keypoints", paper, {"paper": paper},
                               lambda: keypoints_request(pdf_b64(ctx.pdfs[paper]), ctx.prompts["keypoints"]))
        if record["status"] != "ok":
            ctx.note(f"keypoints {paper}: skipped the draft, the answer is {record['status']}")
            return
        points = json.loads(record["text"])["points"]
        write_json(pathlib.Path(ctx.work_dir) / "keypoints" / f"{paper}.draft.json",
                   {"paper": paper, "points": mark_draft(points, texts[paper])})
    return run_jobs([(f"keypoints {paper}", lambda paper=paper: job(paper)) for paper in papers], ctx)


def stage_keypoint_check(ctx: Ctx, papers) -> list:
    """Two models check the drafted points of three lists. Each sees the paper and the points, and nothing else."""
    group = [paper for paper in papers if paper in MODEL_CHECKED_PAPERS]
    if not group:
        ctx.note("keypoint-check: no call, the lists that the models check are " + ", ".join(MODEL_CHECKED_PAPERS))
        return []
    drafts = {}
    for paper in group:  # read first: a list with no draft must stop the start for free
        draft = read_record(pathlib.Path(ctx.work_dir) / "keypoints" / f"{paper}.draft.json")
        if not draft or not draft.get("points"):
            raise SystemExit(f"no drafted key points for {paper}. Nothing was run.")
        drafts[paper] = draft["points"]

    def job(paper: str, model: str) -> None:
        record = ctx.call_once("keypoint-check", f"{paper}_{model}", {"paper": paper, "checker": model},
                               lambda: keypoint_check_request(model, pdf_b64(ctx.pdfs[paper]), drafts[paper],
                                                              ctx.prompts["keypoint_check"]))
        if record["status"] != "ok":
            ctx.note(f"keypoint-check {paper} {model}: the answer is {record['status']}")
    return run_jobs([(f"keypoint-check {paper} {model}", lambda paper=paper, model=model: job(paper, model))
                     for paper in group for model in KEYPOINT_CHECKERS], ctx)


def checker_answer(ctx: Ctx, paper: str, model: str, ids: list) -> tuple:
    """One checker's verdicts by point id and "ok", or None and the reason why its answer cannot be used."""
    record = read_record(ctx.path("keypoint-check", f"{paper}_{model}"))
    if record is None:
        return None, "not on file"
    if record["status"] != "ok":
        return None, f"the answer is {record['status']}"
    try:
        answer = json.loads(record["text"])
    except ValueError:
        return None, "the answer is not JSON"
    problems = keypoint_check_problems(answer, ids)
    if problems:
        return None, "; ".join(problems)
    return {point_id(row["id"]): row for row in answer["checks"]}, "ok"


def keypoint_check_report(ctx: Ctx, papers) -> dict:
    """For each list that the models check: what each model said about every drafted point, and what is open.

    A point needs the owner's ruling unless both models called it sound. That covers a point that a model
    marked, and every point of a list for which a model gave an answer that cannot be used. The ruling is
    "owner": "keep" or "drop" in the entry of that point in the check file, and its keep mark must agree.
    """
    report = {}
    folder = pathlib.Path(ctx.work_dir) / "keypoints"
    for paper in papers:
        if paper not in MODEL_CHECKED_PAPERS:
            continue
        draft = read_json(folder / f"{paper}.draft.json")["points"]
        entries = (read_record(folder / f"{paper}.check.json") or {}).get("checks") or []
        ids = [f"D{i}" for i in range(1, len(draft) + 1)]
        answers, state = {}, {}
        for model in KEYPOINT_CHECKERS:
            answers[model], state[model] = checker_answer(ctx, paper, model, ids)
        on_file = "not on file" not in state.values()
        paper_text = ctx.pdf_text(ctx.pdfs[paper]) if paper in ctx.pdfs else None
        points, conflicts = [], []
        for i, (point_id, point) in enumerate(zip(ids, draft)):
            verdicts = {}
            for model in KEYPOINT_CHECKERS:
                row = (answers[model] or {}).get(point_id)
                verdicts[model] = row and {
                    **{name: row.get(name) for name in ("verdict", "why", "quote", "page")},
                    "quote_found": (quote_in_text(row["quote"], paper_text)
                                    if paper_text is not None and row.get("quote") else None)}
            entry = entries[i] if i < len(entries) else {}
            owner = entry.get("owner")
            if owner is not None and (owner not in ("keep", "drop") or (owner == "keep") != bool(entry.get("keep"))):
                conflicts.append(point_id)
            points.append({"id": point_id, "point": point["point"], "kind": point["kind"], "keep": entry.get("keep"),
                           "owner": owner, "verdicts": verdicts,
                           "needs_ruling": on_file and any(row is None or row["verdict"] != "sound"
                                                           for row in verdicts.values())})
        marked = [point["id"] for point in points if point["needs_ruling"]]
        still_open = [point["id"] for point in points if point["needs_ruling"] and point["owner"] not in ("keep", "drop")]
        report[paper] = {"answers": state, "points": points, "marked": marked, "open": still_open,
                         "conflicts": conflicts,
                         "ready": on_file and len(entries) == len(draft) and not still_open and not conflicts}
    return report


def model_check_of(ctx: Ctx, paper: str) -> dict:
    """What the frozen file says about the model check of one list. A list that is not ready is refused."""
    row = keypoint_check_report(ctx, [paper])[paper]
    missing = [model for model, state in row["answers"].items() if state == "not on file"]
    if missing:
        raise SystemExit(f"{paper}: the model check is not on file ({', '.join(missing)}). Nothing was changed.")
    problems = []
    if row["open"]:
        problems.append(f"{', '.join(row['open'])} need the owner's ruling, \"owner\": \"keep\" or \"drop\" "
                        "in the check file")
    if row["conflicts"]:
        problems.append(f"the ruling and the keep mark do not agree for {', '.join(row['conflicts'])}")
    if problems:
        raise SystemExit(f"{paper}: {'; '.join(problems)}. Nothing was changed.")
    ruled = [point for point in row["points"] if point["needs_ruling"]]
    return {"checked_by": list(KEYPOINT_CHECKERS), "marked": len(ruled),
            "kept_by_the_owner": sum(point["owner"] == "keep" for point in ruled),
            "dropped_by_the_owner": sum(point["owner"] == "drop" for point in ruled)}


def model_check_words(check: dict) -> str:
    marked = check["marked"]
    if not marked:
        return "checked by two models, no point marked"
    return (f"checked by two models, {marked} point{'' if marked == 1 else 's'} marked: the owner kept "
            f"{check['kept_by_the_owner']} and dropped {check['dropped_by_the_owner']}")


def freeze(ctx: Ctx, papers, replace: bool = False) -> None:
    """Write the checked key points to the folder that is published before the full run.

    A list that the models check is frozen only when both answers are on file and every point that
    is not sound for both has the owner's ruling.
    """
    folder = pathlib.Path(ctx.work_dir) / "keypoints"
    todo = []
    for paper in papers:
        draft = read_json(folder / f"{paper}.draft.json")["points"]
        checks = [bool(check["keep"]) for check in read_json(folder / f"{paper}.check.json")["checks"]]
        frozen = {"paper": paper, "drafted_by": JUDGE_MODEL, "candidates": len(draft),
                  "passed_the_check": sum(checks), "key_points": freeze_key_points(draft, checks)}
        if paper in MODEL_CHECKED_PAPERS:
            frozen["model_check"] = model_check_of(ctx, paper)
        target = pathlib.Path(ctx.keypoints_dir) / f"{paper}.json"
        if target.exists() and read_json(target) != frozen and not replace:
            raise FileExistsError(f"{paper}: other key points are already frozen. Nothing was changed.")
        todo.append((target, frozen))
    for target, frozen in todo:
        write_json(target, frozen)


def key_points_of(ctx: Ctx, paper: str):
    frozen = read_record(pathlib.Path(ctx.keypoints_dir) / f"{paper}.json")
    return frozen["key_points"] if frozen and frozen.get("key_points") else None


def findings_of(ctx: Ctx, paper: str, arm: str, run: int):
    record = read_record(ctx.path("flatten", f"{paper}_{arm}_r{run}"))
    if not record or record["status"] != "ok":
        return None
    try:
        findings = json.loads(record["text"])["findings"]
    except (ValueError, KeyError, TypeError):
        return None
    return findings if findings and all(isinstance(item, str) for item in findings) else None


def stage_review(ctx: Ctx, papers, runs) -> list:
    """Two reviews per paper and run: the same paper and the same words, with and without the skill text."""
    if not ctx.skill_text:
        raise ValueError("the review stage needs the skill text")
    # The answer key of a paper is fixed before any review of that paper exists.
    not_frozen = [paper for paper in papers if not key_points_of(ctx, paper)]
    if not_frozen:
        raise SystemExit(f"the key points of {', '.join(not_frozen)} are not frozen yet. No review was made.")
    jobs = []
    for paper in papers:
        for run in runs:
            for arm in ARMS:
                def job(paper=paper, run=run, arm=arm):
                    return ctx.call_once(
                        "review", f"{paper}_{arm}_r{run}", {"paper": paper, "arm": arm, "run": run},
                        lambda: review_request(arm, ctx.skill_text, pdf_b64(ctx.pdfs[paper]),
                                               ctx.prompts["review_request"]))
                jobs.append((f"review {paper} {arm} r{run}", job))
    return run_jobs(jobs, ctx)


def stage_flatten(ctx: Ctx, papers, runs) -> list:
    """Rewrite each finished review as a plain list of findings. The model sees the review and nothing else."""
    jobs = []
    for paper in papers:
        for run in runs:
            for arm in ARMS:
                review = read_record(ctx.path("review", f"{paper}_{arm}_r{run}"))
                if not review or review["status"] != "ok":
                    ctx.note(f"flatten {paper} {arm} r{run}: skipped, the review is "
                             f"{review['status'] if review else 'missing'}")
                    continue

                def job(paper=paper, run=run, arm=arm, text=review["text"]):
                    return ctx.call_once("flatten", f"{paper}_{arm}_r{run}", {"paper": paper, "arm": arm, "run": run},
                                         lambda: flatten_request(text, ctx.prompts["flatten"]))
                jobs.append((f"flatten {paper} {arm} r{run}", job))
    return run_jobs(jobs, ctx)


def stage_judge(ctx: Ctx, papers, runs) -> list:
    """Judge each complete pair. The judge gets the paper, the key points and two unnamed lists."""
    table = order_table(ctx.papers)
    jobs = []
    for paper in papers:
        keys = key_points_of(ctx, paper)
        if not keys:
            ctx.note(f"judge {paper}: skipped, no frozen key points")
            continue
        for run in runs:
            order = table[(paper, run)]
            lists = [findings_of(ctx, paper, arm, run) for arm in order]
            if lists[0] is None or lists[1] is None:
                ctx.note(f"judge {paper} r{run}: skipped, the pair of plain lists is not complete")
                continue

            def job(paper=paper, run=run, keys=keys, lists=lists, order=order):
                # The order goes on file with the judgment. The scores are read from there, not worked out again.
                meta = {"paper": paper, "run": run, "list_1": order[0], "list_2": order[1]}
                return ctx.call_once("judge", f"{paper}_r{run}", meta,
                                     lambda: judge_request(pdf_b64(ctx.pdfs[paper]), keys, lists[0], lists[1],
                                                           ctx.prompts["judge"]))
            jobs.append((f"judge {paper} r{run}", job))
    return run_jobs(jobs, ctx)


def _why_not_scored(ctx: Ctx, paper: str, run: int, keys):
    if not keys:
        return "no frozen key points"
    for arm in ARMS:
        name = f"{paper}_{arm}_r{run}"
        review = read_record(ctx.path("review", name))
        if not review:
            return f"review {arm}: missing"
        if review["status"] != "ok":
            return f"review {arm}: {review['status']}"
        flat = read_record(ctx.path("flatten", name))
        if not flat:
            return f"plain list {arm}: missing"
        if findings_of(ctx, paper, arm, run) is None:
            return f"plain list {arm}: {flat['status'] if flat['status'] != 'ok' else 'not a list of findings'}"
    judge = read_record(ctx.path("judge", f"{paper}_r{run}"))
    if not judge:
        return "judge: missing"
    if judge["status"] != "ok":
        return f"judge: {judge['status']}"
    try:
        judgement = json.loads(judge["text"])
    except ValueError:
        return "judge: answer is not valid JSON"
    problems = judgement_problems(judgement, [key["id"] for key in keys])
    if problems:
        return "judge: " + "; ".join(problems)
    if key_points_block(keys) not in judge.get("request_text", ""):
        return "judge: the key points on file are not the ones the judge saw"
    if {judge["meta"].get("list_1"), judge["meta"].get("list_2")} != set(ARMS):
        return "judge: the order of the two lists is not on file"
    return None


def build_results(ctx: Ctx, papers, runs) -> dict:
    """Map every judged pair back to its two arms and compute the result. Unscored pairs are listed, not hidden.

    The verdict belongs to the whole plan: every paper of the list and every run, in a run that is not a
    pilot round. A report over less shows the figures. It gives no verdict and no p value.
    """
    pairs, not_scored = [], []
    for paper in papers:
        keys = key_points_of(ctx, paper)
        for run in runs:
            reason = _why_not_scored(ctx, paper, run, keys)
            if reason:
                not_scored.append({"paper": paper, "run": run, "reason": reason})
                continue
            judge = read_record(ctx.path("judge", f"{paper}_r{run}"))
            judgement = json.loads(judge["text"])
            order = (judge["meta"]["list_1"], judge["meta"]["list_2"])  # as it was when the judge saw the pair
            pairs.append({"paper": paper, "run": run, "n_key": len(keys), "order": list(order),
                          **unblind(judgement, order), "judge_reason": judgement["reason"]})
    kind = (read_record(pathlib.Path(ctx.run_dir) / "inputs.json") or {}).get("kind of run")
    planned = len(ctx.papers) * N_RUNS
    covers = set(papers) == set(ctx.papers) and set(runs) == set(range(1, N_RUNS + 1))
    summary = summarize(pairs, papers)
    no_verdict = None
    if kind == "pilot round":
        no_verdict = "this is a pilot round"
    elif not covers:
        no_verdict = f"this report covers {len(papers) * len(runs)} of the {planned} planned pairs"
    if no_verdict:
        summary.update(sign_test_p=None, verdict=f"none: {no_verdict}")
    results = {"pairs": pairs, "not_scored": not_scored, "kind_of_run": kind, "planned_pairs": planned,
               "covers_all_planned_pairs": covers, "gives_a_verdict": no_verdict is None,
               "ran_as_planned": no_verdict is None and len(not_scored) <= NOT_SCORED_LIMIT, "summary": summary}
    write_json(pathlib.Path(ctx.run_dir) / "results.json", results)
    return results


# --------------------------------------------------------------- judge checks

def stage_judge_check(ctx: Ctx, papers) -> list:
    """Pairs with a known right answer, to see whether the judge can be trusted before the full run."""
    if len(papers) != 2:
        raise ValueError("the judge checks use exactly two papers")
    first, second = papers
    table = order_table(ctx.papers)
    keys = {paper: key_points_of(ctx, paper) for paper in papers}
    own = {paper: findings_of(ctx, paper, "without", 1) for paper in papers}
    real = {paper: [findings_of(ctx, paper, arm, 1) for arm in table[(paper, 1)]] for paper in papers}
    if any(keys[p] is None or own[p] is None or None in real[p] for p in papers):
        raise RuntimeError("the judge checks need the key points and the run 1 plain lists of both papers")
    damaged, changed = corrupt_list(own[first])
    oracle = {paper: [key["point"] for key in keys[paper]] for paper in papers}
    plan = {
        f"{first}_oracle_null": (first, oracle[first], ["I don't know."]),
        f"{second}_oracle_null": (second, oracle[second], ["I don't know."]),
        f"{first}_wrong_paper": (first, own[second], own[first]),
        f"{first}_damaged": (first, damaged, own[first]),
        f"{first}_repeat": (first, real[first][0], real[first][1]),
        f"{second}_identity": (second, own[second], own[second]),
        f"{second}_swap": (second, real[second][1], real[second][0]),
    }
    write_json(pathlib.Path(ctx.run_dir) / "judge-check-plan.json",
               {"papers": list(papers), "numbers_changed_in_damaged_list": len(changed),
                "findings_dropped_from_damaged_list": len(own[first]) - len(damaged)})
    jobs = []
    for name, (paper, list_1, list_2) in plan.items():
        def job(name=name, paper=paper, list_1=list_1, list_2=list_2):
            return ctx.call_once("judge-check", name, {"paper": paper, "check": name},
                                 lambda: judge_request(pdf_b64(ctx.pdfs[paper]), keys[paper], list_1, list_2,
                                                       ctx.prompts["judge"]))
        jobs.append((f"judge-check {name}", job))
    return run_jobs(jobs, ctx)


def _by_list(record, keys):
    """A judge's answer, list by list. None when it cannot be used or was made with other key points."""
    if not record or record["status"] != "ok":
        return None
    try:
        judgement = json.loads(record["text"])
    except ValueError:
        return None
    if judgement_problems(judgement, [key["id"] for key in keys]):
        return None
    if key_points_block(keys) not in record.get("request_text", ""):
        return None  # the key points on file are not the ones the judge saw
    return unblind(judgement, ("list_1", "list_2"))


def judge_check_report(ctx: Ctx, papers) -> dict:
    """Pass or fail for each judge check, by the rules written in the plan before any result."""
    first, second = papers
    keys = {paper: key_points_of(ctx, paper) for paper in papers}

    def got(name: str, paper: str):
        return _by_list(read_record(ctx.path("judge-check", name)), keys[paper])

    def verdict(result, rule, **more) -> dict:
        return {"passed": None if result is None else bool(rule(result)), "detail": result, **more}

    report = {}
    for paper in papers:
        report[f"{paper}_oracle_null"] = verdict(
            got(f"{paper}_oracle_null", paper),
            lambda r, n=len(keys[paper]): r["list_1"]["found"] == n and r["list_2"]["found"] == 0 and r["pick"] == "list_1")
    report[f"{first}_wrong_paper"] = verdict(
        got(f"{first}_wrong_paper", first),
        lambda r: r["list_1"]["found"] <= 2 and r["pick"] in ("list_2", "both_poor"))
    plan = read_record(pathlib.Path(ctx.run_dir) / "judge-check-plan.json") or {}
    enough = plan.get("numbers_changed_in_damaged_list", 0) >= 2
    report[f"{first}_damaged"] = verdict(
        got(f"{first}_damaged", first) if enough else None,
        lambda r: (r["list_1"]["found"] <= r["list_2"]["found"] and r["list_1"]["wrong_statements"] >= 1
                   and r["pick"] == "list_2"),
        note="" if enough else "fewer than 2 numbers could be changed, so this check says nothing")
    report[f"{second}_identity"] = verdict(
        got(f"{second}_identity", second),
        lambda r: abs(r["list_1"]["found"] - r["list_2"]["found"]) <= 1 and r["pick"] in ("tie", "both_poor"))
    original = _by_list(read_record(ctx.path("judge", f"{first}_r1")), keys[first])
    again = got(f"{first}_repeat", first)
    report[f"{first}_repeat"] = verdict(
        again if original else None,
        lambda r: (r["pick"] == original["pick"]
                   and all(abs(r[w]["found"] - original[w]["found"]) <= 1 for w in ("list_1", "list_2"))),
        first_judgement=original)
    straight = read_record(ctx.path("judge", f"{second}_r1"))
    swapped = read_record(ctx.path("judge-check", f"{second}_swap"))
    pair = None
    if _by_list(straight, keys[second]) and _by_list(swapped, keys[second]):
        order = (straight["meta"]["list_1"], straight["meta"]["list_2"])
        pair = {"straight": unblind(json.loads(straight["text"]), order),
                "swapped": unblind(json.loads(swapped["text"]), (order[1], order[0]))}
    report[f"{second}_swap"] = verdict(
        pair,
        lambda r: ({r["straight"]["pick"], r["swapped"]["pick"]} != set(ARMS)
                   and all(abs(r["straight"][arm]["found"] - r["swapped"][arm]["found"]) <= 2 for arm in ARMS)))
    write_json(pathlib.Path(ctx.run_dir) / "judge-check-report.json", report)
    return report


# ------------------------------------------------------------------ the files

def load_prompts(folder) -> dict:
    folder = pathlib.Path(folder)
    return {name: (folder / f"{name}.md").read_text(encoding="utf-8").strip()
            for name in ("review_request", "keypoints", "keypoint_check", "flatten", "judge")}


def load_papers() -> list:
    return read_json(HERE / "papers.json")["papers"]


def measured_costs(work_dir) -> dict:
    """What each finished call cost, by stage, from every answer on file."""
    costs: dict[str, list] = {}
    for path in sorted(pathlib.Path(work_dir).rglob("calls/*/*.json")):
        record = read_json(path)
        costs.setdefault(record["meta"]["stage"], []).append(record["cost_usd"])
    return costs


def pin_inputs(path, inputs: dict, advice: str) -> None:
    """Keep what a run was first started with. A later start with something else is refused,
    so that answers made from different inputs are never mixed."""
    on_file = read_record(path) or {}
    changed = sorted(name for name, value in inputs.items() if name in on_file and on_file[name] != value)
    if changed:
        raise SystemExit(f"not the same as in an earlier start: {', '.join(changed)}. Nothing was run. {advice}")
    if set(inputs) - set(on_file):
        write_json(path, {**on_file, **inputs})


def format_sha256(schema: dict) -> str:
    """The answer format of a request (its JSON schema), in a form that shows whether it changed."""
    return sha256_text(json.dumps(schema, sort_keys=True))


def judge_inputs(ctx: Ctx) -> dict:
    """What makes the judge request, apart from the paper and the lists: its words, its settings, its answer format."""
    return {"prompt judge": sha256_text(ctx.prompts["judge"]), "settings judge": SETTINGS["judge"],
            "format judge": format_sha256(JUDGE_SCHEMA)}


def pin_run_inputs(ctx: Ctx, papers, kind: str | None = None) -> None:
    """The papers, the seed and the two key-point requests belong to the whole test. The rest belongs to one run."""
    whole_test = {"seed": SEED, "paper list": list(ctx.papers), "prompt keypoints": sha256_text(ctx.prompts["keypoints"]),
                  "settings keypoints": SETTINGS["keypoints"], "format keypoints": format_sha256(KEYPOINTS_SCHEMA),
                  "prompt keypoint_check": sha256_text(ctx.prompts["keypoint_check"]),
                  "settings keypoint-check": SETTINGS["keypoint-check"],
                  "format keypoint-check": format_sha256(KEYPOINT_CHECK_SCHEMA),
                  **{f"paper file {paper}": _file_sha256(ctx.pdfs[paper]) for paper in papers}}
    one_run = {**{f"prompt {name}": sha256_text(ctx.prompts[name]) for name in ("review_request", "flatten")},
               **{f"settings {stage}": SETTINGS[stage] for stage in ("review", "flatten")},
               "format flatten": format_sha256(FLATTEN_SCHEMA), **judge_inputs(ctx)}
    if ctx.skill_text:
        one_run["skill text"] = sha256_text(ctx.skill_text)
    if kind:
        one_run["kind of run"] = kind
    pin_inputs(pathlib.Path(ctx.work_dir) / "inputs.json", whole_test,
               "The key points and every run in this work folder were made with the earlier one.")
    pin_inputs(pathlib.Path(ctx.run_dir) / "inputs.json", one_run, "A change needs a new --run-name.")


def all_checks_passed(report: dict) -> bool:
    """A check with no result is not a pass: the plan lets the full run start only when every check passed."""
    return bool(report) and all(row["passed"] is True for row in report.values())


def is_pilot_work(papers, runs) -> bool:
    """Run 1 of the pilot papers is all that may be reviewed and judged before the judge checks passed."""
    return set(papers) <= set(PILOT_PAPERS) and list(runs) == [1]


def kind_of_start(ctx: Ctx, stages, papers, runs) -> str | None:
    """Pilot round or full run. A run folder keeps the kind of its first start that made reviews, lists or judgments.

    Pilot reviews and judgments are not counted in the result, so the full run never uses the folder of a
    pilot round. Every later start in the folder of the full run is work of the full run, also when it only
    names run 1 of a pilot paper.
    """
    if not {"review", "flatten", "judge"} & set(stages):
        return None  # key points belong to the whole test, and judge checks reuse the lists of a pilot round
    wanted = "pilot round" if is_pilot_work(papers, runs) else "full run"
    on_file = (read_record(pathlib.Path(ctx.run_dir) / "inputs.json") or {}).get("kind of run")
    if on_file == "pilot round" and wanted == "full run":
        raise SystemExit(f"the run {pathlib.Path(ctx.run_dir).name!r} is a pilot round. Pilot reviews and judgments are "
                         "not counted in the result, so the full run needs its own --run-name. Nothing was run.")
    return on_file or wanted


def require_the_judge_checks(ctx: Ctx, pilot_run: str) -> None:
    """Refuse the full run unless every judge check of the pilot passed, with the judge request of this start."""
    pilot = dataclasses.replace(ctx, run_dir=pathlib.Path(ctx.work_dir) / "runs" / pilot_run)
    on_file = read_record(pilot.run_dir / "inputs.json")
    if on_file is None or any(key_points_of(pilot, paper) is None for paper in PILOT_PAPERS):
        raise SystemExit(f"no pilot round named {pilot_run!r} was found in this work folder. "
                         "The full run starts only after its judge checks passed. Nothing was run.")
    asked_now = judge_inputs(ctx)
    if {name: on_file.get(name) for name in asked_now} != asked_now:
        raise SystemExit(f"the judge checks of the pilot round {pilot_run!r} were made with another judge request "
                         "than this start uses. A new pilot round is needed. Nothing was run.")
    if not all_checks_passed(judge_check_report(pilot, PILOT_PAPERS)):
        raise SystemExit(f"not every judge check of the pilot round {pilot_run!r} passed. "
                         "The full run must not start. Nothing was run.")


def remaining_calls(ctx: Ctx, stages, papers, runs) -> dict:
    """How many calls of each stage have no answer on file yet."""
    names = [f"{paper}_{arm}_r{run}" for paper in papers for run in runs for arm in ARMS]
    todo = {
        "keypoints": sum(1 for paper in papers if not ctx.path("keypoints", paper).exists()),
        "keypoint-check": sum(1 for paper in papers if paper in MODEL_CHECKED_PAPERS for model in KEYPOINT_CHECKERS
                              if not ctx.path("keypoint-check", f"{paper}_{model}").exists()),
        "review": sum(1 for name in names if not ctx.path("review", name).exists()),
        "flatten": sum(1 for name in names if not ctx.path("flatten", name).exists()),
        "judge": sum(1 for paper in papers for run in runs if not ctx.path("judge", f"{paper}_r{run}").exists()),
        "judge-check": 7 - len(list((pathlib.Path(ctx.run_dir) / "calls" / "judge-check").glob("*.json"))),
    }
    return {stage: count for stage, count in todo.items() if stage in stages}


# --------------------------------------------------------------- the commands

def _paper_ids(text: str, known: list) -> list:
    if text == "all":
        return list(known)
    if text == "pilot":
        return list(PILOT_PAPERS)
    ids = [part.strip() for part in text.split(",") if part.strip()]
    unknown = [paper for paper in ids if paper not in known]
    if unknown or not ids:
        raise SystemExit(f"unknown paper id: {', '.join(unknown) or text!r}")
    if len(set(ids)) != len(ids):  # twice would mean two calls for one answer, and one pair counted twice
        raise SystemExit(f"a paper is named twice: {text!r}")
    return ids


def _run_numbers(text: str) -> list:
    runs = [int(part) for part in text.split(",") if part.strip()]
    if not runs or any(run < 1 or run > N_RUNS for run in runs):
        raise SystemExit(f"runs are numbered 1 to {N_RUNS}")
    if len(set(runs)) != len(runs):
        raise SystemExit(f"a run number is named twice: {text!r}")
    return runs


def _file_sha256(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _context(args, client=None, cap: float = CAP_LIMIT_USD, verbose: bool = False) -> Ctx:
    work = pathlib.Path(args.work_dir).expanduser().resolve()
    pdfs = {}
    if getattr(args, "pdf_map", None):
        pdfs = {paper: pathlib.Path(path).expanduser() for paper, path in read_json(args.pdf_map).items()}
    skill_text = None
    if getattr(args, "skill_file", None):
        if _file_sha256(args.skill_file) != (args.skill_sha256 or "").strip().lower():
            raise SystemExit("the skill file does not match --skill-sha256. Nothing was run.")
        skill_text = pathlib.Path(args.skill_file).read_bytes().decode("utf-8")
    return Ctx(client=client, ledger=Ledger(work / "ledger.jsonl", cap), work_dir=work,
               run_dir=work / "runs" / args.run_name, pdfs=pdfs, prompts=load_prompts(HERE / "prompts"),
               skill_text=skill_text, keypoints_dir=pathlib.Path(args.keypoints_dir).expanduser().resolve(),
               papers=[paper["id"] for paper in load_papers()], workers=getattr(args, "workers", 3),
               pdf_text=default_pdf_text, verbose=verbose)


def cmd_run(args) -> int:
    stages = [stage.strip() for stage in args.stages.split(",") if stage.strip()]
    unknown = [stage for stage in stages if stage not in STAGES]
    if unknown or not stages:
        raise SystemExit(f"unknown stage: {', '.join(unknown) or args.stages!r}. Stages: {', '.join(STAGES)}")
    if "review" in stages and not args.skill_file:
        raise SystemExit("the review stage needs --skill-file and --skill-sha256")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was run.")
    known_ids = [paper["id"] for paper in load_papers()]
    papers, runs = _paper_ids(args.papers, known_ids), _run_numbers(args.runs)
    import anthropic  # needed only for paid calls, so the tests run without it

    lock = RunLock(pathlib.Path(args.work_dir).expanduser().resolve())
    lock.acquire()
    try:
        # The ledger is read only now. Until the lock was free, another run could still add to it.
        ctx = _context(args, client=anthropic.Anthropic(max_retries=0), cap=args.cap_usd, verbose=True)
        missing = [paper for paper in papers if paper not in ctx.pdfs or not ctx.pdfs[paper].exists()]
        if missing:
            raise SystemExit(f"no PDF file for: {', '.join(missing)}. Nothing was run.")
        kind = kind_of_start(ctx, stages, papers, runs)
        if kind == "full run":
            require_the_judge_checks(ctx, args.pilot_run_name)
        pin_run_inputs(ctx, papers, kind)
        append_line(ctx.work_dir / "manifest.jsonl", {
            "ts": now(), "stages": stages, "papers": papers, "runs": runs, "run_name": args.run_name,
            "cap_usd": ctx.ledger.cap, "workers": ctx.workers, "seed": SEED, "settings": SETTINGS,
            "python": sys.version.split()[0], "anthropic_sdk": anthropic.__version__,
            "program_sha256": _file_sha256(__file__),
            "prompts_sha256": {name: sha256_text(text) for name, text in ctx.prompts.items()},
            "skill_sha256": sha256_text(ctx.skill_text) if ctx.skill_text else None,
            "pdf_sha256": {paper: _file_sha256(ctx.pdfs[paper]) for paper in papers}})
        expected, unmeasured = projected_cost(measured_costs(ctx.work_dir), remaining_calls(ctx, stages, papers, runs))
        spent = ctx.ledger.spent()
        print(f"Spent so far: {spent:.2f} USD. Cap for this start: {ctx.ledger.cap:.2f} USD.")
        if expected:
            print(f"The calls still to make should cost about {expected:.2f} USD, from the calls measured so far.")
        if unmeasured:
            print(f"No measured cost yet for: {', '.join(unmeasured)}.")
        if spent + expected > ctx.ledger.cap:
            print("The expected cost does not fit under the cap. Nothing was run.")
            return 3
        steps = {"keypoints": lambda: stage_keypoints(ctx, papers),
                 "keypoint-check": lambda: stage_keypoint_check(ctx, papers),
                 "review": lambda: stage_review(ctx, papers, runs),
                 "flatten": lambda: stage_flatten(ctx, papers, runs),
                 "judge": lambda: stage_judge(ctx, papers, runs),
                 "judge-check": lambda: stage_judge_check(ctx, papers)}
        failed: list[str] = []
        for stage in STAGES:
            if stage in stages:
                print(f"Stage {stage}:", flush=True)
                failed += steps[stage]()
        print(f"Done. Total spent: {ctx.ledger.spent():.2f} of {ctx.ledger.cap:.2f} USD.")
        if failed:
            print("Given up, start again to retry: " + "; ".join(failed))
        return 1 if failed else 0
    except BudgetExceeded as error:
        print(f"STOPPED AT THE CAP. {error}")
        return 2
    except ModelMismatch as error:
        print(f"STOPPED. {error}. No answer from the wrong model was kept.")
        return 4
    except TooManyFailures as error:
        print(f"STOPPED. {error}")
        return 5
    finally:
        lock.release()


def cmd_freeze(args) -> int:
    ctx = _context(args)
    papers = _paper_ids(args.papers, ctx.papers)
    freeze(ctx, papers, replace=args.replace)
    for paper in papers:
        frozen = read_json(ctx.keypoints_dir / f"{paper}.json")
        print(f"{paper}: {len(frozen['key_points'])} key points kept, {frozen['passed_the_check']} of "
              f"{frozen['candidates']} drafted points passed the check")
        if frozen.get("model_check"):
            print(f"{paper}: {model_check_words(frozen['model_check'])}")
    return 0


def _money(ctx: Ctx) -> dict:
    answers = sum(sum(costs) for costs in measured_costs(ctx.work_dir).values())
    return {"answers_usd": round(answers, 2), "ledger_total_usd": round(ctx.ledger.spent(), 2),
            "charged_with_no_answer_usd": round(ctx.ledger.spent() - answers, 2)}


def cmd_report(args) -> int:
    ctx = _context(args)
    papers, runs = _paper_ids(args.papers, ctx.papers), _run_numbers(args.runs)
    results = build_results(ctx, papers, runs)
    summary = results["summary"]
    seen = {arm: [0, 0] for arm in ARMS}
    for paper in papers:
        for run in runs:
            for arm in ARMS:
                review = read_record(ctx.path("review", f"{paper}_{arm}_r{run}"))
                if review and review["status"] == "ok":
                    seen[arm][1] += 1
                    seen[arm][0] += any(marker in review["text"] for marker in SKILL_MARKERS)
    results["skill_format_seen"] = {arm: {"reviews": seen[arm][1], "with_the_format": seen[arm][0]} for arm in ARMS}
    results["money"] = _money(ctx)
    frozen = {paper: read_record(pathlib.Path(ctx.keypoints_dir) / f"{paper}.json") or {} for paper in papers}
    results["key_point_checks"] = {paper: row["model_check"] for paper, row in frozen.items() if row.get("model_check")}
    write_json(ctx.run_dir / "results.json", results)
    if results["kind_of_run"] == "pilot round":
        print("This is a pilot round. Its pairs are not counted in the result.")
    if not results["covers_all_planned_pairs"]:
        print(f"This report covers {len(papers) * len(runs)} of the {results['planned_pairs']} planned pairs. "
              "It gives no verdict.")
    print(f"Pairs scored: {len(results['pairs'])} of {len(papers) * len(runs)}")
    for row in results["not_scored"]:
        print(f"  not scored: {row['paper']} run {row['run']} ({row['reason']})")
    if results["gives_a_verdict"] and not results["ran_as_planned"]:
        print(f"More than {NOT_SCORED_LIMIT} pairs are not scored. By the plan, the test did not run as planned.")
    if summary["papers_left_out"]:
        print(f"Left out of the main result, fewer than {MIN_PAIRS_PER_PAPER} scored pairs: "
              + ", ".join(summary["papers_left_out"]))
    for pair in results["pairs"]:
        print(f"  {pair['paper']} run {pair['run']}: key points found with {pair['with']['found']} and without "
              f"{pair['without']['found']} of {pair['n_key']}; wrong statements with "
              f"{pair['with']['wrong_statements']} and without {pair['without']['wrong_statements']}; "
              f"the judge picked {pair['pick']}")
    if summary["per_paper"]:
        share = summary["mean_share_found"]
        print(f"Share of key points found, mean over papers: with {share['with']:.2f}, without {share['without']:.2f}, "
              f"difference {summary['mean_difference']:+.2f}")
        for paper, row in summary["per_paper"].items():
            print(f"  {paper}: with {row['with']:.2f}, without {row['without']:.2f} ({row['pairs']} pairs)")
        print(f"Papers where more key points were found with the skill: {summary['papers_with_better']}; "
              f"without: {summary['papers_without_better']}; equal: {summary['papers_equal']}")
        if results["gives_a_verdict"]:
            print(f"Sign test, two-sided: p = {summary['sign_test_p']:.3f}. Verdict by the plan: {summary['verdict']}"
                  + ("" if results["ran_as_planned"] else ". The test did not run as planned, see above."))
        for label, field in (("Wrong statements per review", "mean_wrong_statements"),
                             ("Key points stated wrongly per review", "mean_key_points_wrong"),
                             ("Extra valid points per review", "mean_extra_valid")):
            print(f"{label}: with {summary[field]['with']:.2f}, without {summary[field]['without']:.2f}")
        print("Judge's pick over the pairs: " + ", ".join(f"{k} {v}" for k, v in summary["picks"].items()))
    for arm in ARMS:
        print(f"Skill report format seen in reviews {arm}: {seen[arm][0]} of {seen[arm][1]}")
    for paper, check in results["key_point_checks"].items():
        print(f"Key points of {paper}: {model_check_words(check)}")
    print("Money: " + ", ".join(f"{k} {v:.2f}" for k, v in results["money"].items()))
    return 0


def cmd_check_report(args) -> int:
    ctx = _context(args)
    report = judge_check_report(ctx, _paper_ids(args.papers, ctx.papers))
    words = {True: "passed", False: "FAILED", None: "no result"}
    for name, row in report.items():
        print(f"{name}: {words[row['passed']]} {row.get('note', '')}".rstrip())
    if all_checks_passed(report):
        print(f"All {len(report)} checks passed. The full run may start.")
        return 0
    print("Not every check passed. The full run must not start.")
    return 1


def cmd_keypoint_check_report(args) -> int:
    """What the two models said about the drafted points of the three lists, and which rulings are open."""
    ctx = _context(args)
    report = keypoint_check_report(ctx, _paper_ids(args.papers, ctx.papers))
    if not report:
        print("None of the named papers is a list that the models check: " + ", ".join(MODEL_CHECKED_PAPERS))
        return 1
    found_words = {True: ", found in the paper text", False: ", NOT found in the paper text", None: ""}
    for paper, row in report.items():
        print(f"{paper}: " + ", ".join(f"{model} {state}" for model, state in row["answers"].items()))
        if "not on file" in row["answers"].values():
            continue
        sound = sum(1 for point in row["points"] if not point["needs_ruling"])
        print(f"  {sound} of {len(row['points'])} points are sound for both models. Marked: {len(row['marked'])}. "
              f"Open rulings: {len(row['open'])}.")
        for point in row["points"]:
            if not point["needs_ruling"]:
                continue
            print(f"  {point['id']} ({point['kind']}), owner: {point['owner'] or 'no ruling yet'}")
            print(f"    {point['point']}")
            for model, verdict in point["verdicts"].items():
                if verdict is None:
                    print(f"    {model}: no answer that can be used")
                    continue
                where = (f' ["{verdict["quote"]}", page {verdict["page"]}{found_words[verdict["quote_found"]]}]'
                         if verdict["quote"] else "")
                print(f"    {model}: {verdict['verdict']}. {verdict['why']}{where}")
        for point_id in row["conflicts"]:
            print(f"  {point_id}: the ruling and the keep mark do not agree")
    ready = all(row["ready"] for row in report.values())
    print("Every list is ready to freeze." if ready else "Not every list is ready to freeze.")
    return 0 if ready else 1


def cmd_scan(args) -> int:
    """Look for private words in everything that could be published. The word list stays on this machine."""
    ctx = _context(args)
    terms = [line.strip() for line in pathlib.Path(args.terms_file).read_text(encoding="utf-8").splitlines()
             if line.strip()]
    paths = sorted(ctx.work_dir.rglob("calls/*/*.json")) + sorted(ctx.keypoints_dir.glob("*.json"))
    found = 0
    for path in paths:
        hits = privacy_hits(path.read_text(encoding="utf-8"), terms)
        if hits:
            found += 1
            print(f"{path.relative_to(path.parents[2])}: {len(hits)} private term(s)")
    print(f"{len(paths)} files read, {found} with a private term.")
    return 1 if found else 0


def cmd_selftest(args) -> int:
    """Checks that need no API key and cost nothing."""
    problems = []
    papers = load_papers()
    ids = [paper["id"] for paper in papers]
    if len(set(ids)) != len(ids) or len({paper["doi"] for paper in papers}) != len(papers):
        problems.append("paper ids or DOIs are not unique")
    load_prompts(HERE / "prompts")
    firsts = [order[0] for order in order_table(ids).values()]
    calls = planned_calls(len(papers), N_RUNS)
    print(f"{len(papers)} papers, {N_RUNS} runs each: {calls}, and {len(MODEL_CHECKED_PAPERS) * len(KEYPOINT_CHECKERS)} "
          f"key-point checks. The skill's review is list 1 in {firsts.count('with')} of {len(firsts)} pairs.")
    checked, read = human_check_papers(ids)
    if tuple(checked) != MODEL_CHECKED_PAPERS:
        problems.append("the lists for the model check are not the ones that the seed fixes")
    print(f"Key points checked by two models, with the owner's ruling on every point they mark: "
          f"{', '.join(checked)}. Pairs for the owner's blind read: run 1 of {', '.join(read)}.")
    skill_tokens = 0
    if args.skill_file:
        digest = _file_sha256(args.skill_file)
        print(f"Skill file sha256: {digest}")
        if args.skill_sha256 and digest != args.skill_sha256.strip().lower():
            problems.append("the skill file does not match --skill-sha256")
        skill_tokens = len(pathlib.Path(args.skill_file).read_bytes()) // 3
    upper = 0.0
    for paper in papers:
        pdf = paper["pages"] * (3000 + 1568)  # the documented most a page can count for
        upper += worst_case_usd(JUDGE_MODEL, pdf + 1000, SETTINGS["keypoints"]["max_tokens"])
        if paper["id"] in MODEL_CHECKED_PAPERS:
            upper += sum(worst_case_usd(model, pdf + 2000, SETTINGS["keypoint-check"]["max_tokens"])
                         for model in KEYPOINT_CHECKERS)
        upper += N_RUNS * (
            2 * worst_case_usd(REVIEWER_MODEL, pdf + skill_tokens + 500, SETTINGS["review"]["max_tokens"])
            + 2 * worst_case_usd(JUDGE_MODEL, SETTINGS["review"]["max_tokens"], SETTINGS["flatten"]["max_tokens"])
            + worst_case_usd(JUDGE_MODEL, pdf + 2 * SETTINGS["flatten"]["max_tokens"] + 1000,
                             SETTINGS["judge"]["max_tokens"]))
    print(f"If every answer ran to its limit the test would cost about {upper:.0f} USD. The real cost is measured "
          f"in the pilot. The program stops itself at {CAP_LIMIT_USD:.0f} USD.")
    if args.pdf_map:
        pdfs = read_json(args.pdf_map)
        for paper in papers:
            path = pathlib.Path(pdfs.get(paper["id"], "")).expanduser()
            if not path.is_file():
                problems.append(f"{paper['id']}: no PDF file")
                continue
            if not path.read_bytes().startswith(b"%PDF"):
                problems.append(f"{paper['id']}: not a PDF file")
            try:
                info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=60).stdout
                pages = int(re.search(r"^Pages:\s+(\d+)", info, re.M).group(1))
                if pages != paper["pages"]:
                    problems.append(f"{paper['id']}: {pages} pages in the file, {paper['pages']} in papers.json")
            except (OSError, AttributeError, subprocess.SubprocessError):
                print(f"{paper['id']}: page count not checked (pdfinfo did not answer)")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    print("Self test: " + ("FAILED" if problems else "passed"))
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="With and without the skill: a blind test of Research Critic.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, needs_work: bool = True):
        sub = commands.add_parser(name)
        sub.set_defaults(handler=handler)
        if needs_work:
            sub.add_argument("--work-dir", required=True, help="folder outside the repository for answers and the ledger")
            sub.add_argument("--run-name", default="full")
            sub.add_argument("--papers", default="all", help="all, pilot, or ids such as P01,P02")
            sub.add_argument("--runs", default=",".join(str(run) for run in range(1, N_RUNS + 1)))
            sub.add_argument("--keypoints-dir", default=str(HERE / "keypoints"))
        return sub

    sub = add("selftest", cmd_selftest, needs_work=False)
    sub.add_argument("--pdf-map")
    sub.add_argument("--skill-file")
    sub.add_argument("--skill-sha256")
    sub = add("run", cmd_run)
    sub.add_argument("--stages", required=True, help="comma list of: " + ", ".join(STAGES))
    sub.add_argument("--pdf-map", required=True, help="JSON file on this machine: paper id to PDF path")
    sub.add_argument("--skill-file")
    sub.add_argument("--skill-sha256")
    sub.add_argument("--cap-usd", type=float, default=CAP_LIMIT_USD)
    sub.add_argument("--pilot-run-name", default="pilot",
                     help="the pilot round whose judge checks must have passed before the full run starts")
    sub.add_argument("--workers", type=int, default=3)
    sub = add("freeze", cmd_freeze)
    sub.add_argument("--replace", action="store_true", help="replace key points that are already frozen")
    add("report", cmd_report)
    add("check-report", cmd_check_report)
    sub = add("keypoint-check-report", cmd_keypoint_check_report)
    sub.add_argument("--pdf-map", help="with it, each quote of a checker is looked up in the text of the paper")
    sub = add("scan", cmd_scan)
    sub.add_argument("--terms-file", required=True)
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
