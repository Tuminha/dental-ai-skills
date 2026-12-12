#!/usr/bin/env python3
"""Offline tests for clean_paper.py. Every PDF here is made up in a temp folder; no real paper is used."""
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clean_paper  # noqa: E402

REVIEW_SENTENCE = ("The outcome assessor was not blinded and no flow diagram is shown, "
                   "which makes the trial hard to trust.")
REPORTS = [{"reviewers": ["Rita Reviewer"], "text": "Dear authors,\nShort note. " + REVIEW_SENTENCE + " Thank you."}]

PAGE_1 = [
    (60, 80, "A trial of cryotherapy [version 1; peer review: 1 approved,", 11),
    (60, 96, "1 not approved]", 11),
    (60, 140, "Abstract. Background: oral mucositis is common.", 10),
    (60, 160, "Methods: sixty patients were randomized.", 10),
    (400, 140, "Open Peer Review", 10),
    (400, 160, "Approval Status", 10),
    (400, 180, "1. Rita Reviewer, Some University", 8),
    (400, 200, "Any reports and responses or comments on the", 8),
    (400, 212, "article can be found at the end of the article.", 8),
    (60, 260, "Keywords: mucositis, cryotherapy", 10),
    (60, 700, "How to cite this article: Example A. A trial of cryotherapy [version 1; peer", 8),
    (60, 712, "review: 1 approved, 1 not approved]. F1000Research 2025, 14:999", 8),
]
PAGE_2 = [
    (60, 80, "Methods. Patients were randomized by a coin toss.", 10),
    (60, 100, "Competing interests: No competing interests were disclosed.", 10),
]
PAGE_3 = [
    (60, 80, "Open Peer Review", 14),
    (60, 110, "Current Peer Review Status:", 10),
    (60, 140, "Reviewer Report 07 May 2025", 10),
    (60, 170, "Rita Reviewer, Some University", 10),
    (60, 200, "The outcome assessor was not blinded and no flow diagram is shown,", 10),
    (60, 214, "which makes the trial hard to trust.", 10),
]
PAGE_4 = [(60, 80, "Is the work clearly and accurately presented? Partly", 10),
          (60, 100, "Reviewer Expertise: oral medicine", 10)]
PAPER = [PAGE_1, PAGE_2, PAGE_3, PAGE_4]


def make_pdf(path, pages, extras=None):
    doc = pymupdf.open()
    for _ in pages:
        doc.new_page(width=595, height=842)
    for index, lines in enumerate(pages):
        for x, y, text, size in lines:
            doc[index].insert_text((x, y), text, fontsize=size)
    if extras:
        extras(doc)
    doc.save(str(path))
    doc.close()
    return path


def text_of(path):
    return " ".join(" ".join(clean_paper.page_texts(path)).split())


class Folder(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.folder = Path(self._folder.name)
        self.src = self.folder / "paper.pdf"
        self.dst = self.folder / "clean.pdf"


class CleanCopyTests(Folder):
    def test_the_clean_copy_keeps_the_paper_and_drops_the_reports(self):
        make_pdf(self.src, PAPER)
        info = clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual((info["pages_in"], info["pages_out"]), (4, 2))
        self.assertTrue(info["box_removed"])
        self.assertEqual(info["status_lines_removed"], 2)
        self.assertTrue(info["cut_at_page_top"])
        text = text_of(self.dst)
        for kept in ("A trial of cryotherapy", "Abstract. Background: oral mucositis is common.",
                     "Methods: sixty patients were randomized.", "Keywords: mucositis, cryotherapy",
                     "How to cite this article: Example A. A trial of cryotherapy", "F1000Research 2025, 14:999",
                     "Methods. Patients were randomized by a coin toss.",
                     "Competing interests: No competing interests were disclosed."):
            self.assertIn(kept, text)
        for gone in ("Open Peer Review", "Approval Status", "Rita Reviewer", "not approved", "peer review", "peer",
                     "Any reports", "end of the article", "outcome assessor", "Reviewer Report", "Reviewer Expertise",
                     "[version"):
            self.assertNotIn(gone, text)

    def test_the_signs_of_later_versions_and_of_removed_pages_are_taken_out(self):
        head = (330, 40, "F1000Research 2026, 15:130 Last updated: 28 JUL 2026", 8)
        history = [(60, 300, "First published: 28 Jan 2026, 15:130", 8),
                   (60, 312, "https://doi.org/10.12688/f1000research.174734.1", 8),
                   (60, 324, "Second version: 15 Jul 2026, 15:130", 8),
                   (60, 336, "https://doi.org/10.12688/f1000research.174734.2", 8),
                   (60, 348, "Latest published: 28 Jul 2026, 15:130", 8),
                   (60, 360, "https://doi.org/10.12688/f1000research.174734.3", 8)]
        cite = (60, 140, "First published: 28 Jan 2026, 15:130 https://doi.org/10.12688/f1000research.174734.1", 8)
        pages = [PAGE_1 + history + [head, (500, 820, "Page 1 of 4", 8)],
                 PAGE_2 + [cite, head, (500, 820, "Page 2 of 4", 8)], PAGE_3, PAGE_4]
        make_pdf(self.src, pages)
        info = clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual((info["history_lines_removed"], info["last_updated_removed"], info["page_totals_removed"]),
                         (2, 2, 2))
        first, second = (" ".join(text.split()) for text in clean_paper.page_texts(self.dst))
        for kept in ("First published: 28 Jan 2026, 15:130", "https://doi.org/10.12688/f1000research.174734.1",
                     "F1000Research 2026, 15:130", "Page 1", "Abstract. Background: oral mucositis is common."):
            self.assertIn(kept, first)
        for kept in ("First published: 28 Jan 2026, 15:130 https://doi.org/10.12688/f1000research.174734.1",
                     "F1000Research 2026, 15:130", "Page 2"):
            self.assertIn(kept, second)
        for gone in ("Second version", "Latest published", "174734.2", "174734.3", "15 Jul 2026", "28 Jul 2026",
                     "Last updated", "28 JUL 2026", "of 4"):
            self.assertNotIn(gone, first + " " + second)

    def test_a_later_version_line_that_cannot_be_removed_stops_the_copy(self):
        odd = (60, 300, "Latest published on 28 July 2026", 8)  # not the known form, so the removal cannot find it
        make_pdf(self.src, [PAGE_1 + [odd], PAGE_2, PAGE_3, PAGE_4])
        with self.assertRaises(ValueError) as stop:
            clean_paper.make_clean_copy(self.src, self.dst)
        self.assertIn("page 1", str(stop.exception))
        self.assertFalse(self.dst.exists())

    def test_ordinary_words_of_a_paper_are_not_taken_out(self):
        body = [(60, 300, "The guideline was last updated in 2019, see page 4 of 12 in the appendix.", 8),
                (60, 312, "Version 2 of the questionnaire was used.", 8)]
        make_pdf(self.src, [PAGE_1 + body, PAGE_2, PAGE_3, PAGE_4])
        info = clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual((info["history_lines_removed"], info["last_updated_removed"], info["page_totals_removed"]),
                         (0, 0, 0))
        self.assertIn("The guideline was last updated in 2019, see page 4 of 12 in the appendix.", text_of(self.dst))
        self.assertIn("Version 2 of the questionnaire was used.", text_of(self.dst))

    def test_the_source_file_is_not_changed(self):
        make_pdf(self.src, PAPER)
        before = self.src.read_bytes()
        clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual(self.src.read_bytes(), before)

    def test_pictures_and_drawings_inside_the_box_are_blanked_and_others_stay(self):
        def extras(doc):
            page = doc[0]
            page.draw_circle((500, 165), 5, color=(1, 0, 0), fill=(1, 0, 0))         # a status icon in the box
            page.draw_rect(pymupdf.Rect(100, 300, 140, 320), color=(0, 0, 1), fill=(0, 0, 1))  # a figure of the paper
            square = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
            square.set_rect(square.irect, (0, 128, 0))
            page.insert_image(pymupdf.Rect(540, 150, 560, 170), pixmap=square)       # an icon picture in the box
            page.insert_image(pymupdf.Rect(200, 300, 220, 320), pixmap=square)       # a picture of the paper
        make_pdf(self.src, PAPER, extras)
        before = pymupdf.open(str(self.src))[0].get_pixmap()
        self.assertEqual(before.pixel(500, 165), (255, 0, 0))
        self.assertEqual(before.pixel(550, 160), (0, 128, 0))
        clean_paper.make_clean_copy(self.src, self.dst)
        after = pymupdf.open(str(self.dst))[0].get_pixmap()
        self.assertEqual(after.pixel(500, 165), (255, 255, 255))
        self.assertEqual(after.pixel(550, 160), (255, 255, 255))
        self.assertEqual(after.pixel(120, 310), (0, 0, 255))
        self.assertEqual(after.pixel(210, 310), (0, 128, 0))

    def test_title_field_bookmarks_and_links_are_cleared(self):
        def extras(doc):
            doc.set_metadata({"title": "A trial of cryotherapy [version 1; peer review: 1 not approved]",
                              "author": "Example A", "subject": "Rita Reviewer"})
            doc.set_toc([[1, "Abstract", 1], [1, "Open Peer Review", 3]])
            doc[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(400, 170, 560, 184),
                                "uri": "https://example.org/articles/14-999/v1#referee-response-555001"})
        make_pdf(self.src, PAPER, extras)
        self.assertIn("referee-response-555001", clean_paper.pdf_text(self.src))
        clean_paper.make_clean_copy(self.src, self.dst)
        everything = clean_paper.pdf_text(self.dst)
        for gone in ("Rita Reviewer", "peer review", "Open Peer Review", "referee-response"):
            self.assertNotIn(gone, everything)
        self.assertEqual(pymupdf.open(str(self.dst)).get_toc(), [])

    def test_a_paper_without_the_box_but_with_reports_is_cut_at_the_reports(self):
        make_pdf(self.src, [PAGE_2, PAGE_2, PAGE_3])
        info = clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual((info["pages_out"], info["box_removed"]), (2, False))

    def test_a_file_with_no_box_and_no_reports_is_refused(self):
        make_pdf(self.src, [PAGE_2, PAGE_2])
        with self.assertRaises(ValueError):
            clean_paper.make_clean_copy(self.src, self.dst)
        self.assertFalse(self.dst.exists())

    def test_a_box_without_its_last_sentence_is_refused(self):
        page_1 = [line for line in PAGE_1 if "Any reports" not in line[2] and "end of the article" not in line[2]]
        make_pdf(self.src, [page_1, PAGE_2, PAGE_3])
        with self.assertRaises(ValueError):
            clean_paper.make_clean_copy(self.src, self.dst)
        self.assertFalse(self.dst.exists())

    def test_a_box_that_would_take_most_of_the_page_is_refused(self):
        # The box is expected in the narrow right column. A heading far left would blank the abstract too.
        page_1 = [(60, y, text, size) if x == 400 else (300, y, text, size) for x, y, text, size in PAGE_1]
        make_pdf(self.src, [page_1, PAGE_2, PAGE_3])
        with self.assertRaises(ValueError):
            clean_paper.make_clean_copy(self.src, self.dst)

    def test_reports_that_start_in_the_middle_of_a_page_are_reported(self):
        long_page = [(60, 60 + 14 * row, f"Reference {row}. Example A, Sample B. A paper about rinses.", 9)
                     for row in range(30)]
        page_3 = long_page + [(60, y + 460, text, size) for _, y, text, size in PAGE_3]
        make_pdf(self.src, [PAGE_1, PAGE_2, page_3])
        info = clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual(info["pages_out"], 2)
        self.assertFalse(info["cut_at_page_top"])

    def test_a_page_can_be_saved_as_a_picture(self):
        make_pdf(self.src, PAPER)
        target = self.folder / "page-1.png"
        clean_paper.render_page(self.src, 0, target)
        self.assertEqual(target.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")


class ReportStartTests(unittest.TestCase):
    def test_the_box_on_page_1_is_not_the_start_of_the_reports(self):
        pages = ["Title Open Peer Review Approval Status Reviewer Report", "Methods",
                 "Open  Peer\nReview Current Peer Review Status: Reviewer Report 07 May 2025", "more"]
        self.assertEqual(clean_paper.report_start_page(pages), 2)

    def test_the_heading_alone_is_not_enough(self):
        self.assertIsNone(clean_paper.report_start_page(["Title", "This journal uses open peer review.", "References"]))

    def test_referee_is_the_older_word_for_reviewer(self):
        self.assertEqual(clean_paper.report_start_page(["Title", "Open Peer Review\nReferee Report 01 Jan 2016"]), 1)

    def test_no_pages(self):
        self.assertIsNone(clean_paper.report_start_page([]))


class StatusLineTests(unittest.TestCase):
    def test_the_status_line_is_matched_across_a_line_break(self):
        text = "A trial [version 1; peer\nreview: 2 approved, 1 approved with reservations] F1000Research"
        self.assertEqual(len(clean_paper.STATUS_LINE.findall(" ".join(text.split()))), 1)

    def test_a_missing_closing_bracket_does_not_take_the_rest_of_the_page(self):
        text = "[version 1; peer review: awaiting " + "word " * 80 + "] see reference [12]"
        self.assertEqual(clean_paper.STATUS_LINE.findall(text), [])


class LeakTests(unittest.TestCase):
    def test_a_clean_text_has_no_hit(self):
        self.assertEqual(clean_paper.leak_hits("Abstract. Sixty patients were randomized by a coin toss.", REPORTS), [])

    def test_a_fixed_marker_is_a_hit(self):
        hits = clean_paper.leak_hits("Open  Peer\nReview\nApproval Status", REPORTS)
        self.assertEqual({(hit["kind"], hit["text"]) for hit in hits},
                         {("marker", "open peer review"), ("marker", "approval status")})

    def test_the_name_of_a_reviewer_is_a_hit(self):
        hits = clean_paper.leak_hits("We thank RITA  REVIEWER for her comments.", REPORTS)
        self.assertEqual([(hit["kind"], hit["text"]) for hit in hits], [("name", "Rita Reviewer")])

    def test_a_one_word_name_is_not_searched(self):
        reports = [{"reviewers": ["Rita"], "text": ""}]
        self.assertEqual(clean_paper.leak_hits("Rita is a name in a reference.", reports), [])

    def test_a_long_sentence_of_a_report_is_a_hit(self):
        text = "Discussion. the outcome assessor was not blinded and no flow\ndiagram is shown, which makes the trial hard to trust."
        hits = clean_paper.leak_hits(text, REPORTS)
        self.assertEqual([(hit["kind"], hit["text"], hit["report"]) for hit in hits], [("sentence", REVIEW_SENTENCE, 1)])

    def test_a_short_sentence_of_a_report_is_not_a_hit(self):
        self.assertEqual(clean_paper.leak_hits("Short note. Dear authors, Thank you.", REPORTS), [])

    def test_an_allowed_hit_is_shown_as_allowed_not_dropped(self):
        text = "We thank Rita Reviewer. Approval Status."
        hits = clean_paper.leak_hits(text, REPORTS, allowed=[{"text": "rita reviewer", "places": 1}])
        self.assertEqual({(hit["text"], hit["allowed"]) for hit in hits},
                         {("Rita Reviewer", True), ("approval status", False)})

    def test_a_name_inside_other_words_is_not_a_hit(self):
        reports = [{"reviewers": ["Li Wei"], "text": ""}]
        self.assertEqual(clean_paper.leak_hits("A Somali weighing scale was used. Bali weir.", reports), [])

    def test_a_name_is_found_across_a_line_break_with_marks_or_without_accents(self):
        reports = [{"reviewers": ["José Peña-Ruiz"], "text": ""}]
        for text in ("We thank Jose\nPena Ruiz.", "JOSÉ PEÑA-RUIZ read it.", "(Jose  Pena-Ruiz)"):
            hits = clean_paper.leak_hits(text, reports)
            self.assertEqual([(hit["kind"], hit["count"]) for hit in hits], [("name", 1)], text)

    def test_each_hit_says_how_often_and_where_it_stands(self):
        parts = [("page 1", "Abstract. We thank Rita Reviewer for her help."), ("page 2", "Methods. A coin toss."),
                 ("title fields", "Reviewed by Rita\nReviewer")]
        (hit,) = clean_paper.leak_hits(parts, REPORTS)
        self.assertEqual((hit["kind"], hit["count"]), ("name", 2))
        self.assertEqual([place["where"] for place in hit["places"]], ["page 1", "title fields"])
        self.assertIn("we thank rita reviewer for her help", hit["places"][0]["context"])

    def test_a_long_sentence_of_a_report_says_where_it_stands(self):
        parts = [("page 1", "Abstract."), ("page 3", "Discussion. " + REVIEW_SENTENCE)]
        (hit,) = clean_paper.leak_hits(parts, REPORTS)
        self.assertEqual((hit["kind"], hit["count"], [place["where"] for place in hit["places"]]),
                         ("sentence", 1, ["page 3"]))

    def test_an_allowed_hit_covers_only_the_number_of_places_that_was_looked_at(self):
        text = "We thank Rita Reviewer. Later: Rita Reviewer, Some University."
        looked_at_one = clean_paper.leak_hits(text, REPORTS, allowed=[{"text": "Rita Reviewer", "places": 1}])
        self.assertEqual([(hit["count"], hit["allowed"]) for hit in looked_at_one], [(2, False)])
        looked_at_both = clean_paper.leak_hits(text, REPORTS, allowed=[{"text": "Rita Reviewer", "places": 2}])
        self.assertEqual([hit["allowed"] for hit in looked_at_both], [True])

    def test_the_text_of_a_file_comes_with_the_place_of_each_part(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = make_pdf(Path(folder.name) / "p.pdf", PAPER, extras=lambda doc: doc.set_metadata({"title": "A title"}))
        parts = clean_paper.pdf_parts(path)
        self.assertEqual([where for where, _ in parts][:4], ["page 1", "page 2", "page 3", "page 4"])
        self.assertIn("A title", dict(parts)["title fields"])
        self.assertEqual(clean_paper.pdf_text(path), "\n".join(text for _, text in parts))

    def test_the_paper_s_own_competing_interests_line_is_not_a_hit(self):
        text = "Competing interests: No competing interests were disclosed. Grant information: none."
        self.assertEqual(clean_paper.leak_hits(text, REPORTS), [])

    def test_sentences_do_not_break_at_a_decimal_point(self):
        self.assertEqual(clean_paper.sentences("A value of p = 0.05 was used. Was it right?\nThird line"),
                         ["A value of p = 0.05 was used.", "Was it right?", "Third line"])


class WholeFileLeakTests(Folder):
    def test_the_source_file_fails_the_leak_check_and_the_clean_copy_passes(self):
        make_pdf(self.src, PAPER)
        kinds = {hit["kind"] for hit in clean_paper.leak_hits(clean_paper.pdf_text(self.src), REPORTS)}
        self.assertEqual(kinds, {"marker", "name", "sentence"})
        clean_paper.make_clean_copy(self.src, self.dst)
        self.assertEqual(clean_paper.leak_hits(clean_paper.pdf_text(self.dst), REPORTS), [])


if __name__ == "__main__":
    unittest.main()
