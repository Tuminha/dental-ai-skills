#!/usr/bin/env python3
"""Render a standalone HTML evidence report from a compact JSON payload."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import pathlib
import re
import sys
import urllib.parse
from typing import Any


SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
DEFAULT_TEMPLATE = SKILL_DIR / "assets" / "evidence-report-template.html"


def plain(value: Any) -> str:
    """The value as text, without NUL characters: they are not valid in HTML."""
    return ("" if value is None else str(value)).replace("\x00", "")


def esc(value: Any) -> str:
    return html.escape(plain(value), quote=True)


CODE_SPAN = re.compile(r"`([^`\n]+)`")
# A mark is a whole run of stars: two for bold, three for bold emphasis. A longer or shorter run
# next to it is something else, such as the significance stars in "*P < .05, **P < .01, ***P < .001".
BOLD_EMPHASIS = re.compile(r"(?<!\*)\*{3}(?![\s*])([^*\n]+?)(?<![\s*])\*{3}(?!\*)")
BOLD = re.compile(r"(?<!\*)\*\*(?![\s*])(.+?)(?<![\s*])\*\*(?!\*)")
EMPHASIS = re.compile(r"(?<![*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![*\w])")
INLINE_TAG = re.compile(r"<(/?)(strong|em)>")
# The address of a link may hold bracket pairs, as old DOIs do: 10.1002/(SICI)1097-4636(199822)...
MARKDOWN_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://(?:[^\s()\x00]|\([^\s()\x00]*\))+)\)")
HELD = re.compile("\x00(\\d+)\x00")
WEB_ADDRESS = re.compile(r"https?://\S+")
IDENTIFIER = re.compile(
    r"\bPMID:?\s*([1-9]\d{0,8})\b|\b(?:doi:?\s*|https?://(?:dx\.)?doi\.org/)(10\.\d{4,9}/\S+)", re.IGNORECASE)
DOI = re.compile(r"10\.\d{4,9}/\S+")
CLOSERS = {")": "(", "]": "[", ">": "<", "}": "{"}
TEMPLATE_WORD = re.compile(r"\{\{[A-Z]+\}\}")


def link(url: str, text: str) -> str:
    """A link. Both parts must be escaped already."""
    return f'<a href="{url}" rel="noopener noreferrer">{text}</a>'


def block_text(value: Any) -> str:
    """Markdown-lite: **bold**, *emphasis*, `code` and [text](http or https link). The text is
    escaped first, so markup written in the payload is shown, never interpreted. A finished
    code span or link is set aside under a marker, so no later step can change it."""
    held: list[str] = []

    def hold(piece: str) -> str:
        held.append(piece)
        return f"\x00{len(held) - 1}\x00"

    def emphasis(text: str) -> str:
        marked = BOLD_EMPHASIS.sub(r"<strong><em>\1</em></strong>", text)
        marked = EMPHASIS.sub(r"<em>\1</em>", BOLD.sub(r"<strong>\1</strong>", marked))
        return marked if well_nested(marked) else text  # marks that overlap are shown as typed

    text = esc(value)
    text = CODE_SPAN.sub(lambda match: hold(f"<code>{match.group(1)}</code>"), text)
    text = MARKDOWN_LINK.sub(lambda match: hold(link(match.group(2), emphasis(match.group(1)))), text)
    text = emphasis(text)
    while HELD.search(text):  # a link text may hold the marker of a code span: two passes at most
        text = HELD.sub(lambda match: held[int(match.group(1))], text)
    return text


def well_nested(text: str) -> bool:
    """True when every <strong> and <em> closes in the order it opened. The text was escaped
    before, so these are tags of the renderer only."""
    open_tags: list[str] = []
    for closing, name in INLINE_TAG.findall(text):
        if not closing:
            open_tags.append(name)
        elif not open_tags or open_tags.pop() != name:
            return False
    return not open_tags


def trim_doi(doi: str) -> str:
    """Cut what belongs to the sentence and not to the DOI: closing punctuation, a quote, and
    a closing bracket that the DOI itself never opened."""
    while doi and (doi[-1] in ".,;:\"'" or (doi[-1] in CLOSERS and doi.count(doi[-1]) > doi.count(CLOSERS[doi[-1]]))):
        doi = doi[:-1]
    return doi


def linked_text(value: Any) -> str:
    """Escaped text in which "PMID 12345678", "doi:10.xxxx/..." and doi.org addresses are links
    to PubMed and doi.org. Nothing else is interpreted."""
    text = plain(value)
    chunks, position = [], 0
    for match in IDENTIFIER.finditer(text):
        shown = match.group(0)
        if match.group(1):
            url = f"https://pubmed.ncbi.nlm.nih.gov/{match.group(1)}/"
        else:
            typed = trim_doi(match.group(2))
            address = shown.lower().startswith("http")
            # In an address a raw "?" starts a query. A "%3F" there, every "?" after "doi:" and
            # every "#" are characters of the DOI itself.
            doi, _, query = typed.partition("?") if address else (typed, "", "")
            if not DOI.fullmatch(doi):
                continue
            shown = shown[:len(shown) - (len(match.group(2)) - len(typed))]
            if address:  # an address may be percent-encoded already
                doi = urllib.parse.unquote(doi)
            url = "https://doi.org/" + urllib.parse.quote(doi, safe="/:;()-._~!$&'*+,=@")
            if query:  # kept as typed: "%" stays, so nothing is encoded twice
                url += "?" + urllib.parse.quote(query, safe="/?:;()-._~!$&'*+,=@%")
        chunks.append(esc(text[position:match.start()]) + link(esc(url), esc(shown)))
        position = match.start() + len(shown)
    return "".join(chunks) + esc(text[position:])


def render_metrics(metrics: list[dict[str, Any]]) -> str:
    chunks = []
    for metric in metrics:
        chunks.append(
            '<article class="card metric">'
            f'<div class="metric-label">{esc(metric.get("label"))}</div>'
            f'<div class="metric-value">{esc(metric.get("value"))}</div>'
            f'<div class="metric-note">{esc(metric.get("note"))}</div>'
            "</article>"
        )
    return "\n".join(chunks)


def render_flags(flags: list[dict[str, Any]]) -> str:
    if not flags:
        return '<div class="flag minor"><div class="flag-title">No major flags supplied</div><div>No major flags were provided in the source analysis.</div></div>'
    chunks = []
    for flag in flags:
        severity = str(flag.get("severity", "moderate")).lower()
        if severity not in {"critical", "moderate", "minor"}:
            severity = "moderate"
        chunks.append(
            f'<div class="flag {severity}">'
            f'<div class="flag-title">{esc(flag.get("title"))}</div>'
            f'<div class="body-text">{block_text(flag.get("body"))}</div>'
            "</div>"
        )
    return "\n".join(chunks)


def render_table(table: Any) -> str:
    """An optional per-section table, {"columns": [...], "rows": [[...], ...]}. Every cell is escaped."""
    if not isinstance(table, dict):
        return ""
    columns = table.get("columns") or []
    rows = table.get("rows") or []
    if not isinstance(columns, list) or not isinstance(rows, list):
        return ""
    head = "".join(f"<th>{esc(column)}</th>" for column in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
        if isinstance(row, list)
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_sections(sections: list[dict[str, Any]]) -> str:
    chunks = []
    for section in sections:
        width = "wide" if section.get("wide", False) else "section"
        chunks.append(
            f'<article class="card {width}">'
            f'<h2>{esc(section.get("heading"))}</h2>'
            f'<div class="body-text">{block_text(section.get("body"))}</div>'
            f'{render_table(section.get("table"))}'
            "</article>"
        )
    return "\n".join(chunks)


def render_citations(citations: list[dict[str, Any]]) -> str:
    if not citations:
        return "<p>No source list supplied.</p>"
    rows = []
    for citation in citations:
        label = esc(citation.get("label"))
        url = str(citation.get("url") or "")
        if WEB_ADDRESS.fullmatch(url):  # http and https only
            label = link(esc(url), label)
        rows.append(f"<tr><td>{label}</td><td>{linked_text(citation.get('detail'))}</td></tr>")
    return "<table><thead><tr><th>Source</th><th>Detail</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


def render_meta(data: dict[str, Any]) -> str:
    generated = data.get("generated_date") or dt.date.today().isoformat()
    report_type = data.get("report_type") or "Dental Evidence Report"
    skill = data.get("source_skill") or "not specified"
    meta = [
        f'<span class="pill">{esc(report_type)}</span>',
        f'<span class="pill">Generated: {esc(generated)}</span>',
        f'<span class="pill">Source skill: {esc(skill)}</span>',
    ]
    retrieval = data.get("retrieval_status")
    if retrieval:
        meta.append(f'<span class="pill">Retrieval: {esc(retrieval)}</span>')
    return "\n".join(meta)


def render(data: dict[str, Any], template_path: pathlib.Path) -> str:
    template = template_path.read_text(encoding="utf-8")
    severity = str(data.get("severity", "moderate")).lower()
    if severity not in {"critical", "moderate", "minor"}:
        severity = "moderate"
    replacements = {
        "{{TITLE}}": esc(data.get("title", "Dental Evidence Report")),
        "{{SUBTITLE}}": esc(data.get("subtitle", "")),
        "{{META}}": render_meta(data),
        "{{SEVERITY}}": severity,
        "{{VERDICT}}": block_text(data.get("verdict", "No verdict supplied.")),
        "{{METRICS}}": render_metrics(data.get("metrics", [])),
        "{{FLAGS}}": render_flags(data.get("flags", [])),
        "{{SECTIONS}}": render_sections(data.get("sections", [])),
        "{{CITATIONS}}": render_citations(data.get("citations", [])),
    }
    # One pass over the template: text that was put in is never searched again, so a title
    # or a body that names {{VERDICT}} is shown as written.
    return TEMPLATE_WORD.sub(lambda match: replacements.get(match.group(0), match.group(0)), template)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Input JSON report payload")
    parser.add_argument("--output", required=True, help="Output HTML path")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="HTML template path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = pathlib.Path(args.input)
    output_path = pathlib.Path(args.output)
    template_path = pathlib.Path(args.template)
    data = json.loads(input_path.read_text(encoding="utf-8"))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render(data, template_path), encoding="utf-8")
    print(output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
