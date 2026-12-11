#!/usr/bin/env python3
"""Check DOI, PMID and PMCID identifiers for evidence-retrieval workflows.

Without options the script checks the form of each identifier and goes nowhere
online. With --check-network it asks PubMed, PMC and Crossref for each record,
prints the title, first author, journal and year, and marks papers that the
registry lists as retracted or under an expression of concern.

A record that exists does not prove that the citation is right: the identifier
of another paper exists too. Compare the printed details with the citation.
A paper with no retraction mark may still be retracted: registries can lag.

Exit codes:
  0  every identifier is well-formed. With --check-network: every one was found
     and none is marked as retracted or under an expression of concern.
  1  an identifier is malformed, unknown to its registry, retracted or under an
     expression of concern.
  2  no identifier was given.
  3  none of the problems of code 1, but an identifier could not be checked, or
     its details or its retraction status could not be read. Treat it as
     unverified.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Iterable


USER_AGENT = "dental-ai-skills-citation-validator/1.1"
ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
NCBI_BATCH = 200  # identifiers per request
NCBI_PAUSE = 0.34  # seconds between requests: NCBI allows three per second without a key

# Old DOIs carry characters such as < > ( ) ; : so only spaces are refused. The digits are
# written out: \d would also take the digits of other scripts, which no registry uses.
DOI_RE = re.compile(r"^10\.[0-9]{4,9}/\S+$")
PMID_RE = re.compile(r"^[1-9][0-9]{0,8}$")
PMCID_RE = re.compile(r"^PMC[1-9][0-9]{0,9}$")

# A PubMed or PMC link counts only when the whole value is the address of one record: an
# optional label, scheme and www., the exact host, the identifier, then at most a slash and a
# query or fragment. Looked for anywhere in the value, it gave the number of another paper.
LINK_START = r"(?:https?://)?(?:www\.)?"
LINK_END = r"/?(?:[?#]\S*)?$"
PUBMED_LINK_RE = re.compile(
    r"^(?:pmid\s*:?\s*)?" + LINK_START + r"(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(\d+)" + LINK_END,
    re.IGNORECASE)
PMC_LINK_RE = re.compile(
    r"^(?:pmcid\s*:?\s*)?" + LINK_START + r"(?:pmc\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)" + LINK_END,
    re.IGNORECASE)
DOI_LINK_RE = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/(.+)$", re.IGNORECASE)
PMCID_LABEL_RE = re.compile(r"^(?:pmcid\s*:?\s*)?(pmc\s*\d*)$", re.IGNORECASE)
PMID_LABEL_RE = re.compile(r"^pmid\s*:?\s*(.*)$", re.IGNORECASE)
DOI_LABEL_RE = re.compile(r"^doi\s*:?\s*(.*)$", re.IGNORECASE)

NAMES = {"pmid": "PMID", "doi": "DOI", "pmcid": "PMCID", "unknown": "identifier"}
NOT_CHECKED = "{name} could not be checked online; treat it as unverified."
NO_RECORD = "{name} is well-formed, but {registry} has no record of it."
NO_TITLE = "{registry} has a record with no title, so it cannot be compared with the citation: check it by hand."


@dataclass
class ValidationResult:
    input: str
    identifier_type: str
    syntax_valid: bool
    normalized: str | None
    resolves: bool | None = None
    title: str | None = None
    first_author: str | None = None
    journal: str | None = None
    year: str | None = None
    retracted: bool | None = None
    expression_of_concern: bool | None = None
    notice: str | None = None
    warning: str | None = None


def normalize_identifier(raw: str) -> tuple[str, str]:
    """Return the kind of identifier (pmid, pmcid, doi or unknown) and its bare value."""
    value = raw.strip().rstrip(".,;")  # the end of a sentence or of a list entry, not of the identifier
    link = PUBMED_LINK_RE.match(value)
    if link:
        return "pmid", link.group(1)
    link = PMC_LINK_RE.match(value)
    if link:
        return "pmcid", link.group(1).upper()
    link = DOI_LINK_RE.match(value)
    if link:
        return "doi", urllib.parse.unquote(link.group(1)).strip()
    label = PMCID_LABEL_RE.match(value)
    if label:
        return "pmcid", re.sub(r"\s+", "", label.group(1)).upper()
    label = PMID_LABEL_RE.match(value)
    if label:
        return "pmid", label.group(1).strip()
    label = DOI_LABEL_RE.match(value)
    if label:
        rest = label.group(1).strip()
        link = DOI_LINK_RE.match(rest)  # "DOI: https://doi.org/10.xxxx/..."
        return "doi", urllib.parse.unquote(link.group(1)).strip() if link else rest
    if value.isdigit():
        return "pmid", value
    if value.startswith("10."):
        return "doi", value
    return "unknown", value


def check_syntax(raw: str) -> ValidationResult:
    kind, value = normalize_identifier(raw)
    pattern = {"pmid": PMID_RE, "pmcid": PMCID_RE, "doi": DOI_RE}.get(kind)
    if pattern is not None and pattern.match(value):
        return ValidationResult(input=raw, identifier_type=kind, syntax_valid=True, normalized=value)
    warning = "Not a DOI, PMID or PMCID." if kind == "unknown" else f"{NAMES[kind]} syntax is invalid or unsupported."
    return ValidationResult(input=raw, identifier_type=kind, syntax_valid=False, normalized=None, warning=warning)


def fetch_json(url: str, timeout: float) -> dict | None:
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - user-requested network check
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return None
    except Exception:
        return None


def clean_text(value: object) -> str | None:
    """Registry titles carry markup, entities, line breaks and runs of spaces."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", value))).strip()
    return text or None


def year_of(*values: object) -> str | None:
    for value in values:
        found = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(value or ""))
        if found:
            return found.group(1)
    return None


# A web page that answers 200 proves nothing: PubMed serves a challenge page
# for any PMID, real or not, and publishers block scripts behind a DOI. Ask the
# registries for the record instead. Each helper maps an identifier to its
# record, to False when the registry says it has none, or to None when there
# was no clear answer, so the citation stays unverified.
def ncbi_records(database: str, ids: list[str], timeout: float) -> dict[str, dict | bool | None]:
    found: dict[str, dict | bool | None] = {}
    unique = list(dict.fromkeys(ids))
    for start in range(0, len(unique), NCBI_BATCH):
        if start:
            time.sleep(NCBI_PAUSE)
        batch = unique[start:start + NCBI_BATCH]
        data = fetch_json(f"{ESUMMARY}?db={database}&retmode=json&id={','.join(batch)}", timeout)
        result = data.get("result") if isinstance(data, dict) else None
        for uid in batch:
            record = result.get(uid) if isinstance(result, dict) else None
            if not isinstance(record, dict):
                found[uid] = None
            elif record.get("error"):
                found[uid] = False
            else:
                found[uid] = record if str(record.get("uid")) == uid else None
    return found


def crossref_record(doi: str, timeout: float) -> dict | None:
    data = fetch_json(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}", timeout)
    message = data.get("message") if isinstance(data, dict) else None
    # An error answer carries a "message" object too, so take only the record of the DOI asked for.
    if isinstance(message, dict) and str(message.get("DOI") or "").lower() == doi.lower():
        return message
    return None


def doi_registered(doi: str, timeout: float) -> bool | None:
    data = fetch_json(f"https://doi.org/api/handles/{urllib.parse.quote(doi, safe='/')}", timeout)
    code = data.get("responseCode") if isinstance(data, dict) else None
    if code == 1:
        return True
    if code in (100, 200):
        return False
    return None


def first_author_name(authors: object) -> str | None:
    if isinstance(authors, list) and authors and isinstance(authors[0], dict):
        return clean_text(authors[0].get("family") or authors[0].get("name"))
    return None


def apply_pubmed_marks(result: ValidationResult, record: dict) -> None:
    """PubMed marks a retracted paper by publication type and links the notice."""
    links = [item for item in record.get("references") or [] if isinstance(item, dict)]
    retractions = [item for item in links if item.get("reftype") == "Retraction in"]
    concerns = [item for item in links if item.get("reftype") == "Expression of concern in"]
    result.retracted = bool(retractions) or "Retracted Publication" in (record.get("pubtype") or [])
    result.expression_of_concern = bool(concerns)
    notices = [f"{item.get('reftype')}: {item.get('refsource')} (PMID {item.get('pmid')})" for item in retractions + concerns]
    result.notice = " | ".join(notices) or None
    add_mark_warning(result, "PubMed")


def apply_crossref_marks(result: ValidationResult, record: dict) -> None:
    """Crossref lists the notices that update a paper, from publishers and from Retraction Watch."""
    retracted = concern = False
    notices = []
    for update in record.get("updated-by") or []:
        if not isinstance(update, dict):
            continue
        kind = str(update.get("type") or "").lower().replace("-", "_")
        if "retra" in kind or kind in ("withdrawal", "removal"):
            retracted = True
        elif kind == "expression_of_concern":
            concern = True
        else:
            continue
        label = update.get("label") or kind.replace("_", " ").capitalize()
        target = str(update.get("DOI") or "")
        own = target.lower() == str(result.normalized).lower()
        notices.append(label if own or not target else f"{label}: doi:{target}")
    result.retracted, result.expression_of_concern = retracted, concern
    named = [text for text in notices if ": doi:" in text] or notices
    result.notice = " | ".join(dict.fromkeys(named)) or None
    add_mark_warning(result, "Crossref")


def add_mark_warning(result: ValidationResult, registry: str) -> None:
    if result.retracted:
        result.warning = f"RETRACTED: {registry} marks this paper as retracted. Do not cite it as valid evidence."
    elif result.expression_of_concern:
        result.warning = f"EXPRESSION OF CONCERN: {registry} lists an expression of concern for this paper."


def note_missing_title(result: ValidationResult, registry: str) -> None:
    """A more serious message, such as a retraction, stays."""
    if result.title is None and result.warning is None:
        result.warning = NO_TITLE.format(registry=registry)


def fill_from_pubmed(result: ValidationResult, record: dict) -> None:
    result.title = clean_text(record.get("title"))
    result.first_author = clean_text(record.get("sortfirstauthor")) or first_author_name(record.get("authors"))
    result.journal = clean_text(record.get("source"))
    result.year = year_of(record.get("pubdate"), record.get("epubdate"))
    apply_pubmed_marks(result, record)
    note_missing_title(result, "PubMed")


def linked_pmid(record: dict) -> str | None:
    for item in record.get("articleids") or []:
        if isinstance(item, dict) and item.get("idtype") == "pmid" and PMID_RE.match(str(item.get("value"))):
            return str(item["value"])
    return None


def check_doi(result: ValidationResult, timeout: float) -> None:
    doi = str(result.normalized)
    record = crossref_record(doi, timeout)
    if record is not None:
        result.resolves = True
        titles = record.get("title") or [None]
        journals = record.get("container-title") or [None]
        dates = (record.get("issued") or {}).get("date-parts") or [[None]]
        result.title = clean_text(titles[0])
        result.first_author = first_author_name(record.get("author"))
        result.journal = clean_text(journals[0])
        result.year = year_of(dates[0][0] if dates[0] else None)
        apply_crossref_marks(result, record)
        note_missing_title(result, "Crossref")
        return
    registered = doi_registered(doi, timeout)
    if registered is True:
        result.resolves = True
        result.warning = ("The DOI exists, but Crossref gave no record of it. Title, authors and retraction status "
                          "could not be read: compare the citation by hand.")
    elif registered is False:
        result.resolves = False
        result.warning = NO_RECORD.format(name="DOI", registry="the DOI registry")
    else:
        result.warning = NOT_CHECKED.format(name="DOI")


def check_online(results: list[ValidationResult], timeout: float) -> None:
    valid = [result for result in results if result.syntax_valid]
    pmc_rows = [result for result in valid if result.identifier_type == "pmcid"]
    pmc = ncbi_records("pmc", [str(row.normalized)[3:] for row in pmc_rows], timeout) if pmc_rows else {}
    links = {}
    for row in pmc_rows:
        record = pmc.get(str(row.normalized)[3:])
        if isinstance(record, dict):
            links[row.normalized] = linked_pmid(record)

    pmids = [str(row.normalized) for row in valid if row.identifier_type == "pmid"]
    pmids += [pmid for pmid in links.values() if pmid]
    if pmc_rows and pmids:
        time.sleep(NCBI_PAUSE)
    pubmed = ncbi_records("pubmed", pmids, timeout) if pmids else {}

    for row in valid:
        if row.identifier_type == "doi":
            check_doi(row, timeout)
            continue
        if row.identifier_type == "pmid":
            record = pubmed.get(str(row.normalized))
            registry = "PubMed"
        else:
            record = pmc.get(str(row.normalized)[3:])
            registry = "PMC"
        if record is None:
            row.warning = NOT_CHECKED.format(name=NAMES[row.identifier_type])
        elif record is False:
            row.resolves = False
            row.warning = NO_RECORD.format(name=NAMES[row.identifier_type], registry=registry)
        elif row.identifier_type == "pmid":
            row.resolves = True
            fill_from_pubmed(row, record)
        else:
            row.resolves = True
            row.title = clean_text(record.get("title"))
            row.first_author = first_author_name(record.get("authors"))
            row.journal = clean_text(record.get("source"))
            row.year = year_of(record.get("pubdate"), record.get("epubdate"))
            pubmed_record = pubmed.get(links.get(row.normalized) or "")
            if isinstance(pubmed_record, dict):
                apply_pubmed_marks(row, pubmed_record)
            else:
                row.warning = ("PMC has this paper, but its PubMed record could not be read, so the retraction "
                               "status is unknown: check it by hand.")
            note_missing_title(row, "PMC")


def exit_code(results: list[ValidationResult]) -> int:
    if any(not row.syntax_valid or row.resolves is False or row.retracted or row.expression_of_concern for row in results):
        return 1
    return 3 if any(row.warning for row in results) else 0


def iter_inputs(args: argparse.Namespace) -> Iterable[str]:
    for item in args.identifiers:
        yield item
    if args.file:
        with open(args.file, "r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    yield stripped


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("identifiers", nargs="*",
                        help="DOIs, PMIDs or PMCIDs: bare, with a label (PMID 123, doi:10.1/x) or as a link")
    parser.add_argument("--file", help="Optional file with one identifier per line")
    parser.add_argument("--check-network", action="store_true",
                        help="Ask PubMed, PMC and Crossref for each record and its retraction status")
    parser.add_argument("--timeout", type=float, default=8.0, help="Network timeout in seconds")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    items = list(iter_inputs(args))
    if not items:
        print(json.dumps({"error": "provide at least one identifier or --file"}, indent=2))
        return 2
    results = [check_syntax(item) for item in items]
    report: dict[str, object] = {"mode": "network" if args.check_network else "syntax-only"}
    if args.check_network:
        check_online(results, args.timeout)
        report["note"] = ("A record that exists does not prove the citation: compare title, first author, journal and "
                          "year with the citation. A paper with no retraction mark may still be retracted.")
    else:
        report["note"] = ("Form check only. Nothing was looked up, so these identifiers are not verified. "
                          "Run again with --check-network, or check each one by hand.")
    report["results"] = [asdict(row) for row in results]
    print(json.dumps(report, indent=2, sort_keys=True))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
