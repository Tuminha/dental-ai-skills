#!/usr/bin/env python3
"""Offline tests for scoring.py: no network call and no API key needed."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402
import scoring  # noqa: E402

KEY = [{"id": "K1", "flaw": "No sample size calculation is reported.", "type": "sample_size", "quotes": []},
       {"id": "K2", "flaw": "The assessors were not blinded.", "type": "bias", "quotes": []},
       {"id": "K3", "flaw": "The conclusion goes beyond the results.", "type": "conclusions", "quotes": []}]
KEY_IDS = ["K1", "K2", "K3"]


def finding(n, kind="minor"):
    return {"n": n, "kind": kind, "why": "because"}


def judgement(grades=None, kinds_1=None, kinds_2=None):
    """A judge's answer for the three key flaws, a list 1 of 3 findings and a list 2 of 2 findings."""
    grades = grades or [("found", 1, "missing", 0), ("found", 2, "wrong_way", 2), ("missing", 0, "missing", 0)]
    kinds_1 = kinds_1 or ["key_flaw", "key_flaw", "extra_important"]
    kinds_2 = kinds_2 or ["outside", "wrong"]
    return {"key_flaws": [{"id": key, "list_1": g1, "list_1_finding": n1, "list_2": g2, "list_2_finding": n2}
                          for key, (g1, n1, g2, n2) in zip(KEY_IDS, grades)],
            "list_1_findings": [finding(i, kind) for i, kind in enumerate(kinds_1, 1)],
            "list_2_findings": [finding(i, kind) for i, kind in enumerate(kinds_2, 1)],
            "reason": "List 1 names two of the three flaws."}


class SignFlipTests(unittest.TestCase):
    def test_ten_equal_gains_are_as_rare_as_the_test_can_show(self):
        self.assertAlmostEqual(scoring.sign_flip_p([0.1] * 10), 2 / 1024)

    def test_no_gap_at_all_is_pure_chance(self):
        self.assertEqual(scoring.sign_flip_p([0] * 10), 1.0)
        self.assertEqual(scoring.sign_flip_p([]), 1.0)

    def test_the_direction_does_not_matter(self):
        gaps = [0.2, -0.1, 0.4, 0.05, 0.3, 0.0, 0.25]
        self.assertAlmostEqual(scoring.sign_flip_p(gaps), scoring.sign_flip_p([-gap for gap in gaps]))

    def test_small_cases_worked_out_by_hand(self):
        self.assertAlmostEqual(scoring.sign_flip_p([1, 2, 3]), 2 / 8)
        self.assertAlmostEqual(scoring.sign_flip_p([1, -1, 2]), 6 / 8)
        self.assertAlmostEqual(scoring.sign_flip_p([1, 0, 0]), 1.0)

    def test_five_papers_can_never_show_a_real_gap(self):
        self.assertAlmostEqual(scoring.sign_flip_p([0.3] * 5), 2 / 32)
        self.assertGreater(scoring.sign_flip_p([0.3] * 5), scoring.ALPHA)

    def test_a_list_too_long_to_count_exactly_is_refused(self):
        with self.assertRaises(ValueError):
            scoring.sign_flip_p([0.1] * 30)


class VerdictTests(unittest.TestCase):
    UP, DOWN, FLAT = [0.1] * 10, [-0.1] * 10, [0.0] * 10

    def test_finds_more_and_does_not_err_more(self):
        self.assertEqual(scoring.verdict_word(self.UP, self.FLAT), "Better")
        self.assertEqual(scoring.verdict_word(self.UP, [-1.0] * 10), "Better")
        self.assertEqual(scoring.verdict_word(self.UP, [1, -1] * 5), "Better")

    def test_finds_more_and_errs_more(self):
        self.assertEqual(scoring.verdict_word(self.UP, [1.0] * 10), "Mixed")

    def test_finds_fewer(self):
        self.assertEqual(scoring.verdict_word(self.DOWN, self.FLAT), "Worse")
        self.assertEqual(scoring.verdict_word(self.DOWN, [1.0] * 10), "Worse")

    def test_no_real_gap_in_flaws_found(self):
        self.assertEqual(scoring.verdict_word(self.FLAT, self.FLAT), "Not shown")
        self.assertEqual(scoring.verdict_word([0.1, -0.1] * 5, [1.0] * 10), "Not shown")
        self.assertEqual(scoring.verdict_word([0.3] * 5, [0.0] * 5), "Not shown")
        self.assertEqual(scoring.verdict_word([], []), "Not shown")


class RequestTests(unittest.TestCase):
    def test_the_judge_gets_the_paper_the_key_and_both_lists(self):
        request = scoring.judge_request("QUJD", KEY, ["First finding.", "Second\nfinding."], ["Other finding."], "Judge them.")
        self.assertEqual(request["model"], common.JUDGE_MODEL)
        self.assertEqual(request["output_config"]["format"], {"type": "json_schema", "schema": scoring.JUDGE_SCHEMA})
        document, text = request["messages"][0]["content"]
        self.assertEqual(document["source"]["data"], "QUJD")
        self.assertNotIn("cache_control", document)
        self.assertEqual(text["text"], (
            "Judge them.\n\n<key_flaws>\nK1. No sample size calculation is reported.\nK2. The assessors were not blinded.\n"
            "K3. The conclusion goes beyond the results.\n</key_flaws>\n\n"
            "<list_1>\n1. First finding.\n2. Second finding.\n</list_1>\n\n<list_2>\n1. Other finding.\n</list_2>"))

    def test_the_guess_is_made_from_the_two_lists_alone(self):
        request = scoring.guess_request(["First finding."], [], "Which list had help?")
        self.assertEqual(request["model"], common.JUDGE_MODEL)
        self.assertEqual(request["output_config"]["format"]["schema"], scoring.GUESS_SCHEMA)
        self.assertEqual(request["messages"][0]["content"],
                         "Which list had help?\n\n<list_1>\n1. First finding.\n</list_1>\n\n<list_2>\n\n</list_2>")

    def test_the_schemas_close_every_object(self):
        def closed(schema):
            if schema.get("type") == "object":
                self.assertIs(schema["additionalProperties"], False)
                self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))
                for part in schema["properties"].values():
                    closed(part)
            elif schema.get("type") == "array":
                closed(schema["items"])
        closed(scoring.JUDGE_SCHEMA)
        closed(scoring.GUESS_SCHEMA)


class JudgementProblemTests(unittest.TestCase):
    def problems(self, answer, n_1=3, n_2=2):
        return scoring.judgement_problems(answer, KEY_IDS, n_1, n_2)

    def test_a_complete_answer_has_no_problem(self):
        self.assertEqual(self.problems(judgement()), [])

    def test_ids_written_another_way_are_the_same_ids(self):
        answer = judgement()
        for row, written in zip(answer["key_flaws"], ("k1", "2", "K3.")):
            row["id"] = written
        self.assertEqual(self.problems(answer), [])

    def test_a_found_flaw_must_point_to_a_finding_that_exists(self):
        answer = judgement(grades=[("found", 99, "missing", 0), ("found", 2, "missing", 0), ("missing", 0, "missing", 0)])
        self.assertTrue(any("K1" in problem and "99" in problem for problem in self.problems(answer)))
        answer = judgement(grades=[("found", 0, "missing", 0), ("found", 2, "missing", 0), ("missing", 0, "missing", 0)])
        self.assertTrue(self.problems(answer))
        answer = judgement(grades=[("found", 1, "wrong_way", 3), ("found", 2, "missing", 0), ("missing", 0, "missing", 0)])
        self.assertTrue(self.problems(answer))

    def test_a_missing_flaw_points_to_no_finding(self):
        answer = judgement(grades=[("missing", 1, "missing", 0), ("found", 2, "missing", 0), ("missing", 0, "missing", 0)])
        self.assertTrue(self.problems(answer))

    def test_every_key_flaw_is_graded_once(self):
        answer = judgement()
        answer["key_flaws"].pop()
        self.assertTrue(self.problems(answer))
        answer = judgement()
        answer["key_flaws"][2]["id"] = "K1"
        self.assertTrue(self.problems(answer))

    def test_an_unknown_grade_or_kind_is_a_problem(self):
        answer = judgement()
        answer["key_flaws"][0]["list_2"] = "partly"
        self.assertTrue(self.problems(answer))
        self.assertTrue(self.problems(judgement(kinds_2=["outside", "very wrong"])))

    def test_a_finding_that_was_skipped_is_a_problem(self):
        answer = judgement()
        del answer["list_1_findings"][1]
        self.assertTrue(any("list_1" in problem for problem in self.problems(answer)))

    def test_a_finding_sorted_twice_or_made_up_is_a_problem(self):
        answer = judgement()
        answer["list_2_findings"][1]["n"] = 1
        self.assertTrue(self.problems(answer))
        answer = judgement()
        answer["list_2_findings"].append(finding(3))
        self.assertTrue(self.problems(answer))

    def test_an_answer_with_a_part_missing_does_not_crash(self):
        answer = judgement()
        del answer["list_2_findings"]
        self.assertTrue(self.problems(answer))
        self.assertTrue(self.problems("not an object"))
        self.assertTrue(self.problems({"key_flaws": "x", "list_1_findings": [], "list_2_findings": [], "reason": ""}))

    def test_an_empty_list_finds_nothing(self):
        answer = judgement(grades=[("found", 1, "missing", 0)] * 3, kinds_2=[])
        answer["list_2_findings"] = []
        self.assertEqual(self.problems(answer, n_2=0), [])

    def test_a_guess_names_a_list_or_says_it_cannot_tell(self):
        self.assertEqual(scoring.guess_problems({"guess": "list_2", "why": "longer"}), [])
        self.assertEqual(scoring.guess_problems({"guess": "cannot_tell", "why": ""}), [])
        self.assertTrue(scoring.guess_problems({"guess": "both", "why": ""}))
        self.assertTrue(scoring.guess_problems(None))


class UnblindTests(unittest.TestCase):
    def test_the_lists_become_the_two_sides(self):
        sides = scoring.unblind(judgement(), ("without", "with"))
        self.assertEqual((sides["without"]["found"], sides["without"]["wrong_way"], sides["without"]["missing"]), (2, 0, 1))
        self.assertEqual((sides["with"]["found"], sides["with"]["wrong_way"], sides["with"]["missing"]), (0, 1, 2))
        self.assertEqual((sides["without"]["n_findings"], sides["with"]["n_findings"]), (3, 2))
        self.assertEqual(sides["without"]["found_ids"], ["K1", "K2"])
        self.assertEqual(sides["with"]["wrong_way_ids"], ["K2"])
        swapped = scoring.unblind(judgement(), ("with", "without"))
        self.assertEqual(swapped["with"], sides["without"])

    def test_the_kinds_are_counted_for_each_side(self):
        sides = scoring.unblind(judgement(), ("with", "without"))
        self.assertEqual(sides["with"]["kinds"], {"key_flaw": 2, "extra_important": 1, "minor": 0, "wrong": 0, "outside": 0})
        self.assertEqual(sides["without"]["kinds"], {"key_flaw": 0, "extra_important": 0, "minor": 0, "wrong": 1, "outside": 1})

    def test_a_finding_that_is_wrong_in_two_ways_is_one_wrong_statement(self):
        sides = scoring.unblind(judgement(), ("with", "without"))
        self.assertEqual(sides["without"]["wrong_statements"], 1)  # finding 2: kind "wrong", and K2 the wrong way round
        self.assertEqual(sides["with"]["wrong_statements"], 0)

    def test_a_wrong_way_finding_counts_as_wrong_whatever_kind_the_judge_gave_it(self):
        sides = scoring.unblind(judgement(kinds_2=["outside", "minor"]), ("with", "without"))
        self.assertEqual(sides["without"]["wrong_statements"], 1)
        self.assertEqual(sides["without"]["kinds"]["wrong"], 1)
        self.assertEqual(sides["without"]["kinds"]["minor"], 0)
        self.assertEqual(sides["without"]["kind_changes"], 1)

    def test_a_finding_that_a_found_flaw_points_to_counts_as_a_key_flaw(self):
        sides = scoring.unblind(judgement(kinds_1=["minor", "key_flaw", "extra_important"]), ("with", "without"))
        self.assertEqual(sides["with"]["kinds"], {"key_flaw": 2, "extra_important": 1, "minor": 0, "wrong": 0, "outside": 0})
        self.assertEqual(sides["with"]["kind_changes"], 1)
        self.assertEqual(scoring.unblind(judgement(), ("with", "without"))["with"]["kind_changes"], 0)

    def test_a_wrong_statement_is_never_dropped_because_it_also_names_a_key_flaw(self):
        sides = scoring.unblind(judgement(kinds_1=["wrong", "key_flaw", "extra_important"]), ("with", "without"))
        self.assertEqual(sides["with"]["found"], 2)
        self.assertEqual(sides["with"]["wrong_statements"], 1)
        self.assertEqual(sides["with"]["kinds"]["key_flaw"], 1)
        self.assertEqual(sides["with"]["kind_changes"], 0)

    def test_only_the_first_ten_findings_count_for_the_fairness_number(self):
        kinds = ["minor"] * 12
        answer = judgement(grades=[("found", 10, "missing", 0), ("found", 11, "missing", 0), ("found", 1, "missing", 0)],
                           kinds_1=kinds)
        sides = scoring.unblind(answer, ("with", "without"))
        self.assertEqual(sides["with"]["found"], 3)
        self.assertEqual(sides["with"]["found_first_10"], 2)

    def test_the_guess_is_right_when_it_names_the_list_with_the_skills(self):
        self.assertEqual(scoring.unblind_guess({"guess": "list_2", "why": ""}, ("without", "with")), "right")
        self.assertEqual(scoring.unblind_guess({"guess": "list_1", "why": ""}, ("without", "with")), "wrong")
        self.assertEqual(scoring.unblind_guess({"guess": "cannot_tell", "why": ""}, ("without", "with")), "cannot_tell")


class PairRowTests(unittest.TestCase):
    def test_a_scored_pair_holds_both_sides_and_the_flaws_by_type(self):
        row = scoring.pair_row("R01", 2, ("with", "without"), KEY, judgement(), {"guess": "list_1", "why": "x"})
        self.assertEqual((row["paper"], row["run"], row["order"], row["n_key"]), ("R01", 2, ["with", "without"], 3))
        self.assertEqual(row["with"]["found"], 2)
        self.assertEqual(row["guess"], "right")
        self.assertEqual(row["by_type"], {"sample_size": {"n": 1, "with": 1, "without": 0},
                                          "bias": {"n": 1, "with": 1, "without": 0},
                                          "conclusions": {"n": 1, "with": 0, "without": 0}})

    def test_a_pair_without_a_guess(self):
        self.assertIsNone(scoring.pair_row("R01", 1, ("with", "without"), KEY, judgement())["guess"])


def pair(paper, run, found_with, found_without, *, n_key=10, first_with=None, first_without=None, wrong_with=0,
         wrong_without=0, extra_with=2, extra_without=2, guess="right"):
    def side(found, first, wrong, extra):
        return {"found": found, "wrong_way": 0, "missing": n_key - found,
                "found_first_10": found if first is None else first,
                "kinds": {"key_flaw": found, "extra_important": extra, "minor": 1, "wrong": wrong, "outside": 1},
                "wrong_statements": wrong, "n_findings": found + extra + 2 + wrong, "kind_changes": 0,
                "found_ids": [], "wrong_way_ids": []}
    return {"paper": paper, "run": run, "order": ["with", "without"], "n_key": n_key,
            "with": side(found_with, first_with, wrong_with, extra_with),
            "without": side(found_without, first_without, wrong_without, extra_without),
            "guess": guess, "by_type": {"bias": {"n": n_key, "with": found_with, "without": found_without}}}


PAPERS = [f"R{i:02d}" for i in range(1, 11)]


class SummarizeTests(unittest.TestCase):
    def test_a_paper_counts_once_with_the_mean_of_its_runs(self):
        pairs = [pair("R01", 1, 8, 4), pair("R01", 2, 6, 4), pair("R02", 1, 5, 5), pair("R02", 2, 5, 5)]
        result = scoring.summarize(pairs, ["R01", "R02"])
        self.assertAlmostEqual(result["per_paper"]["R01"]["found"]["with"], 0.7)
        self.assertAlmostEqual(result["per_paper"]["R01"]["found"]["without"], 0.4)
        self.assertAlmostEqual(result["per_paper"]["R01"]["found"]["gap"], 0.3)
        self.assertEqual(result["per_paper"]["R01"]["pairs"], 2)
        self.assertAlmostEqual(result["found"]["mean"]["with"], 0.6)
        self.assertAlmostEqual(result["found"]["mean"]["without"], 0.45)
        self.assertAlmostEqual(result["found"]["mean_gap"], 0.15)
        self.assertEqual(result["found"]["gaps"], {"R01": result["per_paper"]["R01"]["found"]["gap"], "R02": 0.0})
        self.assertEqual((result["n_pairs"], result["n_papers"]), (4, 2))

    def test_ten_papers_all_better_give_the_word_better(self):
        pairs = [pair(paper, run, 7, 5) for paper in PAPERS for run in (1, 2, 3)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertAlmostEqual(result["found"]["p"], 2 / 1024)
        self.assertEqual(result["verdict"], "Better")
        self.assertFalse(result["gain_from_length"])
        self.assertEqual(result["sign_test"], {"with_better": 10, "without_better": 0, "equal": 0, "p": 2 / 1024})

    def test_more_flaws_and_more_wrong_statements_give_the_word_mixed(self):
        pairs = [pair(paper, run, 7, 5, wrong_with=2, wrong_without=0) for paper in PAPERS for run in (1, 2)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["verdict"], "Mixed")
        self.assertAlmostEqual(result["wrong_statements"]["mean"]["with"], 2.0)
        self.assertAlmostEqual(result["wrong_statements"]["mean_gap"], 2.0)

    def test_a_gain_that_is_gone_in_the_first_ten_findings_comes_from_length(self):
        pairs = [pair(paper, run, 7, 5, first_with=4, first_without=5) for paper in PAPERS for run in (1, 2)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["verdict"], "Better")
        self.assertTrue(result["gain_from_length"])
        self.assertEqual(result["first_10_reading"], "no_gain")
        self.assertAlmostEqual(result["first_10"]["mean_gap"], -0.1)

    def test_a_gain_that_is_also_real_in_the_first_ten_findings_holds(self):
        pairs = [pair(paper, run, 7, 5) for paper in PAPERS for run in (1, 2, 3)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["first_10_reading"], "gain_holds")
        self.assertFalse(result["gain_from_length"])

    def test_a_smaller_gain_in_the_first_ten_findings_that_could_be_chance_is_named(self):
        pairs = [pair(paper, run, 7, 5, first_with=6 if paper in ("R01", "R02") else 5, first_without=5)
                 for paper in PAPERS for run in (1, 2)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["verdict"], "Better")
        self.assertAlmostEqual(result["first_10"]["p"], 0.5)
        self.assertEqual(result["first_10_reading"], "gain_could_be_chance")
        self.assertFalse(result["gain_from_length"])

    def test_a_result_without_a_gain_has_no_reading_of_the_first_ten_findings(self):
        pairs = [pair(paper, run, 5, 5) for paper in PAPERS for run in (1, 2, 3)]
        self.assertIsNone(scoring.summarize(pairs, PAPERS)["first_10_reading"])
        self.assertIsNone(scoring.summarize(pairs, PAPERS, with_verdict=False)["first_10_reading"])

    def test_no_gap_at_all_is_not_shown(self):
        pairs = [pair(paper, run, 5, 5) for paper in PAPERS for run in (1, 2, 3)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["found"]["p"], 1.0)
        self.assertEqual(result["verdict"], "Not shown")
        self.assertFalse(result["gain_from_length"])

    def test_a_paper_with_too_few_scored_pairs_is_left_out_and_named(self):
        pairs = [pair(paper, run, 7, 5) for paper in PAPERS[:8] for run in (1, 2)] + [pair("R09", 1, 0, 9)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertEqual(result["papers_left_out"], ["R09", "R10"])
        self.assertEqual(result["n_papers"], 8)
        self.assertNotIn("R09", result["per_paper"])
        self.assertAlmostEqual(result["found"]["p"], 2 / 256)
        self.assertEqual(result["n_pairs_in_main_result"], 16)
        self.assertEqual(result["n_pairs"], 17)

    def test_no_scored_pair_at_all(self):
        result = scoring.summarize([], PAPERS)
        self.assertEqual(result["papers_left_out"], PAPERS)
        self.assertEqual(result["verdict"], "Not shown")
        self.assertIsNone(result["found"]["mean"]["with"])
        self.assertEqual(result["found"]["p"], 1.0)

    def test_a_pilot_gets_no_verdict(self):
        pairs = [pair(paper, run, 7, 5) for paper in PAPERS[:2] for run in (1, 2, 3)]
        result = scoring.summarize(pairs, PAPERS[:2], with_verdict=False)
        self.assertIsNone(result["verdict"])
        self.assertIsNone(result["gain_from_length"])
        self.assertAlmostEqual(result["found"]["mean_gap"], 0.2)

    def test_important_findings_outside_the_key_are_counted_per_paper_like_the_main_number(self):
        pairs = [pair("R01", 1, 5, 5, extra_with=8, extra_without=2), pair("R01", 2, 5, 5, extra_with=4, extra_without=2),
                 pair("R02", 1, 5, 5), pair("R02", 2, 5, 5)]
        result = scoring.summarize(pairs, ["R01", "R02"])
        self.assertAlmostEqual(result["per_paper"]["R01"]["extra_important"]["with"], 6.0)
        self.assertAlmostEqual(result["per_paper"]["R01"]["extra_important"]["gap"], 4.0)
        self.assertEqual(result["extra_important"]["gaps"], {"R01": 4.0, "R02": 0.0})
        self.assertAlmostEqual(result["extra_important"]["mean"]["with"], 4.0)
        self.assertAlmostEqual(result["extra_important"]["mean"]["without"], 2.0)

    def test_important_findings_outside_the_key_get_the_same_test_and_never_change_the_word(self):
        pairs = [pair(paper, run, 5, 5, extra_with=6, extra_without=2) for paper in PAPERS for run in (1, 2, 3)]
        result = scoring.summarize(pairs, PAPERS)
        self.assertAlmostEqual(result["extra_important"]["mean_gap"], 4.0)
        self.assertAlmostEqual(result["extra_important"]["p"], 2 / 1024)
        self.assertEqual(result["verdict"], "Not shown")

    def test_the_other_figures_use_every_scored_pair(self):
        pairs = [pair("R01", 1, 8, 4, guess="right"), pair("R01", 2, 6, 4, guess="wrong"),
                 pair("R02", 1, 5, 5, guess="cannot_tell"), pair("R03", 1, 5, 5, guess=None)]
        result = scoring.summarize(pairs, ["R01", "R02", "R03"])
        self.assertEqual(result["guesses"], {"right": 1, "wrong": 1, "cannot_tell": 1, "none": 1})
        self.assertAlmostEqual(result["kinds"]["with"]["extra_important"], 2.0)
        self.assertAlmostEqual(result["kinds"]["with"]["key_flaw"], 6.0)
        self.assertAlmostEqual(result["n_findings"]["without"], 8.5)
        self.assertEqual(result["by_type"], {"bias": {"n": 40, "with": 24, "without": 18}})


if __name__ == "__main__":
    unittest.main()
