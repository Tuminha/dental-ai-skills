"""One paid call of round 2, from the first request to the saved answer.

Round 1 sent every request once and got one answer. In round 2 the reviews run with the code
execution tool: the model works in a closed machine at Anthropic, may run several steps there,
and the API can pause a long turn and hand it back to be continued. So one call can be several
requests. Each request is reserved against the cap before it is sent and counted at its real
cost after it. The rules for a try that failed are those of round 1.
"""
from __future__ import annotations

import itertools
import json
import pathlib
import re
import time
from typing import Callable

import common
from common import ARMS, document_block, plain_request, r1

CODE_EXECUTION_TOOL = {"type": "code_execution_20260521", "name": "code_execution"}
REVIEW_BETAS: tuple = ()  # beta flags for both sides; empty means the normal messages API
# Each request of a review may write this much. Round 1 had 32,000 for a review with no tools; here
# the steps in the machine and the answer share one request, and a review that is cut off loses its pair.
REVIEW_SETTINGS = {"max_tokens": 64000, "effort": "medium"}
MAX_CONTINUATIONS = 4  # how often a paused turn is continued before the call is kept as not usable
REVIEW_RESERVE_USD = 5.0  # held against the cap for each request of a review; see the README on why it is flat
OUTPUT_LIMIT = 20000  # characters of a tool's output that are kept in the record


def review_request(arm: str, model: str, pdf_b64: str, request_text: str, skills=None) -> dict:
    """The same paper, the same words and the same tool for both sides. Only `with` gets the skills."""
    if arm not in ARMS:
        raise ValueError(f"unknown side {arm!r}")
    if arm == "with" and not skills:
        raise ValueError("the `with` side needs the uploaded skills")
    if arm == "without" and skills:
        raise ValueError("the `without` side gets no skills")
    content = [document_block(pdf_b64, cached=True), {"type": "text", "text": request_text}]
    request = plain_request(model, content, max_tokens=REVIEW_SETTINGS["max_tokens"], effort=REVIEW_SETTINGS["effort"])
    request["tools"] = [dict(CODE_EXECUTION_TOOL)]
    if REVIEW_BETAS:
        request["betas"] = list(REVIEW_BETAS)
    if arm == "with":
        request["container"] = {"skills": [dict(skill) for skill in skills]}
    return request


def _field(thing, name: str, default=None):
    return thing.get(name, default) if isinstance(thing, dict) else getattr(thing, name, default)


def _is_tool_result(kind) -> bool:
    return isinstance(kind, str) and kind.endswith("_tool_result")


def turn_text(blocks: list) -> str:
    """Everything the model wrote to the reader in one turn. A blank line marks where a tool ran in between."""
    parts, tool_ran = [], False
    for block in blocks:
        kind = _field(block, "type")
        if kind == "text":
            if parts and tool_ran:
                parts.append("\n\n")
            parts.append(_field(block, "text", "") or "")
            tool_ran = False
        elif kind == "server_tool_use" or _is_tool_result(kind):
            tool_ran = True
    return "".join(parts)


# The first two lines of a skill's SKILL.md: a line of three dashes, then its name. An output that
# shows them shows the start of that file. A line with the name alone (a search result) does not count.
_FILE_START = re.compile(r"(?m)^(?:[ \t]*\d+[ \t:|]+)?---[ \t]*\r?\n(?:[ \t]*\d+[ \t:|]+)?name:[ \t]*[\"']?([\w.-]+)[\"']?[ \t]*$")
MAX_STARTS = 50
HEAD_LIMIT = 300  # of a file the model looked at, the first characters are kept for a person to see what it was


def tool_log(blocks: list) -> list:
    """Every step the model ran in the machine, with what came back. Long output is cut."""
    log, by_id = [], {}
    for block in blocks:
        kind = _field(block, "type")
        if kind == "server_tool_use":
            entry = {"id": _field(block, "id"), "name": _field(block, "name"),
                     "input": json.loads(json.dumps(_field(block, "input", {}) or {}, default=str)), "result": None}
            log.append(entry)
            by_id[entry["id"]] = entry
        elif _is_tool_result(kind) and _field(block, "tool_use_id") in by_id:
            content = _field(block, "content")
            result = {"type": _field(content, "type")}
            for name in ("return_code", "error_code"):
                if _field(content, name) is not None:
                    result[name] = _field(content, name)
            for name in ("stdout", "stderr"):
                if isinstance(_field(content, name), str):
                    result[name] = _field(content, name)[:OUTPUT_LIMIT]
            if isinstance(_field(content, "content"), str):
                result["chars"] = len(_field(content, "content"))
                result["head"] = _field(content, "content")[:HEAD_LIMIT]
            # Read from the whole output, before the cut: one step can print many skill files in a row.
            started = [name for text in (_field(content, "stdout"), _field(content, "content"))
                       if isinstance(text, str) for name in _FILE_START.findall(text)]
            if started:
                result["skill_files_started"] = list(dict.fromkeys(started))[:MAX_STARTS]
            by_id[_field(block, "tool_use_id")]["result"] = result
    return log


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


_WRAPPERS = ("time", "bash", "sh", "exec", "nohup", "env")
_HELP_FLAGS = ("--help", "-h")


def _code(line: str) -> str:
    """The line without its comment: a # that starts a word outside quotes ends the code."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote and line[index - 1] != "\\":
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _start(step: str, base: str):
    """How the step starts the script: "run", "help" when every start only asks for its help text, or None.

    A script is started by Python, as a module, by its own name, or by importing it. Code that is
    handed to Python on the command line (-c) starts the script only by importing or executing it
    (exec, runpy): opening the file there is reading it. A start by import, exec or runpy counts
    as a run whatever arguments follow. A comment starts nothing.

    This reads the text of a step, so it is a best reading and not a proof: a start through a
    variable is missed, and a command that is only printed or written to a file is counted.
    """
    stem = base.removesuffix(".py")
    code = "\n".join(_code(line) for line in step.split("\n"))
    kinds = set()
    if re.search(rf"\b(?:import|from)\s+{re.escape(stem)}\b", code) or re.search(
            rf"(?<![\w-])(?:exec|run_path|run_module)\s*\([^\n;]*{re.escape(stem)}", code):
        kinds.add("run")
    for part in re.split(r"&&|\|\||[;|\n]", code):
        words = re.sub(r"[\"',\[\]()]", " ", part).split()
        while words and (words[0] in _WRAPPERS or re.fullmatch(r"\w+=\S*", words[0])):
            words = words[1:]
        after = words[1:] if words and (words[0] == base or words[0].endswith("/" + base)) else None
        for index, word in enumerate(words):
            if after is not None or not re.fullmatch(r"(?:\S*/)?python[\d.]*", word):
                continue
            rest = words[index + 1:]
            if "-c" in itertools.takewhile(lambda item: item.startswith("-") and item != "-m", rest):
                continue
            for position, later in enumerate(rest):
                if later == base or later.endswith("/" + base):
                    after = rest[position + 1:]
                elif later == "-m" and rest[position + 1:position + 2] == [stem]:
                    after = rest[position + 2:]
                if after is not None:
                    break
        if after is not None:
            kinds.add("help" if any(flag in after for flag in _HELP_FLAGS) else "run")
    return "run" if "run" in kinds else "help" if kinds else None


def skills_used(log: list, names, scripts=()) -> dict:
    """Which skills the model opened and which of their scripts it ran, read from the steps it took.

    A skill counts as read when a step names its SKILL.md, in whatever folder the machine keeps the
    skills, or when the output of a step shows the first lines of that file. The second rule finds
    a skill that was opened with no name in the command: after a change of folder, in a loop, or in
    a folder with another name. A script counts as run when a step starts it with work to do. A
    script that was only asked for its help text is listed apart, and looking at a script's text
    is neither. The rules read the saved steps only, so they can be made better later and run
    again at no cost.
    """
    wanted = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    files, ran, helped = set(), set(), set()
    for entry in log:
        files.update(f"{name}/SKILL.md" for name in (entry.get("result") or {}).get("skill_files_started", [])
                     if name in names)
        for step in _strings(entry.get("input", {})):
            if wanted:
                for name, rest in re.findall(rf"(?<![\w.-])({wanted})/([\w./-]+)", step):
                    rest = rest.rstrip("./")
                    if re.search(r"\.\w+$", rest):
                        files.add(f"{name}/{rest}")
            for script in scripts:
                kind = _start(step, script.rsplit("/", 1)[-1])
                if kind:
                    (ran if kind == "run" else helped).add(script)
    return {"skills_read": sorted(name for name in names if f"{name}/SKILL.md" in files),
            "skill_files": sorted(files), "scripts_run": sorted(ran), "scripts_help_only": sorted(helped - ran),
            "tool_calls": len(log)}


def _send(route, ledger, meta: dict, request: dict, worst: float, tries: dict, *, errors_path, sleep: Callable,
          ceiling_s: float, should_stop: Callable) -> tuple:
    """One request, tried until it gives a finished answer from the model that was asked for.

    A try that the API turned away with a status code costs nothing, and so does a try that could
    not connect at all. A try that broke, hung or ended early after it started may have been
    billed, so it is charged at the amount that was reserved for it.
    """
    model = request["model"]
    while True:
        if should_stop():  # asked before every try: the run may have had to stop during a wait
            raise r1.RunStopping(f"not tried{' again' if tries['attempts'] else ''}, the run is stopping")
        token = ledger.reserve(worst, meta)
        tries["attempts"] += 1
        kind, result, seconds, request_id = r1._attempt(route, request, ceiling_s)
        if kind == "ok":
            break
        status_code = getattr(result, "status_code", None)
        detail = {"timeout": "no answer within the time limit",
                  "incomplete": "the answer ended without a stop reason"}.get(kind, repr(result)[:300])
        row = {"ts": r1.now(), **meta, "attempt": tries["attempts"], "status_code": status_code, "detail": detail}
        if kind == "turned_away" and isinstance(status_code, int):
            ledger.release(token)
            again = status_code == 429 or status_code >= 500
            r1.append_line(errors_path, {**row, "class": "rate_limited" if again else "api_error", "charged_usd": 0.0})
            if not again:
                raise result
            tries["free"] += 1
            if tries["free"] >= r1.MAX_FREE_TRIES:
                raise r1.CallFailed(f"turned away {tries['free']} times (status {status_code})")
            sleep(r1.wait_seconds(result, tries["free"]))
            continue
        if kind == "turned_away" and isinstance(result, (TypeError, ValueError)):
            ledger.release(token)  # the request never left this machine
            raise result
        if kind == "turned_away" and r1._never_connected(result):
            ledger.release(token)
            r1.append_line(errors_path, {**row, "class": "no_connection", "charged_usd": 0.0})
            tries["free"] += 1
            if tries["free"] >= r1.MAX_FREE_TRIES:
                raise r1.CallFailed(f"no connection to the API on {tries['free']} tries")
            sleep(r1.wait_seconds(None, tries["free"]))
            continue
        ledger.settle(token, {**meta, "kind": "failed_try_charged_at_the_reserve"}, worst)
        failure = kind if kind in ("timeout", "incomplete") else "api_error"
        r1.append_line(errors_path, {**row, "class": failure, "charged_usd": worst})
        tries["charged"] += 1
        if kind == "timeout" or tries["charged"] >= r1.MAX_CHARGED_TRIES:
            raise r1.CallFailed(f"{failure} on try {tries['attempts']}")
        sleep(r1.wait_seconds(None, tries["charged"]))
    message = result
    usage = common.usage_dict(message.usage)
    served = str(getattr(message, "model", ""))
    if not r1.served_matches(model, served):
        ledger.settle(token, {**meta, "kind": "wrong_model_charged_at_the_reserve"}, worst)
        r1.append_line(errors_path, {"ts": r1.now(), **meta, "attempt": tries["attempts"], "class": "model_mismatch",
                                     "charged_usd": worst, "model": served, "usage": usage})
        raise r1.ModelMismatch(f"asked for {model}, answered by {served}")
    cost = common.cost_usd(served, usage)
    ledger.settle(token, {**meta, "kind": "call", "model": served, "usage": usage}, cost)
    if cost > worst + 1e-9:
        r1.append_line(errors_path, {"ts": r1.now(), **meta, "class": "cost_above_reserve", "reserve_usd": worst,
                                     "cost_usd": round(cost, 6)})
    return message, seconds, request_id, served, usage, cost


def _continuation(request: dict, paused: list, container_id) -> dict:
    """The request that continues a paused turn: the same words, every paused answer, the same machine.

    Each paused answer goes back as a message of its own, exactly as the API gave it. The newest
    models check that what they wrote earlier comes back unchanged.
    """
    following = dict(request)
    following["messages"] = [request["messages"][0]] + [{"role": "assistant", "content": list(content)}
                                                        for content in paused]
    if container_id:
        skills = (request.get("container") or {}).get("skills")
        following["container"] = {"id": container_id, **({"skills": skills} if skills else {})}
    return following


def call(client, ledger, out_path, meta: dict, request: dict, *, errors_path, reserve_usd: float | None = None,
         sleep: Callable = time.sleep, ceiling_s: float = r1.CALL_CEILING_S,
         should_stop: Callable = lambda: False, max_continuations: int = MAX_CONTINUATIONS) -> dict:
    """Make one call unless its answer is already on file. Every cent goes through the ledger.

    Without `reserve_usd` the worst case of the request is worked out from a free token count, as
    in round 1. A request with tools has no such worst case, because the model decides how many
    steps it runs; for those the caller gives a fixed amount to hold.
    """
    out_path = pathlib.Path(out_path)
    if out_path.exists():
        return r1.read_json(out_path)
    model = request["model"]
    if reserve_usd is None:
        counted = r1.count_input_tokens(client, request, sleep)
        worst = common.worst_case_usd(model, r1.padded_input(counted), request["max_tokens"])
    else:
        worst = float(reserve_usd)
    route = client.beta if "betas" in request else client
    tries = {"attempts": 0, "free": 0, "charged": 0}
    blocks: list = []
    paused: list = []  # every paused answer as the API gave it
    rows: list = []
    usage: dict = {}
    seconds_total, cost_total, container_id, served, current = 0.0, 0.0, None, model, request
    while True:
        tries["free"] = 0  # a busy API is counted for each request; a try that broke is counted for the whole call
        try:
            # A call that has a paid request behind it is not cut off because the run has to stop:
            # its answer is only kept when it ends.
            message, seconds, request_id, served, row_usage, cost = _send(
                route, ledger, meta, current, worst, tries, errors_path=errors_path, sleep=sleep, ceiling_s=ceiling_s,
                should_stop=(lambda: False) if rows else should_stop)
        except BaseException as error:
            if rows:  # what was paid so far bought an answer that is now lost; say so where a person will look
                r1.append_line(errors_path, {"ts": r1.now(), **meta, "class": "paid_requests_lost",
                                             "paid_requests": len(rows), "paid_usd": round(cost_total, 6),
                                             "request_ids": [row["request_id"] for row in rows],
                                             "detail": repr(error)[:300]})
            raise
        rows.append({"request_id": request_id or getattr(message, "_request_id", None), "usage": row_usage,
                     "cost_usd": cost, "stop_reason": message.stop_reason, "latency_s": round(seconds, 1)})
        usage = common.add_usage(usage, row_usage)
        seconds_total, cost_total = seconds_total + seconds, cost_total + cost
        blocks += list(message.content)
        container_id = getattr(getattr(message, "container", None), "id", None) or container_id
        if message.stop_reason != "pause_turn" or len(rows) > max_continuations:
            break
        paused.append(list(message.content))
        current = _continuation(request, paused, container_id)
    text, stop = turn_text(blocks), rows[-1]["stop_reason"]
    if stop == "pause_turn":
        status = "paused_out"
    elif stop == "refusal":
        status = "refusal"
    elif stop == "max_tokens":
        status = "truncated"
    elif stop == "end_turn":
        status = "ok" if text.strip() else "empty"
    else:
        status = "other"
    record = {"meta": meta, "status": status, "model_requested": model, "model_served": served, "stop_reason": stop,
              "usage": usage, "cost_usd": cost_total, "requests": rows, "attempts": tries["attempts"],
              "latency_s": round(seconds_total, 1), "finished_at": r1.now(), "max_tokens": request["max_tokens"],
              "effort": request.get("output_config", {}).get("effort"),
              "system_sha256": r1.sha256_text(request["system"]) if "system" in request else None,
              "tools": [tool.get("type") for tool in request.get("tools", [])],
              "skills": (request.get("container") or {}).get("skills"), "container_id": container_id,
              "request_text": r1.request_text(request), "text": text, "tool_log": tool_log(blocks)}
    r1.write_json(out_path, record)
    return record
