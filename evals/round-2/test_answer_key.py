#!/usr/bin/env python3
"""Offline tests for answer_key.py. The reports and flaws below are made up."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import answer_key  # noqa: E402

REPORTS = [
    {"reviewers": ["Rita Reviewer"], "date": "07 May 2025", "doi": "10.5256/f1000research.1.r1",
     "text": "Dear authors,\nThe method of randomization is not described, and allocation\nconcealment is not "
             "mentioned at all.\nThe sample size of 20 per group has no “power calculation” behind it.\n"
             "Table 2 reports p = 0.000, which is not a valid p value."},
    {"reviewers": ["Omar Second"], "date": "12 Apr 2025", "doi": "10.5256/f1000research.1.r2",
     "text": "The outcome assessor was not blinded to the group.\nThe conclusion that the rinse prevents mucositis "
             "goes beyond a two-week follow-up.\nPlease improve the English."},
]


def flaw(text, kind, *quotes):
    return {"flaw": text, "type": kind, "quotes": [{"report": report, "sentence": sentence} for report, sentence in quotes]}


DRAFT = [
    flaw("The randomization method and allocation concealment are not described.", "bias",
         (1, "The method of randomization is not described, and allocation concealment is not mentioned at all.")),
    flaw("The sample size has no power calculation.", "sample_size",
         (1, 'The sample size of 20 per group has no "power calculation" behind it.')),
    flaw("A p value is reported as 0.000.", "statistics", (1, "Table 2 reports p = 0.000, which is not a valid p value.")),
    flaw("The outcome assessor was not blinded.", "bias", (2, "The outcome assessor was not blinded to the group.")),
    flaw("The conclusion goes beyond the two-week follow-up.", "conclusions",
         (2, "The conclusion that the rinse prevents mucositis goes beyond a two-week follow-up.")),
    flaw("The English needs work.", "design", (2, "Please improve the English.")),
]


def checks(*verdicts):
    return [{"id": f"D{i}", "verdict": verdict, "quote": "", "page": 0, "why": f"reason {i}"}
            for i, verdict in enumerate(verdicts, 1)]


SOUND = checks("sound", "sound", "sound", "sound", "sound", "not_a_flaw")
HAND = [{"keep": True, "why": ""}] * 5 + [{"keep": False, "why": ""}]
WHO = {"drafted_by": "claude-fable-5-2", "checked_by": "claude-opus-5-5"}


class QuoteTests(unittest.TestCase):
    def setUp(self):
        self.marked = answer_key.mark_draft(DRAFT, REPORTS)

    def test_a_quote_is_found_despite_line_breaks_and_curly_quotes(self):
        self.assertTrue(self.marked[0]["quotes"][0]["quote_found"])
        self.assertTrue(self.marked[1]["quotes"][0]["quote_found"])

    def test_a_quote_under_the_wrong_report_number_is_not_found(self):
        wrong = [flaw("x", "bias", (2, "The method of randomization is not described, and allocation concealment "
                                       "is not mentioned at all."))]
        self.assertFalse(answer_key.mark_draft(wrong, REPORTS)[0]["quotes"][0]["quote_found"])

    def test_a_report_number_that_does_not_exist_is_not_found(self):
        for number in (0, 3, -1):
            wrong = [flaw("x", "bias", (number, "The outcome assessor was not blinded to the group."))]
            self.assertFalse(answer_key.mark_draft(wrong, REPORTS)[0]["quotes"][0]["quote_found"])

    def test_a_reworded_quote_is_not_found(self):
        reworded = [flaw("x", "bias", (2, "The outcome assessor was not masked to the study group."))]
        self.assertFalse(answer_key.mark_draft(reworded, REPORTS)[0]["quotes"][0]["quote_found"])

    def test_a_very_short_quote_is_not_found(self):
        short = [flaw("x", "bias", (2, "was not blinded"))]
        self.assertFalse(answer_key.mark_draft(short, REPORTS)[0]["quotes"][0]["quote_found"])

    def test_marking_does_not_change_the_draft(self):
        self.assertNotIn("quote_found", DRAFT[0]["quotes"][0])


class BlockTests(unittest.TestCase):
    def test_the_reports_go_to_the_drafter_without_names_dates_or_links(self):
        block = answer_key.reports_block(REPORTS)
        self.assertIn("<report_1>\nDear authors,", block)
        self.assertIn("</report_1>\n\n<report_2>\nThe outcome assessor", block)
        for outside in ("Rita", "Omar", "2025", "10.5256"):
            self.assertNotIn(outside, block)

    def test_the_checker_gets_each_line_with_the_reviewer_s_words(self):
        block = answer_key.draft_block(DRAFT[:2])
        self.assertEqual(block, (
            "<candidate_flaws>\n"
            "D1. The randomization method and allocation concealment are not described.\n"
            '    Reviewer 1 wrote: "The method of randomization is not described, and allocation concealment is not '
            'mentioned at all."\n'
            "D2. The sample size has no power calculation.\n"
            '    Reviewer 1 wrote: "The sample size of 20 per group has no "power calculation" behind it."\n'
            "</candidate_flaws>"))

    def test_the_judge_gets_the_key_as_numbered_sentences_only(self):
        key = [{"id": "K1", "flaw": "No power  calculation.", "type": "sample_size", "quotes": []},
               {"id": "K2", "flaw": "Assessor not blinded.", "type": "bias", "quotes": []}]
        self.assertEqual(answer_key.key_block(key),
                         "<key_flaws>\nK1. No power calculation.\nK2. Assessor not blinded.\n</key_flaws>")


class RequestTests(unittest.TestCase):
    def test_the_drafter_sees_the_reports_and_no_paper(self):
        request = answer_key.key_draft_request(REPORTS, "INSTRUCTIONS")
        self.assertEqual(request["model"], "claude-fable-5-2")
        content = request["messages"][0]["content"]
        self.assertIsInstance(content, str)
        self.assertTrue(content.startswith("INSTRUCTIONS\n\n<report_1>"))
        self.assertEqual(request["output_config"]["format"]["schema"], answer_key.KEY_DRAFT_SCHEMA)
        self.assertEqual(request["output_config"]["effort"], "high")
        self.assertNotIn("system", request)
        self.assertNotIn("tools", request)

    def test_the_checker_sees_the_paper_and_the_lines(self):
        request = answer_key.key_check_request("QUJD", DRAFT, "CHECK THESE")
        self.assertEqual(request["model"], "claude-opus-5-5")
        document, text = request["messages"][0]["content"]
        self.assertEqual(document["source"]["data"], "QUJD")
        self.assertTrue(text["text"].startswith("CHECK THESE\n\n<candidate_flaws>\nD1. "))
        self.assertEqual(request["output_config"]["format"]["schema"], answer_key.KEY_CHECK_SCHEMA)

    def test_the_formats_name_the_allowed_words(self):
        item = answer_key.KEY_DRAFT_SCHEMA["properties"]["flaws"]["items"]["properties"]
        self.assertEqual(item["type"]["enum"], list(answer_key.FLAW_TYPES))
        row = answer_key.KEY_CHECK_SCHEMA["properties"]["checks"]["items"]["properties"]
        self.assertEqual(row["verdict"]["enum"], ["sound", "wrong", "not_checkable", "not_a_flaw"])


class AnswerShapeTests(unittest.TestCase):
    def test_a_good_draft_has_no_problem(self):
        self.assertEqual(answer_key.draft_problems({"flaws": DRAFT}), [])

    def test_draft_problems_are_named(self):
        self.assertEqual(answer_key.draft_problems({}), ["the list of flaws is missing"])
        bad = [flaw("", "bias", (1, "x")), flaw("y", "style", (1, "x")), {"flaw": "z", "type": "bias", "quotes": []}]
        problems = answer_key.draft_problems({"flaws": bad})
        self.assertEqual(len(problems), 3)
        self.assertIn("D1", problems[0])
        self.assertIn("style", problems[1])
        self.assertIn("no sentence", problems[2])

    def test_a_check_must_judge_every_line_once(self):
        ids = ["D1", "D2", "D3"]
        self.assertEqual(answer_key.check_problems({"checks": checks("sound", "wrong", "not_checkable")}, ids), [])
        self.assertTrue(answer_key.check_problems({"checks": checks("sound", "sound")}, ids))
        self.assertTrue(answer_key.check_problems({"checks": checks("sound", "sound", "fine")}, ids))
        self.assertEqual(answer_key.check_problems({"nothing": 1}, ids), ["the list of checks is missing"])

    def test_a_check_may_write_the_id_in_another_way(self):
        rows = [{"id": "d1.", "verdict": "sound"}, {"id": "2", "verdict": "sound"}]
        self.assertEqual(answer_key.check_problems({"checks": rows}, ["D1", "D2"]), [])


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.marked = answer_key.mark_draft(DRAFT, REPORTS)

    def freeze(self, draft=None, check=SOUND, hand=HAND, **more):
        return answer_key.freeze_key("R02", self.marked if draft is None else draft, check, hand, **WHO, **more)

    def test_the_frozen_key_numbers_the_kept_lines_in_draft_order(self):
        key = self.freeze()
        self.assertEqual([item["id"] for item in key["key_flaws"]], ["K1", "K2", "K3", "K4", "K5"])
        self.assertEqual([item["flaw"] for item in key["key_flaws"]], [item["flaw"] for item in DRAFT[:5]])
        self.assertEqual(key["key_flaws"][1]["type"], "sample_size")
        self.assertEqual((key["paper"], key["candidates"], key["kept"]), ("R02", 6, 5))
        self.assertEqual((key["drafted_by"], key["checked_by"]), ("claude-fable-5-2", "claude-opus-5-5"))

    def test_a_kept_line_carries_the_reviewer_s_sentence_and_no_working_marks(self):
        quote = self.freeze()["key_flaws"][3]["quotes"]
        self.assertEqual(quote, [{"report": 2, "sentence": "The outcome assessor was not blinded to the group."}])

    def test_a_dropped_line_is_listed_with_the_reason(self):
        self.assertEqual(self.freeze()["dropped"],
                         [{"flaw": "The English needs work.", "why": "model check: not_a_flaw (reason 6)"}])

    def test_the_reports_are_credited(self):
        key = self.freeze(report_dois=[report["doi"] for report in REPORTS])
        self.assertEqual(key["reports"], [{"report": 1, "doi": "10.5256/f1000research.1.r1"},
                                          {"report": 2, "doi": "10.5256/f1000research.1.r2"}])

    def test_a_line_with_a_reworded_quote_cannot_be_frozen(self):
        draft = [dict(item) for item in DRAFT]
        draft[3] = flaw("The outcome assessor was not blinded.", "bias",
                        (2, "The outcome assessor was not masked to the study group."))
        with self.assertRaisesRegex(ValueError, "D4"):
            self.freeze(draft=answer_key.mark_draft(draft, REPORTS))

    def test_a_line_that_was_never_marked_cannot_be_frozen(self):
        with self.assertRaisesRegex(ValueError, "D1"):
            self.freeze(draft=DRAFT)

    def test_only_the_quotes_that_were_found_go_into_the_key(self):
        draft = [dict(item) for item in DRAFT]
        draft[3] = flaw("The outcome assessor was not blinded.", "bias",
                        (2, "The outcome assessor was not masked to the study group."),
                        (2, "The outcome assessor was not blinded to the group."))
        key = self.freeze(draft=answer_key.mark_draft(draft, REPORTS))
        self.assertEqual(key["key_flaws"][3]["quotes"],
                         [{"report": 2, "sentence": "The outcome assessor was not blinded to the group."}])

    def test_keeping_a_line_the_model_check_did_not_call_sound_needs_a_reason(self):
        check = checks("sound", "wrong", "sound", "sound", "sound", "not_a_flaw")
        with self.assertRaisesRegex(ValueError, "D2"):
            self.freeze(check=check)
        hand = list(HAND)
        hand[1] = {"keep": True, "why": "The paper gives n = 20 per group and no calculation; the checker misread page 3."}
        self.assertEqual(self.freeze(check=check, hand=hand)["kept"], 5)

    def test_dropping_a_line_the_model_check_called_sound_needs_a_reason(self):
        check = checks("sound", "sound", "sound", "sound", "sound", "sound")
        with self.assertRaisesRegex(ValueError, "D6"):
            self.freeze(check=check)
        hand = HAND[:5] + [{"keep": False, "why": "Language is out of scope."}]
        self.assertEqual(self.freeze(check=check, hand=hand)["dropped"],
                         [{"flaw": "The English needs work.", "why": "Language is out of scope."}])

    def test_fewer_than_five_kept_lines_is_refused(self):
        hand = HAND[:4] + [{"keep": False, "why": "Too vague to grade."}, HAND[5]]
        with self.assertRaisesRegex(ValueError, "at least 5"):
            self.freeze(hand=hand)

    def test_the_hand_check_must_cover_every_line(self):
        with self.assertRaisesRegex(ValueError, "6 drafted lines"):
            self.freeze(hand=HAND[:5])

    def test_the_model_check_must_cover_every_line(self):
        with self.assertRaises(ValueError):
            self.freeze(check=SOUND[:5])

    def test_lines_over_the_limit_are_left_out_and_listed(self):
        many = answer_key.mark_draft([DRAFT[0]] * 22, REPORTS)
        key = answer_key.freeze_key("R02", many, checks(*["sound"] * 22), [{"keep": True, "why": ""}] * 22, **WHO)
        self.assertEqual(key["kept"], 20)
        self.assertEqual(key["key_flaws"][-1]["id"], "K20")
        self.assertEqual([item["why"] for item in key["dropped"]], ["over the limit of 20 flaws"] * 2)


if __name__ == "__main__":
    unittest.main()
