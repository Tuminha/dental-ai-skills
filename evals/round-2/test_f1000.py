#!/usr/bin/env python3
"""Offline tests for f1000.py. The page below is made up; only its structure follows the real pages."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import f1000  # noqa: E402

LEGEND = """<div class="o-actions__secondary _mdl-layout"> <dl>
 <dt class="c-definitions__term"><span>Approved</span></dt>
 <dd class="c-definitions__description t-caption">The paper is scientifically sound in its current form</dd>
 <dt class="c-definitions__term"><span>Not approved</span></dt>
 <dd class="c-definitions__description t-caption">Fundamental flaws in the paper seriously undermine the findings and conclusions</dd>
 </dl> </div> </div> </div> </div>"""


def report_block(report_id, date, version, names, status, body, doi_tail):
    people = " ".join(f'<div class="u-mb--1/2"> <span class=bold>{name}</span><span class=f1r-article-desk-inline>,'
                      f'</span> Some University, City&nbsp; </div>' for name in names)
    return f"""<div class="p-article__sidebar-view" data-view=report-{report_id}>
<aside class="c-referee-report js-referee-report t-body u-pr--2 u-pb--8" data-reportid={report_id} data-test-id=article_referee_report>
 <div class=o-layout> <header class="o-layout__item c-referee-report__header">
 <h2 class="t-h3 u-weight--md">Reviewer Report</h2> <span>&copy; 2025 Someone A.</span>
 <p class="u-black--medium u-mt--0 u-mb--1"><em>{date} | for Version {version}</em></p> {people}
 <hr class="c-hr c-hr--low u-mt--2 u-mb--2 u-hide@expanded">
 <span class="p-article__report-status t-caption u-upper-spacing u-upper u-ib u-middle">{status}</span>
 {LEGEND}
 <div class="">{body}</div>
 <div class=u-mb--2> <div class=md> <div class=questionnaire> <ul class=c-questionnaire>
 <li class=c-questionnaire__item> <p class=c-questionnaire__question>Is the study design appropriate and is the work technically sound?</p> <p class=c-questionnaire__answer>Partly</p> </li>
 <li class=c-questionnaire__item> <p class=c-questionnaire__question>Are the conclusions drawn adequately supported by the results?</p> <p class=c-questionnaire__answer>No</p> </li>
 </ul> </div> </div> </div>
 <hr class="c-hr"> <h5 class="t-body u-weight--md">Competing Interests</h5> <p class="u-italic">No competing interests were disclosed.</p>
 <h5 class="t-body">Reviewer Expertise</h5> <p>oral medicine</p>
 <p><strong>I confirm that I have read this submission and believe that I have an appropriate level of expertise.</strong></p>
 <section class="c-comments" data-id={report_id}> <h4>Responses <span>(0)</span></h4> </section>
 <script type="text/template" data-template=refereeReportCitation-{report_id} class=u-hide> <div> <p id="referee-report-citation">Someone A. Peer Review Report For: A made-up trial [version 1; peer review: 1 approved with reservations, 1 not approved]. <i>F1000Research</i> 2025 (<a href="https://doi.org/10.5256/f1000research.222222.{doi_tail}">https://doi.org/10.5256/f1000research.222222.{doi_tail})</a></p> </div> </script>
</aside> </div>"""


BODY_1 = ("Dear author,<br/> <br/> 1. Mention the randomization method&nbsp;used.<br/> <br/>"
          " 2. The sample size &amp; power are not justified.<br/> <p>3. Table 2 gives p = 0.0000,"
          " which is not a valid way to report a p value.</p>")
BODY_2 = "The outcome assessor was not blinded.<br/>No CONSORT flow diagram is shown."
BODY_3 = "The authors have answered my points in the new version."

PAGE = f"""<!DOCTYPE html><html><head><title>A made-up trial... | F1000Research</title>
<meta name="citation_title" content="A made-up trial of rinse A against rinse B">
<meta name="citation_author" content="Ana Example"> <meta name="citation_author" content="Ben Sample">
<meta name="citation_publication_date" content="2025/03/19">
<meta name="citation_doi" content="10.12688/f1000research.111111.1">
<meta name="citation_pdf_url" content="https://f1000research.com/articles/14-999/pdf">
<style>.x {{ color: red }}</style></head><body>
<a class="js-download" href="https://f1000research.com/articles/14-999/pdf">PDF</a>
<a href="https://f1000research.com/articles/14-999/v1/pdf?article_uuid=0000-aaaa-1111">Download version 1</a>
{report_block(555001, "07 May 2025", 1, ["Rita Reviewer"], "Approved With Reservations", BODY_1, "r555001")}
{report_block(555002, "12 Apr 2025", 1, ["Omar Second", "Li Third"], "Not Approved", BODY_2, "r555002")}
{report_block(555003, "01 Aug 2025", 2, ["Rita Reviewer"], "Approved", BODY_3, "r555003")}
</body></html>"""


class TextTests(unittest.TestCase):
    def test_breaks_and_entities_become_plain_text(self):
        text = f1000.html_to_text("One&nbsp;&amp; two<br/>three<p>four</p><ul><li>five</li></ul>")
        self.assertEqual(text, "One & two\nthree\nfour\n- five")

    def test_scripts_and_styles_are_dropped(self):
        self.assertEqual(f1000.html_to_text("a<script>var x = '<b>';</script>b<style>p {}</style>c"), "a b c")

    def test_runs_of_blank_lines_collapse(self):
        self.assertEqual(f1000.html_to_text("a<br><br><br><br>b"), "a\n\nb")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.parsed = f1000.parse_article_page(PAGE)

    def test_paper_facts_come_from_the_meta_tags(self):
        self.assertEqual(self.parsed["title"], "A made-up trial of rinse A against rinse B")
        self.assertEqual(self.parsed["authors"], ["Ana Example", "Ben Sample"])
        self.assertEqual(self.parsed["published"], "2025-03-19")
        self.assertEqual(self.parsed["doi"], "10.12688/f1000research.111111.1")

    def test_the_pdf_link_is_the_one_of_version_1(self):
        self.assertEqual(self.parsed["pdf_url"],
                         "https://f1000research.com/articles/14-999/v1/pdf?article_uuid=0000-aaaa-1111")

    def test_every_report_block_is_read(self):
        reports = self.parsed["reports"]
        self.assertEqual([report["report_id"] for report in reports], ["555001", "555002", "555003"])
        self.assertEqual([report["version"] for report in reports], [1, 1, 2])
        self.assertEqual(reports[0]["date"], "07 May 2025")
        self.assertEqual(reports[0]["status"], "Approved With Reservations")
        self.assertEqual(reports[1]["status"], "Not Approved")
        self.assertEqual(reports[0]["doi"], "10.5256/f1000research.222222.r555001")

    def test_reviewer_names_are_read_also_when_two_people_signed(self):
        reports = self.parsed["reports"]
        self.assertEqual(reports[0]["reviewers"], ["Rita Reviewer"])
        self.assertEqual(reports[1]["reviewers"], ["Omar Second", "Li Third"])

    def test_the_text_is_the_free_text_of_the_report_only(self):
        text = self.parsed["reports"][0]["text"]
        self.assertTrue(text.startswith("Dear author,"))
        self.assertIn("1. Mention the randomization method used.", text)
        self.assertIn("2. The sample size & power are not justified.", text)
        self.assertTrue(text.endswith("which is not a valid way to report a p value."))
        for outside in ("Fundamental flaws", "scientifically sound", "Is the study design", "Competing Interests",
                        "Reviewer Expertise", "I confirm", "Responses", "Peer Review Report For", "Rita", "University"):
            self.assertNotIn(outside, text)

    def test_the_answers_to_the_standard_questions_are_kept_apart(self):
        answers = self.parsed["reports"][0]["answers"]
        self.assertEqual(answers[0], ["Is the study design appropriate and is the work technically sound?", "Partly"])
        self.assertEqual(answers[1][1], "No")

    def test_version_reports_keeps_one_version(self):
        self.assertEqual([r["report_id"] for r in f1000.version_reports(self.parsed, 1)], ["555001", "555002"])
        self.assertEqual([r["report_id"] for r in f1000.version_reports(self.parsed, 2)], ["555003"])

    def test_a_page_with_no_report_has_an_empty_list(self):
        parsed = f1000.parse_article_page("<html><head><title>x</title></head><body><p>No reports yet</p></body></html>")
        self.assertEqual(parsed["reports"], [])
        self.assertIsNone(parsed["title"])
        self.assertIsNone(parsed["pdf_url"])

    def test_a_known_layout_is_marked_as_read_in_full(self):
        self.assertEqual([report["layout_ok"] for report in self.parsed["reports"]], [True, True, True])

    def test_an_unknown_layout_is_marked_and_gives_no_text(self):
        # Without the status line the program cannot tell where the reviewer's own words start.
        page = PAGE.replace('<span class="p-article__report-status t-caption u-upper-spacing u-upper u-ib u-middle">'
                            'Not Approved</span>', "")
        report = f1000.parse_article_page(page)["reports"][1]
        self.assertFalse(report["layout_ok"])
        self.assertEqual(report["text"], "")
        self.assertIsNone(report["status"])

    def test_a_report_that_names_no_reviewer_by_a_full_name_is_counted(self):
        reports = [{"reviewers": ["Rita Reviewer"]}, {"reviewers": []}, {"reviewers": ["Rita"]}, {}]
        self.assertEqual(f1000.nameless_reports(reports), [2, 3, 4])

    def test_a_report_with_no_free_text_has_an_empty_text(self):
        page = PAGE.replace(f'<div class="">{BODY_2}</div>', "")
        self.assertEqual(f1000.parse_article_page(page)["reports"][1]["text"], "")


if __name__ == "__main__":
    unittest.main()
