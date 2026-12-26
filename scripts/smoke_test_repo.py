#!/usr/bin/env python3
"""Repository smoke tests for dental-ai-skills.

These tests intentionally use only the Python standard library so they can run
in Claude Code, Codex, CI, or a minimal local checkout.
"""

from __future__ import annotations

import base64
import contextlib
import decimal
import http.client
import http.server
import importlib.util
import io
import itertools
import json
import os
import pathlib
import random
import time
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import types
import urllib.error
import urllib.parse
import urllib.request


ROOT = pathlib.Path(__file__).resolve().parents[1]
PAPER_FETCH = "dental-paper-fetch/scripts/paper_fetch.py"
IMAGE_SCRIPT = "dental-image-generator/scripts/generate_dental_image.py"
PROTOCOL_VERSION = "2026.09.30"
REQUIRED_SKILLS = {
    "dental-author-disclosures",
    "clinical-evidence-reviewer",
    "dental-content-creator",
    "dental-evidence-report-artifact",
    "dental-evidence-retriever",
    "dental-image-generator",
    "dental-paper-fetch",
    "dental-statistical-forensics",
    "research-critic",
}


def fail(message: str) -> None:
    raise AssertionError(message)


def run(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=True, env=env)


def skill_dirs() -> list[pathlib.Path]:
    return sorted(path.parent for path in ROOT.glob("*/SKILL.md"))


def test_required_skills_present() -> None:
    found = {path.name for path in skill_dirs()}
    missing = REQUIRED_SKILLS - found
    if missing:
        fail(f"missing skill dirs: {sorted(missing)}")


def test_skill_frontmatter_validator() -> None:
    run([sys.executable, "scripts/validate_skills.py"])


def test_protocol_versions() -> None:
    for path in skill_dirs():
        text = (path / "SKILL.md").read_text(encoding="utf-8")
        if f"**Skill protocol version:** {PROTOCOL_VERSION}" not in text:
            fail(f"missing protocol version in {path}")


def test_openai_metadata() -> None:
    for path in skill_dirs():
        meta = path / "agents" / "openai.yaml"
        if not meta.exists():
            fail(f"missing agents/openai.yaml for {path.name}")
        text = meta.read_text(encoding="utf-8")
        for required in ("display_name:", "short_description:", "default_prompt:", "allow_implicit_invocation: true"):
            if required not in text:
                fail(f"{meta} missing {required}")
        if f"${path.name}" not in text:
            fail(f"{meta} default_prompt must mention ${path.name}")


def test_statistical_forensics_references_exist() -> None:
    skill = ROOT / "dental-statistical-forensics" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")
    expected = [
        "references/core-numerical-audit.md",
        "references/effect-measure-guide.md",
        "references/dental-domain-modules.md",
        "references/clinical-thresholds-and-mcid.md",
    ]
    for rel in expected:
        if rel not in text:
            fail(f"{skill} does not mention {rel}")
        if not (ROOT / "dental-statistical-forensics" / rel).exists():
            fail(f"missing referenced file {rel}")


def test_examples_and_artifact_renderer() -> None:
    data_path = ROOT / "examples" / "iasella-statistical-forensics-report-data.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))
    for key in ("title", "verdict", "metrics", "flags", "sections", "citations"):
        if key not in data:
            fail(f"example JSON missing {key}")
    html_path = ROOT / "examples" / "iasella-statistical-forensics-report.html"
    html = html_path.read_text(encoding="utf-8")
    if "Iasella 2003 Ridge Preservation" not in html or "Major Flags" not in html:
        fail("generated HTML example missing expected content")
    with tempfile.TemporaryDirectory() as tmp:
        output = pathlib.Path(tmp) / "report.html"
        run([
            sys.executable,
            "dental-evidence-report-artifact/scripts/render_evidence_report.py",
            "--input",
            str(data_path),
            "--output",
            str(output),
        ])
        if "Iasella 2003 Ridge Preservation" not in output.read_text(encoding="utf-8"):
            fail("renderer output missing expected text")

        # An optional per-section table renders as an HTML table with every cell escaped
        payload = {"title": "Table check", "verdict": "v", "metrics": [], "flags": [], "citations": [],
                   "sections": [{"heading": "Author relationships", "body": "1 of 2 rows externally documented",
                                 "table": {"columns": ["Author", "Status <b>"],
                                           "rows": [["A. Author", "declared in paper"],
                                                    ["<script>alert(1)</script>", "externally documented"]]}}]}
        payload_path = pathlib.Path(tmp) / "table.json"
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        table_output = pathlib.Path(tmp) / "table.html"
        run([
            sys.executable,
            "dental-evidence-report-artifact/scripts/render_evidence_report.py",
            "--input",
            str(payload_path),
            "--output",
            str(table_output),
        ])
        rendered = table_output.read_text(encoding="utf-8")
        if "<th>Author</th>" not in rendered or "<td>declared in paper</td>" not in rendered:
            fail("a section table must render as an HTML table with its columns and rows")
        if "<script>" in rendered or "&lt;script&gt;alert(1)&lt;/script&gt;" not in rendered \
                or "<th>Status &lt;b&gt;</th>" not in rendered:
            fail("every table heading and cell must be escaped")


def test_helper_scripts() -> None:
    continuous = run([
        sys.executable,
        "dental-statistical-forensics/scripts/stats_forensics_calculator.py",
        "continuous",
        "--mean-a",
        "-1.2",
        "--sd-a",
        "0.9",
        "--n-a",
        "12",
        "--mean-b",
        "-2.6",
        "--sd-b",
        "2.3",
        "--n-b",
        "12",
    ])
    result = json.loads(continuous.stdout)
    if round(result["mean_difference"], 1) != 1.4:
        fail("continuous helper returned unexpected mean difference")
    if not result["flags"]:
        fail("continuous helper should flag imprecision/dispersion concerns for Iasella-like data")

    diagnostic = run([
        sys.executable,
        "dental-statistical-forensics/scripts/stats_forensics_calculator.py",
        "diagnostic",
        "--sensitivity",
        "0.91",
        "--specificity",
        "0.84",
    ])
    diag = json.loads(diagnostic.stdout)
    if diag["positive_likelihood_ratio"] is None:
        fail("diagnostic helper did not compute LR+")

    citation = run([
        sys.executable,
        "dental-evidence-retriever/scripts/citation_validator.py",
        "PMID:123456",
        "10.1000/example-doi",
    ])
    cited = json.loads(citation.stdout)
    if len(cited["results"]) != 2:
        fail("citation validator did not return two results")
    if not all(item["syntax_valid"] for item in cited["results"]):
        fail("citation validator rejected syntactically valid examples")


def test_paper_fetch_offline() -> None:
    """Commands that need no network. CI has none, so nothing here may download."""
    script = PAPER_FETCH
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        env = {**os.environ, "PAPERS_DIR": str(papers)}
        help_text = run([sys.executable, script, "--help"], env=env).stdout
        for command in ("get", "search", "import", "topics"):
            if command not in help_text:
                fail(f"paper_fetch.py --help does not list the command {command}")
        if "--emails" not in run([sys.executable, script, "get", "--help"], env=env).stdout:
            fail("paper_fetch.py get --help does not list --emails")
        empty = run([sys.executable, script, "topics"], env=env).stdout.splitlines()
        if empty != [str(papers)]:
            fail(f"paper_fetch.py topics should print only the PAPERS_DIR folder, got {empty!r}")
        if papers.exists():
            fail("paper_fetch.py topics must not create the papers folder")
        topic = papers / "Peri-implantitis"
        topic.mkdir(parents=True)
        (topic / "2020 Example - Invented test paper [PMID 1].pdf").write_bytes(b"%PDF-1.4\n")
        listed = run([sys.executable, script, "topics"], env=env).stdout.splitlines()
        if len(listed) != 2 or listed[1].split() != ["1", "Peri-implantitis"]:
            fail(f"paper_fetch.py topics should list one topic with one PDF, got {listed!r}")
        source = (ROOT / script).read_text(encoding="utf-8")
        if "Mozilla" in source:
            fail("paper_fetch.py must not send a browser-style User-Agent")


# ---------- paper_fetch.py logic, tested offline with a fake network ----------

class FakeNetwork:
    """Stands in for paper_fetch.http_get. It answers from a table of (URL part, answer),
    logs every URL and raises an error for any other URL. Nothing reaches the network."""

    def __init__(self, answers: list[tuple[str, object]]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str, **kwargs: object) -> bytes:
        self.calls.append(url)
        for part, answer in self.answers:
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer  # type: ignore[return-value]
        raise urllib.error.URLError(f"offline test: no answer for {url}")


class FakeProcesses:
    """Stands in for the subprocess module inside paper_fetch.py. Logs each command."""

    SubprocessError = subprocess.SubprocessError
    CalledProcessError = subprocess.CalledProcessError
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, returncode: int = 0, stdout: object = b"") -> None:
        self.returncode, self.stdout = returncode, stdout
        self.commands: list[list[str]] = []
        self.options: list[dict[str, object]] = []

    def run(self, cmd: list[str], **kwargs: object) -> types.SimpleNamespace:
        self.commands.append([str(part) for part in cmd])
        self.options.append(kwargs)
        return types.SimpleNamespace(returncode=self.returncode, stdout=self.stdout, stderr="")


def load_paper_fetch(papers: pathlib.Path, answers: list[tuple[str, object]] | None = None):
    """Load paper_fetch.py as a fresh module with a fake network and no waiting."""
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # leave no __pycache__ inside the skill folder
    try:
        spec = importlib.util.spec_from_file_location("paper_fetch_under_test", ROOT / PAPER_FETCH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    module.ROOT = papers
    module.CONTACT = ""
    module.real_http_get = module.http_get  # the script's own helper, for the tests of its guards
    module.http_get = FakeNetwork(answers or [])
    module.time = types.SimpleNamespace(sleep=lambda seconds: None, time=lambda: 0.0)
    return module


def tools_found(*names: str) -> types.SimpleNamespace:
    """Stands in for shutil inside paper_fetch.py: only the named programs exist."""
    def refuse(*args: object) -> None:
        fail("the test expected no file to be copied or moved")
    return types.SimpleNamespace(which=lambda tool, path=None: f"/usr/bin/{tool}" if tool in names else None,
                                 copy2=refuse, move=refuse)


def bucket_listing(*keys: str) -> bytes:
    items = "".join(f"<Contents><Key>{key}</Key></Contents>" for key in keys)
    return ('<?xml version="1.0" encoding="UTF-8"?><ListBucketResult '
            f'xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{items}</ListBucketResult>').encode()


def invented_paper(**fields: str) -> dict[str, str]:
    paper = {"pmid": "", "pmcid": "", "doi": "", "title": "Invented test paper on bone levels",
             "journal": "Invented Journal", "year": "2020", "first_author": "Example"}
    return {**paper, **fields}


def printed(function, *args: object, **kwargs: object) -> tuple[object, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = function(*args, **kwargs)
    return result, out.getvalue()


def test_paper_fetch_version_folder() -> None:
    """The newest PubMed Central version that holds the PDF wins; with no PDF, the newest."""
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("prefix=PMC101.", bucket_listing(
                "PMC101.1/PMC101.1.pdf", "PMC101.1/PMC101.1.xml", "PMC101.1/PMC101.1.json",
                "PMC101.1/AB-1-g001.jpg", "PMC101.2/PMC101.2.xml", "PMC101.2/PMC101.2.json")),
            ("prefix=PMC102.", bucket_listing("PMC102.1/PMC102.1.xml", "PMC102.2/PMC102.2.xml")),
            ("prefix=PMC103.", bucket_listing("PMC103.1/PMC103.1.pdf", "PMC103.2/PMC103.2.pdf")),
            ("PMC101.1/PMC101.1.json", b'{"license_code": "CC BY"}'),
            ("PMC101.2/PMC101.2.json", b'{"license_code": "TDM"}'),
        ])
        folder, keys = pf.pmc_latest("PMC101")
        if folder != "PMC101.1" or "PMC101.1/AB-1-g001.jpg" not in keys:
            fail(f"newer folder without PDF, older with PDF: expected PMC101.1, got {folder}")
        if pf.pmc_latest("PMC102")[0] != "PMC102.2":
            fail("no version holds a PDF: expected the newest folder")
        if pf.pmc_latest("PMC103")[0] != "PMC103.2":
            fail("two versions hold a PDF: expected the newest folder")
        paper = invented_paper(pmid="101", pmcid="PMC101")
        first = next(pf.pdf_candidates(paper))
        if first != ("PubMed Central open-access copy", f"{pf.PMC_S3}/PMC101.1/PMC101.1.pdf"):
            fail(f"the PDF link must point to the version that holds the PDF, got {first!r}")
        if pf.lookup_license(paper) != "CC BY":
            fail("the license must come from the same version folder as the PDF")


def test_paper_fetch_webp_figures() -> None:
    """Figures stored as WebP in the PubMed Central bucket are saved with label and caption."""
    article = (b'<article xmlns:xlink="http://www.w3.org/1999/xlink"><body><fig id="f1">'
               b"<label>Figure 1</label><caption><p>Bone level at 12 months</p></caption>"
               b'<graphic xlink:href="AB-2-g001.webp"/></fig></body></article>')
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("prefix=PMC201.", bucket_listing(
                "PMC201.1/PMC201.1.pdf", "PMC201.1/PMC201.1.xml", "PMC201.1/AB-2-g001.webp")),
            ("PMC201.1/PMC201.1.xml", article),
            ("PMC201.1/AB-2-g001.webp", b"RIFF-invented-webp"),
        ])
        dest = pathlib.Path(tmp) / "figures"
        dest.mkdir()
        figures = pf.pmc_figures("PMC201", dest)
        if len(figures) != 1 or not figures[0]["file"].endswith(".webp"):
            fail(f"expected one .webp figure, got {figures!r}")
        if figures[0]["label"] != "Figure 1" or "Bone level" not in figures[0]["caption"]:
            fail(f"the .webp figure lost its label or caption: {figures[0]!r}")
        if (dest / figures[0]["file"]).read_bytes() != b"RIFF-invented-webp":
            fail("the .webp figure file was not written")


def test_paper_fetch_pmid_without_doi() -> None:
    """PubMed gives no DOI: one OpenAlex call by PMID supplies the DOI and the free link."""
    summary = {"result": {"uids": ["301"], "301": {
        "uid": "301", "title": "Invented test paper on bone levels.", "source": "Invented J",
        "pubdate": "2020 Oct", "authors": [{"name": "Example A"}],
        "articleids": [{"idtype": "pubmed", "value": "301"}]}}}
    work = {"doi": "https://doi.org/10.1234/Invented.301", "title": "Invented test paper on bone levels",
            "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/301"},
            "best_oa_location": {"is_oa": True, "pdf_url": "https://journal.example/301.pdf"},
            "locations": []}
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("esummary.fcgi", json.dumps(summary).encode()),
            ("api.openalex.org/works/pmid:301", json.dumps(work).encode()),
            ("https://journal.example/301.pdf", b"%PDF-1.4 invented\n"
             b"3 0 obj << /Type /Page >> endobj\n4 0 obj << /Type /Page >> endobj\n"),
        ])
        paper, _ = pf.resolve("301")
        if not paper or paper["doi"] != "10.1234/invented.301":
            fail(f"the DOI must come from the OpenAlex record of the PMID, got {paper!r}")
        data, label, url, failed = pf.download_pdf(paper)
        if not data or "OpenAlex" not in label or url != "https://journal.example/301.pdf":
            fail(f"the open-access location of the same record must be used, got {label!r} {url!r}")
        openalex_calls = [call for call in pf.http_get.calls if "api.openalex.org" in call]
        if len(openalex_calls) != 1 or "works/pmid:301" not in openalex_calls[0]:
            fail(f"expected one OpenAlex call, works/pmid:301, got {openalex_calls!r}")

        # A record with another title is not trusted: the paper keeps no DOI
        other = {**work, "title": "A different article about something else entirely"}
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("esummary.fcgi", json.dumps(summary).encode()),
            ("api.openalex.org/works/pmid:301", json.dumps(other).encode()),
        ])
        paper, _ = pf.resolve("301")
        if not paper or paper["doi"]:
            fail("a DOI from an OpenAlex record with another title must not be used")

        # An OpenAlex answer that is not a record (null, a list): the paper keeps no DOI
        for answer in (b"null", b"[]"):
            pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
                ("esummary.fcgi", json.dumps(summary).encode()),
                ("api.openalex.org/works/pmid:301", answer),
            ])
            paper, _ = pf.resolve("301")
            if not paper or paper["doi"]:
                fail(f"an OpenAlex answer of {answer!r} must leave the paper without a DOI, not crash")


def test_paper_fetch_certificate_retry() -> None:
    """A certificate error is retried once with curl, checking on, and reported as such."""
    url = "https://broken-chain.example/paper.pdf"
    chain_error = urllib.error.URLError(ssl.SSLCertVerificationError(
        1, "certificate verify failed: unable to get local issuer certificate"))
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        pf = load_paper_fetch(papers, [(url, chain_error)])
        pf.shutil = tools_found("curl")
        pf.subprocess = FakeProcesses(returncode=0, stdout=b"%PDF-1.4 through curl")
        if pf.fetch(url) != (b"%PDF-1.4 through curl", ""):
            fail("a certificate error must be retried with curl and the PDF returned")
        command = pf.subprocess.commands[0] if len(pf.subprocess.commands) == 1 else []
        if not command or not command[0].endswith("curl") or command[-1] != url:
            fail(f"expected one curl call for the same URL, got {pf.subprocess.commands!r}")
        if command[1] != "-q":
            fail(f"curl must skip its config file: -q must be the first option, got {command!r}")
        unsafe = {"-k", "--insecure", "--proxy-insecure", "--cacert", "--capath"}
        if unsafe & set(command) or not pf.subprocess.options[0].get("timeout"):
            fail(f"curl must keep certificate checking on and have a time limit: {command!r}")
        if "--fail" not in command:
            fail(f"curl must not return an HTTP error page as a body: --fail missing in {command!r}")
        if "--proto-redir" not in command or command[command.index("--proto-redir") + 1] != "=http,https":
            fail(f"curl must follow redirects to http and https only: --proto-redir =http,https missing in {command!r}")

        # curl fails too: OPEN_MANUALLY names the certificate problem, not a script block
        pf.subprocess = FakeProcesses(returncode=60, stdout=b"")
        pf.resolve = lambda ident: (invented_paper(pmid="401", doi="10.1234/invented.401"), "")
        pf.pdf_candidates = lambda paper: iter([("open-access copy via OpenAlex (host)", url)])
        result, text = printed(pf.get_one, "401", "Test topic", with_figures=False)
        if result != ("OPEN_MANUALLY", ""):
            fail(f"expected OPEN_MANUALLY, got {result!r}")
        if "certificate problem" not in text or "blocks download scripts" in text or url not in text:
            fail(f"OPEN_MANUALLY must name the certificate problem and the link, got: {text}")
        if papers.exists():
            fail("a failed download must not create the papers folder")

        # curl runs out of time (exit 28): a slow server, not a certificate problem
        pf.subprocess = FakeProcesses(returncode=28, stdout=b"")
        result, text = printed(pf.get_one, "401", "Test topic", with_figures=False)
        if result != ("OPEN_MANUALLY", "") or "did not answer in time" not in text or url not in text:
            fail(f"a curl timeout must be reported as 'did not answer in time' with the link, got: {text}")
        if "certificate" in text or "blocks download scripts" in text:
            fail(f"a curl timeout must not be reported as a certificate problem or a block, got: {text}")
        # An HTTP error (curl --fail, exit 22 or 56 with no body) is a plain refusal
        pf.subprocess = FakeProcesses(returncode=22, stdout=b"")
        _, text = printed(pf.get_one, "401", "Test topic", with_figures=False)
        if "blocks download scripts" not in text or "certificate" in text:
            fail(f"an HTTP error after the curl retry is a block, not a certificate problem, got: {text}")

        # Python itself runs out of time: no curl call, same timeout wording
        pf.http_get = FakeNetwork([(url, urllib.error.URLError(TimeoutError("timed out")))])
        pf.subprocess = FakeProcesses(returncode=0, stdout=b"%PDF-1.4 through curl")
        _, text = printed(pf.get_one, "401", "Test topic", with_figures=False)
        if pf.subprocess.commands or "did not answer in time" not in text or "certificate" in text:
            fail(f"a Python timeout must be reported as 'did not answer in time' without curl, got: {text}")

        # Any other network error: no curl call, and the old message stays
        pf.http_get = FakeNetwork([(url, urllib.error.URLError("connection refused"))])
        pf.subprocess = FakeProcesses(returncode=0, stdout=b"%PDF-1.4 through curl")
        result, text = printed(pf.get_one, "401", "Test topic", with_figures=False)
        if pf.subprocess.commands or "blocks download scripts" not in text:
            fail("curl is for certificate errors only")

    source = (ROOT / PAPER_FETCH).read_text(encoding="utf-8")
    for banned in ("_create_unverified_context", "CERT_NONE", "check_hostname = False", "--insecure", '"-k"'):
        if banned in source:
            fail(f"paper_fetch.py must never switch certificate checking off: found {banned}")


def test_paper_fetch_import_needs_yes() -> None:
    """import with no file names lists the PDFs in Downloads and copies nothing without --yes."""
    with tempfile.TemporaryDirectory() as tmp:
        home, papers = pathlib.Path(tmp) / "home", pathlib.Path(tmp) / "papers"
        (home / "Downloads").mkdir(parents=True)
        (home / "Downloads" / "invented-paper.pdf").write_bytes(b"%PDF-1.4\n")
        (home / "Downloads" / "tagged [PMID 502].pdf").write_bytes(b"%PDF-1.4\n")
        (home / "Downloads" / "untitled scan.pdf").write_bytes(b"%PDF-1.4\n")
        pf = load_paper_fetch(papers)
        pf.shutil = tools_found("pdftotext", "pdfinfo")
        pf.doi_in_pdf = lambda pdf: "10.1234/invented.501" if pdf.name == "invented-paper.pdf" else ""
        pf.time = types.SimpleNamespace(sleep=lambda seconds: None, time=__import__("time").time)
        args = types.SimpleNamespace(files=[], topic="Test topic", topic_from_parent=False, days=1,
                                     move=False, yes=False, dry_run=False, no_figures=True, search_names=False)
        keep = {name: os.environ.get(name) for name in ("HOME", "USERPROFILE")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
        try:
            code, text = printed(pf.cmd_import, args)
        finally:
            for name, value in keep.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        if code != 2 or "DRY_RUN" not in text or "invented-paper.pdf" not in text or "--yes" not in text:
            fail(f"import with no file names must list the files and ask for --yes, got {code}: {text}")
        if "10.1234/invented.501" not in text:
            fail("the list must show the DOI found inside each PDF")
        if "WOULD_IMPORT  " + str(home / "Downloads" / "tagged [PMID 502].pdf") + " | tag in the name: PMID 502" not in text:
            fail(f"a tagged PDF without a DOI inside would be imported with --yes, so the list must say so, got: {text}")
        if "NO_DOI        " + str(home / "Downloads" / "untitled scan.pdf") not in text \
                or "skipped, and the file name is not sent anywhere" not in text:
            fail(f"a PDF with no tag and no DOI must say that its name is not sent anywhere, got: {text}")
        if papers.exists() or pf.http_get.calls:
            fail("import without --yes must copy nothing and send no request")
    if "--yes" not in run([sys.executable, PAPER_FETCH, "import", "--help"]).stdout:
        fail("paper_fetch.py import --help does not list --yes")


def import_command(papers: pathlib.Path, texts: dict[str, str], *command: str) -> tuple[object, str, list[str]]:
    """Runs the real command line `import ...` on a fake network that finds nothing, with a fake
    poppler that gives each PDF the text named for it. Returns the exit code, the printed text
    and every address that was asked for, in readable form."""
    pf = load_paper_fetch(papers, [("esearch.fcgi", pubmed_found()), ("api.openalex.org", b"{}"),
                                   ("api.crossref.org", b'{"message": {"items": []}}')])
    pf.shutil = tools_found("pdfinfo", "pdftotext")
    pf.time = types.SimpleNamespace(sleep=lambda seconds: None, time=__import__("time").time)
    pf.subprocess = types.SimpleNamespace(SubprocessError=subprocess.SubprocessError, run=lambda cmd, **options: types.SimpleNamespace(
        returncode=0, stdout=next((texts[n] for n in texts for part in cmd if pathlib.Path(part).name == n), "")))
    keep, sys.argv = sys.argv, ["paper_fetch.py", "import", *command]
    try:
        code, text = printed(pf.main)
    finally:
        sys.argv = keep
    return code, text, [urllib.parse.unquote_plus(call) for call in pf.http_get.calls]


def test_paper_fetch_import_sends_no_file_name() -> None:
    """A PDF in a clinic can carry the name of a patient: in its file name, in a tag, or in a
    letter behind a date that looks like a DOI. `import` sends none of them, in a real run, in
    a dry run and from Downloads. Only --search-names sends the title in a file name, and only
    of a name that also gives a year and an author."""
    names = {"Testname Maria panoramic 2026.pdf": "", "2026 - Panoramic - Testname Maria.pdf": "",
             "2026 OPG - Testname Maria.pdf": "", "OPG - 2026 - Testname Maria.pdf": "",
             "OPG [DOI Testname Maria 1975].pdf": "", "OPG [PMID Testname].pdf": "",
             "Testname OPG [PMID 7561234567897].pdf": "",  # a patient number: a PMID has 1 to 9 digits
             "letter 1.pdf": "Basel, 03.10.2024/Testname", "letter 2.pdf": "Report 10.2024/Testname",
             "letter 3.pdf": "Seen (10.2024/Testname1975)", "letter 4.pdf": "Born 7.10.1956/Testname",
             "letter 5.pdf": "DOI: 03.10.2024/Testname", "letter 6.pdf": "Born 10.1956/Testname",
             "letter 7.pdf": "geb. 10.1945/Testname", "letter 8.pdf": "No DOI. 10.2024/Testname",
             "letter 9.pdf": "Born 3.10.1922/Testname"}
    with tempfile.TemporaryDirectory() as tmp:
        box, papers = pathlib.Path(tmp), pathlib.Path(tmp) / "papers"

        def folder(name: str, texts: dict[str, str]) -> str:
            made = box / name
            made.mkdir(parents=True)
            for n, file in enumerate(texts):
                (made / file).write_bytes(f"%PDF-1.4 invented file {name} {n}\n".encode())
            return str(made)

        private = folder("private", names)
        for flags in ([], ["--dry-run"]):
            code, text, asked = import_command(papers, names, private, "--topic", "T", *flags)
            if asked:
                fail(f"import {' '.join(flags)} must send nothing of a file without a tag and a DOI, it asked for {asked!r}")
            if code != 2 or not text.strip().endswith(f"NO_DOI {len(names)}") \
                    or text.count("The file name was not sent anywhere") != len(names):
                fail(f"import {' '.join(flags)} must list each of these files as NO_DOI and say its name was not sent, got {code}: {text}")

        # The same files in Downloads, listed and with --yes
        folder("home/Downloads", names)
        keep = {name: os.environ.get(name) for name in ("HOME", "USERPROFILE")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(box / "home")
        try:
            for flags in ([], ["--yes"], ["--search-names"]):
                code, text, asked = import_command(papers, names, "--topic", "T", *flags)
                if code != 2 or asked or "Testname Maria panoramic" not in text:
                    fail(f"import of Downloads {' '.join(flags)} must list the files and send nothing, got {code}, {asked!r}: {text}")
                told = [line for line in text.splitlines() if "2026 - Panoramic - Testname Maria.pdf |" in line]
                if flags == ["--search-names"] and "would be sent to PubMed and Crossref" not in "".join(told):
                    fail(f"with --search-names the list must say which title would be sent, got: {text}")
        finally:
            for name, value in keep.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

        # With the flag a name with a year and an author is looked up, any other name is not
        paper = "2019 - Example - Invented short implants after five years.pdf"
        both = folder("both", {paper: "", "Testname Maria panoramic 2026.pdf": "", "4711 OPG - Testname Maria.pdf": "",
                               "0310 Smile - Testname Maria.pdf": "", "n.d. - OPG - Testname Maria.pdf": ""})
        _, text, asked = import_command(papers, {}, both, "--topic", "T", "--search-names", "--dry-run")
        if len(asked) != 2 or not all("Invented short implants after five years" in call for call in asked):
            fail(f"--search-names must send the title of the paper's name to PubMed and Crossref and nothing else, got {asked!r}")

        # A real DOI is still found: in a tag, in the text, behind such a date, behind a number
        # and a dot, and with a prefix that reads like a year when the word DOI stands before
        # it. 10.1902 (Journal of Periodontology) and 10.1922 count without that word
        dois = {"tagged [DOI 10.1234_invented.1].pdf": "", "link.pdf": "see https://doi.org/10.1234/invented.2",
                "date first.pdf": "Accepted 10.2024/Testname. 10.1234/invented.3", "year.pdf": "DOI: 10.2013/invented.4",
                "year link.pdf": "https://doi.org/10.2013/invented.5", "number.pdf": "Vol. 5.10.1016/invented.6",
                "perio.pdf": "J Periodontol 10.1902/invented.7", "cdh.pdf": "10.1922/invented.8"}
        _, text, asked = import_command(papers, dois, folder("dois", dois), "--topic", "T", "--dry-run")
        for n in range(1, 9):
            if not any(f"/invented.{n}" in call for call in asked):
                fail(f"the DOI number {n} must still be looked up, got {asked!r}")
        if any("Testname" in call or "testname" in call for call in asked):
            fail(f"the word behind a date must not be sent, got {asked!r}")
        if text.count("Only the tag of the file name was sent") != 1:
            fail(f"a tag that matched no paper was sent, and the note must say so, got: {text}")
    if "--search-names" not in run([sys.executable, PAPER_FETCH, "import", "--help"]).stdout:
        fail("paper_fetch.py import --help does not list --search-names")


def test_paper_fetch_mount_guard() -> None:
    """PAPERS_DIR on an external drive that is not connected: one sentence, exit 1, nothing
    made under /Volumes. A connected drive is checked once; a folder elsewhere never."""
    root = "/Volumes/Invented Drive/Scientific Articles"
    sentence = "The drive Invented Drive is not connected. Connect it or set PAPERS_DIR."
    for command in (["topics"], ["import", "--topic", "T", "--yes"], ["get", "1", "--topic", "T"]):
        done = subprocess.run([sys.executable, PAPER_FETCH, *command], cwd=ROOT, text=True,
                              capture_output=True, env={**os.environ, "PAPERS_DIR": root})
        if done.returncode != 1 or done.stderr.strip() != sentence or done.stdout:
            fail(f"{command[0]} on a missing drive must exit 1 with one sentence, "
                 f"got {done.returncode}: {done.stderr!r} {done.stdout!r}")
    if pathlib.Path("/Volumes/Invented Drive").exists():
        fail("the guard must not create anything under /Volumes")
    pf = load_paper_fetch(pathlib.Path(root))
    asked: list[str] = []
    pf.os = types.SimpleNamespace(environ=os.environ, path=types.SimpleNamespace(
        ismount=lambda path: asked.append(str(path)) or True))
    pf.require_drive()
    if asked != ["/Volumes/Invented Drive"]:
        fail(f"the guard must ask whether /Volumes/<name> is a mount point, got {asked!r}")
    pf.ROOT = pathlib.Path(tempfile.gettempdir()) / "papers"
    asked.clear()
    pf.require_drive()
    if asked:
        fail("a folder outside /Volumes must not be checked for a mount point")


def test_paper_fetch_file_names() -> None:
    """The file name carries year, first author, title (80 characters at most), journal (40
    at most) and the tag last. An older name without the journal is still found."""
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        pf = load_paper_fetch(papers)
        paper = invented_paper(pmid="801", journal="Invented J Periodontol: Part B/2")
        name = pf.pdf_name(paper)
        if name != ("2020 Example - Invented test paper on bone levels - "
                    "Invented J Periodontol Part B 2 [PMID 801].pdf"):
            fail(f"unexpected file name: {name!r}")
        long = invented_paper(doi="10.1234/invented.802", title="T" * 100, journal="J" * 50)
        name = pf.pdf_name(long)
        if name != f"2020 Example - {'T' * 80} - {'J' * 40} [DOI 10.1234_invented.802].pdf":
            fail(f"title and journal must be cut at 80 and 40 characters, got {name!r}")
        no_journal = pf.pdf_name(invented_paper(pmid="803", journal=""))
        if no_journal != "2020 Example - Invented test paper on bone levels [PMID 803].pdf":
            fail(f"without a journal the name has no empty part, got {no_journal!r}")
        topic = papers / "Test topic"
        topic.mkdir(parents=True)
        old = topic / "2020 Example - Invented test paper on bone levels [PMID 801].pdf"
        old.write_bytes(b"%PDF-1.4\n")
        if pf.find_existing(paper) != old:
            fail("a PDF saved under the older name, without the journal, must still count as EXISTS")
        (topic / "._2020 Example - Other paper [PMID 804].pdf").write_bytes(b"Finder metadata on exFAT")
        if pf.find_existing(invented_paper(pmid="804")) is not None:
            fail("a ._ metadata file that carries the tag must not count as the paper")


def test_paper_fetch_index_columns() -> None:
    """Every row gets the file's sha256 and the OpenAlex open-access status; an older index
    is rewritten with the new columns; the same bytes under another name count as indexed."""
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        topic = papers / "Test topic"
        topic.mkdir(parents=True)
        (papers / "_index.csv").write_text("saved_at,topic,pmid,doi,file\n"
                                           "2026-01-01T00:00:00,Test topic,900,,old.pdf\n", encoding="utf-8")
        pf = load_paper_fetch(papers)
        pf.lookup_license = lambda paper: "CC BY"
        pf.OPENALEX["10.1234/invented.901"] = {"open_access": {"oa_status": "gold"}}
        pdf = topic / "2020 Example - Invented test paper on bone levels [PMID 901].pdf"
        pdf.write_bytes(b"%PDF-1.4 invented bytes\n")
        pf.index_paper(invented_paper(pmid="901", doi="10.1234/invented.901"), pdf, "test")
        rows = pf.index_rows()
        if [r["pmid"] for r in rows] != ["900", "901"] or rows[0]["sha256"] != "" or rows[0]["oa_status"] != "":
            fail(f"the older row must be kept with empty new columns, got {rows!r}")
        expected = pf.sha256_of(pdf)
        if rows[1]["sha256"] != expected or rows[1]["oa_status"] != "gold" or rows[1]["license"] != "CC BY":
            fail(f"the new row must carry sha256, oa_status and license, got {rows[1]!r}")
        with open(papers / "_index.csv", encoding="utf-8") as fh:
            if fh.readline().strip().split(",") != pf.INDEX_FIELDS:
                fail("the index header must list the current columns after a column change")
        if not pf.in_index(digest=expected) or pf.in_index(digest="0" * 64):
            fail("in_index must match a file by its sha256")
        if not pf.in_index(invented_paper(pmid="900")) or pf.in_index(invented_paper(pmid="902")):
            fail("in_index must still match a PMID")
        if pf.oa_status(invented_paper(doi="10.9999/never.read")) != "unknown":
            fail("a paper whose OpenAlex record was not read has oa_status unknown")
        if pf.http_get.calls:
            fail("indexing must read no OpenAlex record on its own")

        # A column added by hand survives an append and a rebuild
        pf.write_index([{**rows[1], "notes": "read on Monday"}])
        pdf2 = topic / "2020 Example - Second invented paper [PMID 902].pdf"
        pdf2.write_bytes(b"%PDF-1.4 second invented bytes\n")
        pf.index_paper(invented_paper(pmid="902", doi="10.1234/invented.902"), pdf2, "test")
        rows = pf.index_rows()
        with open(papers / "_index.csv", encoding="utf-8") as fh:
            header = fh.readline().strip().split(",")
        if header != pf.INDEX_FIELDS + ["notes"] or [r["notes"] for r in rows] != ["read on Monday", ""]:
            fail(f"a hand-added column must survive an append, got {header!r} and {rows!r}")
        code, text = printed(pf.rebuild_index)
        rows = pf.index_rows()
        if code != 0 or [r["pmid"] for r in rows] != ["901", "902"] or [r["notes"] for r in rows] != ["read on Monday", ""]:
            fail(f"a hand-added column must survive rebuild-index, got {code}: {rows!r}\n{text}")
        if pf.http_get.calls:
            fail("a rebuild of known rows must make no lookup")

        # A rewrite that fails half way leaves the old index as it was, and no temporary file
        before = (papers / "_index.csv").read_bytes()

        class Boom:
            def __init__(self, fh: object, **kwargs: object) -> None:
                self.fh = fh

            def writeheader(self) -> None:
                self.fh.write("header\n")

            def writerows(self, rows: object) -> None:
                raise OSError(28, "No space left on device")
        pf.csv = types.SimpleNamespace(DictWriter=Boom, DictReader=__import__("csv").DictReader)
        try:
            pf.write_index(rows)
        except OSError:
            pass
        else:
            fail("a failed write must raise")
        if (papers / "_index.csv").read_bytes() != before or list(papers.glob("*.tmp")):
            fail("a rewrite that fails must leave the old index intact and no temporary file")


def pubmed_summary(pmid: str, title: str, doi: str = "") -> bytes:
    ids = [{"idtype": "pubmed", "value": pmid}] + ([{"idtype": "doi", "value": doi}] if doi else [])
    return json.dumps({"result": {"uids": [pmid], pmid: {
        "uid": pmid, "title": title + ".", "source": "Invented J", "pubdate": "2020 Oct",
        "authors": [{"name": "Example A"}], "articleids": ids}}}).encode()


def pubmed_found(*pmids: str) -> bytes:
    return json.dumps({"esearchresult": {"idlist": list(pmids), "count": str(len(pmids))}}).encode()


def import_test_module(papers: pathlib.Path):
    """paper_fetch with a fake PubMed, a fake DOI reader and a shutil that only copies."""
    pf = load_paper_fetch(papers, [
        ("id=1001", pubmed_summary("1001", "Invented test paper on bone levels", "10.1234/invented.1001")),
        ("id=1002", pubmed_summary("1002", "Completely different paper about something else")),
        ("id=1003", pubmed_summary("1003", "Invented scan with a DOI inside", "10.1234/invented.1003")),
        ("invented.1003%5Bdoi%5D", pubmed_found("1003")),
        ("Some+other+invented+title", pubmed_found("1002")),
        ("made-up-title", pubmed_found()),
        ("api.crossref.org", b'{"message": {"items": []}}'),
    ])
    pf.doi_in_pdf = lambda pdf: "10.1234/invented.1003" if pdf.name == "scan.pdf" else ""
    pf.shutil = types.SimpleNamespace(which=lambda tool, path=None: "/usr/bin/pdftotext" if tool == "pdftotext" else None,
                                      copyfile=__import__("shutil").copyfile, copy2=tools_found().copy2,
                                      move=tools_found().move)
    return pf


def test_paper_fetch_import_folder() -> None:
    """import takes a folder, files each PDF by the tag in its name, the DOI inside or a close
    title match (with --search-names), skips the same bytes and the same paper, never guesses,
    never deletes."""
    with tempfile.TemporaryDirectory() as tmp:
        source = pathlib.Path(tmp) / "source" / "Peri-implantitis"
        source.mkdir(parents=True)
        same, other = b"%PDF-1.4 the same bytes\n", b"%PDF-1.4 another scan\n"
        (source / "1 unknown copy of the same.pdf").write_bytes(same)  # sorts first, matches nothing
        (source / "2020 - Example - Invented test paper on bone levels [PMID 1001].pdf").write_bytes(same)
        (source / "Another scan [PMID 1001].pdf").write_bytes(other)
        (source / "2020 - Example - Some other invented title far away.pdf").write_bytes(b"%PDF-1.4 no match\n")
        (source / "copy of the same.pdf").write_bytes(same)
        (source / "2020 - Example - made-up-title.pdf").write_bytes(b"%PDF-1.4 nothing\n")
        (source / "scan.pdf").write_bytes(b"%PDF-1.4 doi inside\n")
        (source / "._hidden.pdf").write_bytes(b"Finder metadata, not a PDF")
        before = sorted(f.name for f in source.iterdir())
        papers = pathlib.Path(tmp) / "papers"
        args = types.SimpleNamespace(files=[str(source.parent)], topic=None, topic_from_parent=True, days=1,
                                     move=False, yes=False, dry_run=True, no_figures=True, search_names=True)

        # A dry run says what would happen and writes nothing
        pf = import_test_module(papers)
        code, text = printed(pf.cmd_import, args)
        expected = "DRY_RUN  WOULD_IMPORT 2 | EXISTS 1 | DUPLICATE_BYTES 1 | NO_MATCH 1 | NO_DOI 2"
        if code != 2 or text.strip().splitlines()[-1] != expected:
            fail(f"dry run: expected exit 2 and {expected!r}, got {code}: {text}")
        if "NO_DOI  " + str(source / "1 unknown copy of the same.pdf") not in text:
            fail("a copy that cannot be identified is NO_DOI, and must not block the tagged copy after it")
        if papers.exists() or "._hidden" in text:
            fail("a dry run must write nothing, and Finder metadata files are skipped")
        if "-> " + str(papers / "Peri-implantitis" / "2020 Example - Invented test paper on bone levels - Invented J [PMID 1001].pdf") not in text:
            fail(f"the dry run must show the target name with the parent folder as topic, got: {text}")

        # The real run copies, indexes with sha256 and leaves every source file in place
        args.dry_run = False
        pf = import_test_module(papers)
        code, text = printed(pf.cmd_import, args)
        expected = "IMPORTED 2 | EXISTS 1 | DUPLICATE_BYTES 1 | NO_MATCH 1 | NO_DOI 2"
        if code != 2 or text.strip().splitlines()[-1] != expected:
            fail(f"import: expected exit 2 and {expected!r}, got {code}: {text}")
        saved = sorted(f.name for f in (papers / "Peri-implantitis").iterdir() if f.suffix == ".pdf")
        if saved != ["2020 Example - Invented scan with a DOI inside - Invented J [PMID 1003].pdf",
                     "2020 Example - Invented test paper on bone levels - Invented J [PMID 1001].pdf"]:
            fail(f"unexpected files in the topic folder: {saved!r}")
        if (papers / "Peri-implantitis" / saved[1]).read_bytes() != same:
            fail("the imported file must hold the source bytes")
        if sorted(f.name for f in source.iterdir()) != before:
            fail("import must never delete or move a source file")
        rows = pf.index_rows()
        if [r["pmid"] for r in rows] != ["1001", "1003"] or any(len(r["sha256"]) != 64 for r in rows):
            fail(f"the index must hold one row per imported file with its sha256, got {rows!r}")
        if 'closest title found: "Completely different paper about something else"' not in text:
            fail(f"NO_MATCH must name the closest title and its score, got: {text}")
        if "no DOI inside, and no paper found for the title" not in text:
            fail(f"NO_DOI must say what was tried, got: {text}")
        if "EXISTS  " + str(papers / "Peri-implantitis" / saved[1]) not in text:
            fail(f"a second scan of the same paper must be EXISTS, got: {text}")

        # Run again: every file already in the library is the same bytes, so no lookup is made for it
        pf = import_test_module(papers)
        code, text = printed(pf.cmd_import, args)
        if text.strip().splitlines()[-1] != "IMPORTED 0 | EXISTS 1 | DUPLICATE_BYTES 4 | NO_MATCH 1 | NO_DOI 1":
            fail(f"a second import of the same folder must skip by bytes, got: {text}")
        if any("id=1003" in call for call in pf.http_get.calls):
            fail("a file whose bytes are in the index must cost no lookup")

        # A stale index row, its file deleted by hand, must not make the same bytes DUPLICATE_BYTES
        stale = pathlib.Path(tmp) / "papers-stale"
        pf = import_test_module(stale)
        stale.mkdir()
        pf.write_index([{"saved_at": "2026-01-01T00:00:00", "topic": "Gone", "pmid": "1001",
                         "file": "Gone/deleted by hand [PMID 1001].pdf", "sha256": pf.sha256_of(source / "scan.pdf")}])
        args_scan = types.SimpleNamespace(**{**vars(args), "files": [str(source / "scan.pdf")]})
        code, text = printed(pf.cmd_import, args_scan)
        if code != 0 or "IMPORTED  " not in text or not (stale / "Peri-implantitis").exists():
            fail(f"a row whose file is gone must not count as a duplicate, got {code}: {text}")

        # A relative path keeps a parent folder name: "." and ".." are folders, not empty names
        cwd = os.getcwd()
        (source / "sub").mkdir()
        os.chdir(source / "sub")
        try:
            listed = pf.pdf_files(["."]), pf.pdf_files([".."])
        finally:
            os.chdir(cwd)
        if listed[0] or not listed[1] or not all(f.is_absolute() and f.parent.name == "Peri-implantitis"
                                                 for f in listed[1]):
            fail(f"pdf_files must give absolute, normalized paths so --topic-from-parent has a name, got {listed!r}")

        # A folder that cannot be read is UNREADABLE, counted, and the run exits 2
        if os.geteuid() != 0:  # as root every folder can be read, so there is nothing to see
            locked = pathlib.Path(tmp) / "locked" / "Peri-implantitis"
            (locked / "closed").mkdir(parents=True)
            (locked / "closed" / "hidden [PMID 1001].pdf").write_bytes(same)
            (locked / "open [PMID 1003].pdf").write_bytes(b"%PDF-1.4 readable\n")
            (locked / "closed").chmod(0)
            try:
                pf = import_test_module(pathlib.Path(tmp) / "papers-locked")
                pf.doi_in_pdf = lambda pdf: ""
                args_locked = types.SimpleNamespace(**{**vars(args), "files": [str(locked.parent)], "dry_run": True})
                code, text = printed(pf.cmd_import, args_locked)
            finally:
                (locked / "closed").chmod(0o755)
            if code != 2 or "UNREADABLE  " + str(locked / "closed") not in text \
                    or not text.strip().endswith("| UNREADABLE 1"):
                fail(f"an unreadable folder must be reported, counted and make the run exit 2, got {code}: {text}")

        # A copy that fails is ERROR, and the next copy of the same paper is still imported
        failing = pathlib.Path(tmp) / "papers-failing"
        second = pathlib.Path(tmp) / "second" / "Peri-implantitis"
        second.mkdir(parents=True)
        (second / "a [PMID 1001].pdf").write_bytes(same)
        (second / "b [PMID 1001].pdf").write_bytes(same)
        pf = import_test_module(failing)
        real_copy, calls = pf.shutil.copyfile, []

        def copy_once_failing(src: str, dst: str) -> None:
            calls.append(src)
            if len(calls) == 1:
                raise OSError(28, "No space left on device")
            real_copy(src, dst)
        pf.shutil.copyfile = copy_once_failing
        args_second = types.SimpleNamespace(**{**vars(args), "files": [str(second)]})
        code, text = printed(pf.cmd_import, args_second)
        if text.strip().splitlines()[-1] != "IMPORTED 1 | EXISTS 0 | DUPLICATE_BYTES 0 | NO_MATCH 0 | NO_DOI 0 | ERROR 1":
            fail(f"a failed copy must be ERROR and must not make the next copy a duplicate, got: {text}")
        if "ERROR  " + str(second / "a [PMID 1001].pdf") not in text or "No space left" not in text:
            fail(f"the ERROR line must name the file and the fault, got: {text}")

        # A copy that stops half way leaves no truncated PDF under the paper's name and no
        # .part file, and the next copy of the same paper is imported
        halfway = pathlib.Path(tmp) / "papers-halfway"
        pf = import_test_module(halfway)
        real_copy, targets = pf.shutil.copyfile, []

        def copy_once_halfway(src: str, dst: str) -> None:
            targets.append(dst)
            if len(targets) == 1:
                pathlib.Path(dst).write_bytes(same[:10])
                raise OSError(28, "No space left on device")
            real_copy(src, dst)
        pf.shutil.copyfile = copy_once_halfway
        code, text = printed(pf.cmd_import, args_second)
        left = sorted(f.name for f in (halfway / "Peri-implantitis").iterdir() if f.suffix != ".bib")
        if text.strip().splitlines()[-1] != "IMPORTED 1 | EXISTS 0 | DUPLICATE_BYTES 0 | NO_MATCH 0 | NO_DOI 0 | ERROR 1" \
                or left != [saved[1]] or (halfway / "Peri-implantitis" / saved[1]).read_bytes() != same:
            fail(f"a copy that stops half way must leave no truncated PDF and no .part file, got {left!r}: {text}")
        if not all(t.endswith(".pdf.part") for t in targets) \
                or [r["file"] for r in pf.index_rows()] != ["Peri-implantitis/" + saved[1]]:
            fail(f"a copy must go to a .part name first, and only the whole copy is indexed, got {targets!r}")

        # get writes through the same guard
        target = halfway / "Peri-implantitis" / "download [PMID 1002].pdf"

        def write_halfway(part: pathlib.Path) -> None:
            part.write_bytes(b"%PDF-1.4 half")
            raise OSError(28, "No space left on device")
        try:
            pf.into_place(target, write_halfway)
        except OSError:
            pass
        else:
            fail("into_place must raise the fault again")
        if target.exists() or target.with_name(target.name + ".part").exists():
            fail("a write that stops half way must leave no file under the paper's name and no .part file")
        pf.into_place(target, lambda part: part.write_bytes(b"%PDF-1.4 whole"))
        if target.read_bytes() != b"%PDF-1.4 whole" or target.with_name(target.name + ".part").exists():
            fail("a whole write must land under the paper's name with no .part file left")
        if (ROOT / PAPER_FETCH).read_text(encoding="utf-8").count("into_place(path, lambda part: ") != 2:
            fail("get and import must both write the PDF through into_place")

    help_text = run([sys.executable, PAPER_FETCH, "import", "--help"]).stdout
    for flag in ("--topic-from-parent", "--dry-run"):
        if flag not in help_text:
            fail(f"paper_fetch.py import --help does not list {flag}")
    if "TITLE_MATCH = 0.85" not in (ROOT / PAPER_FETCH).read_text(encoding="utf-8"):
        fail("a title found by a file name must need a similarity above 0.85")


def test_paper_fetch_title_guard() -> None:
    """A paper found by the title in a file name is taken only when the numbers in the title,
    the year and the first author agree with the name and it is not a comment or correction:
    a sibling record (Part II for Part I, 10-year for 5-year, "Comment on") is refused."""
    with tempfile.TemporaryDirectory() as tmp:
        source = pathlib.Path(tmp) / "source" / "Bone levels"
        source.mkdir(parents=True)
        long_title = "Invented long report on marginal bone level changes around implants in the posterior maxilla"
        names = ["2020 - Example - Invented follow-up study Part I.pdf",
                 "2020 - Example - Invented outcomes after 5 years of loading.pdf",
                 f"2020 - Example - {long_title}.pdf",
                 "2015 - Example - Invented sound paper about bone levels.pdf",
                 "2020 - Other - Invented sound paper about bone levels.pdf",
                 "2020 - Example T - Invented sound paper about bone levels.pdf",
                 "2021 - Example - Invented crossref only paper.pdf",
                 # round 2 of the review
                 "2021 - Example - Comment on: Invented reply target paper with a fairly long title about implants.pdf",
                 f"2021 - Example - Comment on: {long_title}.pdf",
                 "Invented consensus report on peri-implant diseases.pdf",
                 "Invented single plain title paper.pdf",
                 "Example et al. - 2020 - Invented zotero style paper.pdf",
                 "2020 - Example - Invented five-year results of something.pdf",
                 "2020 - Lindhe and Example - Invented sound paper about bone levels.pdf",
                 "2020 - Example, Lindhe - Invented sound paper about bone levels.pdf",
                 # round 3 of the review
                 "Example et al. - 2018 - Invented consensus report on peri-implant diseases.pdf",
                 "2020 - Example - Invented classic paper on bone.pdf",
                 "2020 - Example - Invented short implants v long implants.pdf",
                 # round 4 of the review: a Crossref sibling or comment cannot lend its DOI
                 "2020 - Example - Invented no-doi part study Part I.pdf",
                 "2020 - Example - Invented no-doi comment target study on marginal bone.pdf"]
        for n, name in enumerate(names):
            (source / name).write_bytes(f"%PDF-1.4 invented file {n}\n".encode())
        before = sorted(f.name for f in source.iterdir())
        crossref = {"message": {"items": [{"DOI": "10.1234/CR.2105", "title": ["Invented crossref only paper"],
                                           "issued": {"date-parts": [[2021, 3]]}, "author": [{"family": "Example", "given": "A"}],
                                           "container-title": ["Invented J"]}]}}
        openalex = {"ids": {}, "title": "Invented crossref only paper", "publication_year": 2021,
                    "authorships": [{"author": {"display_name": "A Example"}}],
                    "primary_location": {"source": {"display_name": "Invented J"}}, "open_access": {"oa_status": "green"}}
        twins = json.dumps({"result": {"uids": ["2107", "2108"], **{
            pmid: {"uid": pmid, "title": "Invented consensus report on peri-implant diseases.", "source": journal,
                   "pubdate": "2018 Jun", "authors": [{"name": "Example A"}],
                   "articleids": [{"idtype": "pubmed", "value": pmid}]}
            for pmid, journal in (("2107", "Invented J"), ("2108", "Other Invented J"))}}}).encode()
        classic = {"message": {"items": [{"DOI": "10.1234/classic.2112", "title": ["Invented classic paper on bone"],
                                          "issued": {"date-parts": [[2020]]}, "author": [{"family": "Example"}],
                                          "container-title": ["Invented J"]}]}}
        def crossref_one(doi: str, title: str) -> bytes:
            return json.dumps({"message": {"items": [{"DOI": doi, "title": [title], "issued": {"date-parts": [[2020]]},
                                                      "author": [{"family": "Example"}], "container-title": ["Invented J"]}]}}).encode()
        papers = pathlib.Path(tmp) / "papers"
        pf = load_paper_fetch(papers, [
            ("Invented+no-doi+part+study+Part+I%5Bti%5D", pubmed_found("2114")),
            ("id=2114", pubmed_summary("2114", "Invented no-doi part study Part I")),
            ("query.bibliographic=Invented+no-doi+part+study+Part+I", crossref_one("10.1234/part.2", "Invented no-doi part study Part II")),
            ("Invented+no-doi+comment+target+study+on+marginal+bone%5Bti%5D", pubmed_found("2115")),
            ("id=2115", pubmed_summary("2115", "Invented no-doi comment target study on marginal bone")),
            ("query.bibliographic=Invented+no-doi+comment+target+study+on+marginal+bone",
             crossref_one("10.1234/comment.2115", "Comment on: Invented no-doi comment target study on marginal bone")),
            ("Invented+classic+paper+on+bone%5Bti%5D", pubmed_found("2112")),
            ("id=2112", pubmed_summary("2112", "Invented classic paper on bone")),
            ("query.bibliographic=Invented+classic+paper+on+bone", json.dumps(classic).encode()),
            ("Invented+short+implants", pubmed_found("2113")),
            ("id=2113", pubmed_summary("2113", "Invented short implants versus long implants")),
            ("Invented+reply+target", pubmed_found("2106")),
            ("id=2106", pubmed_summary("2106", "Invented reply target paper with a fairly long title about implants")),
            ("Invented+consensus+report+on+peri-implant+diseases%5Bti%5D", pubmed_found("2107", "2108")),
            ("id=2107%2C2108", twins),
            ("Invented+zotero+style", pubmed_found("2110")),
            ("id=2110", pubmed_summary("2110", "Invented zotero style paper")),
            ("Invented+five-year+results", pubmed_found("2111")),
            ("id=2111", pubmed_summary("2111", "Invented 5-year results of something")),
            ("Part+I%5Bti%5D", pubmed_found("2101")),
            ("id=2101", pubmed_summary("2101", "Invented follow-up study Part II")),
            ("after+5+years", pubmed_found("2102")),
            ("id=2102", pubmed_summary("2102", "Invented outcomes after 10 years of loading")),
            ("Invented+long+report", pubmed_found("2103")),
            ("id=2103", pubmed_summary("2103", "Comment on: " + long_title)),
            ("Invented+sound+paper", pubmed_found("2104")),
            ("id=2104", pubmed_summary("2104", "Invented sound paper about bone levels")),
            ("Invented+crossref+only+paper%5Bti%5D", pubmed_found()),
            ("cr.2105%5Bdoi%5D", pubmed_found()),
            ("query.bibliographic=Invented+crossref+only+paper", json.dumps(crossref).encode()),
            ("works/doi:10.1234/cr.2105", json.dumps(openalex).encode()),
            ("api.crossref.org", b'{"message": {"items": []}}'),
        ])
        pf.doi_in_pdf = lambda pdf: ""
        pf.shutil = types.SimpleNamespace(which=lambda tool, path=None: "/usr/bin/pdftotext" if tool == "pdftotext" else None,
                                          copyfile=__import__("shutil").copyfile, copy2=tools_found().copy2,
                                          move=tools_found().move)
        args = types.SimpleNamespace(files=[str(source.parent)], topic=None, topic_from_parent=True, days=1,
                                     move=False, yes=False, dry_run=False, no_figures=True, search_names=True)
        code, text = printed(pf.cmd_import, args)
        expected = "IMPORTED 9 | EXISTS 1 | DUPLICATE_BYTES 0 | NO_MATCH 8 | NO_DOI 2"
        if code != 2 or text.strip().splitlines()[-1] != expected:
            fail(f"title guard: expected exit 2 and {expected!r}, got {code}: {text}")
        for reason in ("the numbers differ: 1 in the name, 2 in its title",
                       "the numbers differ: 5 in the name, 10 in its title",
                       "it is a comment, reply, letter or correction about a paper, not the paper",
                       "the name is a comment, reply, letter or correction about a paper, and this is the paper itself",
                       "the year 2015 in the name is not within a year of 2020",
                       "the first author Other in the name is not Example",
                       "the first author Lindhe and Example in the name is not Example",
                       '2 papers pass for this name: PMID 2107 "Invented consensus report on peri-implant diseases" '
                       '(Invented J 2018); PMID 2108 "Invented consensus report on peri-implant diseases" (Other Invented J '
                       "2018); add a [PMID n] or [DOI ...] tag to the name to say which one"):
            if reason not in text:
                fail(f"a refused sibling record must say why: {reason!r} missing in: {text}")
        if text.count("because it is not \"<year> - <author> - <title>\"") != 2 \
                or any("single+plain+title" in call for call in pf.http_get.calls):
            fail(f"a name without a year and an author must not be looked up, also not with --search-names, got: {text}")
        saved = sorted(f.name for f in (papers / "Bone levels").iterdir() if f.suffix == ".pdf")
        if saved != ["2020 Example - Comment on Invented long report on marginal bone level changes around implants i - Invented J [PMID 2103].pdf",
                     "2020 Example - Invented 5-year results of something - Invented J [PMID 2111].pdf",
                     "2020 Example - Invented classic paper on bone - Invented J [PMID 2112].pdf",
                     "2020 Example - Invented no-doi comment target study on marginal bone - Invented J [PMID 2115].pdf",
                     "2020 Example - Invented no-doi part study Part I - Invented J [PMID 2114].pdf",
                     "2020 Example - Invented short implants versus long implants - Invented J [PMID 2113].pdf",
                     "2020 Example - Invented sound paper about bone levels - Invented J [PMID 2104].pdf",
                     "2020 Example - Invented zotero style paper - Invented J [PMID 2110].pdf",
                     "2021 Example - Invented crossref only paper - Invented J [DOI 10.1234_cr.2105].pdf"]:
            fail(f"unexpected set of imported files: {saved!r}")
        if "EXISTS  " not in text or "(left 2020 - Example, Lindhe - Invented sound paper about bone levels.pdf" not in text:
            fail(f"a name whose first surname agrees must reach the EXISTS check, got: {text}")
        row = next(r for r in pf.index_rows() if r["pmid"] == "2112")
        if row["doi"] != "10.1234/classic.2112":
            fail(f"a PubMed paper without a DOI must take the DOI of its Crossref twin, got {row!r}")
        dois = {r["pmid"]: r["doi"] for r in pf.index_rows() if r["pmid"] in ("2114", "2115")}
        if dois != {"2114": "", "2115": ""}:
            fail(f"a Crossref Part II or comment record must not lend its DOI to a PubMed record without one, got {dois!r}")
        if sorted(f.name for f in source.iterdir()) != before:
            fail("the title guard must never delete or move a source file")
        if not any("retmax=3" in c for c in pf.http_get.calls) or not any("rows=3" in c for c in pf.http_get.calls):
            fail("the title fallback must ask PubMed and Crossref for three candidates each")
        if pf.name_parts("2020 - Example - A title [PMID 5]") != ("2020", "Example", "A title") \
                or pf.name_parts("2020 Example - A title") != ("2020", "Example", "A title") \
                or pf.name_parts("Example et al. - 2020 - A title") != ("2020", "Example et al.", "A title") \
                or pf.name_parts("Just a title") != ("", "", "Just a title"):
            fail("name_parts must read year, author and title from a file name, Zotero's order included")
        if not pf.same_author("Berglundh T", "Berglundh") or not pf.same_author("M\u00fcller et al", "Muller") \
                or not pf.same_author("Berglundh, Lindhe", "Berglundh") or pf.same_author("Lindhe and Berglundh", "Berglundh") \
                or pf.same_author("Other", "Example") or pf.same_author("", "Example"):
            fail("same_author must compare the first surname only, without case, accents or initials")
        if pf.title_numbers("Outcomes after 10 years, Part II") != [2, 10] or pf.title_numbers("five-year Part V") != [5, 5] \
                or pf.title_numbers("Part IV and part 4") != [4, 4] or pf.title_numbers("short implants v long implants") != [] \
                or pf.title_numbers("Stage III periodontitis, grade C") != [3]:
            fail("title_numbers must read digits, number words, and roman numerals only after Part, Stage and the like")


def test_paper_fetch_library_commands() -> None:
    """library rebuild-index writes one row per PDF on disk, keeping known rows without a
    lookup and resolving unknown tags once; library stats counts topics, untagged files
    and groups of files with the same bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        a, b = papers / "Topic A", papers / "Topic B"
        a.mkdir(parents=True)
        b.mkdir()
        same = b"%PDF-1.4 the same bytes\n"
        known = a / "2020 Example - Invented test paper on bone levels - Invented J [PMID 1001].pdf"
        known.write_bytes(same)
        (a / "old name [PMID 1003].pdf").write_bytes(b"%PDF-1.4 scan\n")
        (a / "[DOI 10.1234_invented.1005].pdf").write_bytes(b"%PDF-1.4 by doi\n")
        (b / "[PMID 4040].pdf").write_bytes(b"%PDF-1.4 unknown pmid\n")
        (b / "copy [PMID 1001].pdf").write_bytes(same)
        (b / "no tag here.pdf").write_bytes(b"%PDF-1.4 no tag\n")
        (b / "[DOI 10.1234_invented_2020_123].pdf").write_bytes(b"%PDF-1.4 brackets in the doi\n")
        (b / "[DOI 10.9999_nothing].pdf").write_bytes(b"%PDF-1.4 doi that resolves nowhere\n")
        pf = load_paper_fetch(papers, [
            ("id=1003", pubmed_summary("1003", "Invented scan with a DOI inside", "10.1234/invented.1003")),
            ("id=1005", pubmed_summary("1005", "Invented paper found by its DOI tag", "10.1234/invented.1005")),
            ("id=1006", pubmed_summary("1006", "Invented paper with brackets in its DOI", "10.1234/invented(2020)123")),
            ("invented.1005%5Bdoi%5D", pubmed_found("1005")),
            ("invented%282020%29123%5Bdoi%5D", pubmed_found("1006")),
            ("invented_2020_123%5Bdoi%5D", pubmed_found()),
            ("nothing%5Bdoi%5D", pubmed_found()),
            ("id=4040", json.dumps({"result": {"uids": ["4040"], "4040": {"uid": "4040", "error": "no such record"}}}).encode()),
        ])
        pf.doi_in_pdf = lambda pdf: "10.1234/invented(2020)123" if "2020_123" in pdf.name else ""
        pf.write_index([{"saved_at": "2026-01-01T00:00:00", "topic": "Topic A", "pmid": "1001",
                         "doi": "10.1234/invented.1001", "title": "Invented test paper on bone levels",
                         "file": "Topic A/" + known.name, "sha256": pf.sha256_of(known), "license": "CC BY"},
                        {"saved_at": "2026-01-01T00:00:00", "topic": "Topic A", "pmid": "1999",
                         "file": "Topic A/gone [PMID 1999].pdf"}])
        code, text = printed(pf.rebuild_index)
        rows = pf.index_rows()
        expected = [("Topic A/" + known.name, "1001"), ("Topic A/[DOI 10.1234_invented.1005].pdf", "1005"),
                    ("Topic A/old name [PMID 1003].pdf", "1003"),
                    ("Topic B/[DOI 10.1234_invented_2020_123].pdf", "1006"), ("Topic B/[DOI 10.9999_nothing].pdf", ""),
                    ("Topic B/[PMID 4040].pdf", "4040"), ("Topic B/copy [PMID 1001].pdf", "1001")]
        if code != 0 or [(r["file"], r["pmid"]) for r in rows] != expected:
            fail(f"rebuild-index rows: expected {expected!r}, got {[(r['file'], r['pmid']) for r in rows]!r}: {text}")
        if rows[0]["license"] != "CC BY" or rows[6]["license"] != "CC BY" or rows[6]["title"] != rows[0]["title"]:
            fail("a known row must be kept, also for a second file with the same bytes")
        if rows[1]["doi"] != "10.1234/invented.1005" or rows[2]["title"] != "Invented scan with a DOI inside":
            fail(f"unknown tags must be resolved, got {rows[1]!r} {rows[2]!r}")
        if rows[3]["doi"] != "10.1234/invented(2020)123":
            fail(f"a DOI tag that cannot be read back must fall back to the DOI inside the PDF, got {rows[3]!r}")
        if rows[4]["doi"] or rows[4]["title"] or rows[4]["source"] != "on disk":
            fail(f"a DOI read from a name that resolves nowhere must not be stored, got {rows[4]!r}")
        if rows[5]["title"] or rows[5]["source"] != "on disk" or rows[5]["oa_status"] != "unknown":
            fail(f"a PMID tag that matches no paper keeps a row with the PMID and file only, got {rows[5]!r}")
        if any(len(r["sha256"]) != 64 for r in rows):
            fail("every row must carry the file's sha256")
        if any("id=1001" in call for call in pf.http_get.calls):
            fail("a row the index already holds must cost no lookup")
        last = text.strip().splitlines()[-1]
        if "kept 2 | added 3 | no metadata 2 | dropped 1 | files without a tag 1" not in last or "NO_TAG  Topic B/no tag here.pdf" not in text:
            fail(f"rebuild-index must report kept, added, no metadata, dropped and untagged, got: {text}")

        # The next rebuild resolves placeholder rows again: the DOI is known now, the PMID still is not
        answers = list(pf.http_get.answers) + [
            ("id=1007", pubmed_summary("1007", "Invented paper that resolves on the second try", "10.9999/nothing")),
            ("nothing%5Bdoi%5D", pubmed_found("1007"))]
        pf.http_get = FakeNetwork([a for a in answers if a[0] != "nothing%5Bdoi%5D" or a[1] != pubmed_found()])
        code, text = printed(pf.rebuild_index)
        rows = pf.index_rows()
        if code != 0 or rows[4]["title"] != "Invented paper that resolves on the second try" or rows[4]["doi"] != "10.9999/nothing":
            fail(f"a placeholder row must be resolved again on the next rebuild, got {rows[4]!r}: {text}")
        if rows[5]["title"] or "kept 5 | added 1 | no metadata 1 | dropped 0" not in text.strip().splitlines()[-1]:
            fail(f"a placeholder that still resolves nowhere stays one, and full rows are kept, got: {text}")

        code, text = printed(pf.library_stats)
        lines = text.splitlines()
        if code != 0 or lines[1].split() != ["3", "Topic", "A"] or lines[2].split() != ["5", "Topic", "B"]:
            fail(f"stats must count PDFs per topic, got: {text}")
        if "PAPERS  8 PDF files in 2 topic folders | 7 index rows" not in text:
            fail(f"stats must count files and index rows, got: {text}")
        if "NO_TAG  1 file(s)" not in text or "Topic B/no tag here.pdf" not in text:
            fail(f"stats must list files without a tag, got: {text}")
        if "DUPLICATE_BYTES  1 group(s)" not in text or "Topic B/copy [PMID 1001].pdf" not in text:
            fail(f"stats must list groups of files with the same bytes, got: {text}")
    help_text = run([sys.executable, PAPER_FETCH, "library", "--help"]).stdout
    if "rebuild-index" not in help_text or "stats" not in help_text:
        fail("paper_fetch.py library --help must list rebuild-index and stats")


def test_paper_fetch_rebuild_keeps_an_unreadable_doi_tag() -> None:
    """A DOI tag that does not read like a DOI is never sent. rebuild-index still keeps the row
    of such a file, with the user's own columns, and else looks for the DOI inside the PDF."""
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"
        topic = papers / "Topic A"
        topic.mkdir(parents=True)
        names = ["a known [DOI 10.1234-invented.1].pdf", "b inside [DOI 10.1234-invented.2].pdf",
                 "c inside [DOI Testname Maria].pdf", "d nothing [DOI Testname Paul].pdf"]
        for name in names:
            (topic / name).write_bytes(b"%PDF-1.4 " + name.encode())
        pf = load_paper_fetch(papers, [("api.openalex.org", b"{}")] + [a for n in (2, 3) for a in (
            (f"invented.{n}%5Bdoi%5D", pubmed_found(f"100{n}")),
            (f"id=100{n}", pubmed_summary(f"100{n}", f"Invented paper {n}", f"10.1234/invented.{n}")))])
        pf.doi_in_pdf = lambda pdf: {"b": "10.1234/invented.2", "c": "10.1234/invented.3"}.get(pdf.name[0], "")
        pf.write_index([{"saved_at": "2026-01-01T00:00:00", "topic": "Topic A", "doi": "10.1234/invented.1",
                         "title": "Invented paper 1", "file": "Topic A/" + names[0], "my notes": "read, good"}])
        code, text = printed(pf.rebuild_index)
        rows = pf.index_rows()
        got = [(r["title"], r.get("my notes", "")) for r in rows]
        if code != 0 or got != [("Invented paper 1", "read, good"), ("Invented paper 2", ""), ("Invented paper 3", ""), ("", "")]:
            fail(f"rebuild-index must keep the row of a file with an unreadable DOI tag and else use the DOI inside, got {got!r}: {text}")
        if any("estname" in call or "invented.1" in call or "10.1234-" in call for call in pf.http_get.calls):
            fail(f"the words of a tag that is no DOI must never be sent, got {pf.http_get.calls!r}")
        if "kept 1 | added 2 | no metadata 1 | dropped 0 | files without a tag 0" not in text or "DOI tag matched no paper" not in text:
            fail(f"rebuild-index must count these files as tagged and drop nothing, got: {text}")
        if "NO_TAG  0 file(s)" not in printed(pf.library_stats)[1]:
            fail("library stats must count a file with an unreadable DOI tag as tagged, as rebuild-index does")


def test_paper_fetch_sources_and_safety() -> None:
    """OpenAIRE links, the '%PDF' check, the count line, the key redirect rule, poppler limits."""
    found = {"results": [
        {"pids": [{"scheme": "doi", "value": "10.1234/invented.601"}], "instances": [
            {"accessRight": {"label": "OPEN"}, "urls": ["https://repository.example/601.pdf",
                                                        "https://pubmed.ncbi.nlm.nih.gov/601"]},
            {"accessRight": {"label": "CLOSED"}, "urls": ["https://publisher.example/closed.pdf"]},
            {"accessRight": None, "urls": ["https://publisher.example/unknown.pdf"]}]},
        {"pids": [{"scheme": "doi", "value": "10.9999/another.paper"}], "instances": [
            {"accessRight": {"label": "OPEN"}, "urls": ["https://repository.example/other.pdf"]}]}]}
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("api.openaire.eu/graph/v3/research-products", json.dumps(found).encode()),
            ("https://repository.example/601.pdf", b"<html>This page is not a PDF</html>"),
        ])
        paper = invented_paper(doi="10.1234/invented.601")
        if pf.openaire_pdfs(paper) != ["https://repository.example/601.pdf"]:
            fail(f"OpenAIRE: only open-access links of the same DOI count, got {pf.openaire_pdfs(paper)!r}")
        labels = [label for label, _ in pf.pdf_candidates(paper)]
        if labels != ["open-access copy via OpenAIRE"]:
            fail(f"expected OpenAIRE as the only source that answered, got {labels!r}")
        data, _, _, failed = pf.download_pdf(paper)
        if data is not None or failed != [("https://repository.example/601.pdf", "")]:
            fail("an answer that does not start with %PDF must never be saved")

        # A malformed OpenAIRE answer: non-string entries are dropped, a string is not a list
        malformed = {"results": [{"pids": [{"scheme": "doi", "value": "10.1234/invented.601"}], "instances": [
            {"accessRight": {"label": "OPEN"}, "urls": [None, 5, "https://repository.example/a.pdf"]},
            {"accessRight": {"label": "OPEN"}, "urls": "https://repository.example/b.pdf"}]}]}
        pf.http_get = FakeNetwork([("api.openaire.eu/graph/v3/research-products", json.dumps(malformed).encode())])
        if pf.openaire_pdfs(paper) != ["https://repository.example/a.pdf"]:
            fail(f"OpenAIRE: only string links from a list count, got {pf.openaire_pdfs(paper)!r}")

        # Resolver links are not repository copies: doi.org and pubmed instances alone give no candidate
        resolver_only = {"results": [{"pids": [{"scheme": "doi", "value": "10.1234/invented.601"}], "instances": [
            {"accessRight": {"label": "OPEN"}, "urls": ["https://doi.org/10.1234/invented.601"]},
            {"accessRight": {"label": "OPEN"}, "urls": ["https://dx.doi.org/10.1234/invented.601",
                                                        "https://pubmed.ncbi.nlm.nih.gov/601"]}]}]}
        pf.http_get = FakeNetwork([("api.openaire.eu/graph/v3/research-products", json.dumps(resolver_only).encode())])
        if pf.openaire_pdfs(paper) != []:
            fail(f"OpenAIRE: a doi.org or dx.doi.org link is a resolver, not a copy, got {pf.openaire_pdfs(paper)!r}")
        if [label for label, _ in pf.pdf_candidates(paper)]:
            fail("a record with only doi.org and pubmed instances must yield no candidate")

        results = ([("SAVED", "PubMed Central")] * 10 + [("SAVED", "OpenAlex")] * 2
                   + [("OPEN_MANUALLY", "")] * 8 + [("NO_FREE_COPY", "")] * 20)
        expected = "SAVED 12: PubMed Central 10, OpenAlex 2 | OPEN_MANUALLY 8 | NO_FREE_COPY 20"
        if pf.count_line(results) != expected:
            fail(f"count line: expected {expected!r}, got {pf.count_line(results)!r}")
        code, text = printed(pf.finish_run, [("EXISTS", ""), ("NOT_FOUND", "")])
        if code != 2 or text.strip() != "SAVED 0 | EXISTS 1 | OPEN_MANUALLY 0 | NO_FREE_COPY 0 | NOT_FOUND 1":
            fail(f"count line for EXISTS and NOT_FOUND is wrong: {code} {text!r}")

        keyed = urllib.request.Request("https://api.core.ac.uk/v3/search/works/?q=x",
                                       headers={"Authorization": "Bearer invented-test-key"})
        rule = pf.SameHostRedirects()
        for target in ("https://elsewhere.example/v3/", "http://api.core.ac.uk/v3/search/works/"):
            try:
                rule.redirect_request(keyed, None, 301, "Moved", {}, target)
            except urllib.error.HTTPError:
                continue
            fail(f"a request with an API key must not follow a redirect to {target}")
        if rule.redirect_request(keyed, None, 301, "Moved", {}, "https://api.core.ac.uk/v3/other/") is None:
            fail("a redirect that stays on the same https host must still work")

        pf.subprocess = FakeProcesses(stdout="")
        pf.pdf_captions(pathlib.Path(tmp) / "invented.pdf")
        if not pf.subprocess.options or not pf.subprocess.options[0].get("timeout"):
            fail("poppler calls must have a time limit")
        pf.shutil = tools_found("pdfinfo", "pdftotext")
        pf.subprocess = FakeProcesses(stdout="doi:10.1234/invented.601 on page 1")
        if pf.doi_in_pdf(pathlib.Path(tmp) / "invented.pdf") != "10.1234/invented.601":
            fail("import must read the DOI printed in the PDF")
        if pf.subprocess.options[0].get("timeout") != pf.POPPLER_TIMEOUT:
            fail(f"import's poppler calls must use POPPLER_TIMEOUT, got {pf.subprocess.options!r}")
        pf.shutil = tools_found()
        calls = [printed(pf.pdf_figures, pathlib.Path(tmp) / "invented.pdf", pathlib.Path(tmp))
                 for _ in range(2)]
        if [figures for figures, _ in calls] != [[], []]:
            fail("without poppler, pdf_figures must return no figures")
        if "brew install poppler" not in calls[0][1] or "poppler-utils" not in calls[0][1] or calls[1][1]:
            fail(f"without poppler, the install help must print once, got {[t for _, t in calls]!r}")


FIGURE_SCRIPT = "research-critic/scripts/figure_overlap.py"


class Skip(Exception):
    """A test that cannot run here, for a stated reason. Printed as SKIP, never as OK."""


def missing_library(exc, find=importlib.util.find_spec):
    """The library of the figure check that this computer lacks, when that is what stopped a test; otherwise None."""
    name = (getattr(exc, "name", None) or "").split(".")[0] if isinstance(exc, ModuleNotFoundError) else ""
    return name if name in ("numpy", "PIL", "pymupdf", "pypdf") and find(name) is None else None


def load_figure_overlap():
    try:
        import numpy  # noqa: F401
    except ImportError as exc:
        raise Skip(f"needs numpy ({exc})")
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        try:
            import pypdf  # noqa: F401
            import PIL  # noqa: F401
        except ImportError as exc:
            raise Skip(f"needs pymupdf, or pypdf and pillow ({exc})")
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("figure_overlap_under_test", ROOT / FIGURE_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


def _pymupdf_for_test_pdfs():
    try:
        import pymupdf
    except ImportError as exc:
        raise Skip(f"building this test PDF needs pymupdf ({exc})")
    return pymupdf


def _tissue(seed: int, h: int, w: int):
    """Grey picture with blobs and fine grain, like a histology field: no flat areas, no repeats."""
    import numpy as np
    rng = np.random.default_rng(seed)
    coarse = rng.random((h // 6 + 2, w // 6 + 2))
    ys, xs = np.linspace(0, coarse.shape[0] - 1.001, h), np.linspace(0, coarse.shape[1] - 1.001, w)
    y0, x0 = ys.astype(int), xs.astype(int)
    fy, fx = (ys - y0)[:, None], (xs - x0)[None, :]
    c = coarse
    blobs = (c[y0][:, x0] * (1 - fy) * (1 - fx) + c[y0 + 1][:, x0] * fy * (1 - fx)
             + c[y0][:, x0 + 1] * (1 - fy) * fx + c[y0 + 1][:, x0 + 1] * fy * fx)
    picture = 0.8 * blobs + 0.2 * rng.random((h, w))
    return (255 * (picture - picture.min()) / (picture.max() - picture.min())).astype(np.uint8)


def _enlarge(picture, factor: float):
    """Bilinear resize written here, apart from the script, so the test does not grade the script with itself."""
    import numpy as np
    h, w = picture.shape
    nh, nw = int(round(h * factor)), int(round(w * factor))
    ys, xs = np.linspace(0, h - 1.001, nh), np.linspace(0, w - 1.001, nw)
    y0, x0 = ys.astype(int), xs.astype(int)
    fy, fx = (ys - y0)[:, None], (xs - x0)[None, :]
    p = picture.astype(float)
    out = (p[y0][:, x0] * (1 - fy) * (1 - fx) + p[y0 + 1][:, x0] * fy * (1 - fx)
           + p[y0][:, x0 + 1] * (1 - fy) * fx + p[y0 + 1][:, x0 + 1] * fy * fx)
    return out.astype(np.uint8)


def test_research_critic_has_a_figure_check() -> None:
    """The report carries a Figure check line, and Phase 6B says how to check, what a candidate is, and no intent."""
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    template = critic[critic.index("### Short report (default)"):critic.index("### Full report")]
    if "[Figure check:" not in template:
        fail("the Quick Verdict template of research-critic needs a [Figure check: ...] line")
    if "## Phase 6B: Figure check" not in critic:
        fail("research-critic needs a Phase 6B: Figure check")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    for needed in ("python3 scripts/figure_overlap.py", "by eye", "not a finding", "never state or suggest intent",
                   "no repeated picture part found"):
        if needed not in phase:
            fail(f"Phase 6B must contain {needed!r}")
    if "figure check" not in critic[critic.index("### Full report"):critic.index("## Example Prompts")]:
        fail("the full-report fallback list must name the figure check")


def test_figure_overlap_finds_a_crop_shown_again_at_another_magnification() -> None:
    """The same field cropped and enlarged 1.6 times inside another figure: one finding, scale about 1.6."""
    fo = load_figure_overlap()
    first = _tissue(1, 300, 320)
    second = _tissue(2, 340, 360)
    crop = _enlarge(first[60:180, 80:200], 1.6)
    second[20:20 + crop.shape[0], 30:30 + crop.shape[1]] = crop
    found = fo.find_repeats([("Figure 2", first), ("Figure 5", second)])
    pairs = [(f["a"], f["b"]) for f in found]
    if len(found) != 1 or sorted(pairs[0]) != ["Figure 2", "Figure 5"]:
        fail(f"expected one finding linking Figure 2 and Figure 5, got {found!r}")
    ratio = found[0]["scale"] if found[0]["a"] == "Figure 2" else 1 / found[0]["scale"]
    if not 1.4 <= ratio <= 1.8:
        fail(f"the crop was enlarged 1.6 times, the script says {ratio:.2f}")


def test_figure_overlap_finds_a_mirrored_copy() -> None:
    fo = load_figure_overlap()
    first = _tissue(3, 260, 260)
    second = _tissue(4, 260, 260)
    second[40:200, 50:210] = first[70:230, 30:190][:, ::-1]
    found = fo.find_repeats([("Figure 1a", first), ("Figure 1d", second)])
    if len(found) != 1 or found[0]["turn"] not in ("mirrored left-right",):
        fail(f"expected one left-right mirrored copy, got {found!r}")


def _box_covers(box, truth, share: float = 0.6) -> bool:
    x0, y0, x1, y1 = max(box[0], truth[0]), max(box[1], truth[1]), min(box[2], truth[2]), min(box[3], truth[3])
    return max(0, x1 - x0) * max(0, y1 - y0) >= share * (truth[2] - truth[0]) * (truth[3] - truth[1])


def _turned_copy_found(fo, turn_copy, labels) -> None:
    """A 160 x 160 field of Figure 1a pasted into Figure 1d after `turn_copy`: one finding, right turn, right boxes."""
    first, second = _tissue(11, 260, 300), _tissue(12, 280, 260)
    second[60:220, 40:200] = turn_copy(first[50:210, 100:260])
    found = fo.find_repeats([("Figure 1a", first), ("Figure 1d", second)])
    if len(found) != 1 or found[0]["turn"] not in labels:
        fail(f"expected one copy {labels}, got {found!r}")
    f = found[0]
    truth = {"Figure 1a": [100, 50, 260, 210], "Figure 1d": [40, 60, 200, 220]}
    if not (_box_covers(f["box_a"], truth[f["a"]]) and _box_covers(f["box_b"], truth[f["b"]])):
        fail(f"the boxes miss the copied field: {f!r}")


def test_figure_overlap_finds_a_copy_turned_90_degrees() -> None:
    import numpy as np
    fo = load_figure_overlap()
    either = ("turned 90 degrees to the left", "turned 90 degrees to the right")
    _turned_copy_found(fo, lambda part: np.rot90(part, 1), either)
    _turned_copy_found(fo, lambda part: np.rot90(part, 3), either)


def test_figure_overlap_finds_a_copy_turned_90_degrees_and_mirrored() -> None:
    import numpy as np
    fo = load_figure_overlap()
    _turned_copy_found(fo, lambda part: part.T.copy(), ("turned 90 degrees and mirrored",))
    _turned_copy_found(fo, lambda part: np.rot90(part, 2).T.copy(), ("turned 90 degrees the other way and mirrored",))


def test_figure_overlap_finds_a_repeat_inside_one_picture() -> None:
    fo = load_figure_overlap()
    panel = _tissue(5, 280, 400)
    panel[150:250, 260:380] = panel[20:120, 30:150]
    found = fo.find_repeats([("Figure 3", panel)])
    if len(found) != 1 or found[0]["a"] != "Figure 3" or found[0]["b"] != "Figure 3":
        fail(f"expected one repeat inside Figure 3, got {found!r}")


def test_figure_overlap_stays_quiet_on_different_pictures_and_charts() -> None:
    """Different fields, and a bar chart with grid lines, give no finding."""
    import numpy as np
    fo = load_figure_overlap()
    chart = np.full((300, 400), 255, np.uint8)
    chart[::30, :] = 120
    for left, height in ((40, 150), (140, 220), (240, 90), (330, 180)):
        chart[280 - height:280, left:left + 50] = 60
    found = fo.find_repeats([("Figure 1", _tissue(6, 300, 300)), ("Figure 2", _tissue(7, 300, 300)),
                             ("Figure 3", chart)])
    if found:
        fail(f"different pictures must give no finding, got {found!r}")


def test_figure_overlap_ignores_a_symmetric_object() -> None:
    """An implant or a tooth looks the same mirrored: one object matching its own mirror image is no repeat."""
    fo = load_figure_overlap()
    half = _tissue(10, 300, 150)
    symmetric = _tissue(11, 300, 400)
    symmetric[:, 50:350] = __import__("numpy").hstack([half, half[:, ::-1]])
    found = fo.find_repeats([("Figure 2", symmetric)])
    if found:
        fail(f"a symmetric object is not a repeated picture, got {found!r}")


def _band(seed: int, h: int, w: int):
    """A dark textured band crossing a light slide diagonally: tissue edge on empty background."""
    import numpy as np
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    inside = np.abs(yy - 0.8 * xx - 40) < 35
    picture = 235 + 4 * rng.standard_normal((h, w))
    picture[inside] = 0.6 * _tissue(seed + 100, h, w)[inside] + 30
    return np.clip(picture, 0, 255).astype(np.uint8)


def test_figure_overlap_stays_quiet_on_two_different_tissue_edges() -> None:
    """Two different sections whose tissue edge runs the same way are not a repeat."""
    fo = load_figure_overlap()
    found = fo.find_repeats([("Figure 4", _band(12, 300, 300)), ("Figure 6", _band(13, 300, 300))])
    if found:
        fail(f"two different tissue edges are not a repeat, got {found!r}")


def _ring(seed: int, size: int = 170):
    """A ring of tissue on an empty light slide, like a section through a sinus with an empty centre."""
    import numpy as np
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size]
    radius = np.hypot(yy - size / 2, xx - size / 2)
    ring = (radius < 70) & (radius > 46)
    picture = 236 + 3 * rng.standard_normal((size, size))
    picture[ring] = 0.6 * _tissue(seed + 200, size, size)[ring] + 30
    return np.clip(picture, 0, 255).astype(np.uint8)


def test_figure_overlap_finds_a_section_shown_again_on_an_empty_slide() -> None:
    """A thin section on empty slide, reused in another panel, is found; a different section is not."""
    import numpy as np
    fo = load_figure_overlap()
    first = np.full((220, 400), 238, np.uint8)
    first[20:190, 20:190] = _ring(21)
    second = np.full((220, 400), 238, np.uint8)
    second[25:195, 200:370] = _ring(21)
    second[25:195, 10:180] = _ring(22)
    found = fo.find_repeats([("Figure 1", first), ("Figure 4", second)])
    if len(found) != 1:
        fail(f"expected the reused section only, got {found!r}")
    box = found[0]["box_b"] if found[0]["b"] == "Figure 4" else found[0]["box_a"]
    if box[0] < 180:
        fail(f"the finding must point at the reused section on the right, got {found!r}")


def test_figure_overlap_drops_parts_alike_only_in_coarse_shape() -> None:
    """Same coarse shading but different fine detail is not a copy: every candidate needs pixel agreement."""
    import numpy as np
    fo = load_figure_overlap()
    first = _tissue(31, 256, 256).astype(np.float32)
    coarse = fo.resize(fo.resize(first, 1 / 8), 8)
    noise = np.random.default_rng(32).standard_normal((255, 255)).astype(np.float32)
    fine = np.pad(noise - fo.resize(fo.resize(noise, 1 / 3), 3), ((0, 1), (0, 1)))
    second = np.clip(coarse + 25 * fine, 0, 255).astype(np.uint8)
    found = fo.find_repeats([("Figure 1", first.astype(np.uint8)), ("Figure 2", second)])
    if found:
        fail(f"coarse look-alikes are not a copy, got {[(f['tiles'], f['agreement']) for f in found]!r}")


def test_figure_overlap_scores_a_true_copy_near_one() -> None:
    """A reused part, enlarged, keeps a high pixel agreement."""
    fo = load_figure_overlap()
    first = _tissue(1, 300, 320)
    second = _tissue(2, 340, 360)
    crop = _enlarge(first[60:180, 80:200], 1.6)
    second[20:20 + crop.shape[0], 30:30 + crop.shape[1]] = crop
    found = fo.find_repeats([("Figure 2", first), ("Figure 5", second)])
    if len(found) != 1 or found[0]["agreement"] < 0.8:
        fail(f"expected one candidate with agreement of 0.8 or more, got {found!r}")


def test_figure_overlap_marks_graphics_apart_from_photos() -> None:
    """A repeated label or chart part is marked as a graphic; a repeated tissue field as a photo."""
    import numpy as np
    fo = load_figure_overlap()
    rng = np.random.default_rng(14)
    label = np.full((160, 260), 255, np.uint8)
    for _ in range(40):
        y, x = rng.integers(20, 130), rng.integers(20, 230)
        label[y:y + rng.integers(4, 14), x:x + rng.integers(2, 10)] = 0
    other = np.full((160, 260), 255, np.uint8)
    other[10:170 - 20, :] = label[10:150, :]
    photo = _tissue(15, 260, 260)
    photo_again = _tissue(16, 260, 260)
    photo_again[30:190, 40:200] = photo[50:210, 60:220]
    found = fo.find_repeats([("Figure 1", label), ("Figure 2", other), ("Figure 3", photo), ("Figure 4", photo_again)])
    looks = {tuple(sorted((f["a"], f["b"]))): f["looks_like"] for f in found}
    if looks.get(("Figure 3", "Figure 4")) != "photo":
        fail(f"the repeated tissue field must be marked photo, got {found!r}")
    if looks.get(("Figure 1", "Figure 2"), "graphic") != "graphic":
        fail(f"a repeated label must be marked graphic, got {found!r}")
    if found[0]["looks_like"] != "photo":
        fail("photos come first in the list")


def test_figure_overlap_names_the_small_area_limit() -> None:
    """A known-answer test missed most planted copies of a small area: the script, Phase 6B and README say so."""
    fo = load_figure_overlap()
    if not any("small" in line and "area" in line for line in fo.LIMITS):
        fail("the script's Limits line must say that a small repeated area can be missed")
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name, text in (("Phase 6B", phase), ("README", readme)):
        if "small repeated area" not in text:
            fail(f"{name} must name the small-area limit of the figure check")


def test_figure_overlap_reads_a_pdf_and_names_pages() -> None:
    """End to end: the same field on page 2 and, enlarged, on page 3 of a PDF; JSON names both pages."""
    import numpy as np
    load_figure_overlap()
    pymupdf = _pymupdf_for_test_pdfs()
    first = _tissue(8, 300, 300)
    second = _tissue(9, 320, 320)
    crop = _enlarge(first[50:170, 60:180], 1.5)
    second[30:30 + crop.shape[0], 40:40 + crop.shape[1]] = crop
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Methods text only")
        for picture in (first, second):
            pix = pymupdf.Pixmap(pymupdf.csGRAY, picture.shape[1], picture.shape[0],
                                 np.ascontiguousarray(picture).tobytes(), False)
            doc.new_page().insert_image(pymupdf.Rect(72, 72, 372, 372), pixmap=pix)
        doc.save(pdf)
        out = run([sys.executable, FIGURE_SCRIPT, str(pdf), "--json", "--crops", str(pathlib.Path(tmp) / "crops")])
        report = json.loads(out.stdout)
        found = report["findings"]
        if len(found) != 1 or sorted([found[0]["a"]["page"], found[0]["b"]["page"]]) != [2, 3]:
            fail(f"expected one finding on pages 2 and 3, got {report!r}")
        if report["pictures_checked"] != 2:
            fail(f"two pictures were in the PDF, the script checked {report['pictures_checked']}")
        if not list((pathlib.Path(tmp) / "crops").glob("candidate-*.png")):
            fail("--crops must save the matching parts side by side for a person to look at")


def test_figure_overlap_saves_a_very_small_picture_to_open_first() -> None:
    """In Claude's code container an opened picture comes back as text, about one token per character. A very small
    picture shows this before a large one fills the memory. The script saves it with --crops, also without a candidate."""
    import numpy as np
    load_figure_overlap()
    pymupdf = _pymupdf_for_test_pdfs()
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("one-picture", "no-picture"):
            pdf, crops = pathlib.Path(tmp) / f"{name}.pdf", pathlib.Path(tmp) / name
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((72, 60), "Methods text")
            if name == "one-picture":
                picture = _tissue(21, 300, 300)
                page.insert_image(pymupdf.Rect(72, 72, 372, 372), pixmap=pymupdf.Pixmap(
                    pymupdf.csGRAY, 300, 300, np.ascontiguousarray(picture).tobytes(), False))
            doc.save(pdf)
            text = run([sys.executable, FIGURE_SCRIPT, str(pdf), "--crops", str(crops)]).stdout
            first = crops / "open-first.png"
            if not first.exists() or first.stat().st_size > 400:
                fail(f"{name}: --crops must save open-first.png, 400 bytes at most")
            lines = text.splitlines()
            if str(first) not in lines[0] or "letters and digits" not in lines[0] or "open no picture file" not in lines[0]:
                fail(f"{name}: the first line must say to open {first.name} first and what to do when text comes back, got {lines[0]!r}")
            report = json.loads(run([sys.executable, FIGURE_SCRIPT, str(pdf), "--json", "--crops", str(crops)]).stdout)
            if report.get("open_first") != str(first):
                fail(f"{name}: the JSON must name the first picture to open, got {report.get('open_first')!r}")
            if "open-first" in run([sys.executable, FIGURE_SCRIPT, str(pdf)]).stdout:
                fail(f"{name}: without --crops no picture is saved, so none must be named")


def test_research_critic_says_what_to_do_when_pictures_come_back_as_text() -> None:
    """Two paid reviews broke off on 22 Dec 2026: opened pictures came back as text and filled the memory. The rule
    must stand before the first request to open a picture, and hold in every phase."""
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = " ".join(critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")].split())
    for needed in ("Before you open any picture file, in any phase", "`open-first.png`", "a long run of letters and digits",
                   "open no picture file", "read tables from its text", "needs no look", "not seen"):
        if needed not in phase:
            fail(f"Phase 6B must contain {needed!r}")
    if phase.index("`open-first.png`") > phase.index("Open every"):
        fail("the rule must stand before the first request to open a picture")
    testing = (ROOT / "TESTING.md").read_text(encoding="utf-8")
    for needed in ("open-first.png", "`open_first`"):
        if needed not in testing:
            fail(f"TESTING.md must name {needed}")


def _run_without(module: str, script: pathlib.Path, *arguments: str) -> subprocess.CompletedProcess:
    """Run a script as if one library were not installed."""
    code = ("import runpy, sys\n"
            "class Missing:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            f"        if name.split('.')[0] == {module!r}: raise ImportError(name)\n"
            "sys.meta_path.insert(0, Missing()); sys.argv = sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")
    return subprocess.run([sys.executable, "-c", code, str(script), *arguments], capture_output=True, text=True)


def test_figure_scripts_that_cannot_run_say_what_to_do_with_pictures() -> None:
    """Without numpy no open-first.png is saved, and without pillow pixel_check.py gives no word. A reader who gets
    pictures as text cannot "compare by eye", so each message must say what to do then."""
    with tempfile.TemporaryDirectory() as tmp:
        for module, script, arguments, needed in (
                ("numpy", FIGURE_SCRIPT, ("paper.pdf", "--crops", tmp), ("cannot run here", "make a very small picture", "open no picture file")),
                ("PIL", PIXEL_SCRIPT, ("a.png", "all", "b.png", "all"), ("cannot run here", "cannot see them", "stays open"))):
            result = _run_without(module, pathlib.Path(script), *arguments)
            if result.returncode != 2:
                fail(f"{pathlib.Path(script).name} without {module}: exit 2 expected, got {result.returncode}: {result.stderr[-300:]}")
            for words in needed:
                if words not in result.stderr:
                    fail(f"{pathlib.Path(script).name} without {module} must say {words!r}, got {result.stderr!r}")


def test_figure_overlap_reads_a_pdf_with_pypdf_and_pillow() -> None:
    """Claude's code container has pypdf and pillow but not pymupdf: the script reads the PDF with them."""
    fo = load_figure_overlap()
    try:
        import pypdf  # noqa: F401
        from PIL import Image
    except ImportError as error:
        raise Skip(f"needs pypdf and pillow ({error})")
    first = _tissue(8, 300, 300)
    second = _tissue(9, 320, 320)
    crop = _enlarge(first[50:170, 60:180], 1.5)
    second[30:30 + crop.shape[0], 40:40 + crop.shape[1]] = crop
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        Image.init()  # Pillow 12 writes PDF pictures as JPEG but does not load its JPEG writer by itself
        Image.fromarray(first).save(pdf, save_all=True, append_images=[Image.fromarray(second)], quality=95)
        pictures, info, reused, left_out = fo.pictures_in(pdf, reader="pypdf")
        if sorted(row["page"] for row in info.values()) != [1, 2]:
            fail(f"expected one picture on page 1 and one on page 2, got {info!r}")
        found = fo.find_repeats(pictures)
        if len(found) != 1:
            fail(f"expected the reused field once, got {found!r}")
        crop_file = pathlib.Path(fo.save_crops(pathlib.Path(tmp) / "crops", 1, found[0], dict(pictures)))
        if not crop_file.exists() or crop_file.suffix != ".png":
            fail("the side-by-side picture must be saved as PNG without pymupdf")


def _figure_report(fo, pdf, reader: str, *options: str):
    """What figure_overlap.py prints for a PDF when it reads the pictures with this reader."""
    fo.reader_available = lambda: reader
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = fo.main([str(pdf), *options])
    if code != 0:
        fail(f"figure_overlap.py must end with code 0 with {reader}, got {code}")
    return json.loads(printed.getvalue()) if "--json" in options else printed.getvalue()


def _pdf_of_pictures(path, pages, broken=()) -> None:
    """A PDF with these grey pictures on each page. `broken` names (page, place) of pictures whose stored data
    is damaged, so that no program can open them."""
    import numpy as np
    pymupdf = _pymupdf_for_test_pdfs()
    doc = pymupdf.open()
    for pictures in pages:
        page = doc.new_page()
        page.insert_text((72, 30), "Results")
        for place, picture in enumerate(pictures):
            pix = pymupdf.Pixmap(pymupdf.csGRAY, picture.shape[1], picture.shape[0],
                                 np.ascontiguousarray(picture).tobytes(), False)
            page.insert_image(pymupdf.Rect(72, 40 + 180 * place, 372, 210 + 180 * place), pixmap=pix)
    for page_number, place in broken:
        xref = doc[page_number - 1].get_images(full=True)[place - 1][0]
        doc.update_stream(xref, b"damaged", compress=False)
        doc.xref_set_key(xref, "Filter", "/DCTDecode")
        doc.xref_set_key(xref, "DecodeParms", "null")
    doc.save(path)


def _figure_readers() -> list[str]:
    """The PDF readers installed here, of the two that figure_overlap.py can use."""
    import importlib.util
    readers = [name for name, needs in (("pymupdf", ("pymupdf",)), ("pypdf", ("pypdf", "PIL")))
               if all(importlib.util.find_spec(module) for module in needs)]
    if not readers:
        raise Skip("needs pymupdf, or pypdf with pillow")
    return readers


def test_figure_overlap_says_when_no_picture_was_checked() -> None:
    """A PDF without pictures, or with only small ones, is not a clean result: no crash, and "not checked"."""
    fo = load_figure_overlap()
    if fo.find_repeats([]) != []:
        fail("no pictures give no candidates")
    with tempfile.TemporaryDirectory() as tmp:
        for name, pages, small in (("text", [[]], []), ("small", [[], [_tissue(5, 80, 300), _tissue(9, 80, 300)]], [2])):
            pdf = pathlib.Path(tmp) / f"{name}.pdf"
            _pdf_of_pictures(pdf, pages)
            for reader in _figure_readers():
                for options in ((), ("--no-blots",)):
                    report = _figure_report(fo, pdf, reader, "--json", *options)
                    if (report["pictures_checked"], report["findings"], report.get("coverage"),
                            report.get("small_picture_pages"), report["unreadable_pictures"]) != (
                                0, [], "not_checked", small, 0):
                        fail(f"{name}.pdf with {reader} must be reported as not checked, got {report!r}")
                    text = _figure_report(fo, pdf, reader, *options)
                    if "No picture was checked" not in text or "by eye" not in text or "Candidates" in text:
                        fail(f"{name}.pdf with {reader}: the text must say that no picture was checked:\n{text}")


def test_figure_overlap_names_the_pages_of_skipped_pictures() -> None:
    """One large picture must not hide that the small panels were skipped: the report names their pages."""
    fo = load_figure_overlap()
    with tempfile.TemporaryDirectory() as tmp:
        partly, whole = pathlib.Path(tmp) / "partly.pdf", pathlib.Path(tmp) / "whole.pdf"
        _pdf_of_pictures(partly, [[_tissue(5, 80, 300), _tissue(9, 80, 300)], [_tissue(6, 300, 300)], [_tissue(7, 80, 300)]])
        _pdf_of_pictures(whole, [[_tissue(6, 300, 300)], [_tissue(8, 300, 300)]])
        for reader in _figure_readers():
            report = _figure_report(fo, partly, reader, "--json")
            if (report["pictures_checked"], report["skipped_small"], report.get("coverage"),
                    report.get("small_picture_pages")) != (1, 3, "partial", [1, 3]):
                fail(f"with {reader} the report must name pages 1 and 3 and say partial, got {report!r}")
            text = _figure_report(fo, partly, reader)
            if not re.search(r"small pictures.*by eye.*pages 1, 3", text, re.I):
                fail(f"with {reader} the text must send the reader to pages 1 and 3:\n{text}")
            text = _figure_report(fo, whole, reader)
            if "coverage" in _figure_report(fo, whole, reader, "--json") or "small pictures" in text or "in full" in text:
                fail(f"with {reader} a PDF whose pictures were all compared needs no coverage warning")


def test_figure_overlap_names_pictures_it_could_not_read() -> None:
    """A damaged picture is not a checked picture. pypdf dropped it without a word, pymupdf counted a black
    picture as checked and printed its own error text before the JSON."""
    fo = load_figure_overlap()
    good = [_tissue(6, 300, 300), _tissue(8, 300, 300)]
    with tempfile.TemporaryDirectory() as tmp:
        one, all_of_them = pathlib.Path(tmp) / "one.pdf", pathlib.Path(tmp) / "all.pdf"
        _pdf_of_pictures(one, [good[:1], [_tissue(5, 300, 300), good[1]]], broken=[(2, 1)])
        _pdf_of_pictures(all_of_them, [good[:1], good[1:]], broken=[(1, 1), (2, 1)])
        for reader in _figure_readers():
            for pdf, wanted in ((one, (2, 1, "partial", [2])), (all_of_them, (0, 2, "not_checked", [1, 2]))):
                report = _figure_report(fo, pdf, reader, "--json")
                got = (report["pictures_checked"], report.get("unreadable_pictures"), report.get("coverage"),
                       report.get("unreadable_picture_pages"))
                if got != wanted:
                    fail(f"{pdf.name} with {reader}: wanted {wanted}, got {got}")
            text = _figure_report(fo, one, reader)
            if not re.search(r"1 .*could not be read in full.*by eye.*page 2", text, re.I):
                fail(f"with {reader} the text must send the reader to page 2:\n{text}")
        printed = run([sys.executable, FIGURE_SCRIPT, str(one), "--json"]).stdout
        if not printed.startswith("{"):
            fail(f"--json must print only JSON, got {printed[:120]!r}")


def _raw_pdf(path, pages, profile: bytes = b"", drawing: bytes = b"", shared=(), more_names: bytes = b"") -> None:
    """A PDF written by hand, so that a stored picture can be damaged in a chosen way. Each page is a list of
    (width, height, stored bytes, more keys); `profile` is object 3, a colour profile; `drawing` is object 4, what
    every page draws. `shared` are objects that follow the pages, for keys that point to them, as in most real PDFs;
    `more_names` adds names for them to each page's list of pictures."""
    objects = [b"", b"", b"<< /N 1 /Length %d >>\nstream\n%s\nendstream" % (len(profile), profile),
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawing), drawing)]
    kids = []
    for pictures in pages:
        names = b""
        for place, (width, height, data, more) in enumerate(pictures):
            objects.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d %s /Length %d >>\nstream\n%s\nendstream"
                           % (width, height, more.encode(), len(data), data))
            names += b"/I%d %d 0 R " % (place, len(objects))
        names += more_names
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R "
                       b"/Resources << /XObject << %s >> >> >>" % names)
        kids.append(len(objects))
    objects += shared
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % kid for kid in kids))
    out, starts = b"%PDF-1.7\n", []
    for number, body in enumerate(objects, 1):
        starts.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % start for start in starts)
    out += b"xref\n0 %d\n0000000000 65535 f \n%strailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, table, len(objects) + 1, len(out))
    pathlib.Path(path).write_bytes(out)


@contextlib.contextmanager
def _only_reader(reader: str):
    """Let pixel_check.py find only this PDF reader."""
    before = sys.modules.get("pymupdf")
    if reader == "pypdf":
        sys.modules["pymupdf"] = None
    try:
        yield
    finally:
        sys.modules.pop("pymupdf", None)
        if before is not None:
            sys.modules["pymupdf"] = before


GREY = "/BitsPerComponent 8 /ColorSpace /DeviceGray"
INK = ("/BitsPerComponent 8 /ColorSpace [/Separation /Black /DeviceGray << /FunctionType 2 /Domain [0 1] /C0 [1] "
       "/C1 [0] /N 1 >>]")


def test_figure_overlap_tells_damaged_from_sound_pictures() -> None:
    """A picture cut in half, or read as one plain grey, is named with its page. A sound picture is not blamed: not
    for a broken colour profile, not for a damaged small picture on the page before, and a one-bit picture is read."""
    import zlib
    import numpy as np
    fo = load_figure_overlap()
    first, second, small = _tissue(6, 200, 200), _tissue(8, 200, 200), _tissue(9, 60, 60)
    packed = zlib.compress(first.tobytes())
    good = (200, 200, zlib.compress(second.tobytes()), GREY + " /Filter /FlateDecode")
    half = (200, 200, packed[:len(packed) // 2], GREY + " /Filter /FlateDecode")
    plain = (200, 200, bytes(40000), GREY)
    profile = (200, 200, first.tobytes(), "/BitsPerComponent 8 /ColorSpace [/ICCBased 3 0 R]")
    short, large_short = (60, 60, small.tobytes()[:900], GREY), (200, 200, first.tobytes()[:20000], GREY)
    one_bit = (200, 200, np.packbits(first > 128, axis=1).tobytes(), "/ImageMask true /BitsPerComponent 1")
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        for reader in _figure_readers():
            read = reader == "pymupdf"  # pymupdf gives what it could read of a cut picture, pypdf gives nothing
            for name, pages, checked, damaged in (
                    ("a picture cut in half", [[half], [good]], 1 + read, [1]),
                    ("a plain picture", [[plain], [good]], 1, [1]),
                    ("a broken colour profile", [[profile], [good]], 2, []),
                    ("two damaged small pictures on page 1", [[short, short], [good]], 1, None),
                    ("a small damaged picture before a large one", [[short], [large_short]], read, [2] if read else [1, 2]),
                    ("a damaged picture before a good one on one page", [[half, good]], 1 + read, [1]),
                    ("a one-bit picture", [[one_bit], [good]], 2, [])):
                _raw_pdf(pdf, pages, b"x" * 200)
                report = _figure_report(fo, pdf, reader, "--json", "--no-blots")
                pages_named = report.get("unreadable_picture_pages", [])
                if report["pictures_checked"] != checked or (2 in pages_named if damaged is None else pages_named != damaged):
                    fail(f"{name} with {reader}: wanted {checked} checked and pages {damaged}, got "
                         f"{report['pictures_checked']} and {pages_named}")


def test_stored_pictures_are_read_as_drawn() -> None:
    """Both scripts give the picture as the page shows it, with both readers: a one-bit picture black on white, a
    picture stored as black ink not as a negative and without added noise, and see-through parts white."""
    import zlib
    import numpy as np
    from PIL import Image
    fo, pc = load_figure_overlap(), load_pixel_check()
    first = _tissue(6, 200, 200)
    jpeg = io.BytesIO()
    Image.fromarray(first).save(jpeg, "JPEG", quality=97)
    stored = np.asarray(Image.open(jpeg)).astype(int)
    opacity = np.asarray(Image.fromarray(_tissue(9, 100, 100)).resize((200, 200), Image.NEAREST)).astype(float)
    jpeg_2000 = io.BytesIO()
    Image.fromarray(np.dstack([first] * 3 + [opacity.astype(np.uint8)])).save(jpeg_2000, "JPEG2000")
    see_through = first.copy()
    see_through[:60, :60] = 255
    see_through[60:, 60:] = np.minimum(first[60:, 60:], 254)
    pictures = {
        "a one-bit picture": (np.packbits(first > 128, axis=1).tobytes(), "/ImageMask true /BitsPerComponent 1",
                              np.where(first > 128, 255, 0)),
        "a picture stored as black ink": ((255 - first).tobytes(), INK, first),
        "a JPEG stored as black ink": (jpeg.getvalue(), INK + " /Filter /DCTDecode", 255 - stored),
        "a JPEG stored as black ink, turned round": (jpeg.getvalue(), INK + " /Filter /DCTDecode /Decode [1 0]", stored),
        "a picture with a soft mask": (first.tobytes(), GREY + " /SMask 15 0 R",
                                       255 - (255 - first) * opacity / 255),
        "a picture with a see-through ground": (see_through.tobytes(), GREY + " /Mask [255 255]", see_through),
        "a JPEG 2000 picture with its own mask": (jpeg_2000.getvalue(), "/Filter /JPXDecode /SMaskInData 1",
                                                  255 - (255 - first) * opacity / 255),
        "a picture whose colour table is a text stored apart": (
            first.tobytes(), "/BitsPerComponent 8 /ColorSpace [/Indexed /DeviceGray 255 20 0 R]", 255 - first.astype(int)),
        "a JPEG whose keys are stored apart": (jpeg.getvalue(), "/BitsPerComponent 8 /ColorSpace 17 0 R "
                                               "/Filter 18 0 R /Decode 19 0 R", 255 - stored),
        "a picture stored as ink, not as a JPEG, turned round": (
            zlib.compress(first.tobytes()), INK.replace("/Separation /Black", "/DeviceN [/Black]") + " /Filter /FlateDecode "
            "/Decode [1 0]", first),
        "the soft mask": (opacity.astype(np.uint8).tobytes(), GREY, opacity)}
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        apart = [INK[INK.index("["):].encode(), b"[/DCTDecode]", b"[0 1]", b"<%s>" % bytes(range(255, -1, -1)).hex().encode()]
        _raw_pdf(pdf, [[(200, 200, data, more) for data, more, _ in pictures.values()]], shared=apart)
        for reader in _figure_readers():
            large, _, _, left_out = fo.pictures_in(pdf, reader)
            read = dict(large)
            if len(left_out["unreadable"]) != 2 * (reader == "pypdf"):  # the see-through ground and JPEG 2000 with pypdf
                fail(f"these pictures are sound, {reader} names {len(left_out['unreadable'])}")
            for place, (name, (_, _, drawn)) in enumerate(pictures.items(), 1):
                with _only_reader(reader):
                    part = pc.read_part(f"{pdf}:1:{place}")[1]
                for script, grey in (("figure_overlap.py", read[f"page 1 picture {place}"]), ("pixel_check.py", part)):
                    if np.abs(grey.astype(int) - drawn.astype(int)).max() > 2:
                        fail(f"{script} with {reader} must read {name} as it is drawn")


def test_figure_check_names_what_was_not_compared() -> None:
    """Phase 6B, the README and Test 8b say what to do with skipped pictures, so that no gap reads as a clean result."""
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    for needed in ("open each page it names", "not compared"):
        if needed not in phase:
            fail(f"Phase 6B must contain {needed!r}")
    template = critic[critic.index("### Short report (default)"):critic.index("### Full report")]
    if "not compared" not in template[template.index("[Figure check:"):].split("\n")[0]:
        fail("the Figure check line of the report must name the figures that were not compared")
    for name in ("README.md", "TESTING.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for key in ("`coverage`", "`small_picture_pages`", "`unreadable_picture_pages`"):
            if key not in text:
                fail(f"{name} must name the JSON key {key}")


def test_figure_overlap_memory_does_not_grow_with_each_picture() -> None:
    """A paper with many photos must fit in a small laptop: the pictures are compared one at a time. Before that,
    these 4 photos needed 5.9 GB."""
    import tracemalloc
    fo = load_figure_overlap()
    photos = [(f"Figure {n}", _tissue(300 + n, 480, 480)) for n in range(4)]
    photos[3][1][100:260, 120:280] = photos[0][1][200:360, 40:200]
    peaks = []
    tracemalloc.start()
    try:
        for some in (photos[:1], photos):
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            found = fo.find_repeats(some)
            peaks.append((tracemalloc.get_traced_memory()[1] - before) / 2 ** 20)
    finally:
        tracemalloc.stop()
    if len(found) != 1 or {found[0]["a"], found[0]["b"]} != {"Figure 0", "Figure 3"}:
        fail(f"the copied part must still be found, got {found!r}")
    # Under 100 MB for each extra photo keeps a paper with a dozen full-size photos below 1.5 GB.
    if peaks[0] > 500 or peaks[1] - peaks[0] > 3 * 100:
        fail(f"4 photos need {peaks[1]:.0f} MB and 1 photo {peaks[0]:.0f} MB: too much memory for each picture")


def test_figure_overlap_text_lists_at_most_ten_candidates() -> None:
    """A model reads the text output: at most ten candidates, largest first, and a count of the rest."""
    import numpy as np
    load_figure_overlap()
    pymupdf = _pymupdf_for_test_pdfs()
    figure = _tissue(40, 640, 640)
    reused = []
    for n in range(12):
        size = 72 + 4 * n
        y, x = 10 + 210 * (n // 4), 10 + 155 * (n % 4)
        figure[y:y + size, x:x + size] = _tissue(100 + n, size, size)
        other = _tissue(200 + n, 200, 200)
        other[20:20 + size, 30:30 + size] = figure[y:y + size, x:x + size]
        reused.append(other)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        doc = pymupdf.open()
        page = doc.new_page()
        pix = pymupdf.Pixmap(pymupdf.csGRAY, 640, 640, np.ascontiguousarray(figure).tobytes(), False)
        page.insert_image(pymupdf.Rect(36, 36, 556, 556), pixmap=pix)
        for n, other in enumerate(reused):
            if n % 4 == 0:
                page = doc.new_page()
            pix = pymupdf.Pixmap(pymupdf.csGRAY, 200, 200, np.ascontiguousarray(other).tobytes(), False)
            left, top = 36 + 260 * (n % 2), 36 + 260 * (n % 4 // 2)
            page.insert_image(pymupdf.Rect(left, top, left + 200, top + 200), pixmap=pix)
        doc.save(pdf)
        full = json.loads(run([sys.executable, FIGURE_SCRIPT, str(pdf), "--json"]).stdout)["findings"]
        text = run([sys.executable, FIGURE_SCRIPT, str(pdf)]).stdout
    if len(full) < 11:
        fail(f"the test picture holds 12 repeats, the JSON lists only {len(full)}")
    listed = re.findall(r"^(\d+)\. Page", text, re.M)
    if len(listed) != 10:
        fail(f"the text must list exactly ten candidates here, it lists {len(listed)}:\n{text}")
    if f"{len(full) - 10} more" not in text:
        fail(f"the text must say how many more candidates the JSON holds:\n{text}")
    tiles = [f["tiles"] for f in full]
    if tiles != sorted(tiles, reverse=True):
        fail(f"candidates come largest first, got {tiles}")


def _blot_strip(layout: int, texture: int | None = None, lanes: int = 4, h: int = 48, lane_w: int = 96,
                light: int = 205):
    """A western-blot strip: a grey film strip with soft dark bands, grain and a few specks. `layout` fixes where the
    bands are and their shape; `texture` (default: the same) fixes grain, specks and how dark each band is."""
    import numpy as np
    shape_rng = np.random.default_rng(layout)
    rng = np.random.default_rng(layout if texture is None else texture)
    w = lanes * lane_w
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    picture = light + 5 * rng.standard_normal((h, w)) + 6 * np.sin(xx / w * rng.uniform(2, 5) + rng.uniform(0, 6))
    for lane in range(lanes):
        cx, cy = (lane + 0.5) * lane_w + shape_rng.uniform(-5, 5), h / 2 + shape_rng.uniform(-3, 3)
        half_w, half_h = lane_w * shape_rng.uniform(0.33, 0.42), h * shape_rng.uniform(0.14, 0.2)
        smile = shape_rng.uniform(-3, 3) * ((xx - cx) / half_w) ** 2
        picture -= rng.uniform(70, 150) * np.exp(-np.abs((xx - cx) / half_w) ** 5 - ((yy - cy - smile) / half_h) ** 2)
    for _ in range(6):
        y, x = rng.integers(2, h - 3), rng.integers(2, w - 3)
        picture[y - 1:y + 2, x - 1:x + 2] -= rng.uniform(30, 80)
    return np.clip(picture, 0, 255).astype(np.uint8)


def _glyphs(rng, h: int, w: int):
    """Black text-like marks on white: sharp strokes, as in labels and lane names."""
    import numpy as np
    label = np.full((h, w), 255, np.uint8)
    for x in range(2, w - 8, 9):
        top = int(rng.integers(0, max(1, h // 4)))
        label[top:h - 1 - int(rng.integers(0, max(1, h // 4))), x:x + int(rng.integers(2, 6))] = 0
        label[top:top + 3, x:x + 7] = 0
    return label


def _blot_figure(strips, seed: int = 0, width: int | None = None):
    """A blot figure: strips stacked on white paper, a protein name left of each, lane names under the stack.
    Returns the picture and each strip's box [x0, y0, x1, y1]."""
    import numpy as np
    rng = np.random.default_rng(seed)
    width = width or max(s.shape[1] for s in strips) + 200
    height = sum(s.shape[0] + 14 for s in strips) + 90
    figure = np.full((height, width), 255, np.uint8)
    boxes, y = [], 30
    for strip in strips:
        h, w = strip.shape
        figure[y:y + h, 150:150 + w] = strip
        figure[y + h // 2 - 9:y + h // 2 + 9, 20:120] = _glyphs(rng, 18, 100)
        boxes.append([150, y, 150 + w, y + h])
        y += h + 14
    figure[y + 4:y + 24, 150:150 + max(s.shape[1] for s in strips)] = _glyphs(rng, 20, max(s.shape[1] for s in strips))
    return figure, boxes


def _blot_pair(found, labels, truth) -> dict:
    """The one blot candidate that links `labels` with boxes over the true strips."""
    hits = [f for f in found if {f["a"], f["b"]} == set(labels)
            and _box_covers(f["box_a"], truth[f["a"]]) and _box_covers(f["box_b"], truth[f["b"]])]
    if len(found) != 1 or len(hits) != 1:
        fail(f"expected one blot candidate over the copied strips {truth!r}, got {found!r}")
    if hits[0].get("kind") != "blot strip":
        fail(f"a blot candidate must say kind 'blot strip', got {hits[0]!r}")
    return hits[0]


def test_figure_overlap_finds_a_copied_blot_strip() -> None:
    """A blot strip of Figure 2 shown again in Figure 5: one blot candidate, both boxes on the strips, near 0."""
    fo = load_figure_overlap()
    first, boxes_1 = _blot_figure([_blot_strip(1), _blot_strip(3)], seed=1)
    second, boxes_2 = _blot_figure([_blot_strip(5), _blot_strip(1)], seed=2)
    found = fo.find_blot_repeats([("Figure 2", first), ("Figure 5", second)])
    hit = _blot_pair(found, ("Figure 2", "Figure 5"), {"Figure 2": boxes_1[0], "Figure 5": boxes_2[1]})
    if hit["difference"] > 0.05 or hit["turn"] != "not turned":
        fail(f"an unchanged copy must differ by 0.05 or less and not be turned, got {hit!r}")


def test_figure_overlap_finds_a_blot_strip_repeated_inside_one_picture() -> None:
    """The same loading-control strip under two different blots of one figure (as in a stacked western blot)."""
    fo = load_figure_overlap()
    figure, boxes = _blot_figure([_blot_strip(7), _blot_strip(8), _blot_strip(9), _blot_strip(8)], seed=3)
    found = fo.find_blot_repeats([("Figure 4", figure)])
    hits = [f for f in found if f["a"] == f["b"] == "Figure 4"
            and {_box_covers(f["box_a"], boxes[1]), _box_covers(f["box_b"], boxes[1])} == {True, False}
            and {_box_covers(f["box_a"], boxes[3]), _box_covers(f["box_b"], boxes[3])} == {True, False}]
    if len(found) != 1 or len(hits) != 1:
        fail(f"expected the repeated strip of Figure 4 once, got {found!r}")


def test_figure_overlap_finds_a_brighter_resized_blot_strip() -> None:
    """A copy made brighter, with less contrast, and 4% larger is still found, with its size change."""
    import numpy as np
    fo = load_figure_overlap()
    strip = _blot_strip(11)
    changed = np.clip(0.8 * _enlarge(strip, 1.04).astype(float) + 45, 0, 255).astype(np.uint8)
    first, boxes_1 = _blot_figure([strip, _blot_strip(12)], seed=4)
    second, boxes_2 = _blot_figure([_blot_strip(13), changed], seed=5)
    found = fo.find_blot_repeats([("Figure 1", first), ("Figure 3", second)])
    hit = _blot_pair(found, ("Figure 1", "Figure 3"), {"Figure 1": boxes_1[0], "Figure 3": boxes_2[1]})
    ratio = hit["scale"] if hit["a"] == "Figure 1" else 1 / hit["scale"]
    if not 1.02 <= ratio <= 1.06:
        fail(f"the copy is 1.04 times larger, the script says {ratio:.2f}")


def test_figure_overlap_finds_a_flipped_blot_strip() -> None:
    """A strip mirrored left-right, or flipped top-bottom, in another figure is found and the flip is named."""
    fo = load_figure_overlap()
    for flip, name in ((lambda s: s[:, ::-1], "mirrored left-right"), (lambda s: s[::-1, :], "mirrored top-bottom")):
        strip = _blot_strip(21)
        first, boxes_1 = _blot_figure([_blot_strip(22), strip], seed=6)
        second, boxes_2 = _blot_figure([flip(strip).copy(), _blot_strip(23)], seed=7)
        found = fo.find_blot_repeats([("Figure 6", first), ("Figure 7", second)])
        hit = _blot_pair(found, ("Figure 6", "Figure 7"), {"Figure 6": boxes_1[1], "Figure 7": boxes_2[0]})
        if hit["turn"] != name:
            fail(f"expected a strip {name}, got {hit!r}")


def test_figure_overlap_stays_quiet_on_different_blot_strips() -> None:
    """Loading controls of different blots have bands in the same places; only the bands' darkness, grain and
    specks differ. They are not a repeat, nor are strips with other band positions."""
    fo = load_figure_overlap()
    first, _ = _blot_figure([_blot_strip(31, texture=101), _blot_strip(32), _blot_strip(31, texture=102)], seed=8)
    second, _ = _blot_figure([_blot_strip(31, texture=103), _blot_strip(33, lanes=6, lane_w=70)], seed=9)
    found = fo.find_blot_repeats([("Figure 1", first), ("Figure 2", second)])
    if found:
        fail(f"different strips with the same band positions are not a repeat, got {found!r}")


def test_figure_overlap_finds_no_blot_strip_without_blots() -> None:
    """Tissue, a bar chart, the same lane-name labels in two figures (sharp, and blurred as in a low-resolution
    figure) and a wide dark fluorescence picture shown twice: no blot candidate (the picture-part pass, not the
    blot pass, handles repeated photos)."""
    import numpy as np
    fo = load_figure_overlap()
    rng = np.random.default_rng(41)
    labels = _glyphs(rng, 30, 420)
    blurred = np.full((300, 520), 255, np.uint8)
    for top, seed, blur in ((60, 40, 5), (200, 41, 9)):
        glyphs = _glyphs(np.random.default_rng(seed), 40, 420).astype(np.float32)
        blurred[top:top + 40, 40:460] = np.round(fo._blur(glyphs, blur)).astype(np.uint8)
    chart = np.full((300, 400), 255, np.uint8)
    chart[::30, :] = 120
    for left, height in ((40, 150), (140, 220), (240, 90), (330, 180)):
        chart[280 - height:280, left:left + 50] = 60
    dark = (0.25 * _tissue(42, 120, 400)).astype(np.uint8)
    one = np.full((420, 520), 255, np.uint8)
    one[20:320, 20:420], one[350:380, 40:460] = _tissue(43, 300, 400), labels
    two = np.full((420, 520), 255, np.uint8)
    two[20:320, 60:460], two[350:380, 40:460] = chart, labels
    found = fo.find_blot_repeats([("Figure 1", one), ("Figure 2", two), ("Figure 3", dark), ("Figure 4", dark.copy()),
                                  ("Figure 5", blurred), ("Figure 6", blurred.copy())])
    if found:
        fail(f"pictures without blots must give no blot candidate, got {found!r}")


def test_figure_overlap_finds_a_copied_blot_on_white_paper() -> None:
    """Bands shown on white paper with no grey strip around them, copied to another figure, are found."""
    import numpy as np
    fo = load_figure_overlap()

    def on_white(strip):
        return np.clip(255 - 1.6 * (205 - strip.astype(float)), 0, 255).astype(np.uint8)

    first, boxes_1 = _blot_figure([on_white(_blot_strip(51)), on_white(_blot_strip(52))], seed=10)
    second, boxes_2 = _blot_figure([on_white(_blot_strip(51)), on_white(_blot_strip(53))], seed=11)
    found = fo.find_blot_repeats([("Figure 2", first), ("Figure 3", second)])
    _blot_pair(found, ("Figure 2", "Figure 3"), {"Figure 2": boxes_1[0], "Figure 3": boxes_2[0]})


def test_figure_overlap_finds_a_blot_stored_as_its_own_picture() -> None:
    """Older PDFs store each blot strip as its own picture: a strip picture shown twice is found."""
    fo = load_figure_overlap()
    strip = _blot_strip(61, h=56)
    found = fo.find_blot_repeats([("page 3 picture 2", strip), ("page 3 picture 3", _blot_strip(62, h=56)),
                                  ("page 5 picture 1", strip.copy())])
    _blot_pair(found, ("page 3 picture 2", "page 5 picture 1"),
               {"page 3 picture 2": [0, 0, strip.shape[1], strip.shape[0]],
                "page 5 picture 1": [0, 0, strip.shape[1], strip.shape[0]]})


def test_figure_overlap_survives_a_very_large_figure_and_a_thin_strip() -> None:
    """A figure 18,000 pixels wide is shrunk about 11 times; a 14-pixel strip of a small picture shrunk to that
    size is one row high. The check must go on and report, not stop with an error."""
    import numpy as np
    fo = load_figure_overlap()
    wide = np.kron(_blot_strip(81, h=17, lane_w=375), np.ones((12, 12), np.uint8))
    big = np.full((wide.shape[0] + 60, 18000), 255, np.uint8)
    big[30:30 + wide.shape[0], :] = wide[:, :18000]
    try:
        found = fo.find_blot_repeats([("page 1 picture 1", big), ("page 2 picture 1", _blot_strip(82, h=14))])
    except Exception as error:  # noqa: BLE001 - any error here is the failure under test
        fail(f"a very large figure next to a thin strip must not stop the check: {type(error).__name__}: {error}")
    if found:
        fail(f"a one-row strip cannot be compared, so no candidate is expected, got {found!r}")


def _side_by_side(left, right, seed: int):
    """Two blot strips side by side in one row, a protein name on the left. Returns the picture and both boxes."""
    import numpy as np
    h = max(left.shape[0], right.shape[0])
    figure = np.full((h + 120, left.shape[1] + right.shape[1] + 300), 255, np.uint8)
    figure[40:40 + left.shape[0], 120:120 + left.shape[1]] = left
    x = 120 + left.shape[1] + 60
    figure[40:40 + right.shape[0], x:x + right.shape[1]] = right
    figure[40 + h // 2 - 9:40 + h // 2 + 9, 10:110] = _glyphs(np.random.default_rng(seed), 18, 100)
    return figure, [120, 40, 120 + left.shape[1], 40 + left.shape[0]], [x, 40, x + right.shape[1], 40 + right.shape[0]]


def test_figure_overlap_keeps_swapped_blot_strips_apart() -> None:
    """Two strips side by side in Figure 1 come back in the other order in Figure 2. Each copy is its own
    candidate with boxes on the matching strips; one box around the whole row would hide which strip matches which."""
    fo = load_figure_overlap()
    first, left_1, right_1 = _side_by_side(_blot_strip(91), _blot_strip(92), seed=1)
    second, left_2, right_2 = _side_by_side(_blot_strip(92), _blot_strip(91), seed=2)
    found = fo.find_blot_repeats([("Figure 1", first), ("Figure 2", second)])
    pairs = set()
    for f in found:
        in_a = [n for n, box in (("left", left_1), ("right", right_1)) if _box_covers(f["box_a"], box)]
        in_b = [n for n, box in (("left", left_2), ("right", right_2)) if _box_covers(f["box_b"], box)]
        if len(in_a) == 1 and len(in_b) == 1:
            pairs.add((in_a[0], in_b[0]))
    if len(found) != 2 or pairs != {("left", "right"), ("right", "left")}:
        fail(f"expected two candidates, left with right and right with left, got {found!r}")


def test_figure_overlap_reports_blot_strips_in_json_and_text() -> None:
    """End to end: a strip on page 2 shown again on page 3. The JSON keeps its old keys and adds the blot
    candidates; the text lists them as B1, B2; --no-blots switches the blot pass off."""
    import numpy as np
    load_figure_overlap()
    pymupdf = _pymupdf_for_test_pdfs()
    first, _ = _blot_figure([_blot_strip(71), _blot_strip(72)], seed=12)
    second, _ = _blot_figure([_blot_strip(73), _blot_strip(71)], seed=13)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Methods text only")
        for picture in (first, second):
            pix = pymupdf.Pixmap(pymupdf.csGRAY, picture.shape[1], picture.shape[0],
                                 np.ascontiguousarray(picture).tobytes(), False)
            doc.new_page().insert_image(pymupdf.Rect(72, 72, 72 + picture.shape[1] / 2, 72 + picture.shape[0] / 2),
                                        pixmap=pix)
        doc.save(pdf)
        report = json.loads(run([sys.executable, FIGURE_SCRIPT, str(pdf), "--json", "--crops",
                                 str(pathlib.Path(tmp) / "crops")]).stdout)
        for key in ("pdf", "pictures_checked", "skipped_small", "same_picture_object_on_two_pages", "findings", "limits"):
            if key not in report:
                fail(f"the JSON lost its key {key!r}")
        blots = report.get("blot_findings")
        if report.get("blot_check") != "on" or not blots or len(blots) != 1:
            fail(f"expected the blot check on and one blot candidate, got {report!r}")
        hit = blots[0]
        if hit["kind"] != "blot strip" or sorted([hit["a"]["page"], hit["b"]["page"]]) != [2, 3]:
            fail(f"the blot candidate must name kind and both pages, got {hit!r}")
        if not hit.get("crop") or not pathlib.Path(hit["crop"]).exists():
            fail("--crops must save the two strips side by side")
        if report.get("blot_strips_checked", 0) < 4:
            fail(f"four strips are in the PDF, the script compared {report.get('blot_strips_checked')}")
        text = run([sys.executable, FIGURE_SCRIPT, str(pdf)]).stdout
        if not re.search(r"^B1\. Page 2 picture 1 box .* page 3 picture 1 box", text, re.M) or "blot strip" not in text:
            fail(f"the text must list the blot candidate as B1 with both pages:\n{text}")
        off = json.loads(run([sys.executable, FIGURE_SCRIPT, str(pdf), "--json", "--no-blots"]).stdout)
        if off.get("blot_check") != "off" or off.get("blot_findings"):
            fail(f"--no-blots must switch the blot pass off, got {off!r}")


def test_figure_overlap_names_the_blot_limits() -> None:
    """The script, Phase 6B and the README say that blot strips are compared and what the blot pass misses."""
    fo = load_figure_overlap()
    if not any("blot" in line and "lane" in line for line in fo.LIMITS):
        fail("the script's Limits must say what the blot pass misses (a single lane or band inside one strip)")
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name, text in (("Phase 6B", phase), ("README", readme)):
        if "blot strips" not in text or "single lane" not in text:
            fail(f"{name} must say that blot strips are compared and that a single lane repeated inside a strip is missed")
        if "skips plain bands such as western-blot lanes" in text:
            fail(f"{name} still says that the check skips western-blot lanes")


PIXEL_SCRIPT = "research-critic/scripts/pixel_check.py"


def load_pixel_check():
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError as exc:
        raise Skip(f"needs numpy and pillow ({exc})")
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("pixel_check_under_test", ROOT / PIXEL_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


def _on_paper(strip, top: int, left: int):
    """A strip on white paper, and its box [x0, y0, x1, y1] grown by 5 pixels: boxes are drawn by hand, not exactly."""
    import numpy as np
    page = np.full((strip.shape[0] + top + 20, strip.shape[1] + left + 20), 255, np.uint8)
    page[top:top + strip.shape[0], left:left + strip.shape[1]] = strip
    return page, [left - 5, top - 5, left + strip.shape[1] + 5, top + strip.shape[0] + 5]


def _squeeze(picture, wide: float):
    """The picture made narrower by `wide`, height kept, written here apart from the script."""
    import numpy as np
    w = picture.shape[1]
    xs = np.linspace(0, w - 1, int(round(w * wide)))
    return np.array([np.interp(xs, np.arange(w), row) for row in picture.astype(float)]).astype(np.uint8)


def test_pixel_check_calls_a_changed_copy_the_same_picture() -> None:
    """One strip shown twice. The copy is brighter, has less contrast, is 4 percent larger, sits elsewhere in its box
    and has fresh grain on top, as after a new JPEG save. The check calls it the same picture."""
    import numpy as np
    pc = load_pixel_check()
    strip = _blot_strip(31)
    grain = np.random.default_rng(5).normal(0, 1.5, _enlarge(strip, 1.04).shape)
    copy = np.clip(_enlarge(strip, 1.04).astype(float) * 0.8 + 40 + grain, 0, 255).astype(np.uint8)
    first, box_a = _on_paper(strip, 20, 30)
    second, box_b = _on_paper(copy, 12, 18)
    result = pc.check(first, box_a, second, box_b)
    if result["verdict"] != "same" or result["difference"] > pc.SAME:
        fail(f"a changed copy of one strip must be called the same picture, got {result!r}")


def test_pixel_check_calls_different_strips_different() -> None:
    """Two strips with other bands are called different. Two strips with the same band layout but their own grain,
    specks and band darkness, as two blots of one experiment, are never called the same picture."""
    pc = load_pixel_check()
    first, box_a = _on_paper(_blot_strip(31), 20, 30)
    other, box_b = _on_paper(_blot_strip(32), 20, 30)
    twin, box_c = _on_paper(_blot_strip(31, texture=77), 20, 30)
    result = pc.check(first, box_a, other, box_b)
    if result["verdict"] != "different" or result["difference"] < pc.DIFFERENT:
        fail(f"two strips with other bands must be called different, got {result!r}")
    result = pc.check(first, box_a, twin, box_c)
    if result["verdict"] == "same":
        fail(f"two blots with one band layout but their own grain must not be called the same picture, got {result!r}")


def test_pixel_check_finds_a_mirrored_copy_and_names_the_turn() -> None:
    """A copy mirrored left-right is the same picture, and the result says it was mirrored."""
    pc = load_pixel_check()
    strip = _blot_strip(33)
    first, box_a = _on_paper(strip, 20, 30)
    second, box_b = _on_paper(strip[:, ::-1], 20, 30)
    result = pc.check(first, box_a, second, box_b)
    if result["verdict"] != "same" or result["turn"] != "mirrored left-right":
        fail(f"a mirrored copy must be the same picture, mirrored left-right, got {result!r}")


def test_pixel_check_finds_a_copy_turned_90_degrees() -> None:
    """A tissue field pasted after a quarter turn, with or without a mirror, as figure_overlap.py reports it: the check
    calls it the same picture and names the turn from the first part to the second with figure_overlap.py's words."""
    import numpy as np
    pc = load_pixel_check()
    for turn_copy, name in ((lambda part: np.rot90(part, 1), "turned 90 degrees to the left"),
                            (lambda part: np.rot90(part, 3), "turned 90 degrees to the right"),
                            (lambda part: part.T.copy(), "turned 90 degrees and mirrored"),
                            (lambda part: np.rot90(part, 2).T.copy(), "turned 90 degrees the other way and mirrored")):
        first, second = _tissue(11, 260, 300), _tissue(12, 280, 260)
        second[60:220, 40:200] = turn_copy(first[50:210, 100:260])
        result = pc.check(first, [100, 50, 260, 210], second, [37, 57, 203, 223])
        if result["verdict"] != "same" or result["turn"] != name:
            fail(f"a copy {name} must be the same picture, {name}, got {result!r}")


def test_pixel_check_fits_a_copy_printed_narrower() -> None:
    """A copy printed 20 percent narrower, height kept, is the same picture; the result says the second part was
    widened by about 1.25 to fit the first."""
    pc = load_pixel_check()
    strip = _blot_strip(34)
    first, box_a = _on_paper(strip, 20, 30)
    second, box_b = _on_paper(_squeeze(strip, 0.8), 20, 30)
    result = pc.check(first, box_a, second, box_b)
    wide, high = result["second_resized"]
    if result["verdict"] != "same" or abs(wide - 1.25) > 0.08 or abs(high - 1.0) > 0.08:
        fail(f"a copy printed 20 percent narrower must be the same picture, widened about 1.25, got {result!r}")


def test_pixel_check_does_not_call_a_faint_different_strip_the_same() -> None:
    """Contrast does not decide. Two different strips stay apart when one is printed faint (15 percent of its
    contrast), in either order, and when both are."""
    import numpy as np
    pc = load_pixel_check()

    def faint(strip):
        strip = strip.astype(float)
        return np.clip(strip.mean() + (strip - strip.mean()) * 0.15, 0, 255).astype(np.uint8)

    first, box_a = _on_paper(faint(_blot_strip(31)), 20, 30)
    other, box_b = _on_paper(_blot_strip(32), 20, 30)
    both, box_c = _on_paper(faint(_blot_strip(32)), 20, 30)
    for result in (pc.check(first, box_a, other, box_b), pc.check(other, box_b, first, box_a),
                   pc.check(first, box_a, both, box_c)):
        if result["verdict"] == "same":
            fail(f"a faint strip and a different strip must not be called the same picture, got {result!r}")


def test_pixel_check_says_unsure_on_a_faint_part() -> None:
    """In a faint part (a spread under 15 grey levels) noise decides the number, so the check gives the number but
    no "same" and no "different": not for a copy, not for a different strip, whichever of the two parts is faint."""
    import numpy as np
    pc = load_pixel_check()

    def printed(strip, spread, noise_seed):
        strip = strip.astype(float)
        noise = np.random.default_rng(noise_seed).normal(0, 1.5, strip.shape)
        return np.clip(235 + (strip - strip.mean()) * spread / strip.std() + noise, 0, 255).astype(np.uint8)

    faint, box_a = _on_paper(printed(_blot_strip(31), 8, 1), 20, 30)
    faint_copy, box_b = _on_paper(printed(_blot_strip(31), 8, 2), 20, 30)
    faint_other, box_c = _on_paper(printed(_blot_strip(32), 8, 3), 20, 30)
    strong, box_d = _on_paper(_blot_strip(31), 20, 30)
    for name, result in (("two faint copies", pc.check(faint, box_a, faint_copy, box_b)),
                         ("two faint different strips", pc.check(faint, box_a, faint_other, box_c)),
                         ("a faint and a strong copy", pc.check(faint, box_a, strong, box_d)),
                         ("a strong and a faint different strip", pc.check(strong, box_d, faint_other, box_c))):
        if result["verdict"] != "unsure" or "faint" not in result["meaning"] or result["difference"] is None:
            fail(f"{name}: a faint part must give a number, unsure and the reason, got {result!r}")


def test_pixel_check_says_unsure_on_a_part_without_detail() -> None:
    """Two nearly blank parts carry no detail to compare: the check says unsure, never same."""
    import numpy as np
    pc = load_pixel_check()
    blank = np.full((80, 300), 250, np.uint8)
    blank[40, 100] = 245
    result = pc.check(blank, [10, 10, 290, 70], blank.copy(), [10, 10, 290, 70])
    if result["verdict"] != "unsure":
        fail(f"blank parts must give unsure, got {result!r}")


def test_pixel_check_cli_reads_picture_files_and_saves_the_difference() -> None:
    """End to end on two PNG files: --json prints the result and --out saves the first part, the second part and
    their difference, one under the other."""
    from PIL import Image
    pc = load_pixel_check()
    strip = _blot_strip(35)
    first, box_a = _on_paper(strip, 20, 30)
    second, box_b = _on_paper(strip, 25, 40)
    with tempfile.TemporaryDirectory() as tmp:
        a, b, out = (pathlib.Path(tmp) / name for name in ("a.png", "b.png", "difference.png"))
        Image.fromarray(first).save(a)
        Image.fromarray(second).save(b)
        done = run([sys.executable, PIXEL_SCRIPT, str(a), ",".join(map(str, box_a)), str(b),
                    ",".join(map(str, box_b)), "--out", str(out), "--json"])
        result = json.loads(done.stdout)
        for key in ("difference", "verdict", "meaning", "turn", "second_resized", "shift", "compared", "first",
                    "second", "limits"):
            if key not in result:
                fail(f"pixel_check --json must give {key!r}, got {sorted(result)!r}")
        if result["verdict"] != "same" or result["difference"] > pc.SAME:
            fail(f"the same strip in two files must be the same picture, got {result!r}")
        if not out.exists() or Image.open(out).height < 3 * result["compared"][1]:
            fail("--out must save the two parts and their difference, one under the other")


def test_pixel_check_cli_names_the_turn_from_first_to_second() -> None:
    """The text output says how the second part shows the first (turned 90 degrees to the left when the copy was
    turned left) and that the second part was turned back before it was resized and shifted."""
    import numpy as np
    from PIL import Image
    first, second = _tissue(11, 260, 300), _tissue(12, 280, 260)
    second[60:220, 40:200] = np.rot90(first[50:210, 100:260], 1)
    with tempfile.TemporaryDirectory() as tmp:
        a, b = pathlib.Path(tmp) / "a.png", pathlib.Path(tmp) / "b.png"
        Image.fromarray(first).save(a)
        Image.fromarray(second).save(b)
        text = run([sys.executable, PIXEL_SCRIPT, str(a), "100,50,260,210", str(b), "37,57,203,223"]).stdout
        if "shows the first part turned 90 degrees to the left" not in text or "after turning it back" not in text:
            fail(f"the text must name the turn from the first part to the second and say it was turned back, got {text!r}")


def test_pixel_check_reads_a_picture_stored_in_a_pdf() -> None:
    """PAPER.pdf:PAGE:PICTURE reads a picture the PDF stores, numbered as figure_overlap.py numbers it, also one
    under 100 pixels high, which figure_overlap.py skips."""
    import numpy as np
    load_pixel_check()
    pymupdf = _pymupdf_for_test_pdfs()
    strip = _blot_strip(36, h=40)
    first, box_a = _on_paper(strip, 20, 30)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        doc = pymupdf.open()
        for pictures in (((_tissue(3, 200, 200), (72, 72, 272, 272)), (first, (72, 300, 472, 380))),
                         ((strip, (72, 72, 472, 112)),)):
            page = doc.new_page()
            for picture, rect in pictures:
                pix = pymupdf.Pixmap(pymupdf.csGRAY, picture.shape[1], picture.shape[0],
                                     np.ascontiguousarray(picture).tobytes(), False)
                page.insert_image(pymupdf.Rect(*rect), pixmap=pix)
        doc.save(pdf)
        done = run([sys.executable, PIXEL_SCRIPT, f"{pdf}:1:2", ",".join(map(str, box_a)), f"{pdf}:2:1",
                    f"0,0,{strip.shape[1]},{strip.shape[0]}", "--json"])
        result = json.loads(done.stdout)
        if result["verdict"] != "same" or result["first"] != f"{pdf.name} page 1 picture 2":
            fail(f"page 1 picture 2 and page 2 picture 1 hold the same strip, got {result!r}")


def test_a_picture_that_is_not_read_as_drawn_is_never_same_or_different() -> None:
    """Where a reader cannot give what the page shows (a picture, its mask or its table cut short, a mask, a table or a
    kind of picture it does not apply), the word is "unsure". Two parts of one photo that share nothing on the page are
    not "same"."""
    import zlib
    import numpy as np
    from PIL import Image
    pc = load_pixel_check()
    first, other = _tissue(6, 200, 200), _tissue(9, 200, 200)
    ground = np.where(other > 130, 255, 0).astype(np.uint8)
    plain, seen = (200, 200, first.tobytes(), GREY), (200, 200, np.where(ground, first, 255).astype(np.uint8).tobytes(), GREY)
    rgb = "/BitsPerComponent 8 /ColorSpace /DeviceRGB"
    third = (200, 200, np.repeat(first[:, :, None], 3, axis=2).tobytes()[:40000], rgb)
    table = "".join(f"{255 - level:02x}" for level in range(256))
    indexed = "/BitsPerComponent 8 /ColorSpace [/Indexed /DeviceGray 255 "
    jpeg, jpeg_2000, four = io.BytesIO(), io.BytesIO(), io.BytesIO()
    Image.fromarray(first).save(jpeg, "JPEG", quality=97)
    Image.fromarray(np.dstack([np.zeros_like(first)] * 3 + [first]), "CMYK").save(four, "JPEG", quality=97)
    Image.fromarray(255 - first).save(jpeg_2000, "JPEG2000")
    curved = (200, 200, np.round(255 * (1 - (first / 255) ** 3)).astype(np.uint8).tobytes(), GREY)
    opacity = _tissue(9, 200, 200)
    soft = (200, 200, np.round(255 - (255 - first) * (opacity / 255)).astype(np.uint8).tobytes(), GREY)
    blended = np.round(first * (opacity / 255)).astype(np.uint8)
    half_table = (200, 200, first.tobytes(), indexed + "7 0 R]")
    bits = np.packbits(np.repeat(first > 128, 3, axis=1), axis=1).tobytes()
    one_bit = np.packbits(first > 128, axis=1)
    filtered = np.hstack([np.ones((200, 1), np.uint8), one_bit[:, :1], one_bit[:, 1:] - one_bit[:, :-1]])
    black_white = (200, 200, np.where(first > 128, 255, 0).astype(np.uint8).tobytes(), GREY)
    tiff, deep, deep_too = io.BytesIO(), io.BytesIO(), io.BytesIO()
    Image.fromarray(first > 128).save(tiff, "TIFF", compression="group4", tiffinfo={278: 200})
    strip = Image.open(tiff)
    fax = tiff.getvalue()[strip.tag_v2[273][0]:][:strip.tag_v2[279][0]]
    fax_keys = "/BitsPerComponent 1 /ColorSpace /DeviceGray /Filter /CCITTFaxDecode /DecodeParms << /K -1 /Columns 200 /Rows 200"
    for picture, file in ((first, deep), (other, deep_too)):  # two photos with one outline on black
        Image.fromarray(np.where(ground, np.maximum(picture, 1), 0).astype(np.uint16) * 257).save(file, "JPEG2000")
    grey = "".join(f"{level:02x}" * 3 for level in range(256))
    curve = (200, 200, np.round(255 * (first / 255) ** (1 / 2.2)).astype(np.uint8).tobytes(), GREY)
    cases = {
        "two pictures with half of their grey table": (
            [half_table, half_table, (1, 128, bytes(range(128)), GREY)], {"unsure"}, {"unsure"}),
        "two pictures with half of a grey table written as hex": (
            2 * [(200, 200, first.tobytes(), f"{indexed}<{table[:256]}>]")], {"unsure"}, {"unsure"}),
        "two pictures with half of a grey table written as text": (
            2 * [(200, 200, first.tobytes(), indexed + "(" + "".join(f"\\{level:03o}" for level in range(128)) + ")]")],
            {"unsure"}, {"unsure"}),
        "a JPEG that the page shows very faint": (
            [(200, 200, jpeg.getvalue(), GREY + " /Filter /DCTDecode /Decode [0 .1]"), plain], {"unsure"}, {"unsure"}),
        "a grey table read from its other end": (
            [(200, 200, first.tobytes(), f"{indexed}<{table}>] /Decode [255 0]"), plain], {"same"}, {"unsure"}),
        "a JPEG 2000 picture with a grey table": (
            [(200, 200, jpeg_2000.getvalue(), f"{indexed}<{table}>] /Filter /JPXDecode"), plain], {"unsure"},
            {"unsure", "code 2"}),
        "a soft mask with 16 bits per pixel": (
            [(200, 200, first.tobytes(), GREY + " /SMask 7 0 R"), soft,
             (200, 200, (opacity.astype(">u2") * 257).tobytes(), GREY.replace("8", "16"))], {"same"}, {"unsure"}),
        "a picture stored as already blended with its mask": (
            [(200, 200, blended.tobytes(), GREY + " /SMask 7 0 R"), soft,
             (200, 200, opacity.tobytes(), GREY + " /Matte [0]")], {"unsure"}, {"unsure"}),
        "a colour picture with one bit for each colour": (
            [(200, 200, bits, "/BitsPerComponent 1 /ColorSpace /DeviceRGB"),
             black_white], {"same"}, {"unsure"}),
        "a colour table under a soft mask": (
            [(200, 200, first.tobytes(), f"/BitsPerComponent 8 /ColorSpace [/Indexed /DeviceRGB 255 <{grey}>] /SMask 7 0 R"),
             soft, (200, 200, opacity.tobytes(), GREY)], {"same"}, {"unsure"}),
        "a JPEG in print colours, turned round": (
            [(200, 200, four.getvalue(), "/BitsPerComponent 8 /ColorSpace /DeviceCMYK /Filter /DCTDecode "
              "/Decode [1 0 1 0 1 0 1 0]"), plain], {"same", "unsure", "different"}, {"unsure", "code 2"}),
        "a photo in a colour space that is not known": (
            [(200, 200, np.dstack([first] * 3).tobytes(), "/BitsPerComponent 8 /ColorSpace [/CalRGB << /WhitePoint "
              "[0.95 1 1.09] >>]"), plain], {"same", "unsure", "different"}, {"unsure"}),
        "a one-bit picture packed with a row filter": (
            [(200, 200, zlib.compress(filtered.tobytes()), "/BitsPerComponent 1 /ColorSpace /DeviceGray /Filter /FlateDecode "
              "/DecodeParms << /Predictor 15 /Colors 1 /BitsPerComponent 1 /Columns 200 >>"), black_white],
            {"same"}, {"unsure"}),
        "a fax picture where black is 1": (
            [(200, 200, fax, f"{fax_keys} /BlackIs1 true >>"), (200, 200, fax, f"{fax_keys} >>")], {"different"},
            {"unsure"}),
        "two JPEG 2000 pictures with 16 bits": (
            [(200, 200, file.getvalue(), "/ColorSpace /DeviceGray /Filter /JPXDecode") for file in (deep, deep_too)],
            {"different"}, {"unsure"}),
        "a grey scale with its own brightness curve": (
            [(200, 200, first.tobytes(), "/BitsPerComponent 8 /ColorSpace [/CalGray << /WhitePoint [0.95 1 1.09] >>]"),
             curve], {"same"}, {"unsure"}),
        "an ink that does not get darker in even steps": (
            [(200, 200, first.tobytes(), INK.replace("/N 1", "/N 3")), curved], {"same"}, {"unsure"}),
        "an ink that is not black": (
            [(200, 200, (255 - first).tobytes(), INK.replace("/Black", "/Spot")), plain], {"same"}, {"unsure"}),
        "two colour pictures with a third of their data": ([third, third], {"unsure"}, {"unsure"}),
        "a photo whose soft mask is cut short": (
            [(200, 200, first.tobytes(), GREY + " /SMask 7 0 R"), plain, (200, 200, ground.tobytes()[:20000], GREY)],
            {"unsure"}, {"unsure", "code 2"}),
        "one photo seen through two masks that share nothing": (
            [(200, 200, first.tobytes(), GREY + " /SMask 7 0 R"), (200, 200, first.tobytes(), GREY + " /SMask 8 0 R"),
             (200, 200, ground.tobytes(), GREY), (200, 200, (255 - ground).tobytes(), GREY)],
            {"unsure", "different"}, {"unsure", "different"}),
        "a black ground that is see-through": (
            [(200, 200, np.where(ground, np.maximum(first, 1), 0).astype(np.uint8).tobytes(), GREY + " /Mask [0 0]"), seen],
            {"same"}, {"unsure"}),
        "a ground cut out by a one-bit mask": (
            [(200, 200, first.tobytes(), GREY + " /Mask 7 0 R"), seen,
             (200, 200, np.packbits(ground == 0, axis=1).tobytes(), "/ImageMask true /BitsPerComponent 1")],
            {"same"}, {"unsure"}),
        "a picture with 16 bits per pixel": (
            [(200, 200, (first.astype(">u2") * 257).tobytes(), GREY.replace("8", "16")), plain], {"same"}, {"unsure"}),
        "a grey table that runs backwards": (
            [(200, 200, (255 - first).tobytes(), f"{indexed}<{table}>]"), plain], {"same"}, {"same"})}
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        for name, (pictures, *wanted) in cases.items():
            _raw_pdf(pdf, [pictures])
            for reader in _figure_readers():
                printed = io.StringIO()
                with _only_reader(reader), contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                    code = pc.main([f"{pdf}:1:1", "60,60,120,120", f"{pdf}:1:2", "60,60,120,120", "--json"])
                result = json.loads(printed.getvalue()) if code == 0 else {"verdict": f"code {code}", "difference": None}
                if result["verdict"] not in wanted[reader == "pypdf"]:
                    fail(f"{name} with {reader}: wanted {wanted[reader == 'pypdf']}, got {result['difference']} "
                         f"{result['verdict']}")


def test_figure_overlap_names_pictures_without_enough_detail() -> None:
    """A picture too faint, too plain or too thin for the search was not compared: it does not count as checked and its
    page is named. A blot strip counts as checked only when there was another strip to compare it with."""
    fo = load_figure_overlap()
    faint, thin = [_tissue(seed, 200, 200) // 16 + 115 for seed in (6, 9)], _tissue(2, 100, 2400)
    good, strip, second = _tissue(8, 300, 300), _blot_strip(61, h=104, lane_w=400), _blot_strip(62, h=104, lane_w=400)
    _pymupdf_for_test_pdfs()
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        for name, pages, options, checked, coverage, named in (
                ("faint pictures", [faint[:1], faint[1:]], (), 0, "not_checked", [1, 2]),
                ("a thin picture after a good one", [[good], [thin]], (), 1, "partial", [2]),
                ("two blot strips", [[good], [strip], [second]], (), 3, None, None),
                ("a blot strip alone", [[good], [strip]], (), 1, "partial", [2]),
                ("two blot strips without the blot pass", [[good], [strip], [second]], ("--no-blots",), 1, "partial",
                 [2, 3])):
            _pdf_of_pictures(pdf, pages)
            for reader in _figure_readers():
                report = _figure_report(fo, pdf, reader, "--json", *options)
                got = (report["pictures_checked"], report.get("coverage"), report.get("low_detail_picture_pages"))
                if got != (checked, coverage, named):
                    fail(f"{name} with {reader}: wanted {(checked, coverage, named)}, got {got}")
                text = _figure_report(fo, pdf, reader, *options)
                if bool(named) != bool(re.search(r"too little detail.*by eye.*page", text, re.I)):
                    fail(f"{name} with {reader}: the text must name the page only when a picture was not searched:\n{text}")


def test_figure_overlap_reads_what_the_page_draws() -> None:
    """One picture drawn twice on one page is noted as reused, also inside a form (a group of drawings the page calls by
    name), and only then. A picture written inside the page's text, and one the page asks for but the PDF does not hold,
    are compared or named with their page."""
    fo = load_figure_overlap()
    first, half = _tissue(6, 200, 200), bytes([255] * 100 + [0] * 100) * 200
    good = (200, 200, first.tobytes(), GREY)
    masked = [(200, 200, first.tobytes(), f"{GREY} /SMask {number} 0 R") for number in (8, 9)]
    masks, other = [half, half[::-1]], _tissue(9, 200, 200).tobytes()
    masks = [b"<< /Type /XObject /Subtype /Image /Width 200 /Height 200 %s /Length 40000 >>\nstream\n%s\nendstream" % (
        GREY.encode(), data) for data in masks]
    beside = [masks[0].replace(half, other)]
    once, twice = b"q 90 0 0 90 0 0 cm /I0 Do Q ", b"q 90 0 0 90 200 0 cm /I0 Do Q "
    large, small = (b"q 90 0 0 90 300 0 cm BI /W %d /H %d /BPC 8 /CS /G /F /AHx ID %s> EI Q" % (
        side, side, _tissue(8, side, side).tobytes().hex().encode()) for side in (120, 60))
    full_size = large.replace(b"q 90 0 0 90 ", b"q 120 0 0 120 ")  # one pixel for each point of the page, as in a gradient
    gradient = b"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 300 300] /Extend [true true] /Function << /FunctionType 2 " \
               b"/Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>"
    shaded = b"<< /Type /XObject /Subtype /Form /BBox [0 0 600 800] /Resources << /Shading << /S %s >> >> /Length 116 >>" \
             b"\nstream\n%s\nendstream" % (gradient, b"q 10 10 300 300 re W n /S sh Q q 400 400 30 30 re W n /S sh Q".ljust(116))

    def form(content, names=b""):
        return b"<< /Type /XObject /Subtype /Form /BBox [0 0 600 800] /Resources << /XObject << %s >> >> /Length %d >>" \
               b"\nstream\n%s\nendstream" % (names, len(content), content)

    again, lost, clean = [{"first_page": 1, "page": 1}], (1, "partial", [1], []), (1, None, None, None)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        for name, drawing, more, shared, reused, wanted in (
                ("a picture drawn once", once, b"", [], [], clean),
                ("a picture drawn twice", once + twice, b"", [], again, clean),
                ("a picture drawn twice, another of its size not", once + twice, b"/J 7 0 R", beside, again,
                 (2, None, None, None)),
                ("a picture with two names, drawn once", once, b"/B 5 0 R", [], [], clean),
                ("a form with a picture, drawn twice", b"/F Do /F Do", b"/F 7 0 R", [form(once, b"/I0 5 0 R")], again, clean),
                ("a form that calls itself", once + b"/F Do", b"/F 7 0 R", [form(b"/F Do", b"/F 7 0 R")], [], clean),
                ("a large picture inside the text", once + large, b"", [], [],
                 {"pymupdf": lost, "pypdf": (2, "partial", [1], [])}),
                ("a picture inside the text beside two forms", once + large + b"/F Do /G Do", b"/F 7 0 R /G 8 0 R",
                 [form(b"0 0 9 9 re f"), form(b"0 0 8 9 re f")], [], {"pymupdf": lost, "pypdf": (2, "partial", [1], [])}),
                ("a small picture inside the text", once + small, b"", [], [], (1, "partial", [], [1])),
                ("a picture inside the text beside two colour gradients", once + full_size + b"/F Do", b"/F 7 0 R", [shaded], [],
                 {"pymupdf": lost, "pypdf": (2, "partial", [1], [])}),
                ("two colour gradients", once + b"/F Do", b"/F 7 0 R", [shaded], [], clean),
                ("a form with a small picture, drawn 3 times", once + 3 * b"/F Do ", b"/F 7 0 R", [form(small)], [],
                 (1, "partial", [], [1])),
                ("a picture drawn twice beside a damaged form", once + twice + b"/F Do", b"/F 7 0 R", [form(b"q ) Q")], again,
                 {"pymupdf": clean, "pypdf": lost}),
                ("a form that is damaged", once + b"/F Do", b"/F 7 0 R", [form(b"q ) Q")], [],
                 {"pymupdf": clean, "pypdf": lost}),
                ("a large picture inside a form's text", once + b"/F Do", b"/F 7 0 R", [form(large)], [], lost),
                ("a small picture inside a form's text", once + b"/F Do", b"/F 7 0 R", [form(small)], [],
                 (1, "partial", [], [1])),
                ("a missing picture", once + b"q /Gone Do Q", b"", [], [], lost),
                ("a missing picture in a form", once + b"/F Do", b"/F 7 0 R", [form(b"/Gone Do")], [], lost),
                ("a name that points to nothing", once + b"/B Do", b"/B 35 0 R", [], [], lost),
                ("no list of pictures", once, None, [], [], (0, "not_checked", [1], [])),
                ("one photo under two masks", once + twice.replace(b"I0", b"I1"), b"", masks, [], (2, None, None, None))):
            _raw_pdf(pdf, [masked if shared is masks else [good]], drawing=drawing, shared=shared, more_names=more or b"")
            if more is None:
                pdf.write_bytes(pdf.read_bytes().replace(b"/XObject << /I0 5 0 R  >>", b"/XObject null            "))
            for reader in _figure_readers():
                report = _figure_report(fo, pdf, reader, "--json")
                got = (report["pictures_checked"], report.get("coverage"), report.get("unreadable_picture_pages"),
                       report.get("small_picture_pages"))
                if got != (wanted[reader] if isinstance(wanted, dict) else wanted):
                    fail(f"{name} with {reader}: wanted {wanted}, got {got}")
                if report["skipped_small"] != bool(report.get("small_picture_pages")):
                    fail(f"{name} with {reader}: a small picture counts once, got {report['skipped_small']}")
                if report["same_picture_object_on_two_pages"] != reused:
                    fail(f"{name} with {reader}: wanted {reused}, got {report['same_picture_object_on_two_pages']}")
                if reused and "drawn twice on page 1" not in _figure_report(fo, pdf, reader):
                    fail(f"{name} with {reader}: the text must say that it is drawn twice on page 1")


def test_figure_overlap_notes_a_reused_picture_only_where_it_is_drawn() -> None:
    """The pages of a PDF often share one list of pictures. The note names the pages that draw the picture, not those that
    only list it, and each reused picture gives a note of its own."""
    fo = load_figure_overlap()
    pictures = [(200, 200, _tissue(seed, 200, 200).tobytes(), GREY) for seed in (6, 9)]
    a, b = b"q 90 0 0 90 0 0 cm /A Do Q ", b"q 90 0 0 90 200 0 cm /B Do Q "
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        for first, second, wanted in ((b"q Q", a + a, [(2, 2)]), (a, b, []), (a + b, a + b, [(1, 2), (1, 2)]),
                                      (a, a + a, [(1, 2), (2, 2)]), (a, a + b"/C Do ", [(1, 2)])):
            damaged = b"<< /Type /XObject /Subtype /Image /Width 200 /Height 200 /Filter /JPXDecode /Length 1 >>\nstream\nx\nendstream"
            _raw_pdf(pdf, [pictures, []], profile=first, drawing=second, shared=[damaged],
                     more_names=b"/A 5 0 R /B 6 0 R /C 9 0 R")
            pdf.write_bytes(pdf.read_bytes().replace(b"/Contents 4 0 R", b"/Contents 3 0 R", 1))
            for reader in _figure_readers():
                _, _, reused, left_out = fo.pictures_in(pdf, reader)
                if left_out["unreadable"] not in ([1], [1, 2]):  # pypdf before 7 does not tell that it is one picture
                    fail(f"{reader} must name the damaged picture once for a page that lists it, got {left_out}")
                notes = [(note["first_page"], note["page"]) for note in reused]
                if notes != wanted:
                    fail(f"page 1 draws {first!r} and page 2 {second!r}, {reader} notes {notes}, not {wanted}")


def test_a_mask_of_another_shape_needs_little_memory() -> None:
    """A tall thin picture under a wide thin mask: no array of height times width of the two (100 MB here)."""
    import tracemalloc
    import numpy as np
    fo = load_figure_overlap()
    tracemalloc.start()
    try:
        seen = fo._on_white(np.full((10000, 1), 40, np.uint8), np.full((1, 10000), 255, np.uint8))
        peak = tracemalloc.get_traced_memory()[1] / 2 ** 20
    finally:
        tracemalloc.stop()
    if seen.shape != (10000, 1) or seen.min() != 40 or seen.max() != 40 or peak > 10:
        fail(f"the mask must be applied in little memory, got shape {seen.shape} and {peak:.0f} MB")


def test_pixel_check_shows_no_copy_in_words_unless_the_word_is_same() -> None:
    """After "different" the text may not say that one part shows the other: it names the best alignment it tried. The help
    text holds the rule that "different" never closes a case."""
    from PIL import Image
    pc = load_pixel_check()
    with tempfile.TemporaryDirectory() as tmp:
        a, b = pathlib.Path(tmp) / "a.png", pathlib.Path(tmp) / "b.png"
        Image.fromarray(_tissue(6, 200, 200)).save(a)
        Image.fromarray(_tissue(9, 200, 200)).save(b)
        for second, word in ((a, "same"), (b, "different")):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                pc.main([str(a), "30,30,170,170", str(second), "25,25,175,175"])
            text = printed.getvalue()
            if f"= {word}." not in text or ("shows the first part" in text) != (word == "same"):
                fail(f"the text after {word!r} is wrong:\n{text[:600]}")
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.suppress(SystemExit):
        pc.main(["--help"])
    if "never closes a case" not in re.sub(r"\s+", " ", printed.getvalue()):
        fail("the help text must say that different never closes a case")
    for needed in ("one-bit picture", "damaged picture"):
        if needed not in " ".join(pc.LIMITS):
            fail(f"the limits must say what can go wrong when a {needed} is read from a PDF")


def test_pixel_check_says_when_a_stored_picture_is_damaged() -> None:
    """A half-read picture is named and always gives "unsure": two different pictures that lost the same part would
    score "same". A blank one is refused. The JSON stays clean, and a page that cannot be listed gives a message."""
    import zlib
    import numpy as np
    first, second = _tissue(6, 200, 200), _tissue(8, 200, 200)
    cut = [zlib.compress(picture.tobytes()) for picture in (first, second)]
    packed = GREY + " /Filter /FlateDecode"
    good, half, other = (200, 200, cut[0], packed), (200, 200, cut[0][:len(cut[0]) // 4], packed), (
        200, 200, cut[1][:len(cut[1]) // 4], packed)
    broken = (200, 200, b"damaged", GREY + " /Filter /DCTDecode")
    pc, reads = load_pixel_check(), _figure_readers()[0] == "pymupdf"
    with tempfile.TemporaryDirectory() as tmp:
        pdf = pathlib.Path(tmp) / "paper.pdf"
        _raw_pdf(pdf, [[good, half, other, broken]])
        for pair, verdict in (((1, 1), "same"), ((1, 2), "unsure"), ((2, 3), "unsure"), ((1, 4), None)):
            done = subprocess.run([sys.executable, PIXEL_SCRIPT, f"{pdf}:1:{pair[0]}", "20,20,180,180",
                                   f"{pdf}:1:{pair[1]}", "15,15,185,185", "--json"],
                                  capture_output=True, text=True, cwd=ROOT)
            if verdict is None or (verdict == "unsure" and not reads):
                if done.returncode != 2 or done.stdout or "could not be read" not in done.stderr or "Traceback" in done.stderr:
                    fail(f"pictures {pair} must be refused, got {done.returncode} {done.stdout[:200]!r} {done.stderr[-300:]!r}")
                continue
            result = json.loads(done.stdout)
            if done.returncode != 0 or result["verdict"] != verdict:
                fail(f"pictures {pair} must give {verdict}, got {result['difference']} {result['verdict']}")
            if (verdict == "unsure") != (f"picture {pair[1]} could not be read in full" in result["meaning"]):
                fail(f"the meaning must name picture {pair[1]} only when it is damaged, got {result['meaning']!r}")
        if "pypdf" in _figure_readers():
            _raw_pdf(pdf, [[good]], drawing=b"q 9 0 0 9 9 9 cm BI /W 9 /H 9 /BPC 8 /CS /G ID abc")
            with _only_reader("pypdf"):
                for number in (1, 2):  # the sound picture and the damaged one written inside the page
                    try:
                        _, read, odd = pc.read_part(f"{pdf}:1:{number}")
                    except pc.BoxError:
                        continue  # pypdf cannot list the pictures of this page: said in plain words
                    if number == 2 and not odd or number == 1 and not np.array_equal(read, first):
                        fail(f"picture {number} of a page with a damaged picture must be read right, marked or refused")


def test_a_very_thin_picture_does_not_stop_the_search() -> None:
    """A stored strip of 100 x 20000 pixels becomes 3 pixels high for the search: it is left out, the rest is searched."""
    fo = load_figure_overlap()
    first, second = _tissue(3, 260, 260), _tissue(4, 260, 260)
    second[40:200, 50:210] = first[70:230, 30:190]
    for shape in ((100, 20000), (20000, 100)):
        found = fo.find_repeats([("Figure 1a", first), ("thin", _tissue(9, *shape)), ("Figure 1d", second)])
        if [sorted((f["a"], f["b"])) for f in found] != [["Figure 1a", "Figure 1d"]]:
            fail(f"a {shape} picture must not hide the repeat in Figure 1, got {found!r}")


def test_pixel_check_keeps_the_grey_scale_of_a_file() -> None:
    """A faint picture stays "unsure" in every file type: nothing stretches its greys first. A file whose grey scale is
    not known (numbers below 0, or above 16 bits) is always "unsure"."""
    pc = load_pixel_check()
    import numpy as np
    from PIL import Image
    tissue = _tissue(5, 260, 260).astype(np.float32)
    faint = 230 + (tissue - tissue.mean()) / tissue.std() * 7
    cases = (("faint.png", faint.astype(np.uint8), "unsure"), ("faint-f.tif", faint, "unsure"),
             ("faint-i.tif", faint.astype(np.int32), "unsure"), ("clear-f.tif", tissue, "same"),
             ("clear-0-to-1.tif", tissue / 255, "same"), ("clear-i.tif", tissue.astype(np.int32), "same"),
             ("clear-16-bit.tif", (tissue * 257).astype(np.int32), "same"), ("below-0.tif", tissue - 100, "unsure"),
             ("above-16-bit.tif", tissue * 1000, "unsure"))
    with tempfile.TemporaryDirectory() as tmp:
        for name, picture, verdict in cases:
            path = pathlib.Path(tmp) / name
            Image.fromarray(picture).save(path)
            result = json.loads(run([sys.executable, PIXEL_SCRIPT, str(path), "40,40,200,200", str(path), "30,30,210,210",
                                     "--json"]).stdout)
            if result["verdict"] != verdict:
                fail(f"{name} compared with itself must give {verdict}, got {result['difference']} {result['verdict']}")
        if pc.read_part(str(pathlib.Path(tmp) / "clear-0-to-1.tif"))[1].max() < 200:
            fail("a picture with greys from 0 to 1 must come out on the scale 0 to 255")


def test_pixel_check_sees_transparent_parts_as_white() -> None:
    """Two files with the same hidden pixels that show different halves do not show the same picture."""
    pc = load_pixel_check()
    import numpy as np
    from PIL import Image
    tissue, left = _tissue(6, 260, 260), np.zeros((260, 260), np.uint8)
    left[:, :130] = 255
    with tempfile.TemporaryDirectory() as tmp:
        a, b, whole = (pathlib.Path(tmp) / name for name in ("a.png", "b.png", "whole.png"))
        for path, mask in ((a, left), (b, 255 - left), (whole, np.full_like(left, 255))):
            Image.fromarray(np.dstack([tissue, tissue, tissue, mask])).save(path)
        grey = Image.fromarray(np.dstack([tissue, left]))
        grey.save(pathlib.Path(tmp) / "la.png")
        palette = Image.fromarray(np.where(left, tissue // 2, 255).astype(np.uint8)).convert("P")
        palette.save(pathlib.Path(tmp) / "p.png", transparency=255)
        for name in ("a.png", "la.png", "p.png"):
            read = pc.read_part(str(pathlib.Path(tmp) / name))[1]
            if read[:, 131:].min() != 255 or read[:, :129].std() < 10:
                fail(f"{name}: the transparent half must be read as white and the other half as it is")
        if not np.array_equal(pc.read_part(str(whole))[1], tissue):
            fail("a file without transparent parts must be read as before")
        result = json.loads(run([sys.executable, PIXEL_SCRIPT, str(a), "40,40,220,220", str(b), "30,30,230,230", "--json"]).stdout)
        if result["verdict"] == "same":
            fail(f"different visible halves must not be the same picture, got {result['difference']} {result['verdict']}")


def test_pixel_check_says_when_no_difference_picture_was_saved() -> None:
    """With too little detail nothing is saved: the script says so, because an older file can lie at that place."""
    load_pixel_check()
    import numpy as np
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        plain, out = pathlib.Path(tmp) / "plain.png", pathlib.Path(tmp) / "difference.png"
        Image.fromarray(np.full((200, 200), 128, np.uint8)).save(plain)
        done = subprocess.run([sys.executable, PIXEL_SCRIPT, str(plain), "20,20,180,180", str(plain), "all", "--out", str(out),
                               "--json"], capture_output=True, text=True, cwd=ROOT)
        if done.returncode != 0 or json.loads(done.stdout)["verdict"] != "unsure" or out.exists():
            fail(f"a plain part must give unsure and no picture, got {done.returncode} {done.stdout[:200]!r}")
        if "no difference picture was saved" not in done.stderr:
            fail(f"the script must say that no difference picture was saved, got {done.stderr!r}")


def test_the_figure_check_hands_every_message_to_the_reader() -> None:
    """Phase 6B says what to do with each message of the script: a picture drawn twice, a page that is too early, and
    pictures of an earlier run in the same folder."""
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    for needed in ("a new folder for each paper", "the same picture object is drawn", "read both legends", "look on the pages after it"):
        if needed not in phase:
            fail(f"Phase 6B must contain {needed!r}")
    if "Read both legends" not in (ROOT / FIGURE_SCRIPT).read_text(encoding="utf-8"):
        fail("the note on a picture drawn twice must tell the reader to read both legends")


def test_only_a_missing_library_is_a_reason_to_skip() -> None:
    """A test that needs a library this computer lacks prints SKIP. Any other import error is a failure."""
    lacks = {"numpy", "PIL"}
    find = lambda name: None if name in lacks else object()  # noqa: E731
    for exc, expected in ((ModuleNotFoundError("x", name="numpy"), "numpy"), (ModuleNotFoundError("x", name="PIL.Image"), "PIL"),
                          (ModuleNotFoundError("x", name="pypdf"), None), (ModuleNotFoundError("x", name="figure_overlap"), None),
                          (ImportError("x"), None), (ValueError("x"), None)):
        got = missing_library(exc, find)
        if got != expected:
            fail(f"{exc!r} of {getattr(exc, 'name', None)!r} must give {expected!r}, got {got!r}")


def test_pixel_check_refuses_a_box_outside_the_picture() -> None:
    """A box outside the picture stops with a plain message and exit code 2, not a Python error."""
    from PIL import Image
    load_pixel_check()
    first, box_a = _on_paper(_blot_strip(37), 20, 30)
    with tempfile.TemporaryDirectory() as tmp:
        a = pathlib.Path(tmp) / "a.png"
        Image.fromarray(first).save(a)
        done = subprocess.run([sys.executable, PIXEL_SCRIPT, str(a), ",".join(map(str, box_a)), str(a),
                               "5000,5000,5100,5050"], cwd=ROOT, capture_output=True, text=True)
        if done.returncode != 2 or "box" not in done.stderr or "Traceback" in done.stderr:
            fail(f"a box outside the picture must exit 2 with a message about the box, got {done.returncode} "
                 f"{done.stderr!r}")


def test_research_critic_has_a_doubt_step() -> None:
    """Phase 6B, the README and TESTING.md describe the doubt step: largest original picture, pixel_check.py, its
    three words with their limits, no tool that adds detail, and an open pair when a look and the word disagree."""
    pc = load_pixel_check()
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    for needed in ("scripts/pixel_check.py", "largest", "adds detail", "unsure", f"{pc.SAME:g}", f"{pc.DIFFERENT:g}",
                   "look and the word disagree, the pair stays open"):
        if needed.lower() not in phase.lower():
            fail(f"Phase 6B must describe the doubt step with {needed!r}")
    for name in ("README.md", "TESTING.md"):
        if "pixel_check.py" not in (ROOT / name).read_text(encoding="utf-8"):
            fail(f"{name} must name pixel_check.py")


def test_different_never_closes_a_case() -> None:
    """On marked repeats of a public image set the check says "different" for 61 of 100 microscope pairs, so the word
    may not drop a pair: the skill, the README, TESTING.md and the script's own output say so, and the report names
    a pair that stays open."""
    pc = load_pixel_check()
    critic = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    phase = critic[critic.index("## Phase 6B: Figure check"):critic.index("## Phase 7")]
    rule = '"different" never closes a case'
    for name, text in (("Phase 6B", phase), ("README.md", (ROOT / "README.md").read_text(encoding="utf-8")),
                       ("TESTING.md", (ROOT / "TESTING.md").read_text(encoding="utf-8")), ("pixel_check.py", pc.__doc__)):
        if rule not in " ".join(text.lower().split()):
            fail(f"{name} must say: {rule}")
    for name, text in (("Phase 6B", phase), ("the limits of pixel_check.py", " ".join(pc.LIMITS))):
        for number in ("224 of 370", "68 of 474"):
            if number not in text:
                fail(f"{name} must give the measured {number}")
    if "the number decides" in phase.lower():
        fail("Phase 6B must not let the number decide alone")
    for needed in ("a pair you can neither drop nor confirm stays open", "drop it only when the legend", 'when the word is not "same" and',
                   "a label, an arrow, other printed numbers", "nothing is found and no pair is open"):
        if needed not in phase.lower():
            fail(f"Phase 6B must say {needed!r}")
    line = next(row for row in critic.splitlines() if row.startswith("[Figure check: "))
    full = (ROOT / "research-critic" / "references" / "full-report-template.md").read_text(encoding="utf-8")
    full = full[full.index("## Figure Check"):full.index("## Funding and Relationships")]
    for name, text in (("the Figure check line", line), ("the Figure Check part of the full report", full)):
        for needed in ("not settled", "only when no pair stays open", "not compared"):
            if needed not in text:
                fail(f"{name} must have {needed!r}, so a pair that stays open is not hidden")
    first, box_a = _on_paper(_blot_strip(31), 20, 30)
    other, box_b = _on_paper(_blot_strip(32), 20, 30)
    result = pc.check(first, box_a, other, box_b)
    if result["verdict"] != "different" or "does not rule out a copy" not in result["meaning"]:
        fail(f"the meaning of different must say that it does not rule out a copy, got {result!r}")


def test_iasella_example_interval() -> None:
    """The example's CI is the calculator's Welch interval, and its note states n per group, the method and df."""
    data = json.loads((ROOT / "examples" / "iasella-statistical-forensics-report-data.json").read_text(encoding="utf-8"))
    metrics = {metric.get("label"): metric for metric in data["metrics"]}
    note = str(metrics.get("Approx CI", {}).get("note", ""))
    shown = re.search(r"(-?\d+\.\d) to (-?\d+\.\d) mm", str(metrics.get("Approx CI", {}).get("value", "")))
    n = re.search(r"n = (\d+) per group", note)
    df = re.search(r"df = (\d+\.\d)", note)
    if not shown or not n or not df or "Welch" not in note:
        fail(f"the Approx CI metric must show the interval, and its note n per group, Welch and df, got {note!r}")
    groups = []
    for label in ("Horizontal Change RP", "Horizontal Change EXT"):
        value = re.search(r"(-?\d+\.\d) \+/- (\d+\.\d) mm", str(metrics.get(label, {}).get("value", "")))
        if not value:
            fail(f"metric {label} must read like '-1.2 +/- 0.9 mm'")
        groups.append((value.group(1), value.group(2)))
    result = json.loads(run([
        sys.executable, "dental-statistical-forensics/scripts/stats_forensics_calculator.py", "continuous",
        "--mean-a", groups[0][0], "--sd-a", groups[0][1], "--n-a", n.group(1),
        "--mean-b", groups[1][0], "--sd-b", groups[1][1], "--n-b", n.group(1),
    ]).stdout)
    stated = [float(shown.group(1)), float(shown.group(2))]
    if any(abs(a - b) > 0.05 for a, b in zip(stated, result["ci95"])):
        fail(f"the example shows {stated}, the calculator gives {result['ci95']}: they differ by more than 0.05 mm")
    if abs(float(df.group(1)) - float(result["degrees_of_freedom"])) > 0.05:
        fail(f"the example states df = {df.group(1)}, the calculator gives {result['degrees_of_freedom']}")
    if "z-based" in note:
        fail("the note still describes the old z-based screen")


def test_consistency_checks_text() -> None:
    """The texts keep three things apart: numbers that cannot all be true, rare patterns, and what was not judged."""
    skill = (ROOT / "dental-statistical-forensics/SKILL.md").read_text(encoding="utf-8")
    step = skill.split("### Step 3B: Consistency Checks", 1)[1].split("\n### ", 1)[0]
    for needed in ("one-tailed", "adjusted p", "as independent", "only when the script lists it in `flags`",
                   "One run reads one file", "not checked between tables"):
        if needed not in step:
            fail(f"Step 3B does not say {needed!r}")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    line = next(line for line in readme.splitlines() if line.startswith("- **Consistency checks**"))
    if "honest data" not in line:
        fail("the README must say that honest data can show the rare patterns too")
    critic = (ROOT / "research-critic/SKILL.md").read_text(encoding="utf-8")
    if "Raw data published: yes / no / not reported / not checked" not in critic:
        fail("the raw-data field has no answer for a paper whose raw-data status is unknown")
    testing = (ROOT / "TESTING.md").read_text(encoding="utf-8")
    if "integrity signals" not in testing.split("### Test 0:", 1)[1].split("### Test 0b:", 1)[0]:
        fail("Test 0 does not check the integrity signals line of the short report")


def test_stats_calculator_documented_arguments() -> None:
    """The calculator table in the skill names each command with the arguments the script takes."""
    skill = (ROOT / "dental-statistical-forensics/SKILL.md").read_text(encoding="utf-8")
    section = skill.split("## Calculator", 1)[1].split("\n## ", 1)[0]
    for command in ("continuous", "binary", "diagnostic", "grim", "bounded", "overlap", "pcheck", "baseline", "datafile"):
        rows = [line for line in section.splitlines() if line.startswith("|") and f"`{command}`" in line]
        if len(rows) != 1:
            fail(f"expected one table row for {command}, found {len(rows)}")
        usage = run([sys.executable, "dental-statistical-forensics/scripts/stats_forensics_calculator.py", command, "--help"])
        accepted = set(re.findall(r"--[a-z][a-z-]*", usage.stdout)) - {"--help"}
        documented = set(re.findall(r"--[a-z][a-z-]*", rows[0]))
        if documented != accepted:
            fail(f"{command}: the skill names {sorted(documented)}, the script takes {sorted(accepted)}")


def test_readme_names_reference_folders() -> None:
    """Where a user adds files by hand, the README names each skill that has a references/ folder."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    skills = sorted(path.parent.name for path in ROOT.glob("*/references") if path.is_dir())
    for heading in ("### Claude desktop app or claude.ai", "### ChatGPT"):
        section = readme.split(heading, 1)[1].split("\n### ", 1)[0]
        steps = [line for line in section.splitlines() if "`references/`" in line]
        for skill in skills:
            if not any(f"`{skill}`" in line for line in steps):
                fail(f"{heading}: the step about references/ does not name {skill}")


def test_forensics_compares_only_like_intervals() -> None:
    """Step 3 compares the calculator's interval with the paper's only for the same effect measure, and reads the flags first."""
    skill = (ROOT / "dental-statistical-forensics/SKILL.md").read_text(encoding="utf-8")
    step = skill.split("### Step 3: Core Numerical Audit", 1)[1].split("\n1. Outcome type.", 1)[0]
    for needed in ("risk difference", "same effect measure", "do not compare", "`flags`"):
        if needed not in step:
            fail(f"Step 3 of the statistics skill does not say {needed!r}")


def test_short_report_check_names_every_page_it_needs() -> None:
    """A reader can verify a point only when the check names each page it uses, also the pages beyond "Where"."""
    skill = (ROOT / "research-critic" / "SKILL.md").read_text(encoding="utf-8")
    row = next(line for line in skill.splitlines() if line.startswith("| **Check** |"))
    if "In each check, name every additional PDF page needed to verify the finding." not in row:
        fail("the Check row does not ask for every additional PDF page")
    template = skill.split("### Short report (default)", 1)[1].split("```", 2)[1]
    line = next(line for line in template.splitlines() if line.startswith("- **Check:**"))
    if "every additional PDF page" not in line:
        fail(f"the short report template has no place for the additional pages: {line!r}")


def test_short_report_carries_declared_interests() -> None:
    """The short report shows what the paper itself declares, and the register count when a register was made."""
    skill = (ROOT / "research-critic/SKILL.md").read_text(encoding="utf-8")
    template = skill.split("### Short report (default)", 1)[1].split("```", 2)[1]
    for needed in ("Funding:", "Declared interests:", "externally documented rows"):
        if needed not in template:
            fail(f"the short report template does not carry {needed!r}")


def test_stats_calculator_diagnostic_explains_null_ratios() -> None:
    """A ratio that is null says why: no upper limit (division by zero) or 0/0."""
    perfect = calculated("diagnostic", "--sensitivity", "0.9", "--specificity", "1")
    if perfect["positive_likelihood_ratio"] is not None:
        fail(f"with specificity 1 the LR+ has no finite value, got {perfect['positive_likelihood_ratio']}")
    if not any("LR+" in flag and "no upper limit" in flag for flag in perfect["flags"]):
        fail(f"specificity 1: a flag must say that LR+ has no upper limit, got {perfect['flags']}")
    if not any("odds ratio" in flag and "no upper limit" in flag for flag in perfect["flags"]):
        fail(f"specificity 1: a flag must explain the null diagnostic odds ratio, got {perfect['flags']}")
    undefined = calculated("diagnostic", "--sensitivity", "0", "--specificity", "1")
    if not any("LR+" in flag and "0/0" in flag for flag in undefined["flags"]):
        fail(f"sensitivity 0 with specificity 1: a flag must say that LR+ is 0/0, got {undefined['flags']}")
    no_rule_out = calculated("diagnostic", "--sensitivity", "0.9", "--specificity", "0")
    if no_rule_out["negative_likelihood_ratio"] is not None or not any("LR-" in flag and "no upper limit" in flag for flag in no_rule_out["flags"]):
        fail(f"specificity 0: LR- is null and a flag must say why, got {no_rule_out['negative_likelihood_ratio']}, {no_rule_out['flags']}")
    ordinary = calculated("diagnostic", "--sensitivity", "0.91", "--specificity", "0.84")
    if any("no upper limit" in flag or "0/0" in flag for flag in ordinary["flags"]):
        fail(f"ordinary inputs must not carry a null-ratio flag, got {ordinary['flags']}")


def test_fixtures() -> None:
    fixtures = sorted((ROOT / "fixtures").glob("*.md"))
    if len(fixtures) < 7:
        fail("expected expanded fixture set")
    for path in fixtures:
        text = path.read_text(encoding="utf-8")
        has_companion_expected = path.name == "iasella2003-ridge-preservation.md" and (ROOT / "fixtures" / "iasella2003-expected-flags.md").exists()
        if path.name != "fixture-index.md" and not has_companion_expected and "Expected Flags" not in text:
            fail(f"{path} missing Expected Flags section")


def test_iasella_golden_concepts() -> None:
    """Guard the fixture against losing its core statistical-forensics lesson."""
    fixture = (ROOT / "fixtures" / "iasella2003-ridge-preservation.md").read_text(encoding="utf-8").lower()
    expected = (ROOT / "fixtures" / "iasella2003-expected-flags.md").read_text(encoding="utf-8").lower()
    combined = fixture + "\n" + expected
    required_phrases = [
        "favorable",
        "average",
        "sd",
        "larger than the mean gain",
        "range includes clinically relevant loss",
        "predictable",
        "must be softened",
        "do not make a practice-change recommendation",
    ]
    missing = [phrase for phrase in required_phrases if phrase not in combined]
    if missing:
        fail(f"Iasella fixture missing required anti-regression concepts: {missing}")


def test_paper_fetch_notice_pdf() -> None:
    """A one-page PDF under 60 KB is a repository notice, not the paper: it is never saved."""
    one_page = b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n" \
               b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n" \
               b"3 0 obj << /Type /Page /Parent 2 0 R >> endobj\n%%EOF\n"
    two_pages = one_page.replace(b"/Count 1", b"/Count 2") + b"4 0 obj << /Type /Page /Parent 2 0 R >> endobj\n"
    big_one_page = one_page + b"%" + b"x" * 70_000 + b"\n"
    found = {"results": [{"pids": [{"scheme": "doi", "value": "10.1234/invented.700"}], "instances": [
        {"accessRight": {"label": "OPEN"}, "urls": ["https://repository.example/700.pdf"]}]}]}
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("api.openaire.eu/graph/v3/research-products", json.dumps(found).encode()),
            ("https://repository.example/700.pdf", one_page),
        ])
        if not pf.looks_like_notice(one_page) or pf.looks_like_notice(two_pages) or pf.looks_like_notice(big_one_page):
            fail("looks_like_notice must flag only a one-page PDF under 60 KB")
        paper = invented_paper(doi="10.1234/invented.700")
        data, _, _, failed = pf.download_pdf(paper)
        if data is not None or failed != [("https://repository.example/700.pdf", "notice")]:
            fail(f"a one-page notice PDF must be a failed link with reason 'notice', got {data!r} {failed!r}")
        lines = pf.open_manually_lines(failed)
        if "one-page notice" not in lines[0] or lines[1] != "https://repository.example/700.pdf":
            fail(f"OPEN_MANUALLY must say the free copy is a notice, got {lines!r}")
        pf.http_get = FakeNetwork([("api.openaire.eu/graph/v3/research-products", json.dumps(found).encode()),
                                   ("https://repository.example/700.pdf", two_pages)])
        data, label, _, _ = pf.download_pdf(paper)
        if data != two_pages or label != "open-access copy via OpenAIRE":
            fail("a two-page PDF must be saved as before")


# ---------- generate_dental_image.py, tested offline with a fake Images API ----------

def env_without_key() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name != "OPENAI_API_KEY"}


def test_image_generator_cli_offline() -> None:
    """--help and --dry-run need no key; a missing key is one sentence and exit code 2."""
    env = env_without_key()
    helped = run([sys.executable, IMAGE_SCRIPT, "--help"], env=env)
    for flag in ("--model", "--size", "--quality", "--brand-asset", "--dry-run"):
        if flag not in helped.stdout:
            fail(f"image generator --help must list {flag}")
    if "OPENAI_API_KEY" not in helped.stdout:
        fail("image generator --help must name OPENAI_API_KEY")

    dry = run([sys.executable, IMAGE_SCRIPT, "--prompt", "Healthy periodontium", "--style", "infographic",
               "--size", "1536x1024", "--quality", "low", "--output", "x.webp", "--dry-run"], env=env)
    request = json.loads(dry.stdout)
    body = request["body"]
    if request["url"] != "https://api.openai.com/v1/images/generations":
        fail("dry run must target the generations endpoint")
    if body["model"] != "gpt-image-2.5-sunburst" or body["size"] != "1536x1024" or body["quality"] != "low":
        fail("dry run body does not carry the model, size and quality")
    if body["output_format"] != "webp" or not body["prompt"].startswith("Design a clean dental infographic"):
        fail("dry run body must derive the format from the file name and prefix the style preset")
    if not body["prompt"].endswith("Subject: Healthy periodontium") or body["n"] != 1:
        fail("dry run body must end with the user prompt and ask for one image")

    with tempfile.TemporaryDirectory() as tmp:
        target = pathlib.Path(tmp) / "no-key.png"
        missing = subprocess.run([sys.executable, IMAGE_SCRIPT, "--prompt", "x", "--output", str(target)],
                                 cwd=ROOT, text=True, capture_output=True, env=env)
        lines = missing.stdout.strip().splitlines()
        if missing.returncode != 2 or len(lines) != 1 or "OPENAI_API_KEY" not in lines[0]:
            fail("a missing key must print one sentence naming OPENAI_API_KEY and exit 2")
        if target.exists():
            fail("a missing key must not write an output file")


class FakeImagesApi:
    """Stands in for urlopen inside generate_dental_image.py. Records every request and answers
    with one fixed image, or raises the given error. Nothing reaches the network."""

    def __init__(self, image_bytes: bytes) -> None:
        self.image_bytes = image_bytes
        self.answer: object = None
        self.requests: list[tuple[str, dict[str, str], dict]] = []

    def __call__(self, request, timeout: float = 0) -> io.BytesIO:
        self.requests.append((request.full_url, dict(request.header_items()),
                              json.loads(request.data.decode("utf-8"))))
        if isinstance(self.answer, Exception):
            raise self.answer
        answer = self.answer or {
            "created": 1, "size": "1024x1024", "quality": "low", "output_format": "png",
            "data": [{"b64_json": base64.b64encode(self.image_bytes).decode("ascii")}],
            "usage": {"output_tokens": 5, "total_tokens": 9},
        }
        return io.BytesIO(json.dumps(answer).encode("utf-8"))


def load_image_generator(fake: FakeImagesApi):
    """Load generate_dental_image.py as a fresh module whose urlopen is the fake."""
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("image_generator_under_test", ROOT / IMAGE_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    module.urlopen = fake
    return module


def test_image_generator_fake_api() -> None:
    """Request body, headers and the saved file, checked against a fake Images API."""
    pixels = b"\x89PNG\r\n\x1a\nfake-image-bytes"
    key = "test-key-not-real"
    fake = FakeImagesApi(pixels)
    module = load_image_generator(fake)
    kept = os.environ.get("OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = key
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            asset = folder / "logo.png"
            asset.write_bytes(pixels)
            output = folder / "out" / "implant.png"
            code, text = printed(module.main, ["--prompt", "Implant cross-section", "--quality", "low",
                                               "--size", "1024x640", "--output", str(output)])
            if code != 0 or output.read_bytes() != pixels:
                fail("a generation must exit 0 and write the decoded image bytes")
            if key in text:
                fail("the API key must never be printed")
            url, headers, body = fake.requests[0]
            if url != module.GENERATIONS_URL or headers.get("Authorization") != f"Bearer {key}":
                fail("the generation must go to the generations endpoint with a bearer key")
            if (body["model"] != module.DEFAULT_MODEL or body["size"] != "1024x640" or body["quality"] != "low"
                    or body["output_format"] != "png" or body["n"] != 1 or "images" in body):
                fail(f"unexpected generation body: {body}")
            if not body["prompt"].startswith("Create a professional medical/clinical illustration") \
                    or not body["prompt"].endswith("Subject: Implant cross-section"):
                fail("the clinical preset must wrap the user prompt")

            branded = folder / "branded.jpg"
            code, _ = printed(module.main, ["--prompt", "Post-op care", "--style", "patient-friendly",
                                            "--brand-asset", str(asset), "--output", str(branded)])
            url, _, body = fake.requests[1]
            if code != 0 or branded.read_bytes() != pixels or url != module.EDITS_URL:
                fail("a brand asset must route the request to the edits endpoint and still save the image")
            expected = "data:image/png;base64," + base64.b64encode(pixels).decode("ascii")
            if body.get("images") != [{"image_url": expected}] or body["output_format"] != "jpeg":
                fail(f"the brand asset must travel as a data URL and .jpg must mean jpeg: {body}")
            if "brand asset" not in body["prompt"] or not body["prompt"].startswith("Create a friendly"):
                fail("the brand note must follow the patient-friendly preset")

            # A .webp asset must be accepted from its suffix alone, whatever the system mime table says
            webp_asset = folder / "logo.webp"
            webp_asset.write_bytes(pixels)
            code, _ = printed(module.main, ["--prompt", "Post-op care", "--brand-asset", str(webp_asset),
                                            "--output", str(folder / "branded-webp.png")])
            _, _, body = fake.requests[2]
            if code != 0 or body.get("images") != [{"image_url": "data:image/webp;base64,"
                                                                 + base64.b64encode(pixels).decode("ascii")}]:
                fail(f"a .webp brand asset must be accepted and sent as image/webp: code {code}, {body.get('images')}")
            (folder / "logo.gif").write_bytes(pixels)
            code, text = printed(module.main, ["--prompt", "x", "--brand-asset", str(folder / "logo.gif"),
                                               "--output", str(folder / "gif.png")])
            if code != 1 or "png, jpg or webp" not in text:
                fail("an unsupported asset suffix must exit 1 with the plain message")

            module.MAX_ASSET_BYTES = len(pixels) - 1
            sent = len(fake.requests)
            code, text = printed(module.main, ["--prompt", "x", "--brand-asset", str(asset),
                                               "--output", str(folder / "big.png")])
            module.MAX_ASSET_BYTES = 15_000_000
            if code != 1 or "under 0 MB" not in text or len(fake.requests) != sent or (folder / "big.png").exists():
                fail("an oversized brand asset must exit 1 before any request and write nothing")

            fake.answer = {"created": 2, "data": []}
            code, text = printed(module.main, ["--prompt", "x", "--output", str(folder / "empty.png")])
            if code != 1 or "no image" not in text or (folder / "empty.png").exists():
                fail("an answer without an image must exit 1 and write nothing")

            fake.answer = urllib.error.HTTPError(
                module.GENERATIONS_URL, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "Invalid size 16x16 for ' + key.encode() + b'"}}'))
            code, text = printed(module.main, ["--prompt", "x", "--size", "16x16", "--output", str(folder / "bad.png")])
            if code != 1 or "HTTP 400" not in text or "Invalid size 16x16" not in text or key in text:
                fail("an API error must exit 1, quote the message and mask the key")
    finally:
        if kept is None:
            del os.environ["OPENAI_API_KEY"]
        else:
            os.environ["OPENAI_API_KEY"] = kept


CITATION_VALIDATOR = "dental-evidence-retriever/scripts/citation_validator.py"


class FakeRegistry:
    """Stands in for citation_validator.fetch_json. It answers from a table of (URL part, JSON answer)
    and logs every URL. Any other URL gets None, which the script reads as "no clear answer"."""

    def __init__(self, answers: list[tuple[str, object]]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: float) -> object:
        self.calls.append(url)
        for part, answer in self.answers:
            if part in url:
                return answer
        return None


def load_citation_validator(answers: list[tuple[str, object]] | None = None):
    """Load citation_validator.py as a fresh module with a fake registry. Nothing reaches the network."""
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # leave no __pycache__ inside the skill folder
    try:
        spec = importlib.util.spec_from_file_location("citation_validator_under_test", ROOT / CITATION_VALIDATOR)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # dataclasses look the module up by name
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    module.fetch_json = FakeRegistry(answers or [])
    module.NCBI_PAUSE = 0.0  # no waiting between requests in tests
    return module


def checked(module, *identifiers: str, network: bool = True) -> tuple[int, list[dict[str, object]]]:
    """Run the validator as the command line does. Returns its exit code and its result rows."""
    argv = list(identifiers) + (["--check-network"] if network else [])
    code, out = printed(module.main, argv)
    return int(code), json.loads(out)["results"]


def pubmed_record(pmid: str, **fields: object) -> dict[str, object]:
    record = {"uid": pmid, "title": "Invented test paper on bone levels.", "sortfirstauthor": "Example A",
              "source": "Invented J Periodontol", "pubdate": "2020 Jan", "pubtype": ["Journal Article"],
              "references": [], "articleids": [{"idtype": "pubmed", "value": pmid}]}
    return {**record, **fields}


def pubmed_answer(*records: dict[str, object], missing: tuple[str, ...] = ()) -> dict[str, object]:
    result: dict[str, object] = {"uids": [str(record["uid"]) for record in records] + list(missing)}
    for record in records:
        result[str(record["uid"])] = record
    for pmid in missing:
        result[pmid] = {"uid": pmid, "error": "cannot get document summary"}
    return {"result": result}


def crossref_work(doi: str, **fields: object) -> dict[str, object]:
    work = {"DOI": doi, "title": ["Invented test paper on ridge width"], "author": [{"family": "Example", "given": "Ana"}],
            "container-title": ["Invented Journal of Implants"], "issued": {"date-parts": [[2021, 3]]}}
    return {"status": "ok", "message-type": "work", "message": {**work, **fields}}


def test_citation_validator_accepts_common_id_forms() -> None:
    module = load_citation_validator()
    forms = {
        "PMID 29926491": ("pmid", "29926491"),
        "PMID:29926491": ("pmid", "29926491"),
        "pmid: 29926491": ("pmid", "29926491"),
        "29926491": ("pmid", "29926491"),
        "https://pubmed.ncbi.nlm.nih.gov/29926491/": ("pmid", "29926491"),
        "https://www.ncbi.nlm.nih.gov/pubmed/29926491": ("pmid", "29926491"),
        "https://pubmed.ncbi.nlm.nih.gov/29926491/?from_term=peri-implantitis": ("pmid", "29926491"),
        "10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "doi:10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "DOI 10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "doi: 10.1111/jcpe.12957.": ("doi", "10.1111/jcpe.12957"),
        "https://doi.org/10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "https://dx.doi.org/10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "http://dx.doi.org/10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "doi.org/10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        # A real DOI from 1998 (J Biomed Mater Res): old DOIs carry < > ( ) ; and :
        "10.1002/(SICI)1097-4636(199822)43:2<113::AID-JBM5>3.0.CO;2-R": (
            "doi", "10.1002/(SICI)1097-4636(199822)43:2<113::AID-JBM5>3.0.CO;2-R"),
        "https://doi.org/10.1002/%28SICI%291097-4636%28199822%2943:2%3C113::AID-JBM5%3E3.0.CO;2-R": (
            "doi", "10.1002/(SICI)1097-4636(199822)43:2<113::AID-JBM5>3.0.CO;2-R"),
        # as pasted from a sentence or a reference list
        "PMID: 29926491.": ("pmid", "29926491"),
        "PMID 29926491,": ("pmid", "29926491"),
        "doi:10.1111/jcpe.12957;": ("doi", "10.1111/jcpe.12957"),
        "DOI: https://doi.org/10.1111/jcpe.12957": ("doi", "10.1111/jcpe.12957"),
        "PMC5734306.": ("pmcid", "PMC5734306"),
        "PMC5734306": ("pmcid", "PMC5734306"),
        "pmc5734306": ("pmcid", "PMC5734306"),
        "PMCID: PMC5734306": ("pmcid", "PMC5734306"),
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC5734306/": ("pmcid", "PMC5734306"),
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5734306/": ("pmcid", "PMC5734306"),
    }
    code, rows = checked(module, *forms, network=False)
    if code != 0:
        fail(f"the validator ended with code {code} for well-formed identifiers")
    for row in rows:
        want = forms[str(row["input"])]
        got = (row["identifier_type"], row["normalized"])
        if not row["syntax_valid"] or got != want:
            fail(f"{row['input']!r} was read as {got}, syntax_valid={row['syntax_valid']}; wanted {want}")
    if module.fetch_json.calls:
        fail("the validator went online without --check-network")


def test_citation_validator_rejects_bad_ids() -> None:
    module = load_citation_validator()
    # the last three use digits of other scripts, which no registry uses
    code, rows = checked(module, "PMID 12ab34", "PMID 012345", "10.1/too-short-prefix", "10.1111/two words",
                         "PMC", "see the paper", "PMID 1\u0662\u0663", "\u0661\u0662\u0663\u0664",
                         "PMC1\u0662\u0663", network=False)
    if code != 1:
        fail(f"the validator ended with code {code} for malformed identifiers, wanted 1")
    for row in rows:
        if row["syntax_valid"] or row["normalized"] is not None or not row["warning"]:
            fail(f"{row['input']!r} should be refused with a warning, got {row}")


def test_citation_validator_reads_a_link_as_a_whole() -> None:
    """A PubMed or PMC link counts only when the whole value is the address of one record.
    Looked for anywhere in the value, it gave the identifier of another paper: text after the
    number, a further path, another host in front, or a DOI that holds the host name."""
    module = load_citation_validator()
    code, rows = checked(module,
                         "https://pubmed.ncbi.nlm.nih.gov/29926491junk",
                         "https://pubmed.ncbi.nlm.nih.gov/29926491/extra",
                         "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5734306junk",
                         "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5734306/pdf/",
                         "https://evil.example/pubmed.ncbi.nlm.nih.gov/29926491",
                         "https://evil.example/?next=https://pmc.ncbi.nlm.nih.gov/articles/PMC5734306/",
                         network=False)
    for row in rows:
        if row["syntax_valid"] or row["normalized"] is not None or not row["warning"]:
            fail(f"{row['input']!r} is not the address of one record and should be refused, got {row}")
    if code != 1:
        fail(f"the validator ended with code {code} for links that are not the address of one record, wanted 1")
    forms = {
        "10.1000/pubmed.ncbi.nlm.nih.gov/123": ("doi", "10.1000/pubmed.ncbi.nlm.nih.gov/123"),
        "pubmed.ncbi.nlm.nih.gov/29926491": ("pmid", "29926491"),
        "https://pubmed.ncbi.nlm.nih.gov/29926491/#abstract": ("pmid", "29926491"),
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC5734306/?report=classic": ("pmcid", "PMC5734306"),
        # a label before the link, as "DOI: https://doi.org/..." is read
        "PMID: https://pubmed.ncbi.nlm.nih.gov/29926491/": ("pmid", "29926491"),
        "PMCID: https://pmc.ncbi.nlm.nih.gov/articles/PMC5734306/": ("pmcid", "PMC5734306"),
    }
    code, rows = checked(module, *forms, network=False)
    for row in rows:
        want = forms[str(row["input"])]
        got = (row["identifier_type"], row["normalized"])
        if not row["syntax_valid"] or got != want:
            fail(f"{row['input']!r} was read as {got}, syntax_valid={row['syntax_valid']}; wanted {want}")
    if code != 0:
        fail(f"the validator ended with code {code} for well-formed links")


def test_citation_validator_unknown_pmid_fails() -> None:
    module = load_citation_validator([("esummary.fcgi?db=pubmed", pubmed_answer(missing=("99999999",)))])
    code, rows = checked(module, "PMID 99999999")
    if rows[0]["resolves"] is not False:
        fail(f"a PMID that PubMed does not know must have resolves=false, got {rows[0]['resolves']}")
    if code != 1:
        fail(f"a PMID that PubMed does not know must end with code 1, got {code}")


def test_citation_validator_shows_paper_details() -> None:
    module = load_citation_validator([("esummary.fcgi?db=pubmed", pubmed_answer(pubmed_record("11111111")))])
    code, rows = checked(module, "PMID 11111111")
    row = rows[0]
    got = (row["resolves"], row["title"], row["first_author"], row["journal"], row["year"], row["retracted"])
    want = (True, "Invented test paper on bone levels.", "Example A", "Invented J Periodontol", "2020", False)
    if got != want:
        fail(f"paper details for a known PMID: got {got}, wanted {want}")
    if code != 0 or row["warning"]:
        fail(f"a known, clean PMID should pass with no warning: code {code}, warning {row['warning']!r}")


def test_citation_validator_marks_retracted_pmid() -> None:
    by_type = pubmed_record("22222222", pubtype=["Journal Article", "Retracted Publication"])
    by_notice = pubmed_record("33333333", references=[
        {"refsource": "Invented J. 2026 Apr 24;30(1):74.", "reftype": "Retraction in", "pmid": 44444444, "note": ""}])
    module = load_citation_validator([("esummary.fcgi?db=pubmed", pubmed_answer(by_type, by_notice))])
    code, rows = checked(module, "PMID 22222222", "PMID 33333333")
    for row in rows:
        if row["retracted"] is not True or "retract" not in str(row["warning"]).lower():
            fail(f"PMID {row['normalized']} is retracted in PubMed but the row says {row}")
    if "Invented J. 2026 Apr 24;30(1):74." not in str(rows[1]["notice"]):
        fail(f"the retraction notice should be named, got {rows[1]['notice']!r}")
    if code != 1:
        fail(f"a retracted paper must end with code 1, got {code}")


def test_citation_validator_marks_expression_of_concern() -> None:
    record = pubmed_record("55555555", references=[
        {"refsource": "Invented J. 2025 May 2;23(1):327.", "reftype": "Expression of concern in", "pmid": 66666666, "note": ""}])
    module = load_citation_validator([("esummary.fcgi?db=pubmed", pubmed_answer(record))])
    code, rows = checked(module, "55555555")
    row = rows[0]
    if row["expression_of_concern"] is not True or row["retracted"] is not False:
        fail(f"an expression of concern is not a retraction: got {row}")
    if "concern" not in str(row["warning"]).lower() or code != 1:
        fail(f"an expression of concern needs a warning and code 1: code {code}, warning {row['warning']!r}")


def test_citation_validator_doi_details_and_retraction() -> None:
    retracted = crossref_work("10.5555/pulled.2", title=["RETRACTED ARTICLE: Invented test paper"], **{"updated-by": [
        {"DOI": "10.5555/pulled.2", "type": "retraction", "label": "Retraction"},
        {"DOI": "10.5555/notice.1", "type": "retraction", "label": "Retraction"}]})
    module = load_citation_validator([
        ("api.crossref.org/works/10.5555/clean.1", crossref_work(
            "10.5555/clean.1", title=["Invented test paper\n            on <i>ridge</i> width &amp; height"])),
        ("api.crossref.org/works/10.5555/pulled.2", retracted),
    ])
    code, rows = checked(module, "10.5555/clean.1", "https://dx.doi.org/10.5555/pulled.2")
    clean, pulled = rows
    got = (clean["resolves"], clean["title"], clean["first_author"], clean["journal"], clean["year"], clean["retracted"])
    want = (True, "Invented test paper on ridge width & height", "Example", "Invented Journal of Implants", "2021", False)
    if got != want:
        fail(f"paper details for a known DOI: got {got}, wanted {want}")
    if pulled["retracted"] is not True or "10.5555/notice.1" not in str(pulled["notice"]):
        fail(f"a DOI that Crossref lists as retracted must say so and name the notice, got {pulled}")
    if "10.5555/pulled.2" in str(pulled["notice"]):
        fail(f"the notice should not repeat the paper's own DOI, got {pulled['notice']!r}")
    if code != 1:
        fail(f"a retracted DOI must end with code 1, got {code}")


def test_citation_validator_crossref_error_body() -> None:
    """Crossref's error answer also carries a "message" object. It is not the record of a paper."""
    error = {"status": "error", "message-type": "exception", "message-version": "1.0.0",
             "message": {"name": "class java.lang.RuntimeException", "description": "Invented server error",
                         "message": "Invented server error", "stack": [], "cause": None}}
    module = load_citation_validator([("api.crossref.org/works/", error)])
    code, rows = checked(module, "10.5555/made.up.never.registered")
    row = rows[0]
    if row["resolves"] is not None or row["retracted"] is not None or "unverified" not in str(row["warning"]):
        fail(f"an error answer from Crossref is no record, so the DOI stays unverified; got {row}")
    if code != 3:
        fail(f"a DOI that could not be checked must end with code 3, got {code}")


def test_citation_validator_crossref_record_of_another_doi() -> None:
    module = load_citation_validator([
        ("api.crossref.org/works/", crossref_work("10.5555/another.paper", title=["Another paper"])),
        ("doi.org/api/handles/", {"responseCode": 1, "handle": "10.5555/asked.for"})])
    code, rows = checked(module, "10.5555/asked.for")
    row = rows[0]
    if row["title"] is not None or row["retracted"] is not None:
        fail(f"the record of another DOI must not be shown as this paper, got {row}")
    if code != 3 or "Crossref gave no record" not in str(row["warning"]):
        fail(f"the DOI exists but its details were not read: warning and code 3, got {row['warning']!r}, code {code}")
    module = load_citation_validator([("api.crossref.org/works/", crossref_work("10.5555/asked.for"))])
    code, rows = checked(module, "10.5555/Asked.FOR")
    if code != 0 or rows[0]["title"] != "Invented test paper on ridge width":
        fail(f"a DOI is the same in capitals and small letters: the record should be shown, got {rows[0]}, code {code}")


def test_citation_validator_record_without_title() -> None:
    """A record with no title cannot be compared with the citation: the row says so, with code 3."""
    module = load_citation_validator([
        ("api.crossref.org/works/10.5555/bare.6", crossref_work("10.5555/bare.6", title=[])),
        ("esummary.fcgi?db=pubmed", pubmed_answer(pubmed_record("12121212", title=""))),
    ])
    code, rows = checked(module, "10.5555/bare.6", "PMID 12121212")
    for row in rows:
        if row["resolves"] is not True or row["title"] is not None or "no title" not in str(row["warning"]):
            fail(f"a record without a title needs a warning that says so, got {row}")
    if code != 3:
        fail(f"a record whose details could not be read must end with code 3, got {code}")
    pulled = crossref_work("10.5555/bare.9", title=[], **{"updated-by": [{"DOI": "10.5555/notice.9", "type": "retraction"}]})
    module = load_citation_validator([("api.crossref.org/works/10.5555/bare.9", pulled)])
    code, rows = checked(module, "10.5555/bare.9")
    if code != 1 or "RETRACTED" not in str(rows[0]["warning"]):
        fail(f"a retraction is the more serious message and must stay, got {rows[0]['warning']!r}, code {code}")


def test_citation_validator_pubmed_record_of_another_pmid() -> None:
    answer = {"result": {"uids": ["13131313"], "13131313": pubmed_record("14141414")}}
    module = load_citation_validator([("esummary.fcgi?db=pubmed", answer)])
    code, rows = checked(module, "PMID 13131313")
    row = rows[0]
    if row["resolves"] is not None or row["title"] is not None or "unverified" not in str(row["warning"]) or code != 3:
        fail(f"the record of another PMID must not be shown as this paper: unverified and code 3, got {row}, code {code}")


def test_citation_validator_unknown_doi_fails() -> None:
    # Crossref answers an unknown DOI with a plain-text 404 page, which fetch_json reads as None.
    module = load_citation_validator([("doi.org/api/handles/", {"responseCode": 100, "handle": "10.5555/made.up"})])
    code, rows = checked(module, "10.5555/made.up")
    if rows[0]["resolves"] is not False or code != 1:
        fail(f"a DOI that no registry knows must have resolves=false and code 1: {rows[0]['resolves']}, code {code}")


def test_citation_validator_doi_outside_crossref() -> None:
    module = load_citation_validator([("doi.org/api/handles/", {"responseCode": 1, "handle": "10.5555/other.agency"})])
    code, rows = checked(module, "10.5555/other.agency")
    row = rows[0]
    if row["resolves"] is not True or row["title"] is not None:
        fail(f"a DOI of another agency exists but has no Crossref details, got {row}")
    if row["retracted"] is not None or "Crossref" not in str(row["warning"]):
        fail(f"with no Crossref record the retraction status is unknown and the row must say so, got {row}")
    if code != 3:
        fail(f"a DOI whose paper details could not be read must end with code 3, got {code}")


def test_citation_validator_no_answer_is_unverified() -> None:
    module = load_citation_validator([])  # every request gets no answer, as with no network
    code, rows = checked(module, "PMID 11111111", "10.5555/clean.1", "PMC5734306")
    for row in rows:
        if row["resolves"] is not None or "unverified" not in str(row["warning"]):
            fail(f"with no answer the identifier stays unverified, got {row}")
    if code != 3:
        fail(f"identifiers that could not be checked must end with code 3, got {code}")


def test_citation_validator_one_pubmed_request() -> None:
    records = [pubmed_record(pmid) for pmid in ("11111111", "11111112", "11111113")]
    module = load_citation_validator([("esummary.fcgi?db=pubmed", pubmed_answer(*records))])
    code, rows = checked(module, "11111111", "PMID 11111112", "https://pubmed.ncbi.nlm.nih.gov/11111113/")
    calls = [url for url in module.fetch_json.calls if "db=pubmed" in url]
    if len(calls) != 1:
        fail(f"three PMIDs should go to PubMed in one request, the script made {len(calls)}")
    if code != 0 or [row["resolves"] for row in rows] != [True, True, True]:
        fail(f"three known PMIDs should pass: code {code}, rows {rows}")


def test_citation_validator_pmcid() -> None:
    pmc = {"result": {"uids": ["7654321", "1"], "7654321": {
        "uid": "7654321", "title": "Invented open access paper.", "authors": [{"name": "Example B", "authtype": "Author"}],
        "source": "Invented Open J", "pubdate": "2019 Jun 3",
        "articleids": [{"idtype": "pmid", "value": "77777777"}, {"idtype": "pmcid", "value": "PMC7654321"}]},
        "1": {"uid": "1", "error": "cannot get document summary"}}}
    linked = pubmed_record("77777777", pubtype=["Journal Article", "Retracted Publication"])
    module = load_citation_validator([("esummary.fcgi?db=pmc", pmc), ("esummary.fcgi?db=pubmed", pubmed_answer(linked))])
    code, rows = checked(module, "PMC7654321", "PMC1")
    known, unknown = rows
    got = (known["resolves"], known["title"], known["first_author"], known["journal"], known["year"])
    if got != (True, "Invented open access paper.", "Example B", "Invented Open J", "2019"):
        fail(f"paper details for a known PMC ID: got {got}")
    if known["retracted"] is not True:
        fail("the PubMed record linked to a PMC ID is retracted, so the PMC row must say retracted")
    if unknown["resolves"] is not False or code != 1:
        fail(f"a PMC ID that PMC does not know must have resolves=false and code 1: {unknown['resolves']}, code {code}")


def test_citation_validator_other_crossref_marks() -> None:
    def updated(doi: str, **notice: str) -> tuple[str, dict[str, object]]:
        return f"api.crossref.org/works/{doi}", crossref_work(doi, **{"updated-by": [notice]})

    module = load_citation_validator([
        updated("10.5555/withdrawn.3", DOI="10.5555/notice.3", type="withdrawal", label="Withdrawal"),
        updated("10.5555/concern.4", DOI="10.5555/notice.4", type="expression-of-concern"),
        updated("10.5555/corrected.5", DOI="10.5555/notice.5", type="correction", label="Correction"),
        updated("10.5555/removed.7", DOI="10.5555/notice.7", type="removal", label="Removal"),
        updated("10.5555/partly.8", DOI="10.5555/notice.8", type="partial_retraction", label="Partial retraction"),
    ])
    code, rows = checked(module, "10.5555/withdrawn.3", "10.5555/concern.4")
    if rows[0]["retracted"] is not True or "Withdrawal" not in str(rows[0]["notice"]):
        fail(f"a withdrawn paper counts as retracted and the row names the kind of notice, got {rows[0]}")
    if rows[1]["expression_of_concern"] is not True or rows[1]["retracted"] is not False or code != 1:
        fail(f"Crossref's expression of concern must be marked, got {rows[1]}, code {code}")
    code, rows = checked(module, "10.5555/corrected.5")
    if code != 0 or rows[0]["retracted"] is not False or rows[0]["expression_of_concern"] is not False or rows[0]["warning"]:
        fail(f"a plain correction is not a retraction and should pass, got {rows[0]}, code {code}")
    code, rows = checked(module, "10.5555/removed.7", "10.5555/partly.8")
    for row, kind in zip(rows, ("Removal", "Partial retraction")):
        if row["retracted"] is not True or kind not in str(row["notice"]):
            fail(f"a paper with a {kind!r} notice must be marked and the row must name the notice, got {row}")


def test_citation_validator_says_when_nothing_was_looked_up() -> None:
    module = load_citation_validator()
    code, out = printed(module.main, ["PMID 29926491"])
    report = json.loads(out)
    if report.get("mode") != "syntax-only" or "not verified" not in str(report.get("note")):
        fail(f"without --check-network the report must say that nothing was verified, got {report}")
    row = report["results"][0]
    if row["resolves"] is not None or row["retracted"] is not None or row["title"] is not None:
        fail(f"without --check-network no row may claim a lookup result, got {row}")
    code, out = printed(module.main, ["PMID 29926491", "--check-network"])
    if json.loads(out).get("mode") != "network":
        fail("with --check-network the report must say mode: network")


def test_citation_validator_pmc_without_pubmed_link() -> None:
    pmc = {"result": {"uids": ["7654322"], "7654322": {
        "uid": "7654322", "title": "Invented paper with no PubMed record.", "authors": [{"name": "Example C"}],
        "source": "Invented Open J", "pubdate": "2022", "articleids": [{"idtype": "pmcid", "value": "PMC7654322"}]}}}
    module = load_citation_validator([("esummary.fcgi?db=pmc", pmc)])
    code, rows = checked(module, "PMC7654322")
    row = rows[0]
    if row["resolves"] is not True or row["title"] != "Invented paper with no PubMed record.":
        fail(f"the PMC record exists and its details should be shown, got {row}")
    if row["retracted"] is not None or not row["warning"] or code != 3:
        fail(f"with no PubMed record the retraction status is unknown: warning and code 3, got {row}, code {code}")


STATS_CALCULATOR = "dental-statistical-forensics/scripts/stats_forensics_calculator.py"


def load_stats_calculator():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # leave no __pycache__ inside the skill folder
    try:
        spec = importlib.util.spec_from_file_location("stats_calculator_under_test", ROOT / STATS_CALCULATOR)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # dataclasses look the module up by name
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


def calculated(*argv: str) -> dict[str, object]:
    """Run the calculator as the command line does and return its JSON."""
    try:
        code, out = printed(load_stats_calculator().main, list(argv))
    except SystemExit as stop:  # argparse refused the input: report it as this test's failure
        fail(f"the calculator refused {argv} (exit code {stop.code})")
    if code != 0:
        fail(f"the calculator ended with code {code} for {argv}")
    return json.loads(out)


def refused(*argv: str) -> str:
    """Run the calculator as its own process with an input it must refuse. Returns the error text."""
    done = subprocess.run([sys.executable, STATS_CALCULATOR, *argv], cwd=ROOT, text=True, capture_output=True)
    if done.returncode != 2 or done.stdout.strip():
        fail(f"the calculator should refuse {argv} with exit code 2 and no result; "
             f"got code {done.returncode} and {done.stdout.strip()[:120]!r}")
    return done.stderr


def close(got: object, want: list[float], tolerance: float = 0.0006) -> bool:
    return isinstance(got, list) and len(got) == len(want) and all(abs(a - b) <= tolerance for a, b in zip(got, want))


def continuous_args(mean_a: str, sd_a: str, n_a: str, mean_b: str, sd_b: str, n_b: str) -> list[str]:
    return ["continuous", "--mean-a", mean_a, "--sd-a", sd_a, "--n-a", n_a, "--mean-b", mean_b, "--sd-b", sd_b, "--n-b", n_b]


def test_stats_calculator_t_critical_matches_tables() -> None:
    """Two-sided 95% critical values of Student's t, as printed in any t table."""
    module = load_stats_calculator()
    table = {1: 12.706, 2: 4.303, 5: 2.571, 10: 2.228, 11: 2.201, 14: 2.145, 15: 2.131,
             22: 2.074, 30: 2.042, 60: 2.000, 120: 1.980}
    for df, want in table.items():
        got = module.t_critical_95(df)
        if abs(got - want) > 0.0006:
            fail(f"t for df={df}: got {got:.4f}, the table says {want}")
    between = module.t_critical_95(14.2915)  # Welch gives degrees of freedom that are not whole numbers
    if abs(between - 2.1407) > 0.0002:
        fail(f"t for df=14.2915: got {between:.5f}, wanted 2.1407")
    if abs(module.t_critical_95(5_000_000) - 1.96) > 0.0005:
        fail("for very large degrees of freedom t must approach 1.96")


def test_stats_calculator_small_study_interval() -> None:
    """12 per group with unequal SDs: Welch's t interval, not 1.96 standard errors."""
    result = calculated(*continuous_args("-1.2", "0.9", "12", "-2.6", "2.3", "12"))
    if not close(result["ci95"], [-0.1263, 2.9263]):
        fail(f"Welch interval for the 12 per group example: got {result['ci95']}, wanted [-0.1263, 2.9263]")
    if abs(float(result["degrees_of_freedom"]) - 14.29) > 0.006 or "Welch" not in str(result["ci_method"]):
        fail(f"the result must state Welch degrees of freedom 14.29, got {result.get('degrees_of_freedom')}, "
             f"{result.get('ci_method')!r}")
    if not any("crosses the null" in flag for flag in result["flags"]):
        fail("this interval includes zero, so the result must flag that it crosses the null")


def test_stats_calculator_equal_groups_interval() -> None:
    result = calculated(*continuous_args("2", "1", "12", "1", "1", "12"))
    if not close(result["ci95"], [0.1533, 1.8467]) or abs(float(result["degrees_of_freedom"]) - 22) > 0.001:
        fail(f"equal groups of 12: got {result['ci95']} with df {result['degrees_of_freedom']}, "
             "wanted [0.1533, 1.8467] with df 22")


def test_stats_calculator_large_study_interval() -> None:
    result = calculated(*continuous_args("2", "1", "5000", "1", "1", "5000"))
    if not close(result["ci95"], [0.9608, 1.0392], 0.00006):
        fail(f"5000 per group: the interval should equal the large-sample one, got {result['ci95']}")


def test_stats_calculator_individual_interval() -> None:
    """One new patient: mean +/- t(n-1) x SD x sqrt(1 + 1/n), wider than mean +/- 1.96 SD in a small group."""
    result = calculated(*continuous_args("-1.2", "0.9", "12", "-2.6", "2.3", "12"))
    if not close(result["group_b_individual_interval_approx"], [-7.869, 2.669], 0.001):
        fail(f"prediction interval for -2.6 +/- 2.3 with n=12: got {result['group_b_individual_interval_approx']}, "
             "wanted [-7.869, 2.669]")
    if not any("prediction interval" in line for line in result["assumptions"]):
        fail("the assumptions must name the prediction interval")


def test_stats_calculator_zero_sd() -> None:
    both = calculated(*continuous_args("2", "0", "10", "1", "0", "10"))
    if both["ci95"] != [1.0, 1.0] or both["degrees_of_freedom"] is not None:
        fail(f"with both SDs at zero there is no interval to compute, got {both['ci95']}, df {both['degrees_of_freedom']}")
    if not any("SDs are zero" in flag for flag in both["flags"]):
        fail("two SDs of zero must be flagged")
    one = calculated(*continuous_args("2", "1", "10", "1", "0", "10"))
    if abs(float(one["degrees_of_freedom"]) - 9) > 0.001:
        fail(f"with one SD at zero the degrees of freedom are those of the other group (9), got {one['degrees_of_freedom']}")


def test_stats_calculator_extreme_sds() -> None:
    """Welch's degrees of freedom depend only on the ratio of the two variance terms. With very
    small SDs their squares became 0 and the run ended in 0/0; with very large SDs they overflowed."""
    tiny = calculated(*continuous_args("2", "1e-90", "12", "1", "1e-90", "12"))
    if abs(float(tiny["degrees_of_freedom"]) - 22) > 0.001 or tiny["ci95"] != [1.0, 1.0]:
        fail(f"SDs of 1e-90 in equal groups of 12: got {tiny['ci95']} with df {tiny['degrees_of_freedom']}, "
             "wanted [1.0, 1.0] with df 22")
    ordinary = calculated(*continuous_args("2", "1", "12", "1", "3", "12"))
    if abs(float(ordinary["degrees_of_freedom"]) - 13.41) > 0.006:
        fail(f"SDs of 1 and 3 in groups of 12 give 13.41 degrees of freedom, got {ordinary['degrees_of_freedom']}")
    for scale in ("e80", "e-90"):
        scaled = calculated(*continuous_args("2", "1" + scale, "12", "1", "3" + scale, "12"))
        low, high = scaled["ci95"]
        if scaled["degrees_of_freedom"] != ordinary["degrees_of_freedom"] or not low <= 1 <= high:
            fail(f"SDs of 1{scale} and 3{scale}: the degrees of freedom must be those of SDs 1 and 3 "
                 f"({ordinary['degrees_of_freedom']}) and the interval must hold the difference; "
                 f"got df {scaled['degrees_of_freedom']} and {scaled['ci95']}")


def test_stats_calculator_refuses_impossible_inputs() -> None:
    cases = {
        "a negative SD": continuous_args("1", "-0.5", "12", "0", "1", "12"),
        "one patient in a group with an SD": continuous_args("1", "0.5", "1", "0", "1", "12"),
        "a mean that is not a number": continuous_args("nan", "0.5", "12", "0", "1", "12"),
        "an infinite SD": continuous_args("1", "inf", "12", "0", "1", "12"),
        "a clinical threshold of zero": continuous_args("1", "0.5", "12", "0", "1", "12") + ["--clinical-threshold", "0"],
        "a negative event count": ["binary", "--events-a", "-1", "--n-a", "10", "--events-b", "2", "--n-b", "10"],
        "more events than patients": ["binary", "--events-a", "11", "--n-a", "10", "--events-b", "2", "--n-b", "10"],
    }
    for name, argv in cases.items():
        if not refused(*argv).strip():
            fail(f"the calculator refused {name} without saying why")


def test_stats_calculator_binary_known_answers() -> None:
    """Newcombe 1998 (Stat Med 17:873-90, PMID 9595617), method 10, the paper's own examples."""
    known = {
        ("56", "70", "48", "80"): [0.0524, 0.3339],
        ("9", "10", "3", "10"): [0.1705, 0.8090],
        ("5", "56", "0", "29"): [-0.0381, 0.1926],
        ("10", "10", "0", "20"): [0.6791, 1.0],
    }
    for (events_a, n_a, events_b, n_b), want in known.items():
        result = calculated("binary", "--events-a", events_a, "--n-a", n_a, "--events-b", events_b, "--n-b", n_b)
        if not close(result["ci95_risk_difference"], want, 0.00006):
            fail(f"{events_a}/{n_a} against {events_b}/{n_b}: got {result['ci95_risk_difference']}, the paper says {want}")
        if "Newcombe" not in str(result["ci_method"]):
            fail(f"the result must name the interval method, got {result.get('ci_method')!r}")


def test_stats_calculator_clinical_threshold() -> None:
    """Interval -0.13 to 2.93 mm: a threshold of 2 mm lies inside it, a threshold of 5 mm does not."""
    study = continuous_args("-1.2", "0.9", "12", "-2.6", "2.3", "12")
    inside = calculated(*study, "--clinical-threshold", "2")
    if inside["crosses_clinical_threshold"] is not True or not any("crosses the supplied" in flag for flag in inside["flags"]):
        fail(f"a threshold inside the interval must be reported and flagged, got {inside['crosses_clinical_threshold']}")
    if not any("smaller than the supplied clinical threshold" in flag for flag in inside["flags"]):
        fail("a difference of 1.4 is smaller than a threshold of 2 and must be flagged")
    outside = calculated(*study, "--clinical-threshold", "5")
    if outside["crosses_clinical_threshold"] is not False:
        fail(f"a threshold outside the interval must be reported as not crossed, got {outside['crosses_clinical_threshold']}")
    if calculated(*study)["crosses_clinical_threshold"] is not None:
        fail("with no threshold given the field must be null")


def test_stats_calculator_number_needed_to_treat() -> None:
    """5 of 20 against 10 of 20: the risk difference is 0.25, so the number needed to treat is 4."""
    result = calculated("binary", "--events-a", "5", "--n-a", "20", "--events-b", "10", "--n-b", "20")
    if result["absolute_risk_difference"] != -0.25 or result["nnt_or_nnh"] != 4:
        fail(f"risk difference {result['absolute_risk_difference']} and NNT {result['nnt_or_nnh']}; wanted -0.25 and 4")
    same = calculated("binary", "--events-a", "5", "--n-a", "20", "--events-b", "5", "--n-b", "20")
    if same["nnt_or_nnh"] is not None:
        fail(f"with equal risks there is no number needed to treat, got {same['nnt_or_nnh']}")


def test_stats_calculator_zero_events() -> None:
    result = calculated("binary", "--events-a", "0", "--n-a", "10", "--events-b", "0", "--n-b", "10")
    if not close(result["ci95_risk_difference"], [-0.2775, 0.2775], 0.00006):
        fail(f"0/10 against 0/10: an interval of zero width is wrong, got {result['ci95_risk_difference']}, "
             "wanted [-0.2775, 0.2775]")
    if result["risk_ratio"] is not None or result["odds_ratio"] is not None:
        fail("with zero events the ratios are undefined and must be null")
    if not any("Sparse" in flag for flag in result["flags"]) or not any("crosses the null" in flag for flag in result["flags"]):
        fail(f"zero events must be flagged as sparse and as crossing the null, got {result['flags']}")



PLANTED_BASELINE = [
    "54.2,9.1,20,54.3,9.3,20", "5.81,0.62,20,5.80,0.60,20", "6.43,0.91,20,6.44,0.89,20",
    "62.1,11.4,20,62.0,11.9,20", "1.41,0.33,20,1.41,0.35,20", "3.2,1.1,20,3.2,1.0,20",
    "3.11,0.82,20,3.12,0.85,20", "2.45,0.60,20,2.40,0.68,20",
]


def baseline_args(rows: list[str]) -> list[str]:
    argv = ["baseline"]
    for row in rows:
        argv += ["--row", row]
    return argv


def test_stats_calculator_grim_means() -> None:
    """GRIM (Brown and Heathers 2017): a mean of whole numbers must be a whole total divided by n."""
    impossible = calculated("grim", "--mean", "18.35", "--n", "19")
    if impossible["consistent"] is not False or impossible["testable"] is not True:
        fail(f"18.35 with n = 19 has no whole total (348/19 = 18.32, 349/19 = 18.37), got {impossible}")
    if impossible["nearest_possible"] != [18.32, 18.37]:
        fail(f"the nearest possible means for n = 19 are 18.32 and 18.37, got {impossible['nearest_possible']}")
    if not impossible["flags"]:
        fail("an impossible mean must be flagged")
    if calculated("grim", "--mean", "2.45", "--n", "20")["consistent"] is not True:
        fail("2.45 with n = 20 is 49/20 and must be possible")
    if calculated("grim", "--mean", "3.10", "--n", "5")["consistent"] is not False:
        fail("3.10 with n = 5 lies between 15/5 and 16/5 and must be impossible")
    many = calculated("grim", "--mean", "2.5", "--n", "40")
    if many["testable"] is not False or many["consistent"] is not None:
        fail(f"with one decimal and n = 40 every mean is possible, so the test cannot judge it, got {many}")
    if calculated("grim", "--mean", "2.17", "--n", "6", "--items", "2")["consistent"] is not True:
        fail("2.17 for 6 patients x 2 items is 26/12 and must be possible")
    if calculated("grim", "--mean", "2.20", "--n", "6", "--items", "2")["consistent"] is not False:
        fail("2.20 for 6 patients x 2 items lies between 26/12 and 27/12 and must be impossible")


def test_stats_calculator_grim_percent() -> None:
    """A percentage of n patients must be a whole count divided by n."""
    impossible = calculated("grim", "--percent", "63.5", "--n", "19")
    if impossible["consistent"] is not False:
        fail(f"63.5% of 19 has no whole count (12/19 = 63.2%, 13/19 = 68.4%), got {impossible}")
    if impossible["nearest_possible"] != [63.2, 68.4]:
        fail(f"the nearest possible percentages of 19 are 63.2 and 68.4, got {impossible['nearest_possible']}")
    if calculated("grim", "--percent", "63.2", "--n", "19")["consistent"] is not True:
        fail("63.2% of 19 is 12/19 and must be possible")
    if not refused("grim", "--percent", "101", "--n", "19").strip():
        fail("a percentage above 100 must be refused with a reason")
    if not refused("grim", "--mean", "2.4", "--percent", "50", "--n", "19").strip():
        fail("a mean and a percentage together must be refused with a reason")


def test_stats_calculator_grimmer_sd() -> None:
    """GRIMMER (Anaya 2016): for whole numbers the sum of squares is a whole number with the parity of the total."""
    if calculated("grim", "--mean", "3.00", "--n", "5", "--sd", "1.58")["sd_consistent"] is not True:
        fail("1, 2, 3, 4, 5 give mean 3.00 and SD 1.58, so the SD must be possible")
    if calculated("grim", "--mean", "3.00", "--n", "5", "--sd", "1.60")["sd_consistent"] is not False:
        fail("for n = 5 and mean 3.00 no whole numbers give SD 1.60")
    for mean, sd in (("2.45", "0.60"), ("2.40", "0.68")):
        if calculated("grim", "--mean", mean, "--n", "20", "--sd", sd)["sd_consistent"] is not True:
            fail(f"{mean} ({sd}) with n = 20 is possible and must not be flagged")
    if calculated("grim", "--mean", "2.50", "--n", "40", "--sd", "0.00")["sd_consistent"] is not False:
        fail("40 whole numbers with mean 2.50 have an SD of at least 0.506 (twenty 2s and twenty 3s), so 0.00 is impossible")
    for n, mean, sd in (("2", "3.00", "2.00"), ("3", "3.00", "1.41"), ("4", "0.00", "3.055")):
        # 2 values: the SD is 1.414 x a whole number. 3 values: the squares add up to 31, which no three values
        # with total 9 give. 4 values with total 0: the squares would add up to 28, which none give.
        found = calculated("grim", "--mean", mean, "--n", n, "--sd", sd)
        if found["sd_consistent"] is not False or not any("GRIMMER" in flag for flag in found["flags"]):
            fail(f"no {n} whole numbers have mean {mean} and SD {sd}: the right parity alone is not enough")
    if calculated("grim", "--mean", "3.00", "--n", "2", "--sd", "1.41")["sd_consistent"] is not True:
        fail("2 and 4 have mean 3.00 and SD 1.41, so it is possible")
    exist = load_stats_calculator().whole_numbers_exist
    for n in range(2, 7):  # every set of n whole numbers from -5 to 5: complete for sums of squares up to 25
        real = {(sum(v), sum(x * x for x in v)) for v in itertools.combinations_with_replacement(range(-5, 6), n)}
        for total in range(-4, 10):
            for squares in range(26):
                if exist(n, total, squares) != ((total, squares) in real):
                    fail(f"{n} whole numbers with total {total} and sum of squares {squares}: wrong answer")
    averaged = calculated("grim", "--mean", "2.17", "--n", "6", "--items", "2", "--sd", "0.40")
    if averaged["sd_consistent"] is not None:
        fail("the SD test only holds for one whole number per patient; with items it must be skipped (null)")


def test_stats_calculator_bounded_sd() -> None:
    """On a bounded scale the SD has a ceiling: variance <= (max - mean)(mean - min) x n/(n - 1)."""
    pain = calculated("bounded", "--mean", "1.2", "--sd", "4.1", "--n", "20", "--min", "0", "--max", "10")
    if pain["consistent"] is not False or abs(pain["max_possible_sd"] - 3.334) > 0.001:
        fail(f"pain 1.2 (4.1) on 0 to 10 with n = 20: the largest possible SD is 3.334, got {pain}")
    if calculated("bounded", "--mean", "5", "--sd", "3.0", "--n", "20", "--min", "0", "--max", "10")["consistent"] is not True:
        fail("5 (3.0) on 0 to 10 with n = 20 is possible")
    reported_range = calculated("bounded", "--mean", "2.50", "--sd", "1.58", "--n", "20", "--min", "0.95", "--max", "4.05")
    if reported_range["consistent"] is not True:
        fail("ten values of 0.96 and ten of 4.04 print as 2.50 (1.58), range 1.0 to 4.0: widened by half a digit, it fits")
    if not any("smallest and largest values" in line and "half" in line for line in reported_range["assumptions"]):
        fail("bounded must say that a reported smallest and largest value are widened by half of the last digit")
    above = calculated("bounded", "--mean", "8.6", "--sd", "1", "--n", "20", "--min", "0", "--max", "8")
    if above["consistent"] is not False or above["mean_within_limits"] is not False:
        fail(f"a mean of 8.6 on a 0 to 8 scale is above the limit, got {above}")
    if not refused("bounded", "--mean", "5", "--sd", "1", "--n", "20", "--min", "10", "--max", "0").strip():
        fail("a minimum above the maximum must be refused with a reason")


def test_stats_calculator_overlap() -> None:
    """Dice and IoU (Jaccard) of the same outlines: IoU <= Dice <= 2 IoU / (1 + IoU)."""
    for dice, jaccard, why in (("0.861", "0.874", "Dice below IoU"),
                               ("0.9229", "0.9333", "Dice below IoU (J Clin Periodontol 2021, bone)"),
                               ("0.9533", "0.9026", "Dice above 2J/(1+J) = 0.9488 (J Clin Periodontol 2021, tooth)")):
        result = calculated("overlap", "--dice", dice, "--jaccard", jaccard)
        if result["consistent"] is not False or not result["flags"]:
            fail(f"Dice {dice} with IoU {jaccard} is impossible ({why}), got {result}")
    fits = calculated("overlap", "--dice", "0.889", "--jaccard", "0.800")
    if fits["consistent"] is not True or abs(fits["dice_from_jaccard"] - 0.8889) > 0.0001:
        fail(f"Dice 0.889 with IoU 0.800 fits (2 x 0.8 / 1.8 = 0.8889), got {fits}")
    if not refused("overlap", "--dice", "1.2", "--jaccard", "0.8").strip():
        fail("a Dice above 1 must be refused with a reason")


def test_stats_calculator_pcheck_known_answers() -> None:
    """Critical values from printed tables must give p = 0.05."""
    cases = [("t", "2.228", "10"), ("z", "1.960", None), ("chi2", "3.841", "1"), ("chi2", "5.991", "2"),
             ("F", "4.965", "1,10"), ("F", "3.493", "2,20"), ("r", "0.444", "18")]
    for stat, value, df in cases:
        argv = ["pcheck", "--stat", stat, "--value", value, "--p", "0.05"] + (["--df", df] if df else [])
        result = calculated(*argv)
        if abs(result["recomputed_p"] - 0.05) > 0.001 or result["consistent"] is not True:
            fail(f"{stat} = {value} (df {df}) is the 5% critical value; got p = {result['recomputed_p']}")


def test_stats_calculator_pcheck_flags() -> None:
    """statcheck (Nuijten 2016): a printed p that its own test value cannot give, and a flip at 0.05."""
    wrong = calculated("pcheck", "--stat", "t", "--value", "1.42", "--df", "38", "--p", "0.012")
    if wrong["consistent"] is not False or wrong["decision_error"] is not True or abs(wrong["recomputed_p"] - 0.164) > 0.002:
        fail(f"t(38) = 1.42 gives p = 0.164, not 0.012, and the result flips at 0.05; got {wrong}")
    right = calculated("pcheck", "--stat", "t", "--value", "2.90", "--df", "38", "--p", "0.006")
    if right["consistent"] is not True or right["decision_error"] is not False or right["flags"]:
        fail(f"t(38) = 2.90 with p = 0.006 is correct and must not be flagged, got {right}")
    below = calculated("pcheck", "--stat", "t", "--value", "1.42", "--df", "38", "--p", "<0.05")
    if below["consistent"] is not False or below["decision_error"] is not True:
        fail(f"t(38) = 1.42 cannot give p < 0.05, got {below}")
    if calculated("pcheck", "--stat", "t", "--value", "4.5", "--df", "38", "--p", "<.001")["consistent"] is not True:
        fail("t(38) = 4.5 gives p < 0.001")
    one_tail = calculated("pcheck", "--stat", "t", "--value", "1.80", "--df", "20", "--p", "0.043")
    if one_tail["consistent"] is not False or not any("one-tailed" in flag for flag in one_tail["flags"]):
        fail(f"t(20) = 1.80 gives p = 0.087 two-tailed; 0.043 matches a one-tailed test and must say so, got {one_tail}")
    if any("cannot all be right" in flag for flag in one_tail["flags"]):
        fail("if the test was one-tailed, every printed number can be right: the flag must not say they cannot")
    for value, impossible in (("0.00", ">1"), ("8.000", "<0"), ("8.000", "<0.000")):
        beyond = calculated("pcheck", "--stat", "z", "--value", value, "--p", impossible)
        if beyond["consistent"] is not False or not any("No test gives" in flag for flag in beyond["flags"]):
            fail(f"p {impossible} is impossible for every test and must be flagged as such, got {beyond}")
    if calculated("pcheck", "--stat", "z", "--value", "0.00", "--p", ">=1")["consistent"] is not True:
        fail("z = 0.00 gives p = 1, so p >= 1 fits")
    welch = calculated("pcheck", "--stat", "t", "--value", "2.42", "--df", "2.78", "--p", "0.100")
    if welch["consistent"] is not True:
        fail(f"t = 2.424 with df 2.784 gives p = 0.1005: printed as t(2.78) = 2.42, p = 0.100 it must fit, got {welch}")
    welch_f = calculated("pcheck", "--stat", "F", "--value", "1.7450", "--df", "1.1,80.5", "--p", "0.191")
    if welch_f["consistent"] is not True:
        fail(f"F = 1.7450 with df 1.1 and 80.5 can give p = 0.1905, printed 0.191: it must fit, got {welch_f['p_range']}")
    if calculated("pcheck", "--stat", "r", "--value", "1.00", "--df", "1", "--p", "<0.000001")["consistent"] is not True:
        fail("a perfect correlation has p = 0, so p < 0.000001 fits even with 3 pairs")
    if calculated("pcheck", "--stat", "r", "--value", "1.00", "--df", "18", "--p", "<.001")["consistent"] is not True:
        fail("a correlation printed as 1.00 is a valid input and gives p < 0.001")
    if not refused("pcheck", "--stat", "r", "--value", "1.2", "--df", "18", "--p", "0.05").strip():
        fail("a correlation above 1 must be refused with a reason")
    if not refused("pcheck", "--stat", "F", "--value", "3.1", "--df", "10", "--p", "0.05").strip():
        fail("an F test needs two degrees of freedom; one must be refused with a reason")


def test_stats_calculator_baseline() -> None:
    """Carlisle 2017: in randomised arms the baseline p values spread evenly between 0 and 1."""
    planted = calculated(*baseline_args(PLANTED_BASELINE))
    if len(planted["row_p_values"]) != 8 or planted["p_too_similar"] >= 0.01 or not planted["flags"]:
        fail(f"the planted Table 1 is far too alike for chance (wanted p_too_similar < 0.01), got {planted}")
    if planted["rows_with_equal_means"] != 2:
        fail(f"two planted rows have equal rounded means (Plaque Index, keratinised tissue), got {planted['rows_with_equal_means']}")
    if not any("rows are taken as independent" in line for line in planted["assumptions"]):
        fail("the combined p of the baseline rows must say that it takes them as independent")
    spread = calculated(*baseline_args(["5.00,1.00,20,5.06,1.00,20", "5.00,1.00,20,5.19,1.00,20",
                                        "5.00,1.00,20,5.32,1.00,20", "5.00,1.00,20,5.47,1.00,20",
                                        "5.00,1.00,20,5.11,1.00,20", "5.00,1.00,20,5.27,1.00,20"]))
    if spread["p_too_similar"] < 0.05 or spread["p_too_different"] < 0.05 or spread["flags"]:
        fail(f"baseline rows with ordinary chance differences must not be flagged, got {spread}")
    rows = ["5.00,1.00,20,5.06,1.00,20", "5.00,1.00,20,5.19,1.00,20", "5.00,1.00,20,5.32,1.00,20",
            "5.00,1.00,20,5.47,1.00,20", "5.00,1.00,20,5.11,1.00,20", "5.00,1.00,20,5.27,1.00,20"]
    constant = calculated(*baseline_args(rows + ["1,0,20,1,0,20", "1,0,20,1,0,20"]))
    if constant["flags"] or constant["p_too_similar"] != spread["p_too_similar"] or constant.get("untestable_rows") != 2:
        fail(f"a trait that is the same constant in both arms (SD 0) cannot be tested: it must be left out, got {constant}")
    if calculated(*baseline_args(rows[:4] + ["1,0,20,1,0,20"]))["flags"] != [] or \
            not any("too few" in text.lower() for text in calculated(*baseline_args(rows[:4] + ["1,0,20,1,0,20"]))["assumptions"]):
        fail("four testable rows plus one constant row are still too few to judge")
    if not refused("baseline", "--row", "5.0,1.0,20,5.1,1.0").strip():
        fail("a baseline row with five numbers must be refused with a reason")


def test_stats_calculator_datafile() -> None:
    """Supplementary data: repeated rows, and two columns whose values are the same numbers scaled."""
    with tempfile.TemporaryDirectory() as tmp:
        copied = pathlib.Path(tmp) / "copied.csv"
        lines = ["mouse,male_il6,female_il6,weight"]
        for i in range(38):
            male = 0.5123 + (i * 7919 % 1000) / 613.0 + i / 97.0  # at least 4 significant digits
            female = male * 1.037762 if i < 27 else male * 0.71 + 0.33 + i / 50.0
            lines.append(f"m{i},{male!r},{female!r},{20 + (i * 37 % 11) / 3.0!r}")
        lines.append(lines[29])  # mouse 28, outside the copied rows, appears twice
        lines.append(lines[34])  # and mouse 33
        copied.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = calculated("datafile", "--csv", str(copied))
        ratios = [item for item in result["constant_ratios"] if set(item["columns"]) == {"male_il6", "female_il6"}]
        if not ratios or ratios[0]["rows"] != 27 or ratios[0]["of"] != 40:
            fail(f"27 of 40 rows of female_il6 are male_il6 x 1.037762 and must be found, got {result['constant_ratios']}")
        if len(result["duplicate_rows"]) != 2:
            fail(f"two rows repeat earlier rows in every number, got {result['duplicate_rows']}")
        if not result["flags"]:
            fail("a constant ratio and repeated rows must be flagged")
        if any("cannot all be right" in flag for flag in result["flags"]):
            fail("repeated rows and constant ratios are possible, only rare: their flags must not call the numbers impossible")
        table = pathlib.Path(tmp) / "table.csv"
        table.write_text("row,m1,m3,m12\ncontrol physical,4.2,3.1,2.4\ntest physical,5.1,3.4,2.2\n"
                         "test psychological,4.2,3.1,2.4\n", encoding="utf-8")
        copied_row = calculated("datafile", "--csv", str(table))
        if copied_row["duplicate_rows"] != [{"row": 4, "same_as": 2}] or "1 row repeats" not in copied_row["flags"][0]:
            fail(f"a results table with one copied row must name it in the singular, got {copied_row['flags']}")
        cases = {
            "two groups only": ("row,m1,m3\ncontrol,4.2,3.1\ntest,4.2,3.1\n", [{"row": 3, "same_as": 2}]),
            "a missing value keeps its column": ("a,b,c\n1,2,3\n1,2,4\n2,3,NA\n", []),
            "numbers written two ways": ("row,m1,m3,m12\nx,4.2,3.1,2.4\ny,5.0,1.0,1.1\nz,4.20,3.10,2.40\n",
                                        [{"row": 4, "same_as": 2}]),
            "a numeric patient number is not a measurement": ("patient_id,a,b\n1,4.2,3.1\n2,4.2,3.1\n3,5.0,1.0\n",
                                                              [{"row": 3, "same_as": 2}]),
            "a first column of ages is a measurement": ("age,pd,cal\n24,4.2,3.1\n41,4.2,3.1\n58,5.0,4.0\n", []),
            "a censored value keeps its column": ("weight,pd,cal\n70.1,4.2,3.1\n82.3,4.2,3.1\n<60,5.0,4.0\n", []),
            "a mostly censored column is kept": ("biomarker,pd,cal\n<0.1,4.2,3.1\n<0.2,4.2,3.1\n0.9,5.0,4.0\n", []),
        }
        exponent = pathlib.Path(tmp) / "exponent.csv"
        exponent.write_text("a,b\n" + "".join(f"{i * 1.1:.1e},{i * 2.2:.1e}\n" for i in range(1, 11)), encoding="utf-8")
        if calculated("datafile", "--csv", str(exponent))["constant_ratios"]:
            fail("values with two significant digits, written as 1.1e+00, are too short for the ratio check")
        for name, (text, wanted) in cases.items():
            path = pathlib.Path(tmp) / "case.csv"
            path.write_text(text, encoding="utf-8")
            got = calculated("datafile", "--csv", str(path))["duplicate_rows"]
            if got != wanted:
                fail(f"{name}: wanted {wanted}, got {got}")
        binary = pathlib.Path(tmp) / "binary.csv"
        binary.write_text("patient_id,bleeding,suppuration\n" + "".join(f"{i},{i % 2},{i // 2 % 2}\n" for i in range(40)),
                          encoding="utf-8")
        yes_no = calculated("datafile", "--csv", str(binary))
        if not yes_no["duplicate_rows"] or yes_no["flags"]:
            fail(f"40 patients with two yes/no columns must repeat rows by chance: list them, flag nothing, got {yes_no['flags']}")
        if not any("too few different values" in note for note in yes_no["notes"]):
            fail(f"repeats that chance explains need a note that says so, got {yes_no['notes']}")
        decimals = pathlib.Path(tmp) / "decimals.csv"
        decimals.write_text("patient_id,bop,pus,mobility\n" + "".join(
            f"{i},{i % 2:.2f},{i // 2 % 2:.2f},{i // 4 % 2:.2f}\n" for i in range(40)), encoding="utf-8")
        if calculated("datafile", "--csv", str(decimals))["flags"]:
            fail("yes/no columns written as 0.00 and 1.00 still have only 8 possible rows: repeats are expected")
        padded = pathlib.Path(tmp) / "padded.csv"
        padded.write_text("patient_id,bop,pus\n" + "".join(f"{i},{i % 2:.4f},{i // 2 % 2:.4f}\n" for i in range(40)),
                          encoding="utf-8")
        if calculated("datafile", "--csv", str(padded))["flags"]:
            fail("yes/no columns written as 1.0000: ten rows of 1 and 1 are not one column rescaled from the other")
        linked = pathlib.Path(tmp) / "linked.csv"
        linked.write_text("patient_id," + ",".join(f"q{k}" for k in range(14)) + "\n"
                          + "".join(f"{i}," + ",".join(str(i % 2) for _ in range(14)) + "\n" for i in range(40)),
                          encoding="utf-8")
        if calculated("datafile", "--csv", str(linked))["flags"]:
            fail("14 yes/no answers that all follow one underlying answer give only 2 possible rows: repeats are expected")
        doubled = pathlib.Path(tmp) / "doubled.csv"
        rows = [f"{1 + i * 0.3719 % 2.1:.4f},{3 + i * 0.5303 % 1.7:.4f},{10 + i * 1.913 % 7.3:.4f},{0.5 + i * 0.0719 % 0.9:.4f}"
                for i in range(50)]
        doubled.write_text("a,b,c,d\n" + "\n".join(rows + rows) + "\n", encoding="utf-8")
        if not calculated("datafile", "--csv", str(doubled))["flags"]:
            fail("50 precise rows each copied once are 50 repeats that chance does not give: they must be flagged")
        cohorts = pathlib.Path(tmp) / "cohorts.csv"
        for seed in range(100):  # two cohorts, each answering a different 10 of 20 yes/no questions
            pick = random.Random(seed)
            answers = [[str(pick.randint(0, 1)) if (i < 50) == (k < 10) else "" for k in range(20)] for i in range(100)]
            if len({tuple(row) for row in answers}) < 100:
                break
        cohorts.write_text("patient_id," + ",".join(f"q{k}" for k in range(20)) + "\n"
                           + "".join(f"{i}," + ",".join(row) + "\n" for i, row in enumerate(answers)), encoding="utf-8")
        split = calculated("datafile", "--csv", str(cohorts))
        if not split["duplicate_rows"] or split["flags"]:
            fail(f"two cohorts with 10 yes/no answers each repeat by chance: list the repeats, flag nothing, got {split['flags']}")
        spacing = pathlib.Path(tmp) / "spacing.csv"
        spacing.write_text("group,pd,cal\nA,4.20 (1.10),3.10 (0.90)\nB,5.00 (1.20),4.00 (1.00)\nC,4.2(1.1),3.1(0.9)\n",
                           encoding="utf-8")
        if calculated("datafile", "--csv", str(spacing))["duplicate_rows"] != [{"row": 4, "same_as": 2}]:
            fail("4.20 (1.10) and 4.2(1.1) are the same numbers whatever the spacing: the row repeats")
        pairs = pathlib.Path(tmp) / "pairs.csv"
        distinct = [f"{1 + (i * 37 % 50) / 25:.2f},{2 + (i * 23 % 50) / 25:.2f}" for i in range(50)]
        pairs.write_text("a,b\n" + "\n".join(distinct + distinct) + "\n", encoding="utf-8")
        if not calculated("datafile", "--csv", str(pairs))["flags"]:
            fail("50 of 100 rows repeating is far more than chance gives for two-decimal values: it must be flagged")
        large = pathlib.Path(tmp) / "large.csv"
        pick = random.Random(3)
        large.write_text(",".join(f"v{k}" for k in range(20)) + "\n" + "".join(
            ",".join("" if pick.random() < 0.3 else f"{pick.uniform(0, 9):.2f}" for _ in range(20)) + "\n"
            for _ in range(1000)), encoding="utf-8")
        started = time.monotonic()
        calculated("datafile", "--csv", str(large))
        if time.monotonic() - started > 5:
            fail("1,000 rows with 30% blank cells must be checked in seconds, not minutes")
        pain = pathlib.Path(tmp) / "pain.csv"
        pick = random.Random(11)
        pain.write_text("patient_id,pain_day1,pain_day7\n" + "".join(
            f"{i},{pick.randint(0, 10):.2f},{pick.randint(0, 10):.2f}\n" for i in range(1000)), encoding="utf-8")
        if calculated("datafile", "--csv", str(pain))["flags"]:
            fail("0-10 pain scores written as 3.00 are whole numbers: 1,000 patients repeat rows by chance")
        for moved in ("0", "0.5", "0.1", "-7.3"):  # the same scale, read from another zero
            origin = pathlib.Path(tmp) / "origin.csv"
            origin.write_text("a,b\n" + "".join(
                f"{decimal.Decimal(x) + decimal.Decimal(moved):.2f},{decimal.Decimal(y) + decimal.Decimal(moved):.2f}\n"
                for x, y in ((6, 6), (0, 4), (8, 7), (6, 6))), encoding="utf-8")
            result = calculated("datafile", "--csv", str(origin))
            if result["flags"] or result["duplicate_rows"] != [{"row": 5, "same_as": 2}]:
                fail(f"whole-point values moved by {moved} are the same scale: list the repeat, do not flag it, got {result['flags']}")
        for moved in (0, 10):
            origin.write_text("a,b\n" + "".join(f"{x + moved},{y + moved}\n" for x, y in ((0, 0), (100, 200), (0, 0))),
                              encoding="utf-8")
            if calculated("datafile", "--csv", str(origin))["flags"]:
                fail(f"0 and 100 moved by {moved}: the same steps, so the repeat must stay a note")
        tables = pathlib.Path(tmp) / "tables.csv"  # two tables in one file, with a column that names the table
        tables.write_text("table,group,pd,cal,bop\nTable 2,test,4.21,3.17,24.3\nTable 2,control,5.13,3.46,22.8\n"
                          "Table 3,test,3.92,2.88,19.1\nTable 3,control,4.21,3.17,24.3\n", encoding="utf-8")
        across = calculated("datafile", "--csv", str(tables))
        if across["duplicate_rows"] != [{"row": 5, "same_as": 2}] or not across["flags"]:
            fail(f"a row of Table 2 that comes back in Table 3 must be found and flagged, got {across}")
        bulk = pathlib.Path(tmp) / "bulk.csv"
        base = [f"{i * 2.53 % 25:.1f},{i * 1.91 % 25:.1f}" for i in range(100)]  # chance alone gives about 800 repeats
        bulk.write_text("a,b\n" + "\n".join(base * 100) + "\n", encoding="utf-8")
        if not calculated("datafile", "--csv", str(bulk))["flags"]:
            fail("100 rows copied 100 times each (9,900 repeats) is far beyond chance in a large file and must be flagged")
        for head, lines_ in {"index": ["0", "1", "2"], "": ["0", "1", "2"], "Unnamed: 0": ["0", "1", "2"],
                             "obs": ["1", "2", "3"]}.items():
            indexed = pathlib.Path(tmp) / "indexed.csv"
            indexed.write_text(f"{head},a,b\n{lines_[0]},4.20,3.10\n{lines_[1]},5.00,4.00\n{lines_[2]},4.20,3.10\n",
                               encoding="utf-8")
            if calculated("datafile", "--csv", str(indexed))["duplicate_rows"] != [{"row": 4, "same_as": 2}]:
                fail(f"a row-number column ({head!r}) added when a file is saved must not hide a copied row")
        ages = pathlib.Path(tmp) / "ages.csv"
        ages.write_text("age,pd,cal\n1,4.20,3.10\n2,4.20,3.10\n3,5.00,4.00\n", encoding="utf-8")
        kept = calculated("datafile", "--csv", str(ages))
        if kept["duplicate_rows"] or "age" not in kept["numeric_columns"] or not any("row number" in n for n in kept["notes"]):
            fail(f"a measurement named age that happens to read 1, 2, 3 must stay, with a note, got {kept}")
        counts = [(9, 9), (12, 7), (9, 9), (13, 7), (8, 10)]
        plain = pathlib.Path(tmp) / "plain.csv"
        plain.write_text("a,b\n" + "".join(f"{x},{y}\n" for x, y in counts), encoding="utf-8")
        percent = pathlib.Path(tmp) / "percent.csv"
        percent.write_text("a,b\n" + "".join(f"{x} ({x * 5}%),{y} ({y * 5}%)\n" for x, y in counts), encoding="utf-8")
        if bool(calculated("datafile", "--csv", str(plain))["flags"]) != bool(calculated("datafile", "--csv", str(percent))["flags"]):
            fail("a count and its percentage in one cell (9 (45%)) are one fact: adding the percentage must not change the verdict")
        thirds = {"a,b": "{0} ({1:.2f}%)", "test n (%),control No. (%)": "{0} ({1:.2f})", "a%,b%": "{1:.2f}% ({0})"}
        for head, form in thirds.items():  # thirds print as 33.33: more decimals, no more information than the count
            percent.write_text(head + "\n" + "".join(
                ",".join(form.format(x, 100 * x / 3) for x in row) + "\n" for row in ((0, 0), (1, 2), (2, 1), (0, 0))),
                encoding="utf-8")
            if calculated("datafile", "--csv", str(percent))["flags"]:
                fail(f"0 (0.00%), 1 (33.33%) and 2 (66.67%) are the counts 0, 1 and 2: the repeat must stay a note ({head})")
        spread = pathlib.Path(tmp) / "spread.csv"
        spread.write_text("pd,cal\n4 (1.13),3 (0.87)\n5 (1.42),4 (1.21)\n6 (0.98),5 (1.06)\n4 (1.13),3 (0.87)\n", encoding="utf-8")
        if not calculated("datafile", "--csv", str(spread))["flags"]:
            fail("a mean and its SD are two facts: a copied row of means and SDs must still be flagged")
        signed = pathlib.Path(tmp) / "signed.csv"
        pick = random.Random(1)
        pairs = [f"{pick.gauss(0, 1):.1f},{pick.gauss(0, 1):.1f}" for _ in range(100)]
        signed.write_text("a,b\n" + "\n".join(pairs + pairs[:5]) + "\n", encoding="utf-8")
        shifted = pathlib.Path(tmp) / "shifted.csv"
        moved = [",".join(f"{float(x) + 10:.1f}" for x in row.split(",")) for row in pairs]
        shifted.write_text("a,b\n" + "\n".join(moved + moved[:5]) + "\n", encoding="utf-8")
        if bool(calculated("datafile", "--csv", str(signed))["flags"]) != bool(calculated("datafile", "--csv", str(shifted))["flags"]):
            fail("adding 10 to every value must not change the verdict: -1.0 and 1.0 are different values")
        people = pathlib.Path(tmp) / "people.csv"
        pick = random.Random(42)
        people.write_text("patient_id,age,height\n" + "".join(
            f"{i},{round(pick.gauss(45, 15))},{round(pick.gauss(170, 10))}\n" for i in range(1000)), encoding="utf-8")
        if calculated("datafile", "--csv", str(people))["flags"]:
            fail("1,000 patients with bell-shaped ages and heights in whole numbers repeat rows by chance; not rare")
        tens = pathlib.Path(tmp) / "tens.csv"
        base = [f"{1.2345 + i * 0.3711:.4f},{2.5432 + i * 0.4127:.4f},{3.1416 + i * 0.2953:.4f}" for i in range(10)]
        tens.write_text("a,b,c\n" + "\n".join(base * 10) + "\n", encoding="utf-8")
        if not calculated("datafile", "--csv", str(tens))["flags"]:
            fail("10 rows of four-decimal values, each copied 10 times (90 repeats), must be flagged")
        sparse = pathlib.Path(tmp) / "sparse.csv"
        sparse.write_text("id,a,b\nx,1,\ny,,2\n", encoding="utf-8")
        if calculated("datafile", "--csv", str(sparse))["checked"] is not False:
            fail("a file where no row has two numbers to compare was not checked and must say so")
        written = pathlib.Path(tmp) / "written.csv"
        written.write_text("group,pd,cal\nA,4.20 (1.10),3.10 (0.90)\nB,5.00 (1.20),4.00 (1.00)\n"
                           "C,4.2 (1.1),3.1 (0.9)\n", encoding="utf-8")
        if calculated("datafile", "--csv", str(written))["duplicate_rows"] != [{"row": 4, "same_as": 2}]:
            fail("4.20 (1.10) and 4.2 (1.1) are the same numbers: the row repeats")
        summary = pathlib.Path(tmp) / "summary.csv"
        summary.write_text("group,pd,cal\nA,4.20 (1.10),3.10 (0.90)\nB,5.00 (1.20),4.00 (1.00)\n"
                           "C,4.20 (1.10),3.10 (0.90)\n", encoding="utf-8")
        mean_sd = calculated("datafile", "--csv", str(summary))
        if mean_sd["duplicate_rows"] != [{"row": 4, "same_as": 2}] or not mean_sd["flags"]:
            fail(f"a results table with cells like 4.20 (1.10) and one copied row must flag it, got {mean_sd}")
        words = pathlib.Path(tmp) / "words.csv"
        words.write_text("group,result\nA,improved\nB,improved\n", encoding="utf-8")
        nothing = calculated("datafile", "--csv", str(words))
        if nothing["checked"] is not False or not any("could not check" in note for note in nothing["notes"]):
            fail(f"a file with no comparable numbers must say it could not check, got {nothing}")
        if calculated("datafile", "--csv", str(summary))["checked"] is not True:
            fail("a table with two measurement columns is checked")
        clean = pathlib.Path(tmp) / "clean.csv"
        clean.write_text("id,a,b\n" + "".join(f"p{i},{1 + i * 0.37 % 2.1!r},{3 + i * 0.53 % 1.7!r}\n" for i in range(30)),
                         encoding="utf-8")
        tidy = calculated("datafile", "--csv", str(clean))
        if tidy["flags"] or tidy["constant_ratios"] or tidy["duplicate_rows"]:
            fail(f"a data file with no repeats must not be flagged, got {tidy}")


def test_stats_calculator_diagnostic_accuracy() -> None:
    """Accuracy is a weighted mean of sensitivity and specificity, so it lies between them."""
    wrong = calculated("diagnostic", "--sensitivity", "0.91", "--specificity", "0.84", "--accuracy", "0.95")
    if wrong["accuracy_consistent"] is not False or not any("accuracy" in flag.lower() for flag in wrong["flags"]):
        fail(f"accuracy 0.95 cannot lie outside sensitivity 0.91 and specificity 0.84, got {wrong}")
    if not any("one 2x2 table" in flag for flag in wrong["flags"]):
        fail("averages over folds or subgroups need not fit: the accuracy flag must say it holds for one 2x2 table")
    fits = calculated("diagnostic", "--sensitivity", "0.91", "--specificity", "0.84", "--accuracy", "0.87")
    if fits["accuracy_consistent"] is not True or abs(fits["implied_prevalence"] - 0.4286) > 0.0001:
        fail(f"accuracy 0.87 fits with a prevalence of 0.4286, got {fits}")
    rounded_inputs = calculated("diagnostic", "--sensitivity", "0.80", "--specificity", "0.80", "--accuracy", "0.804")
    if rounded_inputs["accuracy_consistent"] is not True:
        fail("201/250 prints as sensitivity 0.80, specificity 0.80 and accuracy 0.804: the rounding of all three counts")
    if calculated("diagnostic", "--sensitivity", "0.91", "--specificity", "0.84")["accuracy_consistent"] is not None:
        fail("with no accuracy given, accuracy_consistent must be null")


def test_planted_integrity_fixture() -> None:
    """Each of the nine planted problems in the fixture is flagged by the calculator, and the three controls are not.
    Two need the reader's part, as in a real review: the paired test is flagged once the calculator gets the 19
    degrees of freedom that 20 patients allow (with the printed 38 its p fits), and the repeated row once Table 2 is
    saved as a CSV file for `datafile`."""
    fixture = (ROOT / "fixtures" / "planted-integrity-errors.md").read_text(encoding="utf-8")
    for text in ("18.35 (6.20)", "1.2 (4.1)", "0.861 | 0.874", "t(38) = 1.42, p = 0.012", "63.5% of the 19",
                 "0.889 | 0.800", "t(38) = 2.71, p = 0.010", "| 2.45 (0.60) | 2.40 (0.68) |",
                 "paired t-test, t(38) = 2.90, p = 0.006", "| Psychological discomfort | Test | 4.2 | 3.1 | 2.4 |",
                 "| Physical pain | Control | 4.2 | 3.1 | 2.4 |", "| Social disability | Test | 8.6 |",
                 "each of the 7 domains has 2 items, 0 to 8"):
        if text not in fixture:
            fail(f"the fixture no longer contains {text!r}; update this test with it")
    table_2 = fixture.split("**Table 2.", 1)[1].split("**Table 3.", 1)[0]
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in table_2.splitlines() if line.startswith("| ") and not line.startswith("| Domain")]
    with tempfile.TemporaryDirectory() as tmp:
        table_csv = pathlib.Path(tmp) / "table-2.csv"
        table_csv.write_text("domain,group,month_1,month_3,month_12\n" + "".join(",".join(r) + "\n" for r in rows),
                             encoding="utf-8")
        repeated = calculated("datafile", "--csv", str(table_csv))
    if not any("line 5 = line 2" in flag for flag in repeated["flags"]):
        fail(f"Table 2 saved as CSV: the repeated row must be flagged, got {repeated['flags']}")
    if not calculated("pcheck", "--stat", "t", "--value", "2.90", "--df", "38", "--p", "0.006")["consistent"]:
        fail("with the printed df 38 the paired p fits; the planted error is the df, which the reader must see")
    planted = {
        "OHIP-14 total": calculated("grim", "--mean", "18.35", "--n", "19")["consistent"],
        "pain SD": calculated("bounded", "--mean", "1.2", "--sd", "4.1", "--n", "20", "--min", "0", "--max", "10")["consistent"],
        "Network A": calculated("overlap", "--dice", "0.861", "--jaccard", "0.874")["consistent"],
        "attachment p": calculated("pcheck", "--stat", "t", "--value", "1.42", "--df", "38", "--p", "0.012")["consistent"],
        "root coverage %": calculated("grim", "--percent", "63.5", "--n", "19")["consistent"],
        "Table 1": calculated(*baseline_args(PLANTED_BASELINE))["p_too_similar"] >= 0.01,
        "paired test, df 19": calculated("pcheck", "--stat", "t", "--value", "2.90", "--df", "19", "--p", "0.006")["consistent"],
        "social disability 8.6": calculated("bounded", "--mean", "8.6", "--sd", "0.5", "--n", "20", "--min", "0", "--max", "8")["consistent"],
    }
    missed = [name for name, ok in planted.items() if ok]
    if missed:
        fail(f"planted errors the calculator did not flag: {missed}")
    controls = {
        "recessions 2.45": calculated("grim", "--mean", "2.45", "--n", "20", "--sd", "0.60"),
        "recessions 2.40": calculated("grim", "--mean", "2.40", "--n", "20", "--sd", "0.68"),
        "Network B": calculated("overlap", "--dice", "0.889", "--jaccard", "0.800"),
        "between-group p": calculated("pcheck", "--stat", "t", "--value", "2.71", "--df", "38", "--p", "0.010"),
    }
    alarms = [name for name, result in controls.items() if result["flags"]]
    if alarms:
        fail(f"correct numbers flagged as errors: {alarms}")


def test_integrity_checks_documented() -> None:
    """The skills say how the checks run, and that a flag is not a finding of misconduct."""
    forensics = (ROOT / "dental-statistical-forensics/SKILL.md").read_text(encoding="utf-8")
    for phrase in ("Step 3B: Consistency Checks", "a flag, not a finding", "chance rarely gives", "never state", "whole number per patient",
                   "split-mouth", "Bolland", "one 2x2 table", "could not check"):
        if phrase not in forensics:
            fail(f"dental-statistical-forensics/SKILL.md does not say {phrase!r}")
    critic = (ROOT / "research-critic/SKILL.md").read_text(encoding="utf-8")
    if "| **Integrity signals** |" not in critic or "PubPeer" not in critic:
        fail("research-critic Table 0D needs an Integrity signals row that names PubPeer")
    reviewer = (ROOT / "clinical-evidence-reviewer/SKILL.md").read_text(encoding="utf-8")
    if "INSPECT-SR" not in reviewer or "42785807" not in reviewer:
        fail("clinical-evidence-reviewer must point to INSPECT-SR (BMJ 2026, PMID 42785807)")

def fetch_record(pmid: str, **fields: object) -> dict[str, object]:
    record = {"uid": pmid, "title": f"Invented test paper number {pmid}.", "source": "Invented J", "pubdate": "2020 Oct",
              "authors": [{"name": "Example A"}],
              "articleids": [{"idtype": "pubmed", "value": pmid}, {"idtype": "doi", "value": f"10.1234/invented.{pmid}"}]}
    return {**record, **fields}


def pubmed_records(*records: dict[str, object]) -> bytes:
    result: dict[str, object] = {"uids": [str(record["uid"]) for record in records]}
    for record in records:
        result[str(record["uid"])] = record
    return json.dumps({"result": result}).encode()


def notice_link(kind: str, pmid: int) -> list[dict[str, object]]:
    return [{"reftype": kind, "refsource": "Invented J. 2026 Apr 24;30(1):74.", "pmid": pmid, "note": ""}]


TWO_PAGE_PDF = (b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
                b"2 0 obj << /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >> endobj\n"
                b"3 0 obj << /Type /Page /Parent 2 0 R >> endobj\n4 0 obj << /Type /Page /Parent 2 0 R >> endobj\n%%EOF\n")


def test_paper_fetch_reads_retraction_marks() -> None:
    """The PubMed record the script already asks for says when a paper is retracted or under
    an expression of concern. A paper outside PubMed takes the mark from its OpenAlex record."""
    records = [
        fetch_record("701"),
        fetch_record("702", pubtype=["Journal Article", "Retracted Publication"]),
        fetch_record("703", references=notice_link("Retraction in", 799)),
        fetch_record("704", references=notice_link("Expression of concern in", 798)),
        fetch_record("705", references=notice_link("Erratum in", 797)),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [("esummary.fcgi", pubmed_records(*records))])
        got = {paper["pmid"]: paper.get("notice") for paper in pf.pubmed_papers(["701", "702", "703", "704", "705"])}
        want = {"701": "", "702": "RETRACTED", "703": "RETRACTED", "704": "EXPRESSION OF CONCERN", "705": ""}
        if got != want:
            fail(f"retraction marks read from PubMed: got {got}, wanted {want}")
        if len(pf.http_get.calls) != 1:
            fail(f"the mark must come from the one summary request, the script made {len(pf.http_get.calls)}")
        work = {"title": "Invented paper outside PubMed", "ids": {}, "publication_year": 2021, "is_retracted": True}
        marked = pf.paper_from_openalex(work, "10.1234/invented.706").get("notice")
        clean = pf.paper_from_openalex({**work, "is_retracted": False}, "10.1234/invented.707").get("notice")
        if (marked, clean) != ("RETRACTED", ""):
            fail(f"OpenAlex's is_retracted must set the mark, got {marked!r} and {clean!r}")


def test_paper_fetch_prints_retraction_notice() -> None:
    """get and import say RETRACTED or CONCERN before the result line, the index row carries
    the mark, and a paper with no mark gets no such line. import says it for a file it looks
    up: a file with the bytes of a library file is not looked up and gets no such line."""
    records = pubmed_records(
        fetch_record("701"),
        fetch_record("702", pubtype=["Journal Article", "Retracted Publication"]),
        fetch_record("704", references=notice_link("Expression of concern in", 798)))
    work = {"doi": "https://doi.org/10.1234/invented.702", "title": "Invented test paper number 702",
            "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/702"}, "open_access": {"oa_status": "gold"},
            "best_oa_location": {"is_oa": True, "pdf_url": "https://journal.example/702.pdf"}, "locations": []}
    with tempfile.TemporaryDirectory() as tmp:
        papers = pathlib.Path(tmp) / "papers"

        def one_record(pmid: str) -> bytes:
            return pubmed_records(*[r for r in json.loads(records)["result"].values() if isinstance(r, dict) and r["uid"] == pmid])

        def module_for(pmid: str):
            pf = load_paper_fetch(papers, [
                ("esummary.fcgi", one_record(pmid)),
                ("api.openalex.org/works/doi:10.1234/invented.702", json.dumps(work).encode()),
                ("https://journal.example/702.pdf", TWO_PAGE_PDF),
            ])
            pf.lookup_license = lambda paper: "CC BY"
            return pf

        pf = module_for("702")
        (result, _), text = printed(pf.get_one, "702", "Test topic", False)
        lines = text.splitlines()
        notice = [i for i, line in enumerate(lines) if line.startswith("RETRACTED  PMID 702")]
        saved = [i for i, line in enumerate(lines) if line.startswith("SAVED  ")]
        if result != "SAVED" or not notice or not saved or notice[0] > saved[0]:
            fail(f"a retracted paper must print RETRACTED before its SAVED line, got {result}:\n{text}")
        rows = [row for row in pf.index_rows() if row.get("pmid") == "702"]
        if len(rows) != 1 or rows[0].get("notice") != "RETRACTED":
            fail(f"the index row of a retracted paper must say RETRACTED in the notice column, got {rows!r}")
        with open(papers / "_index.csv", encoding="utf-8") as fh:
            if "notice" not in fh.readline().strip().split(","):
                fail("the index must have a notice column")

        (result, _), text = printed(module_for("702").get_one, "702", "Test topic", False)
        if result != "EXISTS" or not any(line.startswith("RETRACTED  PMID 702") for line in text.splitlines()):
            fail(f"a retracted paper that is on disk already must still print RETRACTED, got {result}:\n{text}")

        (result, _), text = printed(module_for("704").get_one, "704", "Test topic", False)
        if not any(line.startswith("CONCERN  PMID 704") for line in text.splitlines()):
            fail(f"an expression of concern must print a CONCERN line, got {result}:\n{text}")

        (result, _), text = printed(module_for("701").get_one, "701", "Test topic", False)
        if "RETRACTED" in text or "CONCERN" in text:
            fail(f"a paper with no mark must print no notice line, got:\n{text}")

        source = pathlib.Path(tmp) / "downloads"
        source.mkdir()
        pdf = source / "some paper [PMID 704].pdf"
        pdf.write_bytes(TWO_PAGE_PDF + b"% another file\n")
        args = types.SimpleNamespace(dry_run=True, move=False, no_figures=True, search_names=False)
        result, text = printed(module_for("704").import_one, pdf, "Test topic", args, {"digests": set(), "tags": set()})
        lines = text.splitlines()
        notice = [i for i, line in enumerate(lines) if line.startswith("CONCERN  PMID 704")]
        would = [i for i, line in enumerate(lines) if line.startswith("WOULD_IMPORT  ")]
        if result != "WOULD_IMPORT" or not notice or not would or notice[0] > would[0]:
            fail(f"import must print the notice before its result line, got {result}:\n{text}")

        other = source / "the same paper, other bytes [PMID 702].pdf"
        other.write_bytes(TWO_PAGE_PDF + b"% other bytes\n")
        result, text = printed(module_for("702").import_one, other, "Test topic", args, {"digests": set(), "tags": set()})
        if result != "EXISTS" or not text.startswith("RETRACTED  PMID 702"):
            fail(f"import of a paper that is on disk already must print the notice before EXISTS, got {result}:\n{text}")
        same = source / "the bytes of the library file.pdf"
        same.write_bytes(TWO_PAGE_PDF)
        pf = module_for("702")
        result, text = printed(pf.import_one, same, "Test topic", args, {"digests": set(), "tags": set()})
        if result != "DUPLICATE_BYTES" or "RETRACTED" in text or pf.http_get.calls:
            fail(f"a file with the bytes of a library file is not looked up: DUPLICATE_BYTES, no notice and "
                 f"no request, got {result} with {len(pf.http_get.calls)} requests:\n{text}")


def test_paper_fetch_search_lists_retraction() -> None:
    records = pubmed_records(fetch_record("701"), fetch_record("702", pubtype=["Journal Article", "Retracted Publication"]))
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers", [
            ("esearch.fcgi", pubmed_found("701", "702")), ("esummary.fcgi", records)])
        args = types.SimpleNamespace(query="invented", free=False, min_year=None, journal=None, sort="relevance",
                                     max=5, download=False, topic=None, no_figures=True, emails=False)
        code, text = printed(pf.cmd_search, args)
        rows = {line.split()[0]: line for line in text.splitlines() if line.strip()[:3] in ("701", "702")}
        if code != 0 or "RETRACTED" not in rows.get("702", "") or "RETRACTED" in rows.get("701", ""):
            fail(f"the search list must mark the retracted paper and no other, got:\n{text}")


RENDERER = "dental-evidence-report-artifact/scripts/render_evidence_report.py"
LINK = 'rel="noopener noreferrer"'


def rendered_report(**fields: object) -> str:
    """Render a report payload with the bundled template and return the HTML."""
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("renderer_under_test", ROOT / RENDERER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    payload = {"title": "Report", "verdict": "v", "metrics": [], "flags": [], "sections": [], "citations": []}
    return module.render({**payload, **fields}, module.DEFAULT_TEMPLATE)


def test_report_renderer_markdown_lite() -> None:
    """Bold, emphasis, code and http links are rendered; everything else stays escaped text."""
    html = rendered_report(
        verdict="A **clear** verdict with <b>markup</b>.",
        flags=[{"severity": "minor", "title": "t", "body": "Uses *emphasis* and `code with *stars*`."}],
        sections=[{"heading": "H", "body": "See [the paper](https://pubmed.ncbi.nlm.nih.gov/12931761/) and "
                                           "[a trap](javascript:alert(1)). The product 2 * 3 * 4 stays."}])
    wanted = ["A <strong>clear</strong> verdict", "&lt;b&gt;markup&lt;/b&gt;", "Uses <em>emphasis</em> and",
              "<code>code with *stars*</code>",
              f'<a href="https://pubmed.ncbi.nlm.nih.gov/12931761/" {LINK}>the paper</a>',
              "The product 2 * 3 * 4 stays."]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the rendered report lacks {missing}")
    if "<b>markup</b>" in html or 'href="javascript' in html:
        fail("raw markup or a javascript link reached the report")


def test_report_renderer_source_links() -> None:
    html = rendered_report(citations=[
        {"label": "Iasella 2003", "detail": "J Periodontol 74(7):990-999. PMID 12931761.",
         "url": "https://pubmed.ncbi.nlm.nih.gov/12931761/"},
        {"label": "Workshop report", "detail": "doi:10.1111/jcpe.12957, PMID: 29926491"},
        {"label": "Trap", "detail": "no identifiers", "url": "javascript:alert(1)"},
    ])
    wanted = [f'<a href="https://pubmed.ncbi.nlm.nih.gov/12931761/" {LINK}>Iasella 2003</a>',
              f'<a href="https://pubmed.ncbi.nlm.nih.gov/12931761/" {LINK}>PMID 12931761</a>.',
              f'<a href="https://doi.org/10.1111/jcpe.12957" {LINK}>doi:10.1111/jcpe.12957</a>,',
              f'<a href="https://pubmed.ncbi.nlm.nih.gov/29926491/" {LINK}>PMID: 29926491</a>',
              "<td>Trap</td>"]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the sources table lacks {missing}")
    if 'href="javascript' in html:
        fail("a javascript link reached the sources table")


def test_report_renderer_markup_inside_links() -> None:
    """No later step changes a link address or a code span, and bold may wrap a link."""
    html = rendered_report(sections=[{"heading": "h", "body":
                                      "[a](https://x.org/*a*) and *b*. **See [the record](https://x.org/r) now**. "
                                      "[`code`](https://x.org/c). \x000\x00 **open only"}])
    wanted = [f'<a href="https://x.org/*a*" {LINK}>a</a> and <em>b</em>.',
              f'<strong>See <a href="https://x.org/r" {LINK}>the record</a> now</strong>.',
              f'<a href="https://x.org/c" {LINK}><code>code</code></a>.',
              " 0 **open only"]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the rendered report lacks {missing}")


def test_report_renderer_identifier_edges() -> None:
    """A link in the sources table ends where the identifier ends, and odd input stays plain text."""
    html = rendered_report(citations=[
        {"label": "A", "detail": 'In brackets (doi:10.1111/jcpe.12957). Quoted "DOI: 10.1111/clr.13126".'},
        {"label": "B", "detail": "Old form doi:10.1002/(SICI)1097-4636(199822)43:2<113::AID-JBM5>3.0.CO;2-R, "
                                 "and https://doi.org/10.1111/jcpe.12957 as an address."},
        {"label": "C", "detail": "PMID 0, PMID: abc, doi:10.1111/. and <PMID 29926491> and **no bold here**."},
    ])
    wanted = [
        f'(<a href="https://doi.org/10.1111/jcpe.12957" {LINK}>doi:10.1111/jcpe.12957</a>). Quoted &quot;'
        f'<a href="https://doi.org/10.1111/clr.13126" {LINK}>DOI: 10.1111/clr.13126</a>&quot;.',
        f'<a href="https://doi.org/10.1002/(SICI)1097-4636(199822)43:2%3C113::AID-JBM5%3E3.0.CO;2-R" {LINK}>'
        "doi:10.1002/(SICI)1097-4636(199822)43:2&lt;113::AID-JBM5&gt;3.0.CO;2-R</a>, and",
        f'and <a href="https://doi.org/10.1111/jcpe.12957" {LINK}>https://doi.org/10.1111/jcpe.12957</a> as an address.',
        f'PMID 0, PMID: abc, doi:10.1111/. and &lt;<a href="https://pubmed.ncbi.nlm.nih.gov/29926491/" {LINK}>'
        "PMID 29926491</a>&gt; and **no bold here**.",
    ]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the sources table lacks {missing}")


def test_report_renderer_doi_address_with_query() -> None:
    """In a doi.org address a raw "?" starts a query, and the link keeps it as one. A "%3F" in
    an address, a "?" after "doi:" and a "#" are characters of the DOI and stay encoded."""
    html = rendered_report(citations=[
        {"label": "A", "detail": "Tracked: https://doi.org/10.1038/nphys1170?utm_source=journal&utm_medium=email."},
        {"label": "B", "detail": "Hash: https://doi.org/10.1234/invented#part and bare doi:10.1234/invented?part."},
        {"label": "C", "detail": "Encoded: https://doi.org/10.1234/invented%3Fpart and https://doi.org/10.1234/invented%3Fpart?nosfx=y%20z here."},
    ])
    wanted = [
        f'Tracked: <a href="https://doi.org/10.1038/nphys1170?utm_source=journal&amp;utm_medium=email" {LINK}>'
        "https://doi.org/10.1038/nphys1170?utm_source=journal&amp;utm_medium=email</a>.",
        f'Hash: <a href="https://doi.org/10.1234/invented%23part" {LINK}>https://doi.org/10.1234/invented#part</a> and',
        f'bare <a href="https://doi.org/10.1234/invented%3Fpart" {LINK}>doi:10.1234/invented?part</a>.',
        f'Encoded: <a href="https://doi.org/10.1234/invented%3Fpart" {LINK}>https://doi.org/10.1234/invented%3Fpart</a> and',
        f'and <a href="https://doi.org/10.1234/invented%3Fpart?nosfx=y%20z" {LINK}>'
        "https://doi.org/10.1234/invented%3Fpart?nosfx=y%20z</a> here.",
    ]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the sources table lacks {missing}")


def test_report_renderer_link_with_brackets() -> None:
    """A Markdown link may hold a bracket pair in its address, as old DOIs do."""
    html = rendered_report(sections=[{"heading": "h", "body":
                                      "[paper](https://doi.org/10.1002/(SICI)1097-4636(199822)43:2<113::AID-JBM5>3.0.CO;2-R) "
                                      "next words. ([see](https://x.org/a)). [open](https://x.org/a(b) end."}])
    wanted = [f'<a href="https://doi.org/10.1002/(SICI)1097-4636(199822)43:2&lt;113::AID-JBM5&gt;3.0.CO;2-R" {LINK}>'
              "paper</a> next words.",
              f'(<a href="https://x.org/a" {LINK}>see</a>).',
              "[open](https://x.org/a(b) end."]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the rendered report lacks {missing}")


def test_report_renderer_stars_that_are_not_markup() -> None:
    """Significance stars stay as typed, three stars give bold emphasis, and marks that overlap
    are shown as typed, so the tags of the report are always closed in the right order."""
    html = rendered_report(
        verdict="*P < .05, **P < .01, ***P < .001",
        flags=[{"severity": "minor", "title": "t", "body": "A ***strong and slanted*** finding."}],
        sections=[{"heading": "h", "body": "Marks that overlap: *a **b* c**."}])
    wanted = ["*P &lt; .05, **P &lt; .01, ***P &lt; .001",
              "A <strong><em>strong and slanted</em></strong> finding.",
              "Marks that overlap: *a **b* c**."]
    missing = [text for text in wanted if text not in html]
    if missing:
        fail(f"the rendered report lacks {missing}")


def test_report_renderer_escapes_every_field() -> None:
    """Markup written in any field of the payload is shown as text, never interpreted."""
    trap = "<script>alert(1)</script>"
    names = ["title", "subtitle", "report_type", "source_skill", "retrieval_status", "generated_date",
             "metric label", "metric value", "metric note", "flag title", "flag body", "section heading",
             "section body", "table column", "table cell", "citation label", "citation detail", "verdict"]
    text = {name: f"{name} {trap}" for name in names}
    html = rendered_report(
        title=text["title"], subtitle=text["subtitle"], report_type=text["report_type"],
        source_skill=text["source_skill"], retrieval_status=text["retrieval_status"],
        generated_date=text["generated_date"], verdict=text["verdict"],
        metrics=[{"label": text["metric label"], "value": text["metric value"], "note": text["metric note"]}],
        flags=[{"severity": "minor", "title": text["flag title"], "body": text["flag body"]}],
        sections=[{"heading": text["section heading"], "body": text["section body"],
                   "table": {"columns": [text["table column"]], "rows": [[text["table cell"]]]}}],
        citations=[{"label": text["citation label"], "detail": text["citation detail"]}])
    if "<script>alert" in html:
        fail("markup from the payload reached the report without escaping")
    shown = "&lt;script&gt;alert(1)&lt;/script&gt;"
    missing = [name for name in names if f"{name} {shown}" not in html]
    if missing:
        fail(f"these fields are not shown as escaped text: {missing}")


def test_report_renderer_drops_nul_characters() -> None:
    html = rendered_report(title="Ti\x00tle", citations=[{"label": "La\x00bel", "detail": "De\x00tail PMID 29926491"}])
    if "\x00" in html or "Title" not in html or "<td>Label</td>" not in html or "Detail <a href" not in html:
        fail("a NUL character from the payload must be dropped everywhere, in the sources table too")


def test_report_renderer_flag_keeps_line_breaks() -> None:
    """The skill says line breaks are kept in a flag body: it needs the same class as a section body."""
    html = rendered_report(flags=[{"severity": "minor", "title": "t", "body": "First line\nSecond line"}])
    if '<div class="body-text">First line\nSecond line</div>' not in html:
        fail("a flag body must be rendered with the body-text class, which keeps its line breaks")


def test_report_renderer_keeps_template_words_in_text() -> None:
    html = rendered_report(title="About {{VERDICT}} and {{CITATIONS}}", verdict="The verdict text",
                           sections=[{"heading": "h", "body": "A body that names {{TITLE}} and {{METRICS}}."}])
    if html.count("The verdict text") != 1:
        fail(f"the verdict must appear once; a title that names {{{{VERDICT}}}} got it pasted in "
             f"({html.count('The verdict text')} times)")
    if "A body that names {{TITLE}} and {{METRICS}}." not in html or "About {{VERDICT}} and {{CITATIONS}}" not in html:
        fail("text that names a template word must be shown as written")


def test_image_generator_keeps_existing_file() -> None:
    """An existing output file is not replaced, and no paid request is made, unless --overwrite is given."""
    pixels = b"\x89PNG\r\n\x1a\nnew-image-bytes"
    fake = FakeImagesApi(pixels)
    module = load_image_generator(fake)
    kept = os.environ.get("OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = "test-key-not-real"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / "implant.png"
            output.write_bytes(b"my own picture")
            code, text = printed(module.main, ["--prompt", "x", "--output", str(output)])
            if code != 1 or output.read_bytes() != b"my own picture" or fake.requests:
                fail(f"an existing file must stay as it is and no request may be sent: code {code}, "
                     f"{len(fake.requests)} requests")
            if "--overwrite" not in text or output.name not in text:
                fail(f"the message must name the file and --overwrite, got {text!r}")
            code, _ = printed(module.main, ["--prompt", "x", "--output", str(output), "--overwrite"])
            if code != 0 or output.read_bytes() != pixels or len(fake.requests) != 1:
                fail("--overwrite must replace the file with the new image")
    finally:
        if kept is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = kept


def test_image_generator_file_appears_during_request() -> None:
    """The output file was not there when the run started, but it is when the paid image comes
    back. The file stays as it is and the image goes to the next free name beside it."""
    pixels = b"\x89PNG\r\n\x1a\nnew-image-bytes"
    theirs = b"written by another program"

    class AppearsMeanwhile(FakeImagesApi):
        appear: list[pathlib.Path] = []

        def __call__(self, request, timeout: float = 0) -> io.BytesIO:
            for path in self.appear:  # another program writes these while the request runs
                path.write_bytes(theirs)
            return super().__call__(request, timeout)

    fake = AppearsMeanwhile(pixels)
    module = load_image_generator(fake)
    kept = os.environ.get("OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = "test-key-not-real"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            output, spare = folder / "implant.png", folder / "implant-1.png"
            fake.appear = [output]
            code, text = printed(module.main, ["--prompt", "x", "--output", str(output)])
            if code != 0 or output.read_bytes() != theirs or not spare.exists() or spare.read_bytes() != pixels:
                fail(f"a file that appeared during the request must stay as it is and the paid image must be "
                     f"saved beside it as {spare.name}: code {code}, files {sorted(f.name for f in folder.iterdir())}")
            if "left as it is" not in text or str(output) not in text or f"Saved {spare}" not in text:
                fail(f"the message must name the file that was left and the file with the new image, got {text!r}")

            taken = [folder / "tooth.png", folder / "tooth-1.png"]
            fake.appear = taken
            code, text = printed(module.main, ["--prompt", "x", "--output", str(taken[0])])
            if code != 0 or any(path.read_bytes() != theirs for path in taken) \
                    or not (folder / "tooth-2.png").exists() or (folder / "tooth-2.png").read_bytes() != pixels:
                fail(f"the image must go to the next free name, tooth-2.png, and no other file may change: "
                     f"code {code}, files {sorted(f.name for f in folder.iterdir())}")

            crown = folder / "crown.png"
            fake.appear = [crown]
            code, _ = printed(module.main, ["--prompt", "x", "--output", str(crown), "--overwrite"])
            if code != 0 or crown.read_bytes() != pixels or (folder / "crown-1.png").exists():
                fail("with --overwrite the output file is replaced, as before")

            # A name at the 255-byte limit of the file system: "-1" must not make the spare name too long.
            # The stem gives way first, down to one letter. Then the extension does: the script takes any extension.
            long_names = (
                ("a" * 251 + ".png", "a" * 249 + "-1.png"),
                ("\u00e9" * 125 + "b.png", "\u00e9" * 124 + "-1.png"),  # 2-byte letters: none is cut in half
                ("a." + "x" * 253, "a-1." + "x" * 251),  # an extension that leaves no room for the counter
            )
            for name, wanted in long_names:
                long_name = folder / name
                before = {f.name for f in folder.iterdir()}
                fake.appear = [long_name]
                code, text = printed(module.main, ["--prompt", "x", "--output", str(long_name)])
                added = sorted({f.name for f in folder.iterdir()} - before - {name})
                if code != 0 or long_name.read_bytes() != theirs or len(added) != 1:
                    fail(f"a {len(name.encode())}-byte name that appeared during the request must stay as it is and "
                         f"the paid image must be saved beside it ({name[:6]}...{name[-6:]}): code {code}, new files "
                         f"{[n[:6] + '...' + n[-8:] for n in added]}, last line {text.strip().splitlines()[-1:]!r}"[:900])
                spare = folder / added[0]
                if added[0] != wanted or len(added[0].encode()) > 255 or spare.read_bytes() != pixels \
                        or f"Saved {spare}" not in text:
                    fail(f"the spare name of {name[:6]}...{name[-6:]} must be {wanted[:8]}...{wanted[-8:]} "
                         f"({len(wanted.encode())} bytes), got {added[0][:8]}...{added[0][-8:]} "
                         f"({len(added[0].encode())} bytes)")
    finally:
        if kept is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = kept


def test_image_generator_broken_answer() -> None:
    """A timeout while the answer is read, a dropped connection and an answer that is not JSON
    end with exit code 1 and one plain line, not a traceback."""

    class Stalls(io.BytesIO):
        def __init__(self, error: Exception) -> None:
            super().__init__()
            self.error = error

        def read(self, *args: object) -> bytes:
            raise self.error

    module = load_image_generator(FakeImagesApi(b""))
    kept = os.environ.get("OPENAI_API_KEY")
    os.environ["OPENAI_API_KEY"] = "test-key-not-real"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / "implant.png"
            cases = {
                "a timeout while reading": lambda request, timeout=0: Stalls(TimeoutError("The read operation timed out")),
                "a dropped connection": lambda request, timeout=0: Stalls(ConnectionResetError(54, "Connection reset by peer")),
                "an answer that is not JSON": lambda request, timeout=0: io.BytesIO(b"<html>Bad gateway</html>"),
            }
            for name, answer in cases.items():
                module.urlopen = answer
                code, text = printed(module.main, ["--prompt", "x", "--output", str(output)])
                if code != 1 or output.exists() or "OpenAI Images API" not in text or "Traceback" in text:
                    fail(f"{name} must end with exit code 1, one plain line and no file, got code {code}: {text!r}")
    finally:
        if kept is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = kept


class FakeSocket:
    """Hands the bytes of one web answer to http.client.HTTPResponse."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    def makefile(self, mode: str, *args: object) -> io.BytesIO:
        return io.BytesIO(self.raw)


def web_answer(body: bytes, promised: int | None = None) -> http.client.HTTPResponse:
    """Python's own response object for a 200 answer. The header promises `promised` bytes
    (the length of the body when not given), so a shorter body is a download that was cut."""
    length = len(body) if promised is None else promised
    head = f"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nContent-Length: {length}\r\n\r\n"
    response = http.client.HTTPResponse(FakeSocket(head.encode() + body))
    response.begin()
    return response


def test_paper_fetch_download_guards() -> None:
    """The download helper opens web addresses only, and stops at the size limit."""
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers")
        local = pathlib.Path(tmp) / "local.pdf"
        local.write_bytes(b"%PDF-1.4 a file on this computer\n")
        for address in (local.as_uri(), "ftp://example.org/paper.pdf", "/etc/hosts"):
            try:
                pf.real_http_get(address, tries=1)
            except ValueError as error:
                if "http" not in str(error):
                    fail(f"the refusal of {address} should say that only http and https are opened, got {error}")
            else:
                fail(f"the download helper opened {address}: it must open http and https addresses only")

        keep = pf.open_url
        pf.open_url = lambda request, timeout=0, keyed=False: web_answer(b"%PDF-1.4 " + b"x" * 91)  # 100 bytes
        try:
            pf.MAX_DOWNLOAD_BYTES = 100
            if len(pf.real_http_get("https://journal.example/small.pdf", tries=1)) != 100:
                fail("a download of exactly the limit must pass")
            pf.MAX_DOWNLOAD_BYTES = 99
            try:
                pf.real_http_get("https://journal.example/big.pdf", tries=1)
            except ValueError as error:
                if "limit" not in str(error):
                    fail(f"the refusal of a download over the limit should name the limit, got {error}")
            else:
                fail("a download over the size limit must be refused")
        finally:
            pf.open_url = keep

        # the curl retry carries the same limit
        pf.MAX_DOWNLOAD_BYTES = 99
        pf.shutil = tools_found("curl")
        pf.subprocess = FakeProcesses(0, b"%PDF-1.4 " + b"x" * 91)
        data, reason = pf.curl_get("https://journal.example/big.pdf")
        command = pf.subprocess.commands[0]
        if data or "--max-filesize" not in command or command[command.index("--max-filesize") + 1] != "99":
            fail(f"curl must get --max-filesize and an answer over the limit must be dropped, got {command!r}")


def test_paper_fetch_cut_download() -> None:
    """A download that ends before the promised length is an error, never a paper to save."""
    with tempfile.TemporaryDirectory() as tmp:
        pf = load_paper_fetch(pathlib.Path(tmp) / "papers")
        whole = len(TWO_PAGE_PDF)
        keep = pf.open_url
        try:
            pf.open_url = lambda request, timeout=0, keyed=False: web_answer(TWO_PAGE_PDF[:whole - 40], promised=whole)
            try:
                pf.real_http_get("https://journal.example/cut.pdf", tries=1)
            except http.client.IncompleteRead as error:
                if error.expected != 40:
                    fail(f"the error should say that 40 bytes are missing, got {error.expected}")
            else:
                fail("a download that ends before the promised length must raise an error")
            pf.open_url = lambda request, timeout=0, keyed=False: web_answer(TWO_PAGE_PDF)
            if pf.real_http_get("https://journal.example/whole.pdf", tries=1) != TWO_PAGE_PDF:
                fail("a complete download must come back as it was sent")
        finally:
            pf.open_url = keep


def test_paper_fetch_redirect_stays_on_the_web() -> None:
    """A redirect to an address that is not http or https is refused before any connection is
    made: Python's own redirect rule follows one to ftp://. A redirect to another web address
    is followed as before. Everything here stays on 127.0.0.1."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    target = f"ftp://127.0.0.1:{listener.getsockname()[1]}/paper.pdf"

    class Answers(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server asks for
            moved = {"/to-ftp.pdf": target, "/old.pdf": "/new.pdf"}.get(self.path)
            body = b"" if moved else TWO_PAGE_PDF
            self.send_response(302 if moved else 200)
            if moved:
                self.send_header("Location", moved)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    refusal = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            pf = load_paper_fetch(pathlib.Path(tmp) / "papers")
            if pf.real_http_get(base + "/old.pdf", timeout=2, tries=1) != TWO_PAGE_PDF:
                fail("a redirect to another http address must still be followed")
            try:
                pf.real_http_get(base + "/to-ftp.pdf", timeout=2, tries=1)
            except urllib.error.HTTPError as error:
                refusal = str(error)
                error.close()
            except Exception:  # noqa: BLE001 - without the rule: an FTP error, after the connection was made
                pass
        listener.settimeout(0.2)
        try:
            listener.accept()[0].close()
            reached = True
        except OSError:
            reached = False
    finally:
        server.shutdown()
        server.server_close()
        listener.close()
    if reached:
        fail("a redirect to ftp:// was followed: the download helper must stay on http and https")
    if refusal is None or "refused" not in refusal:
        fail(f"a redirect to ftp:// must be refused with a clear error, got {refusal!r}")


def test_every_test_is_in_the_list() -> None:
    """A test that is written but missing from TESTS never runs, and nobody sees it."""
    missing = [name for name, value in globals().items()
               if name.startswith("test_") and callable(value) and value not in TESTS]
    if missing:
        fail(f"add to TESTS: {missing}")


TESTS = [
    test_every_test_is_in_the_list,
    test_required_skills_present,
    test_skill_frontmatter_validator,
    test_protocol_versions,
    test_openai_metadata,
    test_statistical_forensics_references_exist,
    test_examples_and_artifact_renderer,
    test_report_renderer_markdown_lite,
    test_report_renderer_source_links,
    test_report_renderer_markup_inside_links,
    test_report_renderer_identifier_edges,
    test_report_renderer_doi_address_with_query,
    test_report_renderer_link_with_brackets,
    test_report_renderer_stars_that_are_not_markup,
    test_report_renderer_escapes_every_field,
    test_report_renderer_drops_nul_characters,
    test_report_renderer_flag_keeps_line_breaks,
    test_report_renderer_keeps_template_words_in_text,
    test_helper_scripts,
    test_stats_calculator_t_critical_matches_tables,
    test_stats_calculator_small_study_interval,
    test_stats_calculator_equal_groups_interval,
    test_stats_calculator_large_study_interval,
    test_stats_calculator_individual_interval,
    test_stats_calculator_zero_sd,
    test_stats_calculator_extreme_sds,
    test_stats_calculator_refuses_impossible_inputs,
    test_stats_calculator_binary_known_answers,
    test_stats_calculator_clinical_threshold,
    test_stats_calculator_number_needed_to_treat,
    test_stats_calculator_zero_events,
    test_stats_calculator_grim_means,
    test_stats_calculator_grim_percent,
    test_stats_calculator_grimmer_sd,
    test_stats_calculator_bounded_sd,
    test_stats_calculator_overlap,
    test_stats_calculator_pcheck_known_answers,
    test_stats_calculator_pcheck_flags,
    test_stats_calculator_baseline,
    test_stats_calculator_datafile,
    test_stats_calculator_diagnostic_accuracy,
    test_planted_integrity_fixture,
    test_integrity_checks_documented,
    test_citation_validator_accepts_common_id_forms,
    test_citation_validator_rejects_bad_ids,
    test_citation_validator_reads_a_link_as_a_whole,
    test_citation_validator_unknown_pmid_fails,
    test_citation_validator_shows_paper_details,
    test_citation_validator_marks_retracted_pmid,
    test_citation_validator_marks_expression_of_concern,
    test_citation_validator_doi_details_and_retraction,
    test_citation_validator_crossref_error_body,
    test_citation_validator_crossref_record_of_another_doi,
    test_citation_validator_record_without_title,
    test_citation_validator_pubmed_record_of_another_pmid,
    test_citation_validator_unknown_doi_fails,
    test_citation_validator_doi_outside_crossref,
    test_citation_validator_no_answer_is_unverified,
    test_citation_validator_one_pubmed_request,
    test_citation_validator_pmcid,
    test_citation_validator_other_crossref_marks,
    test_citation_validator_says_when_nothing_was_looked_up,
    test_citation_validator_pmc_without_pubmed_link,
    test_image_generator_cli_offline,
    test_image_generator_fake_api,
    test_image_generator_keeps_existing_file,
    test_image_generator_file_appears_during_request,
    test_image_generator_broken_answer,
    test_paper_fetch_offline,
    test_paper_fetch_version_folder,
    test_paper_fetch_webp_figures,
    test_paper_fetch_pmid_without_doi,
    test_paper_fetch_certificate_retry,
    test_paper_fetch_import_needs_yes,
    test_paper_fetch_import_sends_no_file_name,
    test_paper_fetch_mount_guard,
    test_paper_fetch_file_names,
    test_paper_fetch_index_columns,
    test_paper_fetch_import_folder,
    test_paper_fetch_title_guard,
    test_paper_fetch_library_commands,
    test_paper_fetch_rebuild_keeps_an_unreadable_doi_tag,
    test_paper_fetch_sources_and_safety,
    test_paper_fetch_notice_pdf,
    test_paper_fetch_reads_retraction_marks,
    test_paper_fetch_prints_retraction_notice,
    test_paper_fetch_search_lists_retraction,
    test_paper_fetch_download_guards,
    test_paper_fetch_cut_download,
    test_paper_fetch_redirect_stays_on_the_web,
    test_consistency_checks_text,
    test_stats_calculator_documented_arguments,
    test_readme_names_reference_folders,
    test_forensics_compares_only_like_intervals,
    test_short_report_check_names_every_page_it_needs,
    test_short_report_carries_declared_interests,
    test_stats_calculator_diagnostic_explains_null_ratios,
    test_fixtures,
    test_iasella_golden_concepts,
    test_iasella_example_interval,
    test_research_critic_has_a_figure_check,
    test_figure_overlap_finds_a_crop_shown_again_at_another_magnification,
    test_figure_overlap_finds_a_mirrored_copy,
    test_figure_overlap_finds_a_copy_turned_90_degrees,
    test_figure_overlap_finds_a_copy_turned_90_degrees_and_mirrored,
    test_figure_overlap_finds_a_repeat_inside_one_picture,
    test_figure_overlap_stays_quiet_on_different_pictures_and_charts,
    test_figure_overlap_ignores_a_symmetric_object,
    test_figure_overlap_stays_quiet_on_two_different_tissue_edges,
    test_figure_overlap_finds_a_section_shown_again_on_an_empty_slide,
    test_figure_overlap_drops_parts_alike_only_in_coarse_shape,
    test_figure_overlap_scores_a_true_copy_near_one,
    test_figure_overlap_marks_graphics_apart_from_photos,
    test_figure_overlap_names_the_small_area_limit,
    test_figure_overlap_reads_a_pdf_and_names_pages,
    test_figure_overlap_says_when_no_picture_was_checked,
    test_figure_overlap_names_the_pages_of_skipped_pictures,
    test_figure_overlap_names_pictures_it_could_not_read,
    test_figure_overlap_tells_damaged_from_sound_pictures,
    test_stored_pictures_are_read_as_drawn,
    test_figure_check_names_what_was_not_compared,
    test_figure_overlap_memory_does_not_grow_with_each_picture,
    test_figure_overlap_text_lists_at_most_ten_candidates,
    test_figure_overlap_reads_a_pdf_with_pypdf_and_pillow,
    test_figure_overlap_finds_a_copied_blot_strip,
    test_figure_overlap_finds_a_blot_strip_repeated_inside_one_picture,
    test_figure_overlap_finds_a_brighter_resized_blot_strip,
    test_figure_overlap_finds_a_flipped_blot_strip,
    test_figure_overlap_stays_quiet_on_different_blot_strips,
    test_figure_overlap_finds_no_blot_strip_without_blots,
    test_figure_overlap_finds_a_copied_blot_on_white_paper,
    test_figure_overlap_finds_a_blot_stored_as_its_own_picture,
    test_figure_overlap_survives_a_very_large_figure_and_a_thin_strip,
    test_figure_overlap_keeps_swapped_blot_strips_apart,
    test_figure_overlap_reports_blot_strips_in_json_and_text,
    test_figure_overlap_names_the_blot_limits,
    test_pixel_check_calls_a_changed_copy_the_same_picture,
    test_pixel_check_calls_different_strips_different,
    test_pixel_check_finds_a_mirrored_copy_and_names_the_turn,
    test_pixel_check_finds_a_copy_turned_90_degrees,
    test_pixel_check_fits_a_copy_printed_narrower,
    test_pixel_check_does_not_call_a_faint_different_strip_the_same,
    test_pixel_check_says_unsure_on_a_faint_part,
    test_pixel_check_says_unsure_on_a_part_without_detail,
    test_pixel_check_cli_reads_picture_files_and_saves_the_difference,
    test_pixel_check_cli_names_the_turn_from_first_to_second,
    test_pixel_check_reads_a_picture_stored_in_a_pdf,
    test_pixel_check_says_when_a_stored_picture_is_damaged,
    test_a_picture_that_is_not_read_as_drawn_is_never_same_or_different,
    test_figure_overlap_names_pictures_without_enough_detail,
    test_figure_overlap_reads_what_the_page_draws,
    test_figure_overlap_notes_a_reused_picture_only_where_it_is_drawn,
    test_a_mask_of_another_shape_needs_little_memory,
    test_pixel_check_shows_no_copy_in_words_unless_the_word_is_same,
    test_pixel_check_refuses_a_box_outside_the_picture,
    test_a_very_thin_picture_does_not_stop_the_search,
    test_pixel_check_keeps_the_grey_scale_of_a_file,
    test_pixel_check_sees_transparent_parts_as_white,
    test_pixel_check_says_when_no_difference_picture_was_saved,
    test_the_figure_check_hands_every_message_to_the_reader,
    test_figure_overlap_saves_a_very_small_picture_to_open_first,
    test_research_critic_says_what_to_do_when_pictures_come_back_as_text,
    test_figure_scripts_that_cannot_run_say_what_to_do_with_pictures,
    test_only_a_missing_library_is_a_reason_to_skip,
    test_research_critic_has_a_doubt_step,
    test_different_never_closes_a_case,
]


def main() -> int:
    failed = False
    for test in TESTS:
        try:
            test()
            print(f"OK: {test.__name__}")
        except Skip as why:
            print(f"SKIP: {test.__name__}: {why}")
        except Exception as exc:  # noqa: BLE001 - smoke test should report all failures clearly
            if missing_library(exc):
                print(f"SKIP: {test.__name__}: needs {missing_library(exc)} ({exc})")
                continue
            failed = True
            print(f"FAIL: {test.__name__}: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
