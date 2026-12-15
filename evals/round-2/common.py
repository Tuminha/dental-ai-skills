"""Shared parts of round 2: round 1's program as a library, the constants, the prices and the ledger.

Round 1's program (evals/with-without/run_eval.py) is used as it is and never changed, so that
round 1 stays reproducible. Round 2 takes from it the ledger, the lock, the retry helpers, the
blinding table and the quote check.
"""
from __future__ import annotations

import pathlib
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "with-without"))
import run_eval as r1  # noqa: E402

SEED = 20261212
N_RUNS = 3
ARMS = ("with", "without")
REVIEW_MODEL = "claude-opus-5-5"  # writes both reviews of every pair, and checks the answer keys
JUDGE_MODEL = "claude-fable-5-2"  # drafts the answer keys, rewrites reviews as plain lists, judges
CAP_LIMIT_USD = 170.0  # the credit of the test account minus the reserve; the program refuses a higher cap

# USD per million tokens: (input, output). Read from the Claude models page on 2026-12-12.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-fable-5-2": (8.0, 40.0),
    "claude-sonnet-5-5": (2.0, 10.0),
}
# A cache read costs this share of the input price. A cache write costs more than plain input.
CACHE_READ = {"claude-opus-5-5": 0.05, "claude-sonnet-5-5": 0.05, "claude-fable-5-2": 0.025}
DEFAULT_CACHE_READ = 0.1
CACHE_WRITE_5M = 1.25
CACHE_WRITE_1H = 2.0

USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                "cache_creation_1h_input_tokens")


def _known_model(model: str) -> str:
    for known in PRICES:
        if r1.served_matches(known, model):
            return known
    raise KeyError(f"no price on file for model {model!r}")


def usage_dict(usage) -> dict:
    """The token counts of one answer. The one-hour part of the cache writes is kept apart, it costs more."""
    counts = {field: int(getattr(usage, field, 0) or 0) for field in USAGE_FIELDS[:4]}
    parts = getattr(usage, "cache_creation", None)
    counts["cache_creation_1h_input_tokens"] = int(getattr(parts, "ephemeral_1h_input_tokens", 0) or 0)
    return counts


def add_usage(first: dict, second: dict) -> dict:
    return {field: int(first.get(field, 0)) + int(second.get(field, 0)) for field in USAGE_FIELDS}


def cost_usd(model: str, usage: dict) -> float:
    """Cost of one answer at list prices, with cache writes and cache reads at their own rates."""
    known = _known_model(model)
    price_in, price_out = PRICES[known]
    written_1h = usage.get("cache_creation_1h_input_tokens", 0)
    written_5m = max(0, usage.get("cache_creation_input_tokens", 0) - written_1h)
    tokens_in = (usage.get("input_tokens", 0) + CACHE_WRITE_5M * written_5m + CACHE_WRITE_1H * written_1h
                 + CACHE_READ.get(known, DEFAULT_CACHE_READ) * usage.get("cache_read_input_tokens", 0))
    return (tokens_in * price_in + usage.get("output_tokens", 0) * price_out) / 1e6


def worst_case_usd(model: str, input_tokens: int, max_tokens: int) -> float:
    """The most one request without tools can cost: its input, and every output token it is allowed."""
    price_in, price_out = PRICES[_known_model(model)]
    return (input_tokens * price_in + max_tokens * price_out) / 1e6


class Ledger(r1.Ledger):
    """Round 1's ledger with the limit of round 2."""

    def __init__(self, path, cap_usd: float):
        if not 0 < cap_usd <= CAP_LIMIT_USD:
            raise ValueError(f"the cap must be above 0 and at most {CAP_LIMIT_USD:.0f} USD")
        super().__init__(path, min(float(cap_usd), r1.CAP_LIMIT_USD))
        self.cap = float(cap_usd)


def document_block(pdf_b64: str, cached: bool = False) -> dict:
    """The paper as a PDF, with no title and no file name. `cached` lets later steps of one call reuse it."""
    block = r1.document_block(pdf_b64)
    if cached:
        block["cache_control"] = {"type": "ephemeral"}
    return block


def plain_request(model: str, content, *, max_tokens: int, effort: str, schema: dict | None = None,
                  system: str | None = None) -> dict:
    """A request with no tools, as in round 1: the model sees the content and nothing else."""
    output_config: dict[str, Any] = {"effort": effort}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    request = {"model": model, "max_tokens": max_tokens, "thinking": {"type": "adaptive"},
               "output_config": output_config, "messages": [{"role": "user", "content": content}]}
    if system is not None:
        request["system"] = system
    return request
