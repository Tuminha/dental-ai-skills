#!/usr/bin/env python3
"""Offline tests for run_eval.py: no network call, no API key and no paper needed.

Run from the repository root:
    python3 evals/with-without/test_run_eval.py
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_eval as ev  # noqa: E402

OPUS = ev.REVIEWER_MODEL
FABLE = ev.JUDGE_MODEL


class StatusError(Exception):
    """Looks like an API error that came back with an HTTP status."""

    def __init__(self, status_code, retry_after=None):
        super().__init__(f"status {status_code}")
        self.status_code = status_code
        self.response = SimpleNamespace(headers={"retry-after": str(retry_after)} if retry_after else {})


def fake_message(text="hello", input_tokens=1000, output_tokens=500, stop_reason="end_turn", model=OPUS):
    usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                            cache_creation_input_tokens=0, cache_read_input_tokens=0)
    content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(content=content, usage=usage, stop_reason=stop_reason, model=model, _request_id="req_test")


class FakeStream:
    def __init__(self, outcome, fails_at_start=False, hangs=False):
        self.outcome, self.fails_at_start, self.hangs = outcome, fails_at_start, hangs
        self.released = threading.Event()

    def __enter__(self):
        if self.fails_at_start:
            raise self.outcome
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        if self.hangs:
            self.released.wait(10)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def close(self):
        self.released.set()


class FakeClient:
    """Stands in for anthropic.Anthropic(). Give a list of outcomes, or a responder(request)."""

    def __init__(self, outcomes=None, responder=None, counted_tokens=1000):
        self.outcomes, self.responder, self.counted_tokens = list(outcomes or []), responder, counted_tokens
        self.requests, self.lock = [], threading.Lock()
        self.count_failures = []
        self.counted = []
        self.messages = self

    def count_tokens(self, **kwargs):
        self.counted.append(kwargs)
        if self.count_failures:
            raise self.count_failures.pop(0)
        return SimpleNamespace(input_tokens=self.counted_tokens)

    def stream(self, **kwargs):
        with self.lock:
            self.requests.append(kwargs)
            outcome = self.responder(kwargs) if self.responder else self.outcomes.pop(0)
        return outcome if isinstance(outcome, FakeStream) else FakeStream(outcome)


def request_for(model=OPUS, max_tokens=1000):
    return {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": "hi"}]}


def read_lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class CostTests(unittest.TestCase):
    def test_cost_uses_list_prices(self):
        million = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
        self.assertAlmostEqual(ev.cost_usd(OPUS, million), 24.0)
        self.assertAlmostEqual(ev.cost_usd(FABLE, million), 48.0)

    def test_cache_tokens_are_never_charged_below_the_input_price(self):
        usage = {"input_tokens": 0, "output_tokens": 0,
                 "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000}
        self.assertGreaterEqual(ev.cost_usd(OPUS, usage), 2 * 4.0)

    def test_worst_case_charges_the_full_answer_limit(self):
        self.assertAlmostEqual(ev.worst_case_usd(OPUS, 1_000_000, 1_000_000), 24.0)

    def test_an_unknown_model_has_no_price(self):
        with self.assertRaises(KeyError):
            ev.cost_usd("some-other-model", {"input_tokens": 1, "output_tokens": 1})

    def test_a_dated_name_of_the_same_model_is_accepted_and_priced(self):
        self.assertTrue(ev.served_matches(OPUS, OPUS + "-20261001"))
        self.assertAlmostEqual(ev.cost_usd(OPUS + "-20261001", {"input_tokens": 1_000_000, "output_tokens": 0}), 4.0)
        self.assertFalse(ev.served_matches(FABLE, OPUS))

    def test_the_counted_input_gets_a_safety_margin(self):
        self.assertGreater(ev.padded_input(40_000), 42_000)

    def test_the_projection_uses_the_measured_cost_per_call(self):
        measured = {"review": [0.30, 0.40], "judge": [0.80]}
        remaining = {"review": 10, "judge": 5, "flatten": 4}
        known, unknown = ev.projected_cost(measured, remaining)
        self.assertAlmostEqual(known, 10 * 0.35 + 5 * 0.80)
        self.assertEqual(unknown, ["flatten"])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ledger.jsonl"

    def tearDown(self):
        self.dir.cleanup()

    def test_ledger_refuses_a_call_that_could_pass_the_cap(self):
        ledger = ev.Ledger(self.path, cap_usd=1.00)
        ledger.settle(ledger.reserve(0.60), {"stage": "review"}, 0.60)
        with self.assertRaises(ev.BudgetExceeded):
            ledger.reserve(0.41)
        ledger.reserve(0.40)  # exactly at the cap is allowed

    def test_ledger_counts_calls_that_are_still_running(self):
        ledger = ev.Ledger(self.path, cap_usd=1.00)
        ledger.reserve(0.60)
        with self.assertRaises(ev.BudgetExceeded):
            ledger.reserve(0.60)

    def test_a_released_reservation_costs_nothing(self):
        ledger = ev.Ledger(self.path, cap_usd=1.00)
        ledger.release(ledger.reserve(0.90))
        self.assertAlmostEqual(ledger.spent(), 0.0)
        ledger.reserve(0.90)

    def test_ledger_remembers_spend_after_a_restart(self):
        first = ev.Ledger(self.path, cap_usd=1.00)
        first.settle(first.reserve(0.70), {"stage": "judge"}, 0.70)
        again = ev.Ledger(self.path, cap_usd=1.00)
        self.assertAlmostEqual(again.spent(), 0.70)
        with self.assertRaises(ev.BudgetExceeded):
            again.reserve(0.31)

    def test_a_call_cut_off_by_a_stop_stays_charged_after_a_restart(self):
        first = ev.Ledger(self.path, cap_usd=1.00)
        first.reserve(0.60)  # the program is stopped here: the call may have been billed and nothing was settled
        again = ev.Ledger(self.path, cap_usd=1.00)
        self.assertAlmostEqual(again.spent(), 0.60)
        with self.assertRaises(ev.BudgetExceeded):
            again.reserve(0.41)

    def test_a_finished_call_is_counted_once_after_a_restart(self):
        first = ev.Ledger(self.path, cap_usd=1.00)
        first.settle(first.reserve(0.60), {"stage": "review"}, 0.20)
        first.release(first.reserve(0.60))
        self.assertAlmostEqual(ev.Ledger(self.path, cap_usd=1.00).spent(), 0.20)

    def test_a_cap_is_required(self):
        with self.assertRaises(ValueError):
            ev.Ledger(self.path, cap_usd=0)

    def test_a_cap_above_the_approved_amount_is_refused(self):
        self.assertEqual(ev.CAP_LIMIT_USD, 120.0)
        with self.assertRaises(ValueError):
            ev.Ledger(self.path, cap_usd=120.01)

    def test_a_second_program_cannot_use_the_same_folder_at_the_same_time(self):
        lock = ev.RunLock(Path(self.dir.name))
        lock.acquire()
        with self.assertRaises(RuntimeError):
            ev.RunLock(Path(self.dir.name)).acquire()
        lock.release()
        again = ev.RunLock(Path(self.dir.name))
        again.acquire()
        again.release()

    def test_a_lock_file_that_is_still_empty_does_not_let_a_second_program_in(self):
        folder = Path(self.dir.name)
        first = ev.RunLock(folder)
        first.acquire()
        (folder / "run.lock").write_text("")  # what a second program sees before the first wrote its number
        with self.assertRaises(RuntimeError):
            ev.RunLock(folder).acquire()
        first.release()

    def test_a_lock_file_left_by_a_program_that_ended_does_not_block_the_next_one(self):
        folder = Path(self.dir.name)
        (folder / "run.lock").write_text("1")  # process 1 is always alive, but it does not hold this lock
        lock = ev.RunLock(folder)
        lock.acquire()
        lock.release()


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.with_req = ev.review_request("with", "SKILL TEXT", "UERG", "Appraise it.")
        self.without_req = ev.review_request("without", "SKILL TEXT", "UERG", "Appraise it.")

    def test_with_arm_gets_the_skill_text_and_without_arm_gets_no_system_prompt(self):
        self.assertEqual(self.with_req["system"], "SKILL TEXT")
        self.assertNotIn("system", self.without_req)

    def test_both_arms_send_the_same_paper_request_and_settings(self):
        strip = lambda r: {k: v for k, v in r.items() if k != "system"}  # noqa: E731
        self.assertEqual(strip(self.with_req), strip(self.without_req))
        self.assertEqual(self.with_req["model"], OPUS)

    def test_the_paper_goes_in_as_a_pdf_without_a_name(self):
        block = self.with_req["messages"][0]["content"][0]
        self.assertEqual(block, {"type": "document",
                                 "source": {"type": "base64", "media_type": "application/pdf", "data": "UERG"}})

    def test_an_unknown_arm_is_refused(self):
        with self.assertRaises(ValueError):
            ev.review_request("maybe", "S", "UERG", "Appraise it.")

    def test_no_request_offers_tools_or_a_fallback_model(self):
        requests = [self.with_req, self.without_req,
                    ev.keypoints_request("UERG", "List points."),
                    ev.flatten_request("THE REVIEW", "Rewrite.\n<review>\n{review}\n</review>"),
                    ev.judge_request("UERG", [{"id": "K1", "point": "p"}], ["a"], ["b"], "Grade.")]
        for req in requests:
            for forbidden in ("tools", "fallbacks", "mcp_servers", "container", "betas"):
                self.assertNotIn(forbidden, req)

    def test_the_key_point_request_holds_the_paper_and_no_skill(self):
        req = ev.keypoints_request("UERG", "List points.")
        self.assertNotIn("system", req)
        self.assertEqual(req["model"], FABLE)
        self.assertEqual(req["messages"][0]["content"][0]["source"]["data"], "UERG")

    def test_the_plain_list_request_holds_the_review_and_no_paper(self):
        req = ev.flatten_request("THE {braces} REVIEW", "Rewrite.\n<review>\n{review}\n</review>")
        text = json.dumps(req)
        self.assertIn("THE {braces} REVIEW", text)
        self.assertNotIn("document", text)
        self.assertEqual(req["model"], FABLE)

    def test_the_judge_request_names_no_arm(self):
        keys = [{"id": "K1", "point": "No sample size calculation is reported."}]
        req = ev.judge_request("UERG", keys, ["a", "b"], ["c"], "Grade.")
        dumped = json.dumps(req)
        for word in ("skill", "with the", "without", "research critic", "opus"):
            self.assertNotIn(word, dumped.lower())
        self.assertIn("K1. No sample size calculation is reported.", dumped)
        self.assertEqual(req["model"], FABLE)

    def test_the_judge_sees_the_lists_in_the_order_given(self):
        req = ev.judge_request("UERG", [{"id": "K1", "point": "p"}], ["first list"], ["second list"], "Grade.")
        text = req["messages"][0]["content"][1]["text"]
        self.assertLess(text.index("<list_1>"), text.index("first list"))
        self.assertLess(text.index("first list"), text.index("<list_2>"))
        self.assertLess(text.index("<list_2>"), text.index("second list"))


class BlindingTests(unittest.TestCase):
    PAPERS = [f"P{n:02d}" for n in range(1, 11)]

    def test_the_order_is_fixed_and_exactly_balanced(self):
        table = ev.order_table(self.PAPERS, 3)
        self.assertEqual(table, ev.order_table(list(reversed(self.PAPERS)), 3))
        self.assertEqual(len(table), 30)
        firsts = [order[0] for order in table.values()]
        self.assertEqual(firsts.count("with"), 15)
        for order in table.values():
            self.assertEqual(set(order), {"with", "without"})

    def test_a_different_seed_gives_a_different_order(self):
        self.assertNotEqual(ev.order_table(self.PAPERS, 3), ev.order_table(self.PAPERS, 3, seed=ev.SEED + 1))

    def test_unblinding_maps_the_lists_back_to_the_arms(self):
        judgement = {"key_points": [{"id": "K1", "list_1": "found", "list_2": "missing"},
                                    {"id": "K2", "list_1": "wrong", "list_2": "found"}],
                     "wrong_statements": [{"list": "list_1", "statement": "s", "why": "w"}],
                     "extra_valid_points": [{"list": "list_2", "statement": "s", "where": "p. 3"},
                                            {"list": "list_2", "statement": "t", "where": "p. 4"}],
                     "reason": "r", "pick": "list_2"}
        got = ev.unblind(judgement, ("without", "with"))
        self.assertEqual(got["without"], {"found": 1, "wrong": 1, "missing": 0, "wrong_statements": 1, "extra_valid": 0})
        self.assertEqual(got["with"], {"found": 1, "wrong": 0, "missing": 1, "wrong_statements": 0, "extra_valid": 2})
        self.assertEqual(got["pick"], "with")
        self.assertEqual(ev.unblind({**judgement, "pick": "tie"}, ("without", "with"))["pick"], "tie")
        self.assertEqual(ev.unblind(judgement, ("with", "without"))["pick"], "without")

    def test_a_judgement_must_grade_every_key_point_once(self):
        good = {"key_points": [{"id": "K1", "list_1": "found", "list_2": "found"},
                               {"id": "K2", "list_1": "found", "list_2": "found"}],
                "wrong_statements": [], "extra_valid_points": [], "reason": "r", "pick": "tie"}
        self.assertEqual(ev.judgement_problems(good, ["K1", "K2"]), [])
        self.assertTrue(ev.judgement_problems({**good, "key_points": good["key_points"][:1]}, ["K1", "K2"]))
        self.assertTrue(ev.judgement_problems({**good, "key_points": good["key_points"] + good["key_points"][:1]}, ["K1", "K2"]))
        self.assertTrue(ev.judgement_problems({**good, "pick": "list_3"}, ["K1", "K2"]))
        self.assertTrue(ev.judgement_problems({k: v for k, v in good.items() if k != "pick"}, ["K1", "K2"]))

    def test_a_grade_without_a_name_is_a_problem_and_not_a_crash(self):
        nameless = {"key_points": [{"list_1": "found", "list_2": "found"},
                                   {"id": "K1", "list_1": "found", "list_2": "found"}],
                    "wrong_statements": [], "extra_valid_points": [], "reason": "r", "pick": "tie"}
        self.assertTrue(ev.judgement_problems(nameless, ["K1", "K2"]))


class KeyPointTests(unittest.TestCase):
    def test_the_quote_check_ignores_line_breaks_hyphens_and_case(self):
        paper = "Patients were ran-\ndomly allocated   to two\ngroups using a computer-generated list."
        self.assertTrue(ev.quote_in_text("randomly allocated to two groups", paper))
        self.assertTrue(ev.quote_in_text("Computer-generated LIST", paper))
        self.assertFalse(ev.quote_in_text("allocated by coin toss", paper))
        self.assertFalse(ev.quote_in_text("", paper))
        self.assertFalse(ev.quote_in_text("to two", paper))  # too short to prove anything

    def test_a_draft_is_marked_with_what_the_paper_text_shows(self):
        paper = "Sixty patients were enrolled. Examiners were blinded to group allocation."
        points = [{"point": "a", "kind": "strength", "evidence_type": "quote",
                   "quote": "Examiners were blinded to group allocation", "page": 2, "search_terms": []},
                  {"point": "b", "kind": "weakness", "evidence_type": "quote",
                   "quote": "a sample size calculation was performed", "page": 2, "search_terms": []},
                  {"point": "c", "kind": "weakness", "evidence_type": "absence",
                   "quote": "", "page": 0, "search_terms": ["sample size", "blinded"]}]
        marked = ev.mark_draft(points, paper)
        self.assertEqual([m["quote_found"] for m in marked], [True, False, None])
        self.assertEqual(marked[2]["term_hits"], {"sample size": 0, "blinded": 1})

    def test_only_checked_points_are_kept_and_at_most_ten(self):
        drafts = [{"point": f"p{i}", "kind": "weakness", "evidence_type": "quote", "quote": "q", "page": 1,
                   "search_terms": []} for i in range(14)]
        checks = [True] * 14
        checks[1] = False
        kept = ev.freeze_key_points(drafts, checks)
        self.assertEqual(len(kept), 10)
        self.assertEqual([k["id"] for k in kept][:3], ["K1", "K2", "K3"])
        self.assertEqual([k["point"] for k in kept][:3], ["p0", "p2", "p3"])
        self.assertNotIn("quote", kept[0])  # quotes from the papers stay out of the public file

    def test_every_draft_point_needs_a_check(self):
        with self.assertRaises(ValueError):
            ev.freeze_key_points([{"point": "p", "kind": "weakness", "page": 1}], [])


class ScoreTests(unittest.TestCase):
    def test_the_sign_test_matches_the_plan(self):
        self.assertAlmostEqual(ev.sign_test_two_sided(10, 0), 2 / 1024)
        self.assertAlmostEqual(ev.sign_test_two_sided(9, 1), 22 / 1024)
        self.assertAlmostEqual(ev.sign_test_two_sided(8, 2), 112 / 1024)
        self.assertAlmostEqual(ev.sign_test_two_sided(1, 9), 22 / 1024)
        self.assertAlmostEqual(ev.sign_test_two_sided(5, 5), 1.0)
        self.assertAlmostEqual(ev.sign_test_two_sided(0, 0), 1.0)

    def pairs(self, with_found, without_found, papers=10, runs=3, n_key=10):
        out = []
        for p in range(1, papers + 1):
            for r in range(1, runs + 1):
                w, wo = with_found(p), without_found(p)
                out.append({"paper": f"P{p:02d}", "run": r, "n_key": n_key, "pick": "with",
                            "with": {"found": w, "wrong": 0, "missing": n_key - w, "wrong_statements": 1, "extra_valid": 2},
                            "without": {"found": wo, "wrong": 0, "missing": n_key - wo, "wrong_statements": 0, "extra_valid": 1}})
        return out

    def test_a_clear_win_on_every_paper_is_called_shown(self):
        s = ev.summarize(self.pairs(lambda p: 8, lambda p: 5))
        self.assertEqual((s["papers_with_better"], s["papers_without_better"], s["papers_equal"]), (10, 0, 0))
        self.assertAlmostEqual(s["mean_share_found"]["with"], 0.8)
        self.assertAlmostEqual(s["mean_share_found"]["without"], 0.5)
        self.assertAlmostEqual(s["mean_difference"], 0.3)
        self.assertEqual(s["verdict"], "shown: with the skill is better")
        self.assertAlmostEqual(s["mean_wrong_statements"]["with"], 1.0)
        self.assertAlmostEqual(s["mean_extra_valid"]["without"], 1.0)
        self.assertEqual(s["picks"]["with"], 30)
        self.assertEqual(s["n_pairs"], 30)

    def test_eight_of_ten_is_called_not_shown(self):
        s = ev.summarize(self.pairs(lambda p: 8 if p <= 8 else 4, lambda p: 6))
        self.assertEqual((s["papers_with_better"], s["papers_without_better"]), (8, 2))
        self.assertAlmostEqual(s["sign_test_p"], 112 / 1024)
        self.assertEqual(s["verdict"], "not shown")

    def test_a_clear_loss_is_reported_as_a_loss(self):
        s = ev.summarize(self.pairs(lambda p: 4, lambda p: 8))
        self.assertEqual(s["verdict"], "shown: without the skill is better")

    def test_equal_papers_are_left_out_of_the_sign_test(self):
        s = ev.summarize(self.pairs(lambda p: 6, lambda p: 6))
        self.assertEqual(s["papers_equal"], 10)
        self.assertEqual(s["verdict"], "not shown")

    def test_a_paper_with_no_scored_pair_is_named_as_left_out(self):
        pairs = [pair for pair in self.pairs(lambda p: 8, lambda p: 5) if pair["paper"] != "P03"]
        s = ev.summarize(pairs, [f"P{number:02d}" for number in range(1, 11)])
        self.assertEqual(s["papers_left_out"], ["P03"])
        self.assertEqual(s["papers_with_better"], 9)

    def test_a_paper_with_one_scored_pair_is_left_out(self):
        pairs = [p for p in self.pairs(lambda p: 8, lambda p: 5) if not (p["paper"] == "P03" and p["run"] > 1)]
        s = ev.summarize(pairs)
        self.assertEqual(s["papers_left_out"], ["P03"])
        self.assertEqual(s["papers_with_better"], 9)

    def test_a_pair_of_a_left_out_paper_still_counts_in_the_other_figures(self):
        pairs = [p for p in self.pairs(lambda p: 8, lambda p: 5) if not (p["paper"] == "P03" and p["run"] > 1)]
        lonely = next(p for p in pairs if p["paper"] == "P03")
        lonely["with"]["wrong_statements"], lonely["pick"] = 29, "tie"
        s = ev.summarize(pairs)
        self.assertEqual(s["papers_left_out"], ["P03"])
        self.assertEqual((s["n_pairs"], s["n_pairs_in_main_result"]), (28, 27))
        self.assertAlmostEqual(s["mean_wrong_statements"]["with"], 2.0)  # (27 x 1 + 29) / 28
        self.assertEqual((s["picks"]["with"], s["picks"]["tie"]), (27, 1))

    def test_the_paper_score_is_the_mean_over_its_runs(self):
        pairs = self.pairs(lambda p: 8, lambda p: 5, papers=1)
        pairs[0]["with"]["found"], pairs[1]["with"]["found"], pairs[2]["with"]["found"] = 10, 7, 4
        s = ev.summarize(pairs)
        self.assertAlmostEqual(s["per_paper"]["P01"]["with"], 0.7)
        self.assertAlmostEqual(s["per_paper"]["P01"]["without"], 0.5)


class CallTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.ledger = ev.Ledger(self.root / "ledger.jsonl", cap_usd=5.00)
        self.errors = self.root / "errors.jsonl"
        self.meta = {"stage": "review", "paper": "P01", "arm": "with", "run": 1}
        self.sleeps = []

    def tearDown(self):
        self.dir.cleanup()

    def call(self, client, out="a.json", ledger=None, request=None, ceiling_s=5):
        return ev.call_model(client, ledger or self.ledger, self.root / out, self.meta, request or request_for(),
                             errors_path=self.errors, sleep=self.sleeps.append, ceiling_s=ceiling_s)

    def worst(self, max_tokens=1000):
        return ev.worst_case_usd(OPUS, ev.padded_input(1000), max_tokens)

    def spent_after_a_restart(self):
        return ev.Ledger(self.root / "ledger.jsonl", cap_usd=5.00).spent()

    def test_a_good_call_is_saved_and_charged_at_its_real_cost(self):
        client = FakeClient([fake_message("the review", 2000, 1000)])
        record = self.call(client)
        self.assertEqual((record["status"], record["text"]), ("ok", "the review"))
        self.assertAlmostEqual(record["cost_usd"], (2000 * 4 + 1000 * 20) / 1e6)
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])
        saved = json.loads((self.root / "a.json").read_text())
        self.assertEqual(saved["request_id"], "req_test")
        self.assertEqual(saved["model_served"], OPUS)
        self.assertEqual(saved["usage"]["output_tokens"], 1000)
        self.assertEqual(saved["meta"], self.meta)
        self.assertEqual(saved["attempts"], 1)

    def test_a_call_is_not_tried_again_once_the_run_is_stopping(self):
        client = FakeClient([FakeStream(StatusError(429), fails_at_start=True), fake_message("too late")])
        with self.assertRaises(ev.RunStopping):
            ev.call_model(client, self.ledger, self.root / "a.json", self.meta, request_for(), errors_path=self.errors,
                          sleep=self.sleeps.append, should_stop=lambda: bool(self.sleeps))  # stopped during the wait
        self.assertEqual(len(client.requests), 1)
        self.assertFalse((self.root / "a.json").exists())
        self.assertEqual(self.spent_after_a_restart(), 0)

    def test_the_record_keeps_what_was_asked_but_not_the_paper_file(self):
        request = ev.review_request("with", "SKILL TEXT", "UERGLWRhdGE=", "Appraise it.")
        record = self.call(FakeClient([fake_message("ok")]), request=request)
        saved = (self.root / "a.json").read_text()
        self.assertIn("Appraise it.", record["request_text"])
        self.assertNotIn("UERGLWRhdGE=", saved)
        self.assertNotIn("SKILL TEXT", saved)
        self.assertEqual(len(record["system_sha256"]), 64)

    def test_a_saved_answer_is_not_asked_for_again(self):
        client = FakeClient([fake_message("first")])
        self.call(client)
        again = self.call(client)  # no outcome is left: a second request would raise IndexError
        self.assertEqual(again["text"], "first")
        self.assertEqual(len(client.requests), 1)
        self.assertEqual(len([row for row in read_lines(self.root / "ledger.jsonl") if "cost_usd" in row]), 1)

    def test_no_call_is_made_when_the_cap_is_too_low(self):
        client = FakeClient([fake_message()], counted_tokens=1_000_000)
        tight = ev.Ledger(self.root / "tight.jsonl", cap_usd=0.50)
        with self.assertRaises(ev.BudgetExceeded):
            self.call(client, ledger=tight)
        self.assertEqual(client.requests, [])

    def test_a_call_that_breaks_after_it_started_is_charged_at_the_worst_case(self):
        client = FakeClient([FakeStream(ConnectionError("dropped")), fake_message("second try", 1000, 500)])
        record = self.call(client)
        self.assertEqual((record["text"], record["attempts"]), ("second try", 2))
        self.assertAlmostEqual(self.ledger.spent(), self.worst() + record["cost_usd"])
        row = read_lines(self.errors)[0]
        self.assertEqual((row["class"], row["paper"]), ("api_error", "P01"))
        self.assertAlmostEqual(row["charged_usd"], self.worst())

    def test_a_call_that_keeps_breaking_is_given_up_and_every_try_is_charged(self):
        client = FakeClient([FakeStream(ConnectionError("dropped")) for _ in range(5)])
        with self.assertRaises(ev.CallFailed):
            self.call(client)
        self.assertEqual(len(client.requests), ev.MAX_CHARGED_TRIES)
        self.assertAlmostEqual(self.ledger.spent(), ev.MAX_CHARGED_TRIES * self.worst())
        self.assertFalse((self.root / "a.json").exists())  # a failed case leaves no answer file, so it can be run again

    def test_a_rate_limit_at_the_start_costs_nothing_and_is_tried_again(self):
        client = FakeClient([FakeStream(StatusError(429), fails_at_start=True),
                             FakeStream(StatusError(529), fails_at_start=True), fake_message("after waiting")])
        record = self.call(client)
        self.assertEqual((record["text"], record["attempts"]), ("after waiting", 3))
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])
        self.assertAlmostEqual(self.spent_after_a_restart(), record["cost_usd"])  # no reservation was left open
        self.assertEqual(len(self.sleeps), 2)
        self.assertTrue(all(s > 0 for s in self.sleeps))
        self.assertEqual([row["class"] for row in read_lines(self.errors)], ["rate_limited", "rate_limited"])

    def test_the_wait_follows_the_server_when_it_says_how_long(self):
        client = FakeClient([FakeStream(StatusError(429, retry_after=42), fails_at_start=True), fake_message("ok")])
        self.call(client)
        self.assertGreaterEqual(self.sleeps[0], 42)
        self.assertLess(self.sleeps[0], 60)

    def test_too_many_rate_limits_end_the_call_without_cost(self):
        client = FakeClient([FakeStream(StatusError(429), fails_at_start=True) for _ in range(20)])
        with self.assertRaises(ev.CallFailed):
            self.call(client)
        self.assertEqual(len(client.requests), ev.MAX_FREE_TRIES)
        self.assertAlmostEqual(self.ledger.spent(), 0.0)
        self.assertAlmostEqual(self.spent_after_a_restart(), 0.0)

    def test_a_bad_request_stops_the_program_and_costs_nothing(self):
        client = FakeClient([FakeStream(StatusError(400), fails_at_start=True)])
        with self.assertRaises(StatusError):
            self.call(client)
        self.assertAlmostEqual(self.ledger.spent(), 0.0)
        self.assertAlmostEqual(self.spent_after_a_restart(), 0.0)
        self.assertEqual(len(client.requests), 1)

    def test_an_answer_cut_off_at_the_limit_is_saved_as_truncated(self):
        record = self.call(FakeClient([fake_message("half an ans", stop_reason="max_tokens")]))
        self.assertEqual(record["status"], "truncated")
        self.assertGreater(self.ledger.spent(), 0)

    def test_a_refusal_is_saved_as_a_refusal(self):
        record = self.call(FakeClient([fake_message("", stop_reason="refusal")]))
        self.assertEqual(record["status"], "refusal")

    def test_an_empty_answer_is_not_called_ok(self):
        record = self.call(FakeClient([fake_message("   ")]))
        self.assertEqual(record["status"], "empty")

    def test_an_answer_that_stopped_for_an_unknown_reason_is_not_called_ok(self):
        record = self.call(FakeClient([fake_message("some text", stop_reason="model_context_window_exceeded")]))
        self.assertEqual(record["status"], "other")

    def test_counting_the_tokens_is_tried_again_when_the_api_is_busy(self):
        client = FakeClient([fake_message("ok")])
        client.count_failures = [StatusError(529), StatusError(429)]
        record = self.call(client)
        self.assertEqual(record["status"], "ok")
        self.assertEqual(len(self.sleeps), 2)
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])

    def test_a_token_count_that_is_refused_stops_the_program_and_costs_nothing(self):
        client = FakeClient([fake_message("never used")])
        client.count_failures = [StatusError(400)]
        with self.assertRaises(StatusError):
            self.call(client)
        self.assertEqual(client.requests, [])
        self.assertAlmostEqual(self.ledger.spent(), 0.0)

    def test_a_mistake_in_the_program_is_not_mistaken_for_a_busy_api(self):
        client = FakeClient([fake_message("never used")])
        client.count_failures = [KeyError("a bug")]
        with self.assertRaises(KeyError):
            self.call(client)
        self.assertEqual(self.sleeps, [])

    def test_a_call_that_cannot_connect_costs_nothing_and_is_tried_again(self):
        class ConnectError(Exception):
            """Named like the error the HTTP library raises when no connection can be made."""

        failure = RuntimeError("Connection error.")
        failure.__cause__ = ConnectError("refused")
        client = FakeClient([FakeStream(failure, fails_at_start=True), fake_message("after the network came back")])
        record = self.call(client)
        self.assertEqual(record["attempts"], 2)
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])
        self.assertAlmostEqual(self.spent_after_a_restart(), record["cost_usd"])
        self.assertEqual(read_lines(self.errors)[0]["class"], "no_connection")

    def test_an_unclear_failure_at_the_start_is_charged_at_the_worst_case(self):
        client = FakeClient([FakeStream(RuntimeError("no answer came back"), fails_at_start=True),
                             fake_message("second try")])
        record = self.call(client)
        self.assertAlmostEqual(self.ledger.spent(), self.worst() + record["cost_usd"])

    def test_an_answer_that_ended_without_a_stop_reason_is_a_broken_try(self):
        client = FakeClient([fake_message("half an ans", stop_reason=None), fake_message("whole answer")])
        record = self.call(client)
        self.assertEqual((record["text"], record["attempts"]), ("whole answer", 2))
        self.assertAlmostEqual(self.ledger.spent(), self.worst() + record["cost_usd"])
        self.assertEqual(read_lines(self.errors)[0]["class"], "incomplete")

    def test_a_call_that_hangs_is_stopped_charged_and_not_repeated(self):
        client = FakeClient([FakeStream(None, hangs=True), fake_message("never used")])
        with self.assertRaises(ev.CallFailed):
            self.call(client, ceiling_s=0.05)
        self.assertEqual(len(client.requests), 1)
        self.assertAlmostEqual(self.ledger.spent(), self.worst())
        self.assertEqual(read_lines(self.errors)[0]["class"], "timeout")
        self.assertFalse((self.root / "a.json").exists())

    def test_an_answer_from_another_model_stops_the_program(self):
        client = FakeClient([fake_message("from the wrong model", model=FABLE)])
        with self.assertRaises(ev.ModelMismatch):
            self.call(client)
        self.assertFalse((self.root / "a.json").exists())
        self.assertGreater(self.ledger.spent(), 0)
        self.assertEqual(read_lines(self.errors)[0]["class"], "model_mismatch")


def scripted_model(truncate=None, judge_prefers=None):
    """A stand-in for both models. The judge always marks list 1 as right and list 2 as empty.

    With `judge_prefers` ("with" or "without") the judge marks the list of that arm as right instead,
    wherever it stands. It can tell: the stand-in for the plain lists writes the arm's name into each list.
    Asked to check drafted key points, either model calls every point sound.
    """
    def respond(request):
        text_blocks = request["messages"][0]["content"]
        text = text_blocks if isinstance(text_blocks, str) else " ".join(b.get("text", "") for b in text_blocks)
        if "checks" in request["output_config"].get("format", {}).get("schema", {}).get("properties", {}):
            ids = [line.split(".")[0] for line in text.split("<points>")[1].split("</points>")[0].strip().splitlines()]
            checks = [{"id": i, "verdict": "sound", "quote": "", "page": 0, "why": "the paper says so"} for i in ids]
            return fake_message(json.dumps({"checks": checks}), model=request["model"])
        if request["model"] == OPUS:
            arm = "with" if "system" in request else "without"
            if truncate == arm:
                return fake_message("REVIEW cut", stop_reason="max_tokens")
            return fake_message(f"REVIEW {arm}")
        fields = request["output_config"]["format"]["schema"]["properties"]
        if "points" in fields:
            points = [{"point": f"point {i}", "kind": "weakness", "evidence_type": "quote",
                       "quote": "sixty patients in two groups", "page": 1, "search_terms": []} for i in range(1, 13)]
            return fake_message(json.dumps({"points": points}), model=FABLE)
        if "findings" in fields:
            arm = "with" if "REVIEW with" in text and "REVIEW without" not in text else "without"
            return fake_message(json.dumps({"findings": [f"finding<{arm}>"]}), model=FABLE)
        ids = [line.split(".")[0] for line in text.split("<key_points>")[1].split("</key_points>")[0].strip().splitlines()]
        marks = ("found", "missing")
        if judge_prefers and f"finding<{judge_prefers}>" not in text.split("<list_1>")[1].split("</list_1>")[0]:
            marks = ("missing", "found")
        judgement = {"key_points": [{"id": i, "list_1": marks[0], "list_2": marks[1]} for i in ids],
                     "wrong_statements": [], "extra_valid_points": [], "reason": "one list covers the key points",
                     "pick": "list_1" if marks[0] == "found" else "list_2"}
        return fake_message(json.dumps(judgement), model=FABLE)
    return respond


class PipelineTests(unittest.TestCase):
    """The whole chain with a scripted model: paper, review, plain list, judge, unblinded scores."""

    PAPERS = ["P01", "P02"]
    PROMPTS = {"review_request": "Appraise.", "keypoints": "List points.",
               "flatten": "Rewrite.\n<review>\n{review}\n</review>", "judge": "Grade."}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        pdfs = {}
        for paper in self.PAPERS:
            pdfs[paper] = root / f"{paper}.pdf"
            pdfs[paper].write_bytes(b"%PDF-1.4 fake " + paper.encode())
        self.client = FakeClient(responder=scripted_model())
        self.ctx = ev.Ctx(client=self.client, ledger=ev.Ledger(root / "work" / "ledger.jsonl", cap_usd=50),
                          work_dir=root / "work", run_dir=root / "work" / "runs" / "test", pdfs=pdfs,
                          prompts=self.PROMPTS, skill_text="SKILL TEXT", keypoints_dir=root / "frozen",
                          papers=self.PAPERS, workers=3, sleep=lambda s: None, ceiling_s=5,
                          pdf_text=lambda path: "The trial enrolled sixty patients in two groups.")

    def tearDown(self):
        self.dir.cleanup()

    def freeze_the_key_points(self):
        ev.stage_keypoints(self.ctx, self.PAPERS)
        for paper in self.PAPERS:
            draft = json.loads((self.ctx.work_dir / "keypoints" / f"{paper}.draft.json").read_text())
            checks = {"checks": [{"keep": True, "note": ""} for _ in draft["points"]]}
            (self.ctx.work_dir / "keypoints" / f"{paper}.check.json").write_text(json.dumps(checks))
        ev.freeze(self.ctx, self.PAPERS)
        return len(self.client.requests)

    def run_all(self, runs=(1, 2, 3)):
        self.freeze_the_key_points()
        ev.stage_review(self.ctx, self.PAPERS, runs)
        ev.stage_flatten(self.ctx, self.PAPERS, runs)
        ev.stage_judge(self.ctx, self.PAPERS, runs)
        return ev.build_results(self.ctx, self.PAPERS, runs)

    def test_each_list_reaches_the_judge_in_its_planned_place_and_is_mapped_back(self):
        results = self.run_all()
        table = ev.order_table(self.PAPERS, 3)
        self.assertEqual(len(results["pairs"]), 6)
        for pair in results["pairs"]:
            first, second = table[(pair["paper"], pair["run"])]
            record = json.loads((self.ctx.run_dir / "calls" / "judge" / f"{pair['paper']}_r{pair['run']}.json").read_text())
            shown = record["request_text"]
            self.assertLess(shown.index(f"finding<{first}>"), shown.index("<list_2>"))
            self.assertGreater(shown.index(f"finding<{second}>"), shown.index("<list_2>"))
            self.assertEqual(pair["pick"], first)
            self.assertEqual((pair[first]["found"], pair[second]["found"]), (10, 0))
            self.assertEqual(pair["n_key"], 10)
        for paper in self.PAPERS:
            share = sum(table[(paper, run)][0] == "with" for run in (1, 2, 3)) / 3
            self.assertAlmostEqual(results["summary"]["per_paper"][paper]["with"], share)
        self.assertEqual(results["not_scored"], [])

    def test_the_planned_number_of_calls_is_made_once_and_the_ledger_adds_up(self):
        self.run_all()
        made = len(self.client.requests)
        self.assertEqual(made, 2 + 12 + 12 + 6)
        self.run_all()  # a second start finds every answer on file
        self.assertEqual(len(self.client.requests), made)
        records = [json.loads(p.read_text()) for p in self.ctx.work_dir.rglob("calls/*/*.json")]
        self.assertEqual(len(records), made)
        self.assertAlmostEqual(self.ctx.ledger.spent(), sum(r["cost_usd"] for r in records), places=4)

    def test_the_frozen_key_points_hold_no_quote_from_the_paper(self):
        self.run_all(runs=(1,))
        frozen = json.loads((self.ctx.keypoints_dir / "P01.json").read_text())
        self.assertEqual([k["id"] for k in frozen["key_points"]], [f"K{i}" for i in range(1, 11)])
        self.assertNotIn("sixty patients", json.dumps(frozen))

    def test_a_cut_off_review_is_not_scored_and_is_reported(self):
        self.client.responder = scripted_model(truncate="with")
        results = self.run_all(runs=(1,))
        self.assertEqual(results["pairs"], [])
        self.assertEqual(len(results["not_scored"]), 2)
        self.assertIn("truncated", results["not_scored"][0]["reason"])
        judge_calls = [r for r in self.client.requests if "key_points" in json.dumps(r.get("output_config", {}))]
        self.assertEqual(judge_calls, [])  # no money is spent on judging half a pair

    def test_a_pair_is_not_scored_when_the_key_points_changed_after_the_judge_saw_them(self):
        self.run_all(runs=(1,))
        path = self.ctx.keypoints_dir / "P01.json"
        frozen = json.loads(path.read_text())
        frozen["key_points"][0]["point"] = "a different point"
        path.write_text(json.dumps(frozen))
        results = ev.build_results(self.ctx, self.PAPERS, (1,))
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["P02"])
        self.assertIn("key points", results["not_scored"][0]["reason"])

    def test_a_key_point_cut_short_after_the_judgement_also_blocks_the_score(self):
        self.run_all(runs=(1,))
        path = self.ctx.keypoints_dir / "P01.json"
        frozen = json.loads(path.read_text())
        self.assertEqual(frozen["key_points"][0]["point"], "point 1")
        frozen["key_points"][0]["point"] = "point"  # the new text is the start of the old one
        path.write_text(json.dumps(frozen))
        results = ev.build_results(self.ctx, self.PAPERS, (1,))
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["P02"])
        self.assertIn("key points", results["not_scored"][0]["reason"])

    def test_the_scores_do_not_move_when_the_order_table_changes_after_the_judgement(self):
        before = self.run_all()
        table = ev.order_table(self.PAPERS)
        turned = {key: (order[1], order[0]) for key, order in table.items()}
        with mock.patch.object(ev, "order_table", lambda *args, **kwargs: turned):
            after = ev.build_results(self.ctx, self.PAPERS, (1, 2, 3))
        self.assertEqual(after["pairs"], before["pairs"])
        self.assertEqual({tuple(pair["order"]) for pair in after["pairs"]}, set(table.values()))

    def test_a_waiting_call_is_not_tried_again_after_another_call_stopped_the_run(self):
        first_paper = ev.pdf_b64(self.ctx.pdfs["P01"])

        def paper_of(request):
            return request["messages"][0]["content"][0]["source"]["data"]

        first_try_made = threading.Event()

        class AfterTheFirstTry(FakeStream):
            def get_final_message(stream):
                first_try_made.wait(5)
                return super().get_final_message()

        def respond(request):
            if paper_of(request) == first_paper:
                first_try_made.set()
                return FakeStream(StatusError(429), fails_at_start=True)  # this call has to wait and try again
            return AfterTheFirstTry(fake_message("from the wrong model", model=OPUS))  # this one stops the run

        self.client.responder = respond
        self.ctx.workers = 2
        self.ctx.sleep = lambda seconds: self.ctx.stop.wait(5)  # the wait ends once the run is stopping
        with self.assertRaises(ev.ModelMismatch):
            ev.stage_keypoints(self.ctx, self.PAPERS)
        self.assertEqual(sum(1 for request in self.client.requests if paper_of(request) == first_paper), 1)

    def test_a_call_that_was_not_tried_again_does_not_hide_why_the_run_stopped(self):
        first_ended = threading.Event()

        def not_tried_again():
            first_ended.set()
            raise ev.RunStopping("not tried again, the run is stopping")

        def the_real_reason():
            first_ended.wait(5)
            threading.Event().wait(0.05)  # so that the other job is the first to end
            raise ev.ModelMismatch("asked for one model, answered by another")

        self.ctx.workers = 2
        with self.assertRaises(ev.ModelMismatch):
            ev.run_jobs([("waiting call", not_tried_again), ("call that stops the run", the_real_reason)], self.ctx)

    def test_the_key_point_stage_reads_the_paper_text_before_it_pays_for_anything(self):
        def no_tool(path):
            raise FileNotFoundError("pdftotext")

        self.ctx.pdf_text = no_tool
        with self.assertRaises(FileNotFoundError):
            ev.stage_keypoints(self.ctx, self.PAPERS)
        self.assertEqual(self.client.requests, [])

    def test_no_review_is_made_before_the_key_points_of_the_paper_are_frozen(self):
        ev.stage_keypoints(self.ctx, self.PAPERS)  # drafted, but not checked and not frozen
        drafted = len(self.client.requests)
        self.assertEqual(drafted, 2)
        with self.assertRaises(SystemExit) as stop:
            ev.stage_review(self.ctx, self.PAPERS, (1,))
        self.assertIn("P01, P02", str(stop.exception))
        self.assertEqual(len(self.client.requests), drafted)

    def test_frozen_key_points_are_not_replaced_without_saying_so(self):
        self.run_all(runs=(1,))
        check = self.ctx.work_dir / "keypoints" / "P01.check.json"
        checks = json.loads(check.read_text())
        checks["checks"][0]["keep"] = False
        check.write_text(json.dumps(checks))
        target = self.ctx.keypoints_dir / "P01.json"
        before = target.read_text()
        with self.assertRaises(FileExistsError):
            ev.freeze(self.ctx, self.PAPERS)
        self.assertEqual(target.read_text(), before)
        ev.freeze(self.ctx, self.PAPERS, replace=True)
        self.assertNotEqual(target.read_text(), before)

    def test_the_result_says_whether_the_test_ran_as_planned(self):
        self.assertTrue(self.run_all()["ran_as_planned"])

    def test_a_report_over_a_part_of_the_plan_gives_no_verdict(self):
        whole = self.run_all()
        self.assertTrue(whole["covers_all_planned_pairs"])
        self.assertEqual(whole["planned_pairs"], 6)
        self.assertEqual(whole["summary"]["verdict"], "not shown")  # two papers can never be enough
        for papers, runs in ((self.PAPERS[:1], (1, 2, 3)), (self.PAPERS, (1, 2))):
            part = ev.build_results(self.ctx, papers, runs)
            self.assertFalse(part["covers_all_planned_pairs"])
            self.assertFalse(part["ran_as_planned"])
            self.assertTrue(part["summary"]["verdict"].startswith("none"), part["summary"]["verdict"])
            self.assertIsNone(part["summary"]["sign_test_p"])  # no verdict, so no p value either

    def test_a_pilot_round_gives_no_verdict(self):
        self.run_all()
        ev.write_json(self.ctx.run_dir / "inputs.json", {"kind of run": "pilot round"})
        results = ev.build_results(self.ctx, self.PAPERS, (1, 2, 3))
        self.assertEqual(results["kind_of_run"], "pilot round")
        self.assertTrue(results["summary"]["verdict"].startswith("none"), results["summary"]["verdict"])
        self.assertIsNone(results["summary"]["sign_test_p"])
        self.assertFalse(results["ran_as_planned"])

    def test_a_paper_with_no_scored_pair_is_named_in_the_results(self):
        normal = scripted_model()
        second_paper = ev.pdf_b64(self.ctx.pdfs["P02"])

        def respond(request):
            blocks = request["messages"][0]["content"]
            if request["model"] == OPUS and blocks[0]["source"]["data"] == second_paper:
                return fake_message("REVIEW cut", stop_reason="max_tokens")
            return normal(request)

        self.client.responder = respond
        results = self.run_all()
        self.assertEqual(len(results["not_scored"]), 3)
        self.assertEqual(results["summary"]["papers_left_out"], ["P02"])

    def test_more_than_three_unscored_pairs_means_it_did_not_run_as_planned(self):
        self.client.responder = scripted_model(truncate="with")
        results = self.run_all()
        self.assertEqual(len(results["not_scored"]), 6)
        self.assertFalse(results["ran_as_planned"])

    def test_the_run_stops_when_call_after_call_is_given_up(self):
        before = self.freeze_the_key_points()
        self.ctx.workers = 1
        self.client.responder = lambda request: FakeStream(ConnectionError("dropped"))
        with self.assertRaises(ev.TooManyFailures):
            ev.stage_review(self.ctx, self.PAPERS, (1, 2, 3))
        self.assertEqual(len(self.client.requests) - before, ev.MAX_GIVEN_UP * ev.MAX_CHARGED_TRIES)

    def test_no_new_call_starts_after_the_cap_is_reached(self):
        before = self.freeze_the_key_points()
        counted = len(self.client.counted)
        self.ctx.workers = 1
        self.ctx.ledger = ev.Ledger(self.ctx.work_dir / "tight.jsonl", cap_usd=0.30)
        with self.assertRaises(ev.BudgetExceeded):
            ev.stage_review(self.ctx, self.PAPERS, (1, 2, 3))
        self.assertEqual(len(self.client.requests), before)
        self.assertEqual(len(self.client.counted) - counted, 1)  # the calls after the stop are not even measured

    def test_what_was_skipped_is_noted(self):
        self.client.responder = scripted_model(truncate="with")
        self.run_all(runs=(1,))
        self.assertTrue(any("skipped" in note and "P01" in note for note in self.ctx.notes))

    def test_the_key_points_never_reach_the_reviewer(self):
        self.run_all(runs=(1,))
        for request in self.client.requests:
            if request["model"] == OPUS:
                self.assertNotIn("point 1", json.dumps(request))

    def test_the_judge_checks_build_the_known_good_and_known_bad_pairs(self):
        self.run_all(runs=(1,))
        ev.stage_judge_check(self.ctx, self.PAPERS)
        folder = self.ctx.run_dir / "calls" / "judge-check"
        names = sorted(p.stem for p in folder.glob("*.json"))
        self.assertEqual(names, ["P01_damaged", "P01_oracle_null", "P01_repeat", "P01_wrong_paper",
                                 "P02_identity", "P02_oracle_null", "P02_swap"])
        oracle = json.loads((folder / "P01_oracle_null.json").read_text())["request_text"]
        self.assertIn("1. point 1", oracle.split("<list_1>")[1].split("</list_1>")[0])
        self.assertIn("I don't know.", oracle.split("<list_2>")[1])
        report = ev.judge_check_report(self.ctx, self.PAPERS)
        self.assertTrue(report["P01_oracle_null"]["passed"])
        self.assertFalse(report["P02_identity"]["passed"])  # this scripted judge always prefers list 1

    def test_a_judge_check_made_with_other_key_points_has_no_result(self):
        self.run_all(runs=(1,))
        ev.stage_judge_check(self.ctx, self.PAPERS)
        before = ev.judge_check_report(self.ctx, self.PAPERS)
        self.assertEqual([before[name]["passed"] for name in ("P01_oracle_null", "P01_wrong_paper", "P01_repeat")],
                         [True, False, True])
        frozen = self.ctx.keypoints_dir / "P01.json"
        data = json.loads(frozen.read_text())
        data["key_points"][0]["point"] = "another first point"  # the ids stay, the words change
        frozen.write_text(json.dumps(data))
        report = ev.judge_check_report(self.ctx, self.PAPERS)
        for name in ("P01_oracle_null", "P01_wrong_paper", "P01_repeat"):
            self.assertIsNone(report[name]["passed"], name)
        self.assertIsNotNone(report["P02_identity"]["passed"])  # the key points of the other paper did not change


class CliTests(unittest.TestCase):
    """The commands as they are typed, with the scripted model in place of the API."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.work = self.root / "work"
        self.work.mkdir()
        pdfs = {}
        for paper in ev.PILOT_PAPERS:
            pdfs[paper] = str(self.root / f"{paper}.pdf")
            Path(pdfs[paper]).write_bytes(b"%PDF-1.4 fake " + paper.encode())
        self.pdf_map = self.root / "papers.local.json"
        self.pdf_map.write_text(json.dumps(pdfs))
        self.skill = self.root / "skill.md"
        self.skill.write_text("SKILL TEXT")
        self.client = FakeClient(responder=scripted_model())
        stand_in = SimpleNamespace(Anthropic=lambda **kwargs: self.client, __version__="test")
        for patch in (mock.patch.dict(sys.modules, {"anthropic": stand_in}),
                      mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "not-a-real-key"}),
                      mock.patch.object(ev, "default_pdf_text", lambda path: "It enrolled sixty patients in two groups."),
                      mock.patch.object(ev.time, "sleep", lambda seconds: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.common = ["--work-dir", str(self.work), "--run-name", "pilot", "--papers", "pilot", "--runs", "1",
                       "--keypoints-dir", str(self.root / "frozen")]
        self.paid = ["--pdf-map", str(self.pdf_map)]
        self.skill_args = ["--skill-file", str(self.skill), "--skill-sha256", ev.sha256_text("SKILL TEXT")]

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ev.main(list(args) + self.common)
        return code, out.getvalue()

    def assert_the_lock_is_free(self):
        lock = ev.RunLock(self.work)
        lock.acquire()
        lock.release()

    def test_the_money_spent_is_read_only_after_the_lock_is_taken(self):
        take = ev.RunLock.acquire

        def take_after_another_run_ended(lock):
            take(lock)  # the other run wrote its last cost just before it gave the lock up
            ev.append_line(self.work / "ledger.jsonl", {"kind": "call", "closes": "none", "cost_usd": 119.99})

        with mock.patch.object(ev.RunLock, "acquire", take_after_another_run_ended):
            code, text = self.cli("run", "--stages", "keypoints", *self.paid)
        self.assertEqual(code, 2)
        self.assertIn("119.99", text)
        self.assertEqual(self.client.requests, [])

    def test_a_run_cannot_go_on_with_another_skill_text(self):
        self.freeze_the_key_points()
        self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
        made = len(self.client.requests)
        self.skill.write_text("ANOTHER SKILL TEXT")
        other = ["--skill-file", str(self.skill), "--skill-sha256", ev.sha256_text("ANOTHER SKILL TEXT")]
        with self.assertRaises(SystemExit) as stop:
            self.cli("run", "--stages", "review,flatten", *self.paid, *other)
        self.assertIn("skill text", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)
        self.assert_the_lock_is_free()
        self.common[self.common.index("pilot")] = "second"  # another run name is another run
        self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *other)[0], 0)
        self.assertEqual(len(self.client.requests), made + 4)

    def test_a_run_cannot_go_on_with_another_paper_file(self):
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        made = len(self.client.requests)
        Path(json.loads(self.pdf_map.read_text())["P02"]).write_bytes(b"%PDF-1.4 another file")
        with self.assertRaises(SystemExit) as stop:
            self.cli("run", "--stages", "review", *self.paid, *self.skill_args)
        self.assertIn("paper file P02", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)

    def test_a_run_cannot_go_on_with_other_prompts(self):
        self.freeze_the_key_points()
        self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
        made = len(self.client.requests)
        prompts = ev.load_prompts(ev.HERE / "prompts")
        changed = {**prompts, "flatten": prompts["flatten"] + " Be brief."}
        with mock.patch.object(ev, "load_prompts", lambda folder: changed):
            with self.assertRaises(SystemExit) as stop:
                self.cli("run", "--stages", "flatten", *self.paid)
        self.assertIn("prompt flatten", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)

    def test_a_run_cannot_go_on_with_another_answer_format(self):
        self.freeze_the_key_points()
        self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
        made = len(self.client.requests)
        with mock.patch.object(ev, "FLATTEN_SCHEMA", {**ev.FLATTEN_SCHEMA, "title": "another format"}):
            with self.assertRaises(SystemExit) as stop:
                self.cli("run", "--stages", "flatten", *self.paid)
        self.assertIn("format flatten", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)

    def test_the_key_points_cannot_go_on_with_another_answer_format(self):
        self.freeze_the_key_points()
        made = len(self.client.requests)
        with mock.patch.object(ev, "KEYPOINTS_SCHEMA", {**ev.KEYPOINTS_SCHEMA, "title": "another format"}):
            with self.assertRaises(SystemExit) as stop:
                self.cli("run", "--stages", "keypoints", *self.paid)
        self.assertIn("format keypoints", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)

    def freeze_the_key_points(self):
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        for paper in ev.PILOT_PAPERS:
            draft = json.loads((self.work / "keypoints" / f"{paper}.draft.json").read_text())
            checks = {"checks": [{"keep": True, "note": ""} for _ in draft["points"]]}
            (self.work / "keypoints" / f"{paper}.check.json").write_text(json.dumps(checks))
        self.assertEqual(self.cli("freeze")[0], 0)

    def get_ready_for_a_full_run(self, more=("P01",)):
        """The pilot papers are done up to their key points. The papers in `more` also get frozen key points."""
        self.freeze_the_key_points()
        pdfs = json.loads(self.pdf_map.read_text())
        for paper in more:
            pdfs[paper] = str(self.root / f"{paper}.pdf")
            Path(pdfs[paper]).write_bytes(b"%PDF-1.4 fake " + paper.encode())
        self.pdf_map.write_text(json.dumps(pdfs))
        self.common[self.common.index("--papers") + 1] = ",".join(more)
        self.common[self.common.index("--run-name") + 1] = "full"
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        for paper in more:
            draft = json.loads((self.work / "keypoints" / f"{paper}.draft.json").read_text())
            checks = {"checks": [{"keep": True, "note": ""} for _ in draft["points"]]}
            (self.work / "keypoints" / f"{paper}.check.json").write_text(json.dumps(checks))
        made = len(self.client.requests)
        self.assertEqual(self.cli("run", "--stages", "keypoint-check", *self.paid)[0], 0)
        in_the_three = [paper for paper in more if paper in ev.MODEL_CHECKED_PAPERS]
        self.assertEqual(len(self.client.requests), made + 2 * len(in_the_three))  # two checkers for each such list
        self.assertEqual(self.cli("freeze")[0], 0)
        return len(self.client.requests)

    def make_the_reviews_lists_and_judgments(self):
        self.common[self.common.index("--runs") + 1] = "1,2,3"
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED):
            self.assertEqual(self.cli("run", "--stages", "review,flatten,judge", *self.paid, *self.skill_args)[0], 0)

    ALL_PASSED = {f"check {number}": {"passed": True, "detail": {}} for number in range(1, 8)}

    def assert_no_review_is_made(self, words, *more):
        made = len(self.client.requests)
        with self.assertRaises(SystemExit) as stop:
            self.cli("run", "--stages", "review", *self.paid, *self.skill_args, *more)
        self.assertIn(words, str(stop.exception))
        self.assertEqual(len(self.client.requests), made)
        self.assert_the_lock_is_free()

    def test_the_full_run_does_not_start_before_the_judge_checks_of_the_pilot_passed(self):
        self.get_ready_for_a_full_run()
        self.assert_no_review_is_made("not every judge check")  # no judge check has been made yet
        one_without_a_result = {**self.ALL_PASSED, "check 7": {"passed": None, "detail": None}}
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: one_without_a_result):
            self.assert_no_review_is_made("not every judge check")

    def test_only_run_1_of_the_pilot_papers_is_reviewed_before_the_judge_checks_passed(self):
        self.freeze_the_key_points()
        self.common[self.common.index("--runs") + 1] = "1,2"
        self.assert_no_review_is_made("not every judge check")

    def test_the_full_run_does_not_start_without_a_pilot_round(self):
        self.get_ready_for_a_full_run()
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED):
            self.assert_no_review_is_made("no pilot round", "--pilot-run-name", "second-pilot")

    def test_the_full_run_cannot_use_the_folder_of_a_pilot_round(self):
        self.freeze_the_key_points()
        stages = "review,flatten,judge,judge-check"
        self.assertEqual(self.cli("run", "--stages", stages, *self.paid, *self.skill_args)[0], 0)  # the pilot round
        self.common[self.common.index("--runs") + 1] = "1,2,3"  # more than run 1: this is work of the full run
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED):
            self.assert_no_review_is_made("is a pilot round")

    def report_of_a_full_run(self, judge_prefers=None):
        """All ten papers, three runs each, from the first command to the printed report."""
        self.client.responder = scripted_model(judge_prefers=judge_prefers)
        every_paper = [paper["id"] for paper in ev.load_papers()]
        self.assertEqual(len(every_paper), 10)
        self.get_ready_for_a_full_run(more=[paper for paper in every_paper if paper not in ev.PILOT_PAPERS])
        self.common[self.common.index("--papers") + 1] = "all"
        self.make_the_reviews_lists_and_judgments()
        code, text = self.cli("report")
        self.assertEqual(code, 0)
        self.assertIn("Pairs scored: 30 of 30", text)
        for words in ("It gives no verdict", "did not run as planned", "Left out", "pilot round"):
            self.assertNotIn(words, text)
        results = json.loads((self.work / "runs" / "full" / "results.json").read_text())
        self.assertEqual(results["kind_of_run"], "full run")
        self.assertTrue(results["ran_as_planned"])
        self.assert_the_lock_is_free()
        return text

    def test_the_full_run_goes_from_the_first_command_to_the_verdict(self):
        text = self.report_of_a_full_run()
        # this judge finds every key point in list 1 and none in list 2, and the skill is list 1
        # in 2 of the 3 runs for 5 papers and in 1 of the 3 runs for the other 5
        self.assertIn("Papers where more key points were found with the skill: 5; without: 5; equal: 0", text)
        self.assertIn("Sign test, two-sided: p = 1.000. Verdict by the plan: not shown\n", text)
        self.assertIn("Judge's pick over the pairs: with 15, without 15, tie 0, both_poor 0", text)

    def test_a_judge_that_prefers_the_reviews_with_the_skill_gives_the_verdict_for_the_skill(self):
        text = self.report_of_a_full_run(judge_prefers="with")
        self.assertIn("Share of key points found, mean over papers: with 1.00, without 0.00, difference +1.00", text)
        self.assertIn("Papers where more key points were found with the skill: 10; without: 0; equal: 0", text)
        self.assertIn("Sign test, two-sided: p = 0.002. Verdict by the plan: shown: with the skill is better\n", text)
        self.assertIn("Judge's pick over the pairs: with 30, without 0, tie 0, both_poor 0", text)

    def test_a_judge_that_prefers_the_reviews_without_the_skill_gives_the_verdict_against_the_skill(self):
        text = self.report_of_a_full_run(judge_prefers="without")
        self.assertIn("Share of key points found, mean over papers: with 0.00, without 1.00, difference -1.00", text)
        self.assertIn("Papers where more key points were found with the skill: 0; without: 10; equal: 0", text)
        self.assertIn("Sign test, two-sided: p = 0.002. Verdict by the plan: shown: without the skill is better\n", text)
        self.assertIn("Judge's pick over the pairs: with 0, without 30, tie 0, both_poor 0", text)

    def test_a_report_over_the_whole_plan_of_an_unfinished_run_says_so_next_to_the_verdict(self):
        self.get_ready_for_a_full_run()  # only P01 is ready
        self.make_the_reviews_lists_and_judgments()
        self.common[self.common.index("--papers") + 1] = "all"
        code, text = self.cli("report")
        self.assertEqual(code, 0)
        self.assertIn("Pairs scored: 3 of 30", text)
        self.assertIn("More than 3 pairs are not scored. By the plan, the test did not run as planned.", text)
        self.assertIn("Left out of the main result, fewer than 2 scored pairs: "
                      "P02, P03, P04, P05, P06, P07, P08, P09, P10", text)
        self.assertIn("Verdict by the plan: not shown. The test did not run as planned, see above.\n", text)
        self.assertNotIn("It gives no verdict", text)

    def test_a_report_over_one_paper_of_the_full_run_shows_figures_and_no_verdict(self):
        self.get_ready_for_a_full_run()
        self.make_the_reviews_lists_and_judgments()
        code, text = self.cli("report")
        self.assertEqual(code, 0)
        self.assertIn("Pairs scored: 3 of 3", text)
        self.assertIn("This report covers 3 of the 30 planned pairs. It gives no verdict.", text)
        self.assertIn("P01: with", text)  # the figures of the paper are shown
        self.assertNotIn("Sign test", text)
        self.assertNotIn("Verdict", text)
        self.assertNotIn("pilot round", text)

    def test_every_start_of_the_full_run_asks_for_the_judge_checks(self):
        made = self.get_ready_for_a_full_run()
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED):
            self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
            self.common[self.common.index("--papers") + 1] = "P02"  # run 1 of a pilot paper, inside the full run
            self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
        self.assertEqual(len(self.client.requests), made + 4)
        self.common[self.common.index("--papers") + 1] = "P09"
        self.assert_no_review_is_made("not every judge check")  # the checks no longer pass: the folder stays closed

    def test_the_full_run_starts_after_every_judge_check_of_the_pilot_passed(self):
        made = self.get_ready_for_a_full_run()
        seen = []

        def report(ctx, papers):
            seen.append((ctx.run_dir.name, list(papers)))
            return self.ALL_PASSED

        with mock.patch.object(ev, "judge_check_report", report):
            self.assertEqual(self.cli("run", "--stages", "review", *self.paid, *self.skill_args)[0], 0)
        self.assertEqual(seen, [("pilot", list(ev.PILOT_PAPERS))])
        self.assertEqual(len(self.client.requests), made + 2)

    def test_judge_checks_made_with_another_judge_prompt_do_not_count(self):
        self.get_ready_for_a_full_run()
        self.common[self.common.index("--run-name") + 1] = "full-with-a-new-judge-prompt"
        prompts = ev.load_prompts(ev.HERE / "prompts")
        changed = {**prompts, "judge": prompts["judge"] + " Be strict."}
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED), \
                mock.patch.object(ev, "load_prompts", lambda folder: changed):
            self.assert_no_review_is_made("another judge request")
        self.assertFalse((self.work / "runs" / "full-with-a-new-judge-prompt").exists())  # nothing was fixed for it

    def test_judge_checks_made_with_another_answer_format_of_the_judge_do_not_count(self):
        self.get_ready_for_a_full_run()
        self.common[self.common.index("--run-name") + 1] = "full-with-a-new-judge-format"
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED), \
                mock.patch.object(ev, "JUDGE_SCHEMA", {**ev.JUDGE_SCHEMA, "title": "another format"}):
            self.assert_no_review_is_made("another judge request")

    def test_judge_checks_made_with_other_judge_settings_do_not_count(self):
        self.get_ready_for_a_full_run()
        self.common[self.common.index("--run-name") + 1] = "full-with-new-judge-settings"
        changed = {"judge": {**ev.SETTINGS["judge"], "effort": "medium"}}
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: self.ALL_PASSED), \
                mock.patch.dict(ev.SETTINGS, changed):
            self.assert_no_review_is_made("another judge request")

    def test_a_run_number_or_a_paper_cannot_be_named_twice(self):
        self.assertEqual(ev._run_numbers("1,3"), [1, 3])
        self.assertEqual(ev._paper_ids("P02,P01", ["P01", "P02"]), ["P02", "P01"])
        with self.assertRaises(SystemExit):
            ev._run_numbers("1,1")
        with self.assertRaises(SystemExit):
            ev._paper_ids("P01,P01", ["P01", "P02"])

    def test_the_pilot_runs_from_the_first_command_to_the_report(self):
        self.freeze_the_key_points()
        code, _ = self.cli("run", "--stages", "review,flatten,judge,judge-check", *self.paid, *self.skill_args)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.client.requests), 2 + 4 + 4 + 2 + 7)
        code, text = self.cli("report")
        self.assertEqual(code, 0)
        self.assertIn("Pairs scored: 2 of 2", text)
        self.assertIn("P02 run 1", text)
        self.assertIn("This is a pilot round. Its pairs are not counted in the result.", text)
        self.assertIn("This report covers 2 of the 30 planned pairs. It gives no verdict.", text)
        self.assertIn("Left out of the main result, fewer than 2 scored pairs: P02, P09", text)
        self.assertNotIn("did not run as planned", text)  # that line is only for a report over the whole plan
        self.assertEqual(json.loads((self.work / "runs" / "pilot" / "results.json").read_text())["kind_of_run"],
                         "pilot round")
        code, text = self.cli("check-report")
        self.assertEqual(code, 1)  # the scripted judge always prefers list 1, so the same-list check must fail
        self.assertIn("FAILED", text)
        self.assert_the_lock_is_free()
        self.assertEqual(len(read_lines(self.work / "manifest.jsonl")), 2)

    def test_a_judge_check_with_no_result_blocks_the_full_run(self):
        rows = {"P02_oracle_null": {"passed": True, "detail": {}},
                "P02_damaged": {"passed": None, "detail": None, "note": "this check says nothing"}}
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: rows):
            code, text = self.cli("check-report")
        self.assertEqual(code, 1)
        self.assertIn("P02_damaged: no result", text)
        self.assertIn("The full run must not start", text)

    def test_the_full_run_may_start_only_when_every_judge_check_passed(self):
        rows = {"P02_oracle_null": {"passed": True, "detail": {}}, "P02_damaged": {"passed": True, "detail": {}}}
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: rows):
            code, text = self.cli("check-report")
        self.assertEqual(code, 0)
        self.assertIn("All 2 checks passed", text)
        with mock.patch.object(ev, "judge_check_report", lambda ctx, papers: {}):
            self.assertEqual(self.cli("check-report")[0], 1)  # no check at all is not a pass

    def test_a_start_without_a_key_makes_no_call(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ANTHROPIC_API_KEY")
            with self.assertRaises(SystemExit):
                self.cli("run", "--stages", "keypoints", *self.paid)
        self.assertEqual(self.client.requests, [])

    def test_a_skill_file_that_does_not_match_is_refused(self):
        self.freeze_the_key_points()
        made = len(self.client.requests)
        with self.assertRaises(SystemExit) as stop:
            self.cli("run", "--stages", "review", *self.paid, "--skill-file", str(self.skill), "--skill-sha256", "0" * 64)
        self.assertIn("does not match", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)
        self.assert_the_lock_is_free()

    def test_a_start_is_refused_when_the_measured_cost_does_not_fit_under_the_cap(self):
        path = self.work / "calls" / "keypoints" / "P01.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"meta": {"stage": "keypoints"}, "cost_usd": 100.0}))
        code, text = self.cli("run", "--stages", "keypoints", *self.paid)
        self.assertEqual(code, 3)
        self.assertIn("Nothing was run", text)
        self.assertEqual(self.client.requests, [])

    def test_the_program_stops_at_the_cap(self):
        code, text = self.cli("run", "--stages", "keypoints", *self.paid, "--cap-usd", "0.01")
        self.assertEqual(code, 2)
        self.assertIn("STOPPED AT THE CAP", text)
        self.assertEqual(self.client.requests, [])
        self.assert_the_lock_is_free()

    def test_a_cap_above_the_approved_amount_cannot_be_typed(self):
        with self.assertRaises(ValueError):
            self.cli("run", "--stages", "keypoints", *self.paid, "--cap-usd", "200")
        self.assertEqual(self.client.requests, [])

    def test_an_answer_from_another_model_stops_the_run_with_a_clear_line(self):
        self.client.responder = lambda request: fake_message("from the wrong model", model=OPUS)
        code, text = self.cli("run", "--stages", "keypoints", *self.paid, "--workers", "1")
        self.assertEqual(code, 4)
        self.assertIn("STOPPED", text)
        self.assertEqual(len(self.client.requests), 1)


def checking_model(marks=None, broken=None, seen=None):
    """A stand-in for the model that drafts the key points and for the two models that check them.

    `marks` maps (model, point id) to a verdict other than "sound". `broken` names a checker whose
    answer is cut off. Every check request is added to `seen`.
    """
    marks = marks or {}
    seen = seen if seen is not None else []

    def respond(request):
        model = request["model"]
        if "points" in request["output_config"]["format"]["schema"]["properties"]:
            points = [{"point": f"point {i}", "kind": "weakness", "evidence_type": "quote",
                       "quote": "sixty patients in two groups", "page": 1, "search_terms": []} for i in range(1, 13)]
            return fake_message(json.dumps({"points": points}), model=FABLE)
        seen.append(request)
        if broken == model:
            return fake_message('{"checks": [', stop_reason="max_tokens", model=model)
        text = request["messages"][0]["content"][1]["text"]
        ids = [line.split(".")[0] for line in text.split("<points>")[1].split("</points>")[0].strip().splitlines()]
        checks = [{"id": i, "verdict": marks.get((model, i), "sound"), "quote": "sixty patients in two groups",
                   "page": 1, "why": f"{model} on {i}"} for i in ids]
        return fake_message(json.dumps({"checks": checks}), model=model)
    return respond


class KeyPointCheckTests(unittest.TestCase):
    """Two models check the drafted points of three lists. The owner rules on every point they mark."""

    PAPERS = ["P03", "P04"]  # P03 is one of the three lists, P04 is not
    PROMPTS = {**PipelineTests.PROMPTS, "keypoint_check": "Check every point."}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        pdfs = {}
        for paper in self.PAPERS:
            pdfs[paper] = root / f"{paper}.pdf"
            pdfs[paper].write_bytes(b"%PDF-1.4 fake " + paper.encode())
        self.seen = []
        self.client = FakeClient(responder=checking_model(seen=self.seen))
        self.ctx = ev.Ctx(client=self.client, ledger=ev.Ledger(root / "work" / "ledger.jsonl", cap_usd=50),
                          work_dir=root / "work", run_dir=root / "work" / "runs" / "test", pdfs=pdfs,
                          prompts=self.PROMPTS, skill_text=None, keypoints_dir=root / "frozen",
                          papers=self.PAPERS, workers=2, sleep=lambda s: None, ceiling_s=5,
                          pdf_text=lambda path: "The trial enrolled sixty patients in two groups.")

    def draft(self, marks=None, broken=None):
        self.client.responder = checking_model(marks, broken, self.seen)
        ev.stage_keypoints(self.ctx, self.PAPERS)
        for paper in self.PAPERS:
            self.write_checks(paper, [{"keep": True, "note": ""} for _ in range(12)])

    def write_checks(self, paper, entries):
        (self.ctx.work_dir / "keypoints" / f"{paper}.check.json").write_text(json.dumps({"checks": entries}))

    def checks(self, paper):
        return json.loads((self.ctx.work_dir / "keypoints" / f"{paper}.check.json").read_text())["checks"]

    def frozen(self, paper):
        return json.loads((self.ctx.keypoints_dir / f"{paper}.json").read_text())

    def test_the_three_lists_are_the_ones_fixed_by_the_seed(self):
        ids = [paper["id"] for paper in ev.load_papers()]
        self.assertEqual(list(ev.MODEL_CHECKED_PAPERS), ev.human_check_papers(ids)[0])
        self.assertEqual(ev.KEYPOINT_CHECKERS, (OPUS, FABLE))

    def test_a_checker_gets_the_paper_and_the_sentences_and_nothing_else(self):
        points = [{"point": "The trial was\nsmall.", "kind": "weakness", "evidence_type": "quote",
                   "quote": "sixty patients", "page": 4, "search_terms": ["power"], "quote_found": True, "term_hits": {}},
                  {"point": "Blinding is not described.", "kind": "context", "evidence_type": "absence", "quote": "",
                   "page": 0, "search_terms": ["blind", "masked"]}]
        request = ev.keypoint_check_request(OPUS, "QUJD", points, "Check every point.")
        self.assertNotIn("system", request)
        self.assertEqual(request["model"], OPUS)
        document, text = request["messages"][0]["content"]
        self.assertEqual(document, ev.document_block("QUJD"))
        self.assertEqual(text["text"], "Check every point.\n\n<points>\nD1. The trial was small.\n"
                                       "D2. Blinding is not described.\n</points>")
        for hidden in ("sixty patients", "masked", "weakness", "context", "absence", "power"):
            self.assertNotIn(hidden, text["text"])
        self.assertEqual(request["output_config"]["format"]["schema"], ev.KEYPOINT_CHECK_SCHEMA)
        other = ev.keypoint_check_request(FABLE, "QUJD", points, "Check every point.")
        self.assertEqual({**other, "model": OPUS}, request)  # both checkers get the same request
        with self.assertRaises(ValueError):
            ev.keypoint_check_request("another-model", "QUJD", points, "Check every point.")

    def test_an_answer_counts_only_when_every_point_has_one_known_verdict(self):
        ids = ["D1", "D2"]

        def row(point, verdict="sound"):
            return {"id": point, "verdict": verdict, "quote": "", "page": 0, "why": ""}

        self.assertEqual(ev.keypoint_check_problems({"checks": [row("D1"), row("D2", "unfair")]}, ids), [])
        self.assertTrue(ev.keypoint_check_problems({"checks": [row("D1")]}, ids))
        self.assertTrue(ev.keypoint_check_problems({"checks": [row("D1"), row("D1"), row("D2")]}, ids))
        self.assertTrue(ev.keypoint_check_problems({"checks": [row("D1"), row("D2", "fine")]}, ids))
        self.assertTrue(ev.keypoint_check_problems({"points": []}, ids))
        self.assertTrue(ev.keypoint_check_problems({"checks": ["D1", "D2"]}, ids))

    def test_a_check_with_no_marked_point_is_said_in_plain_words(self):
        check = {"checked_by": [OPUS, FABLE], "marked": 0, "kept_by_the_owner": 0, "dropped_by_the_owner": 0}
        self.assertEqual(ev.model_check_words(check), "checked by two models, no point marked")
        check.update(marked=2, kept_by_the_owner=1, dropped_by_the_owner=1)
        self.assertEqual(ev.model_check_words(check),
                         "checked by two models, 2 points marked: the owner kept 1 and dropped 1")

    def test_a_point_id_that_a_checker_wrote_loosely_is_still_read(self):
        self.assertEqual([ev.point_id(text) for text in ("D1", "d1", " D2. ", "3", "D 4", "K1", "")],
                         ["D1", "D1", "D2", "D3", "D4", "K1", ""])
        self.draft()
        path = self.ctx.path("keypoint-check", f"P03_{OPUS}")
        path.parent.mkdir(parents=True)
        checks = [{"id": f"{i}.", "verdict": "sound", "quote": "", "page": 0, "why": ""} for i in range(1, 13)]
        path.write_text(json.dumps({"status": "ok", "text": json.dumps({"checks": checks})}))
        ids = [f"D{i}" for i in range(1, 13)]
        rows, state = ev.checker_answer(self.ctx, "P03", OPUS, ids)
        self.assertEqual(state, "ok")
        self.assertEqual(sorted(rows), sorted(ids))
        checks[0]["id"] = "2."  # but two verdicts for one point still make the answer useless
        path.write_text(json.dumps({"status": "ok", "text": json.dumps({"checks": checks})}))
        self.assertIsNone(ev.checker_answer(self.ctx, "P03", OPUS, ids)[0])

    def test_each_of_the_two_models_checks_a_list_of_the_three_once(self):
        self.draft()
        drafted = len(self.client.requests)
        self.assertEqual(ev.remaining_calls(self.ctx, ["keypoint-check"], self.PAPERS, [1]), {"keypoint-check": 2})
        self.assertEqual(ev.stage_keypoint_check(self.ctx, self.PAPERS), [])
        self.assertEqual(sorted(request["model"] for request in self.seen), sorted([OPUS, FABLE]))
        for request in self.seen:
            document, text = request["messages"][0]["content"]
            self.assertEqual(document, ev.document_block(ev.pdf_b64(self.ctx.pdfs["P03"])))
            self.assertTrue(text["text"].startswith("Check every point.\n\n<points>\nD1. point 1\n"))
            self.assertIn("D12. point 12", text["text"])
            self.assertNotIn("sixty patients", text["text"])  # the drafter's quote stays out
        files = sorted(path.name for path in (self.ctx.work_dir / "calls" / "keypoint-check").glob("*.json"))
        self.assertEqual(files, sorted(f"P03_{model}.json" for model in (OPUS, FABLE)))
        self.assertEqual(ev.remaining_calls(self.ctx, ["keypoint-check"], self.PAPERS, [1]), {"keypoint-check": 0})
        ev.stage_keypoint_check(self.ctx, self.PAPERS)  # a second start finds both answers on file
        self.assertEqual(len(self.client.requests), drafted + 2)
        records = [json.loads(path.read_text()) for path in self.ctx.work_dir.rglob("calls/*/*.json")]
        self.assertAlmostEqual(self.ctx.ledger.spent(), sum(record["cost_usd"] for record in records), places=4)
        self.assertEqual(len(ev.measured_costs(self.ctx.work_dir)["keypoint-check"]), 2)

    def test_no_check_is_paid_for_a_list_with_no_draft(self):
        with self.assertRaises(SystemExit) as stop:
            ev.stage_keypoint_check(self.ctx, ["P03"])
        self.assertIn("P03", str(stop.exception))
        self.assertEqual(self.client.requests, [])

    def test_a_list_outside_the_three_gets_no_check_and_is_frozen_as_before(self):
        self.draft()
        drafted = len(self.client.requests)
        self.assertEqual(ev.stage_keypoint_check(self.ctx, ["P04"]), [])
        self.assertEqual(len(self.client.requests), drafted)
        ev.freeze(self.ctx, ["P04"])
        self.assertNotIn("model_check", self.frozen("P04"))

    def test_a_list_of_the_three_is_not_frozen_before_both_models_answered(self):
        self.draft()
        for papers in (self.PAPERS, list(reversed(self.PAPERS))):
            with self.assertRaises(SystemExit) as stop:
                ev.freeze(self.ctx, papers)
            self.assertIn("model check", str(stop.exception))
            self.assertFalse((self.ctx.keypoints_dir / "P03.json").exists())
            self.assertFalse((self.ctx.keypoints_dir / "P04.json").exists())  # nothing was changed

    def test_points_that_both_models_call_sound_need_no_ruling(self):
        self.draft()
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        ev.freeze(self.ctx, ["P03"])
        self.assertEqual(len(self.frozen("P03")["key_points"]), 10)
        self.assertEqual(self.frozen("P03")["model_check"],
                         {"checked_by": [OPUS, FABLE], "marked": 0, "kept_by_the_owner": 0, "dropped_by_the_owner": 0})

    def test_a_point_that_one_model_marks_waits_for_the_owner(self):
        self.draft(marks={(OPUS, "D2"): "wrong"})
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        with self.assertRaises(SystemExit) as stop:
            ev.freeze(self.ctx, ["P03"])
        self.assertIn("D2", str(stop.exception))
        self.assertIn("ruling", str(stop.exception))
        self.assertFalse((self.ctx.keypoints_dir / "P03.json").exists())
        entries = self.checks("P03")
        entries[1] = {"keep": False, "note": "", "owner": "drop"}
        self.write_checks("P03", entries)
        ev.freeze(self.ctx, ["P03"])
        self.assertEqual([key["point"] for key in self.frozen("P03")["key_points"]][:2], ["point 1", "point 3"])
        self.assertEqual(self.frozen("P03")["model_check"],
                         {"checked_by": [OPUS, FABLE], "marked": 1, "kept_by_the_owner": 0, "dropped_by_the_owner": 1})

    def test_the_owner_can_keep_a_marked_point(self):
        self.draft(marks={(FABLE, "D5"): "unfair"})
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        entries = self.checks("P03")
        entries[4]["owner"] = "keep"
        self.write_checks("P03", entries)
        ev.freeze(self.ctx, ["P03"])
        self.assertIn("point 5", [key["point"] for key in self.frozen("P03")["key_points"]])
        self.assertEqual(self.frozen("P03")["model_check"]["kept_by_the_owner"], 1)

    def test_a_ruling_and_the_keep_mark_must_agree(self):
        self.draft(marks={(OPUS, "D2"): "wrong"})
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        entries = self.checks("P03")
        for ruling in ("drop", "maybe"):  # keep is still true; and "maybe" is no ruling
            entries[1]["owner"] = ruling
            self.write_checks("P03", entries)
            with self.assertRaises(SystemExit) as stop:
                ev.freeze(self.ctx, ["P03"])
            self.assertIn("D2", str(stop.exception))
        entries[1] = {"keep": True, "note": ""}
        entries[6] = {"keep": True, "note": "", "owner": "drop"}  # a ruling on a point that no model marked
        self.write_checks("P03", entries)
        with self.assertRaises(SystemExit) as stop:
            ev.freeze(self.ctx, ["P03"])
        self.assertIn("D7", str(stop.exception))
        self.assertFalse((self.ctx.keypoints_dir / "P03.json").exists())

    def test_an_answer_that_cannot_be_used_sends_every_point_to_the_owner(self):
        self.draft(broken=FABLE)
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        report = ev.keypoint_check_report(self.ctx, ["P03"])["P03"]
        self.assertEqual(report["answers"][OPUS], "ok")
        self.assertIn("truncated", report["answers"][FABLE])
        self.assertEqual(report["open"], [f"D{i}" for i in range(1, 13)])
        with self.assertRaises(SystemExit):
            ev.freeze(self.ctx, ["P03"])
        self.write_checks("P03", [{"keep": True, "note": "", "owner": "keep"} for _ in range(12)])
        ev.freeze(self.ctx, ["P03"])
        self.assertEqual(self.frozen("P03")["model_check"]["marked"], 12)
        self.assertEqual(self.frozen("P03")["model_check"]["kept_by_the_owner"], 12)

    def test_the_report_shows_what_each_model_said_about_a_marked_point(self):
        self.draft(marks={(OPUS, "D2"): "wrong"})
        before = ev.keypoint_check_report(self.ctx, self.PAPERS)
        self.assertEqual(list(before), ["P03"])
        self.assertEqual(before["P03"]["answers"], {OPUS: "not on file", FABLE: "not on file"})
        self.assertFalse(before["P03"]["ready"])
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        row = ev.keypoint_check_report(self.ctx, self.PAPERS)["P03"]
        self.assertEqual((row["marked"], row["open"], row["ready"]), (["D2"], ["D2"], False))
        point = row["points"][1]
        self.assertEqual((point["id"], point["point"], point["needs_ruling"]), ("D2", "point 2", True))
        self.assertEqual(point["verdicts"][OPUS]["verdict"], "wrong")
        self.assertEqual(point["verdicts"][OPUS]["why"], f"{OPUS} on D2")
        self.assertEqual(point["verdicts"][FABLE]["verdict"], "sound")
        self.assertIs(point["verdicts"][OPUS]["quote_found"], True)  # the checker's quote is in the paper text
        self.assertFalse(row["points"][0]["needs_ruling"])
        entries = self.checks("P03")
        entries[1] = {"keep": False, "note": "", "owner": "drop"}
        self.write_checks("P03", entries)
        row = ev.keypoint_check_report(self.ctx, self.PAPERS)["P03"]
        self.assertEqual((row["marked"], row["open"], row["ready"]), (["D2"], [], True))

    def test_a_quote_that_is_not_in_the_paper_is_shown_as_not_found(self):
        self.draft()
        ev.stage_keypoint_check(self.ctx, self.PAPERS)
        self.ctx.pdf_text = lambda path: "Another text."
        row = ev.keypoint_check_report(self.ctx, ["P03"])["P03"]
        self.assertIs(row["points"][0]["verdicts"][OPUS]["quote_found"], False)
        del self.ctx.pdfs["P03"]  # with no paper file at hand the quotes are not checked
        row = ev.keypoint_check_report(self.ctx, ["P03"])["P03"]
        self.assertIsNone(row["points"][0]["verdicts"][OPUS]["quote_found"])


class KeyPointCheckCliTests(unittest.TestCase):
    """The model check of the key points as it is typed."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.work = self.root / "work"
        self.work.mkdir()
        pdfs = {}
        for paper in ("P03", "P04"):
            pdfs[paper] = str(self.root / f"{paper}.pdf")
            Path(pdfs[paper]).write_bytes(b"%PDF-1.4 fake " + paper.encode())
        self.pdf_map = self.root / "papers.local.json"
        self.pdf_map.write_text(json.dumps(pdfs))
        self.seen = []
        self.client = FakeClient(responder=checking_model({(OPUS, "D2"): "wrong"}, seen=self.seen))
        stand_in = SimpleNamespace(Anthropic=lambda **kwargs: self.client, __version__="test")
        for patch in (mock.patch.dict(sys.modules, {"anthropic": stand_in}),
                      mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "not-a-real-key"}),
                      mock.patch.object(ev, "default_pdf_text", lambda path: "It enrolled sixty patients in two groups."),
                      mock.patch.object(ev.time, "sleep", lambda seconds: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.common = ["--work-dir", str(self.work), "--run-name", "keypoints", "--papers", "P03,P04",
                       "--keypoints-dir", str(self.root / "frozen")]
        self.paid = ["--pdf-map", str(self.pdf_map)]

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ev.main(list(args) + self.common)
        return code, out.getvalue()

    def write_checks(self, paper, entries):
        (self.work / "keypoints" / f"{paper}.check.json").write_text(json.dumps({"checks": entries}))

    def test_the_check_runs_is_reported_and_gates_the_freeze(self):
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        for paper in ("P03", "P04"):
            self.write_checks(paper, [{"keep": True, "note": ""} for _ in range(12)])
        code, text = self.cli("keypoint-check-report", *self.paid)
        self.assertEqual(code, 1)
        self.assertIn("not on file", text)
        with self.assertRaises(SystemExit):
            self.cli("freeze")
        code, text = self.cli("run", "--stages", "keypoint-check", *self.paid, "--workers", "2")
        self.assertEqual(code, 0)
        self.assertIn("Stage keypoint-check:", text)
        self.assertEqual(sorted(request["model"] for request in self.seen), sorted([OPUS, FABLE]))
        code, text = self.cli("keypoint-check-report", *self.paid)
        self.assertEqual(code, 1)
        for needle in ("P03", "D2", "wrong", "point 2", f"{OPUS} on D2", "no ruling yet"):
            self.assertIn(needle, text)
        self.assertNotIn("D3", text)  # only the points that need a ruling are listed
        self.assertNotIn("P04", text)
        with self.assertRaises(SystemExit) as stop:
            self.cli("freeze")
        self.assertIn("D2", str(stop.exception))
        entries = [{"keep": True, "note": ""} for _ in range(12)]
        entries[1] = {"keep": False, "note": "", "owner": "drop"}
        self.write_checks("P03", entries)
        code, text = self.cli("keypoint-check-report", *self.paid)
        self.assertEqual(code, 0)
        self.assertIn("owner: drop", text)
        code, text = self.cli("freeze")
        self.assertEqual(code, 0)
        self.assertIn("P03: 10 key points kept, 11 of 12 drafted points passed the check", text)
        self.assertIn("P03: checked by two models, 1 point marked: the owner kept 0 and dropped 1", text)
        code, text = self.cli("report", "--runs", "1")
        self.assertEqual(code, 0)
        self.assertIn("Key points of P03: checked by two models, 1 point marked: the owner kept 0 and dropped 1", text)
        results = json.loads((self.work / "runs" / "keypoints" / "results.json").read_text())
        self.assertEqual(results["key_point_checks"]["P03"]["dropped_by_the_owner"], 1)
        self.assertNotIn("P04", results["key_point_checks"])

    def test_the_check_cannot_go_on_with_another_prompt(self):
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        self.assertEqual(self.cli("run", "--stages", "keypoint-check", *self.paid)[0], 0)
        made = len(self.client.requests)
        prompts = ev.load_prompts(ev.HERE / "prompts")
        changed = {**prompts, "keypoint_check": prompts["keypoint_check"] + " Be mild."}
        with mock.patch.object(ev, "load_prompts", lambda folder: changed):
            with self.assertRaises(SystemExit) as stop:
                self.cli("run", "--stages", "keypoint-check", *self.paid)
        self.assertIn("prompt keypoint_check", str(stop.exception))
        self.assertEqual(len(self.client.requests), made)

    def test_the_check_is_planned_before_it_is_paid(self):
        self.assertEqual(self.cli("run", "--stages", "keypoints", *self.paid)[0], 0)
        code, text = self.cli("run", "--stages", "keypoint-check", *self.paid)
        self.assertEqual(code, 0)
        self.assertIn("No measured cost yet for: keypoint-check", text)
        manifest = read_lines(self.work / "manifest.jsonl")[-1]
        self.assertEqual(manifest["stages"], ["keypoint-check"])
        self.assertEqual(manifest["settings"]["keypoint-check"]["models"], [OPUS, FABLE])
        self.assertIn("keypoint_check", manifest["prompts_sha256"])

    def test_the_self_test_names_the_three_lists_and_fails_when_they_are_not_the_seed_ones(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ev.main(["selftest"])
        self.assertEqual(code, 0)
        self.assertIn("checked by two models", out.getvalue())
        self.assertIn("P03, P05, P07", out.getvalue())
        self.assertIn("and 6 key-point checks", out.getvalue())
        worst = float(re.search(r"would cost about (\d+) USD", out.getvalue()).group(1))
        with mock.patch.object(ev, "KEYPOINT_CHECKERS", ()), contextlib.redirect_stdout(io.StringIO()) as less:
            ev.main(["selftest"])
        self.assertGreater(worst, float(re.search(r"would cost about (\d+) USD", less.getvalue()).group(1)))
        with mock.patch.object(ev, "MODEL_CHECKED_PAPERS", ("P01", "P03", "P05")):
            with contextlib.redirect_stdout(io.StringIO()):
                code = ev.main(["selftest"])
        self.assertEqual(code, 1)


class FileTests(unittest.TestCase):
    def test_the_prompts_exist_and_do_not_name_what_is_tested(self):
        prompts = ev.load_prompts(HERE / "prompts")
        self.assertEqual(sorted(prompts), ["flatten", "judge", "keypoint_check", "keypoints", "review_request"])
        self.assertIn("{review}", prompts["flatten"])
        for name in prompts:
            low = prompts[name].lower()
            for word in ("skill", "research critic", "opus", "fable", "claude", "anthropic", "system prompt"):
                self.assertNotIn(word, low, f"{name} names {word}")

    def test_the_check_prompt_names_every_verdict_and_nothing_about_the_test(self):
        prompt = ev.load_prompts(HERE / "prompts")["keypoint_check"]
        for verdict in ev.VERDICTS:
            self.assertIn(f'"{verdict}"', prompt)
        for word in ("review", "judge", "pilot", "owner", "drafted by"):
            self.assertNotIn(word, prompt.lower())

    def test_the_readme_says_who_checks_the_three_lists(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn("prompts/keypoint_check.md", readme)
        self.assertIn("keypoint-check", readme)
        self.assertNotIn("checks the lists of 3 papers himself", readme)
        self.assertIn("10 key-point calls, 6 key-point checks, 60 reviews", readme)

    def test_the_paper_list_has_ten_papers_and_no_local_path(self):
        papers = json.loads((HERE / "papers.json").read_text())["papers"]
        self.assertEqual([p["id"] for p in papers], [f"P{n:02d}" for n in range(1, 11)])
        self.assertEqual(len({p["doi"] for p in papers}), 10)
        self.assertEqual(sum(p["pages"] for p in papers), 102)
        for paper in papers:
            self.assertTrue(paper["doi"].startswith("10."))
            self.assertEqual(sorted(paper), ["design", "doi", "first_author", "id", "journal", "pages", "title", "year"])

    def test_nothing_private_is_in_this_folder(self):
        marks = ["/" + "Users/", "op:" + "//", "sk-" + "ant", "Down" + "loads"]
        for path in sorted(HERE.rglob("*")):
            if path.is_file() and path.suffix in {".py", ".md", ".json", ".txt"} and "local" not in path.parts:
                text = path.read_text(encoding="utf-8")
                for mark in marks:
                    self.assertNotIn(mark, text, f"{path.name} holds {mark}")
                self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text), f"{path.name} holds an email address")

    def test_the_readme_states_the_same_numbers_as_the_program(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for needle in (OPUS, FABLE, f"seed {ev.SEED}", "120 USD", "sign test"):
            self.assertIn(needle, readme)

    def test_every_paper_of_the_plan_has_both_orders_among_its_runs(self):
        ids = [paper["id"] for paper in ev.load_papers()]
        table = ev.order_table(ids)
        for paper in ids:
            firsts = [table[(paper, run)][0] for run in range(1, ev.N_RUNS + 1)]
            self.assertIn(firsts.count("with"), (1, 2), paper)
        for run in range(1, ev.N_RUNS + 1):
            self.assertEqual(sum(table[(paper, run)][0] == "with" for paper in ids), 5)
        self.assertIn("Every paper has both orders among its 3 runs", (HERE / "README.md").read_text(encoding="utf-8"))

    def test_the_readme_names_the_papers_for_the_human_checks(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        ids = [paper["id"] for paper in json.loads((HERE / "papers.json").read_text())["papers"]]
        for first, second, third in ev.human_check_papers(ids):
            self.assertIn(f"{first}, {second} and {third}", readme)


class SmallTests(unittest.TestCase):
    def test_the_planned_number_of_calls(self):
        self.assertEqual(ev.planned_calls(10, 3), {"keypoints": 10, "review": 60, "flatten": 60, "judge": 30})

    def test_the_damaged_list_for_the_judge_check(self):
        findings = ["The trial enrolled 60 patients.", "Follow-up was 12 months.", "No blinding is described.",
                    "Funding came from the maker.", "Dropouts were 8 of 60.", "The outcome was bone level."]
        damaged, changed = ev.corrupt_list(findings)
        self.assertEqual(len(damaged), 4)  # the first third is dropped
        self.assertNotIn(findings[0], damaged)
        self.assertEqual(damaged, ev.corrupt_list(findings)[0])  # the same damage every time
        self.assertTrue(changed)
        for i in changed:
            self.assertNotIn(damaged[i], findings)

    def test_the_papers_for_the_human_checks_are_fixed_and_leave_out_the_pilot_papers(self):
        ids = [f"P{n:02d}" for n in range(1, 11)]
        checked, read = ev.human_check_papers(ids)
        self.assertEqual((checked, read), ev.human_check_papers(list(reversed(ids))))
        for picked in (checked, read):
            self.assertEqual(picked, sorted(set(picked)))
            self.assertEqual(len(picked), 3)
            self.assertFalse(set(picked) & set(ev.PILOT_PAPERS))
        self.assertFalse(set(checked) & set(read))  # six papers get a human look, not three twice

    def test_the_privacy_check_finds_a_term_in_any_case(self):
        self.assertEqual(ev.privacy_hits("Downloaded by SOME Library on 3 May", ["some library", "nobody"]), ["some library"])
        self.assertEqual(ev.privacy_hits("clean text", ["some library"]), [])

    def test_the_text_of_an_answer_leaves_out_the_thinking(self):
        self.assertEqual(ev.message_text(fake_message("only this")), "only this")


if __name__ == "__main__":
    unittest.main(verbosity=1)
