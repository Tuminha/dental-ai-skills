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
MIN_SENTENCE_CHARS = 60  # letters and digits; shorter sentences of a report are too common to prove a leak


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


def _status_lines(page) -> tuple:
    """How many status lines the page has, and a thin strip through every word of them."""
    words = page.get_text("words")
    spans, position = [], 0
    for word in words:
        spans.append((position, position + len(word[4])))
        position += len(word[4]) + 1
    strips, count = [], 0
    for found in STATUS_LINE.finditer(" ".join(word[4] for word in words)):
        count += 1
        for (start, end), word in zip(spans, words):
            if start < found.end() and end > found.start():
                x0, y0, x1, y1 = word[:4]
                third = (y1 - y0) / 3
                # A strip through the middle of the word removes its letters and cannot touch the next line.
                strips.append(pymupdf.Rect(x0 + 0.5, y0 + third, x1 - 0.5, y1 - third))
    return count, strips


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
        status_lines = 0
        for page in doc:
            count, strips = _status_lines(page)
            if strips:
                for strip in strips:
                    page.add_redact_annot(strip, fill=(1, 1, 1))
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
                if _status_lines(page)[0]:
                    raise ValueError(f"a status line is still on page {page.number + 1} after the removal")
            status_lines += count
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
    return {"pages_in": pages_in, "pages_out": pages_out, "box_removed": box is not None,
            "status_lines_removed": status_lines, "cut_at_page_top": cut_at_page_top}


def page_texts(pdf_path) -> list:
    with pymupdf.open(str(pdf_path)) as doc:
        return [page.get_text() for page in doc]


def pdf_text(pdf_path) -> str:
    """Every text a reader program can get from the file: pages, title fields, bookmarks and link targets."""
    with pymupdf.open(str(pdf_path)) as doc:
        parts = [page.get_text() for page in doc]
        parts += [str(value) for value in (doc.metadata or {}).values() if value]
        parts += [str(entry[1]) for entry in doc.get_toc()]
        parts += [link.get("uri") or "" for page in doc for link in page.get_links()]
        parts.append(doc.get_xml_metadata() or "")
    return "\n".join(parts)


def render_page(pdf_path, index: int, png_path, dpi: int = 80) -> None:
    """One page as a picture, for the look by eye: icons and drawings are not text and no check finds them."""
    with pymupdf.open(str(pdf_path)) as doc:
        doc[index].get_pixmap(dpi=dpi).save(str(png_path))


def sentences(text: str) -> list:
    return [part.strip() for part in re.split(r"(?<=[.?!])\s+|\n+", text) if part.strip()]


def leak_hits(clean_text: str, reports: list, allowed=()) -> list:
    """What of the peer review is still in the text: fixed words of the journal's review pages, the full
    name of a reviewer, or a long sentence of a report. A hit in `allowed` is kept in the list and marked."""
    waved = {r1.squash(text) for text in allowed}
    norm, squashed = _norm(clean_text), r1.squash(clean_text)
    hits = [{"kind": "marker", "text": marker} for marker in FIXED_MARKERS if marker in norm]
    seen = set()
    for number, report in enumerate(reports, start=1):
        names = [("name", name) for name in report.get("reviewers", []) if len(name.split()) >= 2]
        long_ones = [("sentence", sentence) for sentence in sentences(report.get("text", ""))
                     if len(r1.squash(sentence)) >= MIN_SENTENCE_CHARS]
        for kind, text in names + long_ones:
            key = r1.squash(text)
            if key and key not in seen and key in squashed:
                seen.add(key)
                hits.append({"kind": kind, "text": text, "report": number})
    for hit in hits:
        hit["allowed"] = r1.squash(hit["text"]) in waved
    return hits
