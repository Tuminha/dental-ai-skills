"""Reads one saved article page of F1000Research: the facts of the paper and its reviewer reports.

F1000Research publishes the first version of a paper before peer review, and then shows every
reviewer report, signed, on the article page. Round 2 takes its answer key from those reports.
This module only reads a page that was saved before. It makes no network call.
"""
from __future__ import annotations

import html
import re

SITE = "https://f1000research.com"

_ATTR = re.compile(r"""([a-zA-Z_:][-\w:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_BLOCK_TAGS = "p|div|li|ul|ol|tr|table|h[1-6]|blockquote|section|article|header|footer|dl|dt|dd|pre|hr"
_SOFT = "\x00"  # a block boundary: one line break, however many boundaries meet

_REPORT = re.compile(r"(?is)(<aside\b[^>]*\bjs-referee-report\b[^>]*>)(.*?)</aside\s*>")
_STATUS = re.compile(r"(?is)<span\b[^>]*\bp-article__report-status\b[^>]*>(.*?)</span>")
_LEGEND_END = re.compile(r"(?i)</dl\s*>")
_WHEN = re.compile(r"(\d{1,2} [A-Za-z]{3,9} \d{4})\s*\|\s*for Version (\d+)", re.I)
_NAME = re.compile(r"""(?is)<span\b[^>]*class\s*=\s*["']?bold["']?[^>]*>(.*?)</span>""")
_TEXT_END = re.compile(r"""(?is)<div\b[^>]*class\s*=\s*["']?questionnaire\b"""
                       r"""|<h\d\b[^>]*>\s*Competing Interests|<section\b""")
_ANSWER = re.compile(r"(?is)<p\b[^>]*c-questionnaire__question[^>]*>(.*?)</p>\s*"
                     r"<p\b[^>]*c-questionnaire__answer[^>]*>(.*?)</p>")
_REPORT_DOI = re.compile(r"10\.5256/f1000research\.\d+\.r\d+")
_PDF_LINK = re.compile(r"""(?i)href\s*=\s*["']?([^"'\s>]*/v1/pdf\?article_uuid=[^"'\s>]+)""")


def html_to_text(fragment: str) -> str:
    """Plain text of a piece of HTML. A <br> is a line break, two or more make one empty line."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", " ", fragment)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)<li\b[^>]*>", _SOFT + "- ", text)
    text = re.sub(rf"(?i)</?(?:{_BLOCK_TAGS})\b[^>]*>", _SOFT, text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(rf" ?([\n{_SOFT}]) ?", r"\1", text)
    text = re.sub(rf"[\n{_SOFT}]+", lambda run: "\n" * min(2, max(1, run.group().count("\n"))), text)
    return text.strip()


def _attrs(tag: str) -> dict:
    return {found.group(1).lower(): next(value for value in found.groups()[1:] if value is not None)
            for found in _ATTR.finditer(tag)}


def _meta(page_html: str) -> dict:
    found: dict[str, list[str]] = {}
    for tag in re.findall(r"(?i)<meta\b[^>]*>", page_html):
        attrs = _attrs(tag)
        name = attrs.get("name") or attrs.get("property")
        if name and "content" in attrs:
            found.setdefault(name.lower(), []).append(html.unescape(attrs["content"]).strip())
    return found


def _report(open_tag: str, body: str) -> dict:
    """One reviewer report. The reviewer's own words sit between the legend of the status and the questions."""
    status = _STATUS.search(body)
    head = body[:status.start()] if status else body
    when = _WHEN.search(html_to_text(head))
    legend_end = _LEGEND_END.search(body, status.end()) if status else None
    text_end = _TEXT_END.search(body, legend_end.end()) if legend_end else None
    layout_ok = bool(status and legend_end and text_end)
    doi = _REPORT_DOI.search(body)
    return {
        "report_id": _attrs(open_tag).get("data-reportid"),
        "date": when.group(1) if when else None,
        "version": int(when.group(2)) if when else None,
        "reviewers": [html_to_text(name) for name in _NAME.findall(head)] if status else [],
        "status": html_to_text(status.group(1)) if status else None,
        "text": html_to_text(body[legend_end.end():text_end.start()]) if layout_ok else "",
        "answers": [[html_to_text(question), html_to_text(answer)] for question, answer in _ANSWER.findall(body)],
        "doi": doi.group(0) if doi else None,
        "layout_ok": layout_ok,
    }


def nameless_reports(reports: list) -> list:
    """The numbers, from 1, of the reports that name no reviewer by a first and a last name.

    The leak check looks for each reviewer's full name in the clean copy of the paper. A report
    without such a name cannot be checked that way, so its paper is not used.
    """
    return [number for number, report in enumerate(reports, start=1)
            if not any(len(str(name).split()) >= 2 for name in report.get("reviewers") or [])]


def parse_article_page(page_html: str) -> dict:
    """The facts of the paper (from the page's citation tags) and every reviewer report on the page."""
    meta = _meta(page_html)

    def first(name: str):
        return (meta.get(name) or [None])[0]

    published = first("citation_publication_date")
    link = _PDF_LINK.search(page_html)
    pdf_url = html.unescape(link.group(1)) if link else None
    if pdf_url and pdf_url.startswith("/"):
        pdf_url = SITE + pdf_url
    return {
        "title": first("citation_title"),
        "authors": meta.get("citation_author", []),
        "published": published.replace("/", "-") if published else None,
        "doi": first("citation_doi"),
        "journal": first("citation_journal_title"),
        "pdf_url": pdf_url,
        "citation_pdf_url": first("citation_pdf_url"),
        "reports": [_report(found.group(1), found.group(2)) for found in _REPORT.finditer(page_html)],
    }


def version_reports(parsed: dict, version: int = 1) -> list:
    """The reports written about one version of the paper. Round 2 uses version 1 only."""
    return [report for report in parsed["reports"] if report["version"] == version]
