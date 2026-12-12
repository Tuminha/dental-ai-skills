#!/usr/bin/env python3
"""Offline tests for common.py: no network call and no API key needed.

Run all tests of round 2 from the repository root:
    python3 -m unittest discover -s evals/round-2 -p "test_*.py"
"""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

OPUS, FABLE, SONNET = "claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"
MILLION = 1_000_000


class RoundOneTests(unittest.TestCase):
    def test_round_1_is_importable(self):
        self.assertEqual(common.r1.sign_test_two_sided(3, 0), 0.25)

    def test_round_1_constants_are_not_changed_by_the_import(self):
        self.assertEqual(common.r1.CAP_LIMIT_USD, 120.0)
        self.assertEqual(sorted(common.r1.PRICES), sorted([OPUS, FABLE]))


class CostTests(unittest.TestCase):
    def test_cost_counts_plain_tokens_at_list_price(self):
        usage = {"input_tokens": MILLION, "output_tokens": MILLION}
        self.assertAlmostEqual(common.cost_usd(OPUS, usage), 24.0)
        self.assertAlmostEqual(common.cost_usd(FABLE, usage), 48.0)
        self.assertAlmostEqual(common.cost_usd(SONNET, usage), 12.0)

    def test_cost_counts_cache_reads_at_the_model_rate(self):
        usage = {"cache_read_input_tokens": MILLION}
        self.assertAlmostEqual(common.cost_usd(OPUS, usage), 0.20)
        self.assertAlmostEqual(common.cost_usd(FABLE, usage), 0.20)
        self.assertAlmostEqual(common.cost_usd(SONNET, usage), 0.10)

    def test_cost_counts_cache_writes(self):
        self.assertAlmostEqual(common.cost_usd(OPUS, {"cache_creation_input_tokens": MILLION}), 5.00)
        one_hour = {"cache_creation_input_tokens": MILLION, "cache_creation_1h_input_tokens": MILLION}
        self.assertAlmostEqual(common.cost_usd(OPUS, one_hour), 8.00)

    def test_a_served_model_with_a_date_has_the_price_of_its_name(self):
        self.assertAlmostEqual(common.cost_usd(OPUS + "-20261001", {"input_tokens": MILLION}), 4.0)

    def test_unknown_model_has_no_price(self):
        with self.assertRaises(KeyError):
            common.cost_usd("some-other-model", {"input_tokens": 1})

    def test_worst_case_is_the_input_plus_every_allowed_output_token(self):
        self.assertAlmostEqual(common.worst_case_usd(FABLE, 100_000, 10_000), 0.8 + 0.4)

    def test_usage_dict_reads_the_one_hour_part(self):
        usage = SimpleNamespace(input_tokens=10, output_tokens=20, cache_creation_input_tokens=30,
                                cache_read_input_tokens=40,
                                cache_creation=SimpleNamespace(ephemeral_5m_input_tokens=25, ephemeral_1h_input_tokens=5))
        self.assertEqual(common.usage_dict(usage), {
            "input_tokens": 10, "output_tokens": 20, "cache_creation_input_tokens": 30,
            "cache_read_input_tokens": 40, "cache_creation_1h_input_tokens": 5})

    def test_usage_dict_takes_missing_fields_as_zero(self):
        usage = SimpleNamespace(input_tokens=7, output_tokens=None)
        self.assertEqual(common.usage_dict(usage)["output_tokens"], 0)
        self.assertEqual(common.usage_dict(usage)["cache_creation_1h_input_tokens"], 0)

    def test_add_usage_adds_field_by_field(self):
        total = common.add_usage({"input_tokens": 1, "output_tokens": 2}, {"input_tokens": 10, "cache_read_input_tokens": 5})
        self.assertEqual(total["input_tokens"], 11)
        self.assertEqual(total["output_tokens"], 2)
        self.assertEqual(total["cache_read_input_tokens"], 5)


class LedgerTests(unittest.TestCase):
    def test_ledger_accepts_150_and_refuses_171(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = common.Ledger(Path(folder) / "ledger.jsonl", 150.0)
            self.assertEqual(ledger.cap, 150.0)
            with self.assertRaises(ValueError):
                common.Ledger(Path(folder) / "ledger.jsonl", 171.0)
            with self.assertRaises(ValueError):
                common.Ledger(Path(folder) / "ledger.jsonl", 0)

    def test_ledger_stops_a_call_that_could_pass_a_cap_above_the_round_1_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = common.Ledger(Path(folder) / "ledger.jsonl", 150.0)
            token = ledger.reserve(140.0, {"stage": "review"})
            ledger.settle(token, {"stage": "review"}, 140.0)
            with self.assertRaises(common.r1.BudgetExceeded):
                ledger.reserve(10.5)
            ledger.reserve(9.5)

    def test_ledger_adds_up_across_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ledger.jsonl"
            first = common.Ledger(path, 20.0)
            first.settle(first.reserve(2.0), {"stage": "judge"}, 1.25)
            self.assertAlmostEqual(common.Ledger(path, 20.0).spent(), 1.25)


class RequestTests(unittest.TestCase):
    def test_plain_request_has_the_round_1_shape(self):
        schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
        request = common.plain_request(FABLE, "hello", max_tokens=1234, effort="high", schema=schema, system="be brief")
        self.assertEqual(request["model"], FABLE)
        self.assertEqual(request["max_tokens"], 1234)
        self.assertEqual(request["thinking"], {"type": "adaptive"})
        self.assertEqual(request["output_config"], {"effort": "high", "format": {"type": "json_schema", "schema": schema}})
        self.assertEqual(request["messages"], [{"role": "user", "content": "hello"}])
        self.assertEqual(request["system"], "be brief")

    def test_plain_request_without_format_or_system(self):
        request = common.plain_request(OPUS, "hello", max_tokens=10, effort="medium")
        self.assertEqual(request["output_config"], {"effort": "medium"})
        self.assertNotIn("system", request)
        self.assertNotIn("tools", request)

    def test_document_block_is_cached_only_when_asked(self):
        plain = common.document_block("QUJD")
        self.assertEqual(plain, {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                                 "data": "QUJD"}})
        self.assertEqual(common.document_block("QUJD", cached=True)["cache_control"], {"type": "ephemeral"})


if __name__ == "__main__":
    unittest.main()
