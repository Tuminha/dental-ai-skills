"""The clean copy of a paper, and the check that nothing of the peer review is left in it.

The PDF of a first version at F1000Research carries the peer review in three places: a box on
page 1 ("Open Peer Review", with the verdicts and the reviewers' names), a status line in square
brackets after the title and in the citation line ("[version 1; peer review: 1 approved, ...]"),
and the full reports on the last pages. A model that sees any of these knows what the reviewers
said, so both sides of the test get a copy without them.

The text is really removed from the file, not covered: a white box alone would leave the words
readable for a program. This is the only module that uses PyMuPDF, which is licensed under the
GNU AGPL 3.0; nothing of PyMuPDF is copied into this repository.
"""
from __future__ import annotations

import re
import unicodedata

import pymupdf

from common import r1

STATUS_LINE = re.compile(r"\[version\s+\d+;\s+peer\s+review:[^\]]{0,200}\]", re.I)
BOX_HEAD = "Open Peer Review"
BOX_END = "at the end of the article"
MAX_BOX_SHARE = 0.5  # the box sits in a narrow column; a wider one means the layout is not the known one
REPORT_HEADS = ("current peer review status", "reviewer report", "referee report")
FIXED_MARKERS = ("open peer review", "reviewer report", "referee report", "approval status",
                 "current peer review status", "peer review:", "approved with reservations", "not approved",
                 "reviewer expertise", "i confirm that i have read this submission")
# Signs that the paper was revised later or that pages were taken away. Page 1 names the later
# versions, every page header gives the date of the last update, and the footer gives the page count
# of the whole file, which includes the reviewer reports.
LATER_VERSION = re.compile(r"(?:Latest published|(?:Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth) "
                           r"version):\s*\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4},\s*\d+:\d+(?:\s+https://doi\.org/\S+)?")
LAST_UPDATED = re.compile(r"Last updated:\s*\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}")
# Looser forms. If one of them is still on a page after the removal, the copy is refused.
LEFT_LATER_VERSION = re.compile(r"Latest published|(?:Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth) "
                                r"version\s*:")
LEFT_LAST_UPDATED = re.compile(r"Last updated:\s*\d")
MIN_SENTENCE_CHARS = 60  # letters and digits; shorter sentences of a report are too common to prove a leak
CONTEXT_CHARS = 60  # how much text around a hit is shown to the person who rules on it


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def report_start_page(page_texts: list) -> int | None:
    """Index of the first page of the reviewer reports. Page 1 never counts: its box has the same heading."""
    for index, text in enumerate(page_texts):
        norm = _norm(text)
        if index and _norm(BOX_HEAD) in norm and any(head in norm for head in REPORT_HEADS):
            return index
    return None


def _box_rect(page):
    """The peer review box of page 1: from its heading down to its last sentence, to the right page edge."""
    heads = page.search_for(BOX_HEAD)
    if not heads:
        return None
    head = min(heads, key=lambda rect: rect.y0)
    ends = [rect for rect in page.search_for(BOX_END) if rect.y1 > head.y0 and rect.x1 > head.x0]
    if not ends:
        raise ValueError("page 1 has the heading of the peer review box but not its last sentence")
    box = pymupdf.Rect(head.x0 - 3, head.y0 - 2, page.rect.x1, max(rect.y1 for rect in ends) + 2)
    if box.width > MAX_BOX_SHARE * page.rect.width:
        raise ValueError("the peer review box of page 1 would take more than half of the page width")
    return box


def _word_strips(page, pattern) -> tuple:
    """How often `pattern` stands in the words of the page, and a thin strip through every word of each match.

    The words are joined with one space. A pattern with a group named "cut" removes only the words of that group.
    """
    words = page.get_text("words")
    spans, position = [], 0
    for word in words:
        spans.append((position, position + len(word[4])))
        position += len(word[4]) + 1
    strips, count = [], 0
    for found in pattern.finditer(" ".join(word[4] for word in words)):
        count += 1
        start, end = found.span("cut") if "cut" in pattern.groupindex else found.span()
        for (first, last), word in zip(spans, words):
            if first < end and last > start:
                x0, y0, x1, y1 = word[:4]
                third = (y1 - y0) / 3
                # A strip through the middle of the word removes its letters and cannot touch the next line.
                strips.append(pymupdf.Rect(x0 + 0.5, y0 + third, x1 - 0.5, y1 - third))
    return count, strips


def _status_lines(page) -> tuple:
    """How many status lines the page has, and a thin strip through every word of them."""
    return _word_strips(page, STATUS_LINE)


def _page_total(page, pages_in: int):
    """The words "of 24" of the footer "Page 3 of 24", where 24 is the page count of the whole file."""
    return re.compile(rf"\bPage {page.number + 1} (?P<cut>of {pages_in})\b")


def _left_over(page, page_total) -> str | None:
    """What should have gone from the page and is still there."""
    text = " ".join(word[4] for word in page.get_text("words"))
    if STATUS_LINE.search(text):
        return "a status line"
    if LEFT_LAST_UPDATED.search(text):
        return 'a "Last updated" date'
    if page_total.search(text):
        return "the page count of the whole file"
    if page.number == 0 and LEFT_LATER_VERSION.search(text):
        return "a line that names a later version"
    return None


def make_clean_copy(src, dst) -> dict:
    """Write a copy of `src` without the peer review box, the status lines and the report pages."""
    doc = pymupdf.open(str(src))
    try:
        pages_in = doc.page_count
        start = report_start_page([page.get_text() for page in doc])
        box = _box_rect(doc[0])
        if start is None and box is None:
            raise ValueError("no peer review box on page 1 and no report pages: not the kind of file this expects")
        cut_at_page_top = None
        if start is not None:
            heads = doc[start].search_for(BOX_HEAD)
            if heads:
                cut_at_page_top = min(rect.y0 for rect in heads) < 0.25 * doc[start].rect.height
            doc.select(list(range(start)))
        if box is not None:
            doc[0].add_redact_annot(box, fill=(1, 1, 1))
            doc[0].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                    graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
        removed = dict.fromkeys(("status_lines_removed", "history_lines_removed", "last_updated_removed",
                                 "page_totals_removed"), 0)
        for page in doc:
            page_total = _page_total(page, pages_in)
            found = {"status_lines_removed": _word_strips(page, STATUS_LINE),
                     "last_updated_removed": _word_strips(page, LAST_UPDATED),
                     "page_totals_removed": _word_strips(page, page_total)}
            if page.number == 0:
                found["history_lines_removed"] = _word_strips(page, LATER_VERSION)
            strips = [strip for _, page_strips in found.values() for strip in page_strips]
            if strips:
                for strip in strips:
                    page.add_redact_annot(strip, fill=(1, 1, 1))
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            left = _left_over(page, page_total)
            if left:
                raise ValueError(f"{left} is still on page {page.number + 1} after the removal")
            for key, (count, _) in found.items():
                removed[key] += count
            for link in page.get_links():
                page.delete_link(link)
            for annot in list(page.annots() or []):
                page.delete_annot(annot)
        doc.set_toc([])
        doc.set_metadata({})
        doc.del_xml_metadata()
        for name in doc.embfile_names():
            doc.embfile_del(name)
        pages_out = doc.page_count
        doc.save(str(dst), garbage=4, deflate=True)
    finally:
        doc.close()
    return {"pages_in": pages_in, "pages_out": pages_out, "box_removed": box is not None, **removed,
            "cut_at_page_top": cut_at_page_top}


def page_texts(pdf_path) -> list:
    with pymupdf.open(str(pdf_path)) as doc:
        return [page.get_text() for page in doc]


def pdf_parts(pdf_path) -> list:
    """Every text a reader program can get from the file, each with the place where it stands."""
    with pymupdf.open(str(pdf_path)) as doc:
        parts = [(f"page {page.number + 1}", page.get_text()) for page in doc]
        parts.append(("title fields", "\n".join(str(value) for value in (doc.metadata or {}).values() if value)))
        parts.append(("bookmarks", "\n".join(str(entry[1]) for entry in doc.get_toc())))
        parts.append(("link targets", "\n".join(link.get("uri") or "" for page in doc for link in page.get_links())))
        parts.append(("xml fields", doc.get_xml_metadata() or ""))
    return parts


def pdf_text(pdf_path) -> str:
    """The same text in one piece: pages, title fields, bookmarks and link targets."""
    return "\n".join(text for _, text in pdf_parts(pdf_path))


def render_page(pdf_path, index: int, png_path, dpi: int = 80) -> None:
    """One page as a picture, for the look by eye: icons and drawings are not text and no check finds them."""
    with pymupdf.open(str(pdf_path)) as doc:
        doc[index].get_pixmap(dpi=dpi).save(str(png_path))


def sentences(text: str) -> list:
    return [part.strip() for part in re.split(r"(?<=[.?!])\s+|\n+", text) if part.strip()]


def _fold(text: str) -> str:
    """Lower case without accents. Every other character stays, so a word still ends where it ends."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(char for char in text if not unicodedata.combining(char)).lower()


def _name_pattern(name: str):
    """The words of a name in their order, as whole words, with anything but letters and digits between them."""
    words = re.findall(r"[^\W_]+", _fold(name))
    return re.compile(r"(?<!\w)" + r"[\W_]+".join(re.escape(word) for word in words) + r"(?!\w)")


def _around(text: str, start: int, end: int) -> str:
    return " ".join(text[max(0, start - CONTEXT_CHARS):end + CONTEXT_CHARS].split())


def leak_hits(clean, reports: list, allowed=()) -> list:
    """What of the peer review is still in the text: fixed words of the journal's review pages, the full
    name of a reviewer, or a long sentence of a report.

    `clean` is the text, or its parts as (place, text). A name counts only as whole words, so a short
    name inside other words is no hit. Every hit says how often it stands in the text and where.

    A hit is allowed only by a line of `allowed` that names the same text and the same number of
    places. So a text that a person looked at in one place is not waved through in a second one. An
    allowed hit stays in the list and is marked.
    """
    parts = [("text", clean)] if isinstance(clean, str) else [(where, text) for where, text in clean]
    whole = "\n".join(text for _, text in parts)
    norm, squashed, folded = _norm(whole), r1.squash(whole), _fold(whole)
    hits = []
    for marker in FIXED_MARKERS:
        if marker in norm:
            places = [{"where": where, "context": marker} for where, text in parts if marker in _norm(text)]
            hits.append({"kind": "marker", "text": marker, "count": norm.count(marker), "places": places})
    seen = set()
    for number, report in enumerate(reports, start=1):
        for name in report.get("reviewers", []):
            key = r1.squash(name)
            if len(name.split()) < 2 or not key or key in seen:
                continue
            pattern = _name_pattern(name)
            count = len(pattern.findall(folded))
            if count:
                seen.add(key)
                places = [{"where": where, "context": _around(_fold(text), found.start(), found.end())}
                          for where, text in parts for found in pattern.finditer(_fold(text))]
                hits.append({"kind": "name", "text": name, "report": number, "count": count, "places": places})
        for sentence in sentences(report.get("text", "")):
            key = r1.squash(sentence)
            if len(key) >= MIN_SENTENCE_CHARS and key not in seen and key in squashed:
                seen.add(key)
                places = [{"where": where, "context": sentence[:2 * CONTEXT_CHARS]}
                          for where, text in parts if key in r1.squash(text)]
                hits.append({"kind": "sentence", "text": sentence, "report": number, "count": squashed.count(key),
                             "places": places})
    waved = {(r1.squash(str(row.get("text", ""))), row.get("places")) for row in allowed}
    for hit in hits:
        hit["allowed"] = (r1.squash(hit["text"]), hit["count"]) in waved
    return hits
