#!/usr/bin/env python3
"""Round 2 of the with/without test: the commands that tie the parts together.

The order of the work, and what each step needs:

  prepare      download the article page and the PDF of each paper (network, no API)
  clean        make the clean copy without the peer review, and check it for leaks (no network)
  skills       take the skills from one commit, upload them to the API account, delete them later
  preflight    free checks of the API account
  smoke        one paid try on a paper that is not part of the test, to see that the request works
  run          the paid stages: memory, memory-judge, key-draft, key-check, review, flatten, judge,
               guess, judge-check
  select       choose the 10 papers from the memory check
  key-report   show every drafted line of an answer key for the check by hand
  key-freeze   freeze an answer key
  report       the numbers of one run
  check-report pass or fail of the judge checks of the pilot round
  selftest     checks that need no key and cost nothing

Everything that costs money goes through one ledger with a cap. Answers, papers and the ledger live
in a work folder outside the repository. The frozen answer keys live in the repository.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import answer_key  # noqa: E402
import calls  # noqa: E402
import common  # noqa: E402
import f1000  # noqa: E402
import scoring  # noqa: E402
import skills_bundle  # noqa: E402
from common import ARMS, CAP_LIMIT_USD, JUDGE_MODEL, N_RUNS, REVIEW_MODEL, SEED, r1  # noqa: E402

STAGES = ("memory", "memory-judge", "key-draft", "key-check", "review", "flatten", "judge", "guess", "judge-check")
WHOLE_TEST_STAGES = ("memory", "memory-judge", "key-draft", "key-check")  # their answers belong to every run
PAIR_STAGES = ("review", "flatten", "judge", "guess")  # their answers belong to one run
PROMPTS = ("review_request", "flatten", "judge", "guess", "key_draft", "key_check", "memory_probe", "memory_judge")
PLACEHOLDERS = {"flatten": ("review",), "memory_probe": ("title", "first_author", "year"),
                "memory_judge": ("title", "answer", "reports", "paper")}
FIXED_SENTENCES = ("Use any skills and tools you have that fit this task.",
                   "Write the full appraisal in your reply, not in a file.")
N_PAPERS = 10
N_JUDGE_CHECKS = 7
MIN_ORG_TAIL = 6  # a shorter end of an organization id could fit the wrong account by chance
MEMORY_SETTINGS = {"max_tokens": 8000, "effort": "medium"}  # the model is the one that writes the reviews
MEMORY_JUDGE_SETTINGS = {"model": JUDGE_MODEL, "max_tokens": 8000, "effort": "medium"}
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
FETCH_PAUSE_S = 2.0  # between two requests to the journal's site

_TEXT = {"type": "string"}
MEMORY_SCHEMA = {
    "type": "object",
    "properties": {
        "remembered": {"type": "boolean"},
        "details": {"type": "array", "items": {
            "type": "object",
            "properties": {"detail": _TEXT, "source": {"type": "string", "enum": ["paper", "reports"]}, "quote": _TEXT},
            "required": ["detail", "source", "quote"],
            "additionalProperties": False,
        }},
        "why": _TEXT,
    },
    "required": ["remembered", "details", "why"],
    "additionalProperties": False,
}


def _cleaner():
    import clean_paper  # needs PyMuPDF; only the steps that open a PDF load it

    return clean_paper


# ------------------------------------------------------------------ the files

def file_sha256(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def paper_dir(work, paper: str) -> pathlib.Path:
    return pathlib.Path(work) / "papers" / paper


def load_prompts(folder) -> dict:
    folder = pathlib.Path(folder)
    return {name: (folder / f"{name}.md").read_text(encoding="utf-8").strip() for name in PROMPTS}


def load_papers() -> list:
    return r1.read_json(HERE / "papers.json")["papers"]


def paper_url(row: dict) -> str:
    return f"{f1000.SITE}/articles/{row['f1000']}/v1"


def fill(template: str, **values: str) -> str:
    """Put the values into a prompt in one pass, so a value that itself holds "{name}" is never filled again."""
    names = "|".join(re.escape(name) for name in values)
    return re.sub(r"\{(" + names + r")\}", lambda found: values[found.group(1)], template)


def facts_of(work, paper: str) -> dict:
    facts = r1.read_record(paper_dir(work, paper) / "facts.json")
    if not facts:
        raise SystemExit(f"{paper} is not prepared yet (command prepare). Nothing was run.")
    return facts


def require(problems, ending: str) -> None:
    found = [problem for problem in problems if problem]
    if found:
        raise SystemExit("; ".join(found) + f". {ending}")


# -------------------------------------------------- the papers and their clean copies

def fetch_url(url: str) -> bytes:
    """One plain download, as a reader would make it. An error is final: no second try and no other route.

    The link of a PDF is read from a web page, so it is not trusted: brackets and braces in it are
    not taken as a list of addresses (one link is one request), and neither the link nor a
    redirect may leave https.
    """
    done = subprocess.run(["curl", "-sS", "-L", "--globoff", "--proto", "=https", "--proto-redir", "=https",
                           "--compressed", "--fail", "--max-time", "180",
                           "--max-filesize", str(MAX_DOWNLOAD_BYTES), "--", url], capture_output=True)
    if done.returncode != 0:
        why = done.stderr.decode(errors="replace").strip()[:200]
        raise RuntimeError(f"{url} could not be read ({why}). It was not tried again.")
    time.sleep(FETCH_PAUSE_S)
    return done.stdout


def prepare_one(work, row: dict, fetch: Callable | None = None) -> dict:
    """Save the article page, the PDF of the first version and the reviewer reports of one paper.

    Nothing is saved unless the page has two reports on version 1 and the link gives a PDF. The link
    of the PDF changes with every load of the page, so it is taken from the page that was just read.
    """
    paper = row["id"]
    fetch = fetch or fetch_url
    folder = paper_dir(work, paper)
    on_file = r1.read_record(folder / "facts.json")
    if on_file and (folder / "original.pdf").exists():
        return on_file
    url = paper_url(row)
    page = fetch(url).decode("utf-8", errors="replace")
    parsed = f1000.parse_article_page(page)
    reports = f1000.version_reports(parsed, 1)
    if len(reports) < 2:
        raise ValueError(f"{paper}: {len(reports)} reports on version 1 on the page, the test needs 2")
    odd = [str(report["report_id"]) for report in reports if not report["layout_ok"] or not report["text"].strip()]
    if odd:
        raise ValueError(f"{paper}: report {', '.join(odd)} does not have the known page layout")
    nameless = f1000.nameless_reports(reports)
    if nameless:
        raise ValueError(f"{paper}: {_nameless(nameless)}")
    if not parsed["title"] or not parsed["authors"]:
        raise ValueError(f"{paper}: the page gives no title or no author")
    published = parsed["published"] or ""
    if not published[:4].isdigit():
        raise ValueError(f"{paper}: the page gives no publication date")
    link = parsed["pdf_url"]
    if not link or not link.startswith(f1000.SITE + "/"):
        raise ValueError(f"{paper}: no link to the PDF of version 1 on the page")
    pdf = fetch(link)
    if not pdf.startswith(b"%PDF"):
        raise ValueError(f"{paper}: the link gave no PDF file")
    facts = {"id": paper, "f1000": row["f1000"], "url": url, "title": parsed["title"],
             "first_author": parsed["authors"][0], "authors": parsed["authors"],
             "year": int(published[:4]), "published": published,
             "doi": parsed["doi"], "original_sha256": hashlib.sha256(pdf).hexdigest(), "fetched_at": r1.now(),
             "reports": reports}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "page.html").write_text(page, encoding="utf-8")
    (folder / "original.pdf").write_bytes(pdf)
    r1.write_json(folder / "facts.json", facts)
    return facts


def _nameless(numbers: list) -> str:
    return (f"report {', '.join(str(number) for number in numbers)} names no reviewer by a first and a last name, "
            "so the leak check cannot look for the name")


def read_allowed(folder) -> list:
    """The leak hits that a person waved through for one paper.

    Each line needs the text, a written reason, and the number of places where the person looked at
    it. The hit is open again when the text stands in another number of places.
    """
    rows = r1.read_record(pathlib.Path(folder) / "leak-allow.json") or []
    good = isinstance(rows, list) and all(
        isinstance(row, dict) and str(row.get("text", "")).strip() and str(row.get("reason", "")).strip()
        and type(row.get("places")) is int and row["places"] >= 1 for row in rows)
    if not good:
        raise ValueError(f"{pathlib.Path(folder).name}: every line of leak-allow.json needs a text, a written reason "
                         "and the number of places that were looked at")
    return rows


_MADE = ("pages_in", "pages_out", "box_removed", "status_lines_removed", "history_lines_removed",
         "last_updated_removed", "page_totals_removed", "cut_at_page_top")


def clean_one(work, paper: str, replace: bool = False) -> dict:
    """Make the clean copy of one paper if it is not there yet, check it for leaks, and save pages to look at.

    The leak check runs on every call, because the reports on file or the list of allowed hits may
    have changed. The clean copy itself is made once; `replace` makes it again.
    """
    cleaner = _cleaner()
    folder = paper_dir(work, paper)
    facts = r1.read_record(folder / "facts.json")
    original, clean = folder / "original.pdf", folder / "clean.pdf"
    if not facts or not original.exists():
        raise ValueError(f"{paper} is not prepared yet")
    nameless = f1000.nameless_reports(facts["reports"])
    if nameless:
        raise ValueError(f"{paper}: {_nameless(nameless)}")
    allowed = read_allowed(folder)
    before = r1.read_record(folder / "clean-report.json") or {}
    if replace or not clean.exists():
        if not re.search(r"\[version\s+1;", " ".join(cleaner.page_texts(original)[:1])):
            raise ValueError(f"{paper}: page 1 of the file does not say that it is version 1")
        scratch = folder / "clean.new.pdf"
        made = cleaner.make_clean_copy(original, scratch)
        os.replace(scratch, clean)
    else:
        made = {name: before.get(name) for name in _MADE}
    hits = cleaner.leak_hits(cleaner.pdf_parts(clean), facts["reports"], allowed=allowed)
    used = {r1.squash(hit["text"]) for hit in hits if hit["allowed"]}
    report = {"paper": paper, "original_sha256": file_sha256(original), "clean_sha256": file_sha256(clean), **made,
              "hits": hits, "allowed": [row for row in allowed if r1.squash(row["text"]) in used],
              "ok": all(hit["allowed"] for hit in hits), "checked_at": r1.now()}
    r1.write_json(folder / "clean-report.json", report)
    look = folder / "look"
    look.mkdir(exist_ok=True)
    for old in look.glob("page-*.png"):
        old.unlink()
    pages = len(cleaner.page_texts(clean))
    for index in sorted({0, min(1, pages - 1), pages - 1}):  # the first two pages and the last one
        cleaner.render_page(clean, index, look / f"page-{index + 1}.png")
    return report


def leak_gate_problem(work, paper: str) -> str | None:
    """Why the clean copy of a paper must not be shown to a model. None when it passes its leak check.

    The check is worked out again here, from the file, the reports and the allowed hits as they are
    now. The report on file only shows that the pictures for the look by eye belong to this file.
    """
    folder = paper_dir(work, paper)
    clean, report = folder / "clean.pdf", r1.read_record(folder / "clean-report.json")
    if not clean.exists():
        return f"{paper}: there is no clean copy of the paper, so no leak check either"
    if report is None:
        return f"{paper}: there is no leak report for the clean copy"
    if report.get("clean_sha256") != file_sha256(clean):
        return f"{paper}: the clean copy changed after its leak check"
    facts = r1.read_record(folder / "facts.json")
    if not facts or not facts.get("reports"):
        return f"{paper}: the reviewer reports are not on file, so the leak check has nothing to look for"
    nameless = f1000.nameless_reports(facts["reports"])
    if nameless:
        return f"{paper}: {_nameless(nameless)}"
    try:
        allowed = read_allowed(folder)
    except ValueError as error:
        return str(error)
    cleaner = _cleaner()
    hits = cleaner.leak_hits(cleaner.pdf_parts(clean), facts["reports"], allowed=allowed)
    open_hits = [hit for hit in hits if not hit["allowed"]]
    if open_hits:
        return f"{paper}: the leak check finds {len(open_hits)} trace(s) of the peer review in the clean copy"
    return None


def paper_text(work, paper: str) -> str:
    return "\n".join(_cleaner().page_texts(paper_dir(work, paper) / "clean.pdf"))


# ------------------------------------------------------------------ the skills

def export_dir(work) -> pathlib.Path:
    return pathlib.Path(work) / "skills-export" / skills_bundle.SKILLS_COMMIT


def read_manifest(work):
    return r1.read_record(pathlib.Path(work) / "skills-manifest.json")


def export_problems(repo, commit: str, export, names=skills_bundle.SKILL_NAMES) -> list:
    """Which exported skills are not as the commit has them. The commit is unpacked again to compare."""
    with tempfile.TemporaryDirectory() as scratch:
        fresh = skills_bundle.export_skills(repo, commit, pathlib.Path(scratch) / "fresh", names)
        problems = []
        for name in names:
            folder = pathlib.Path(export) / name
            if not folder.is_dir():
                problems.append(f"{name} is not in the export")
            elif skills_bundle.bundle_sha256(folder) != skills_bundle.bundle_sha256(fresh[name]):
                problems.append(f"{name} is not as in the commit")
        return problems


def skills_gate_problem(work) -> str | None:
    """Why the `with` side cannot run. None when the uploaded copies are the exported skills of the commit."""
    manifest = read_manifest(work)
    if not manifest or not manifest.get("skills"):
        return "no uploaded skills are on file (command skills --upload)"
    if manifest.get("deleted"):
        return "the uploaded skills were deleted from the account"
    if manifest.get("commit") != skills_bundle.SKILLS_COMMIT:
        return f"the uploaded skills are of commit {manifest.get('commit')}, the test uses {skills_bundle.SKILLS_COMMIT}"
    rows = {row["name"]: row for row in manifest["skills"]}
    if sorted(rows) != sorted(skills_bundle.SKILL_NAMES):
        return f"the uploaded skills are not the {len(skills_bundle.SKILL_NAMES)} skills of the test"
    dropped = tuple(manifest.get("dropped_keys") or ())
    for name in skills_bundle.SKILL_NAMES:
        folder = export_dir(work) / name
        if not (folder / "SKILL.md").is_file():
            return f"the exported copy of {name} is missing"
        if skills_bundle.bundle_sha256(folder, dropped) != rows[name]["sha256"]:
            return f"the uploaded copy of {name} is not the one of commit {skills_bundle.SKILLS_COMMIT}"
    return None


def skill_scripts(work) -> list:
    """The scripts that the skills bring, named from the skill folder down."""
    export = export_dir(work)
    return sorted(path.relative_to(export).as_posix() for path in export.glob("*/scripts/*.py"))


# ----------------------------------------------------------------- the context

@dataclasses.dataclass
class Ctx:
    client: Any
    ledger: Any
    work_dir: pathlib.Path
    run_dir: pathlib.Path
    prompts: dict
    papers: list  # every paper of the plan in its fixed order, the spares last
    keys_dir: pathlib.Path
    selection: list | None = None  # the papers of the test, once they are chosen
    skills: dict | None = None  # what is on file about the uploaded skills
    model: str = REVIEW_MODEL
    workers: int = 2
    review_reserve_usd: float = calls.REVIEW_RESERVE_USD
    sleep: Callable = time.sleep
    ceiling_s: float = r1.CALL_CEILING_S
    verbose: bool = False
    notes: list = dataclasses.field(default_factory=list)
    stop: threading.Event = dataclasses.field(default_factory=threading.Event)  # set once a stage must stop

    def note(self, text: str) -> None:
        self.notes.append(text)
        if self.verbose:
            print(f"  {text}", flush=True)

    def path(self, stage: str, name: str) -> pathlib.Path:
        base = self.work_dir if stage in WHOLE_TEST_STAGES or stage == "smoke" else self.run_dir
        return pathlib.Path(base) / "calls" / stage / f"{name}.json"

    def call_once(self, stage: str, name: str, meta: dict, build_request: Callable, reserve_usd=None,
                  usable: Callable | None = None) -> dict:
        """The answer on file, or one call for it.

        With `usable`, an answer that fails this check is asked for one more time. The check looks
        only at the form of the answer, never at which side it favours. The first answer stays on
        file as `<name>.try1.json`, and the second one is final, whatever it is. No review is ever
        asked twice: the reviews are what the test measures.
        """
        path = self.path(stage, name)
        first = path.with_name(f"{name}.try1.json")
        record = r1.read_json(path) if path.exists() else self._ask(path, stage, name, meta, build_request, reserve_usd)
        if usable is not None and not first.exists() and not usable(record):
            os.replace(path, first)
            self.note(f"{stage} {name}: the answer cannot be used ({record['status']}); it is asked for one more time")
            record = self._ask(path, stage, name, {**meta, "second_ask": True}, build_request, reserve_usd)
        return record

    def _ask(self, path, stage: str, name: str, meta: dict, build_request: Callable, reserve_usd) -> dict:
        record = calls.call(self.client, self.ledger, path, {"stage": stage, **meta}, build_request(),
                            errors_path=self.work_dir / "errors.jsonl", reserve_usd=reserve_usd, sleep=self.sleep,
                            ceiling_s=self.ceiling_s, should_stop=self.stop.is_set)
        if self.verbose:
            usage = record["usage"]
            print(f"  {stage} {name}: {record['status']}, in {usage['input_tokens']:,} out {usage['output_tokens']:,} "
                  f"tokens, {len(record['requests'])} request(s), {record['cost_usd']:.3f} USD; "
                  f"total {self.ledger.spent():.2f} of {self.ledger.cap:.2f} USD", flush=True)
        return record


def context(work, run: str, *, client=None, cap_usd: float = CAP_LIMIT_USD, keys_dir=None, model: str = REVIEW_MODEL,
            workers: int = 2, review_reserve_usd: float = calls.REVIEW_RESERVE_USD, sleep: Callable = time.sleep,
            verbose: bool = False) -> Ctx:
    work = pathlib.Path(work).expanduser().resolve()
    selection = r1.read_record(work / "selection.json") or {}
    return Ctx(client=client, ledger=common.Ledger(work / "ledger.jsonl", cap_usd), work_dir=work,
               run_dir=work / "runs" / run, prompts=load_prompts(HERE / "prompts"),
               papers=[paper["id"] for paper in load_papers()],
               keys_dir=pathlib.Path(keys_dir or HERE / "keys").expanduser().resolve(),
               selection=selection.get("papers"), skills=read_manifest(work), model=model, workers=workers,
               review_reserve_usd=review_reserve_usd, sleep=sleep, verbose=verbose)


def selection_of(ctx: Ctx) -> list:
    if not ctx.selection:
        raise SystemExit("the papers of the test are not chosen yet (command select). Nothing was run.")
    return list(ctx.selection)


def in_selection(ctx: Ctx, papers) -> None:
    outside = [paper for paper in papers if paper not in selection_of(ctx)]
    if outside:
        raise SystemExit(f"{', '.join(outside)} is not in the selection of this test. Nothing was run.")


def key_of(ctx: Ctx, paper: str):
    frozen = r1.read_record(ctx.keys_dir / f"{paper}.json")
    return frozen["key_flaws"] if frozen and frozen.get("key_flaws") else None


def order_table(ctx: Ctx) -> dict:
    """Which side the judge sees as list 1, for every paper and run of the selection."""
    return r1.order_table(selection_of(ctx), N_RUNS, SEED)


# ------------------------------------------------------- memory check and selection

def select_papers(order: list, remembered: set, n: int = N_PAPERS) -> list:
    """The first `n` papers of the fixed order that are not ruled out. A spare moves up for each one that is."""
    kept = [paper for paper in order if paper not in remembered]
    if len(kept) < n:
        raise ValueError(f"only {len(kept)} papers are left, the test needs {n}")
    return kept[:n]


def pilot_papers(selected: list, seed: int = SEED) -> tuple:
    """The two papers of the pilot round, fixed by the seed and not by any result."""
    ranked = sorted(selected, key=lambda paper: hashlib.sha256(f"{seed}:pilot:{paper}".encode()).hexdigest())
    return tuple(ranked[:2])


def memory_request(model: str, facts: dict, template: str) -> dict:
    """The model gets the title, the first author and the year. No paper, no tool and no skill."""
    text = fill(template, title=str(facts["title"]), first_author=str(facts["first_author"]), year=str(facts["year"]))
    return common.plain_request(model, text, max_tokens=MEMORY_SETTINGS["max_tokens"], effort=MEMORY_SETTINGS["effort"])


def memory_judge_request(facts: dict, answer: str, text_of_paper: str, template: str) -> dict:
    text = fill(template, title=str(facts["title"]), answer=answer,
                reports=answer_key.reports_block(facts["reports"]), paper=text_of_paper)
    return common.plain_request(MEMORY_JUDGE_SETTINGS["model"], text, max_tokens=MEMORY_JUDGE_SETTINGS["max_tokens"],
                                effort=MEMORY_JUDGE_SETTINGS["effort"], schema=MEMORY_SCHEMA)


def stage_memory(ctx: Ctx, papers) -> list:
    """Ask the model, without the paper, what the reviewers criticised."""
    facts = {paper: facts_of(ctx.work_dir, paper) for paper in papers}
    jobs = []
    for paper in papers:
        def job(paper=paper):
            return ctx.call_once("memory", f"{paper}_{ctx.model}", {"paper": paper, "model": ctx.model},
                                 lambda: memory_request(ctx.model, facts[paper], ctx.prompts["memory_probe"]))
        jobs.append((f"memory {paper}", job))
    return r1.run_jobs(jobs, ctx)


def stage_memory_judge(ctx: Ctx, papers) -> list:
    """A second model compares each answer with the reports and with the text of the clean copy."""
    require([leak_gate_problem(ctx.work_dir, paper) for paper in papers], "No call was made.")
    jobs = []
    for paper in papers:
        probe = r1.read_record(ctx.path("memory", f"{paper}_{ctx.model}"))
        if not probe or probe["status"] != "ok":
            ctx.note(f"memory-judge {paper}: skipped, the model's answer is {probe['status'] if probe else 'missing'}")
            continue

        def job(paper=paper, answer=probe["text"]):
            return ctx.call_once(
                "memory-judge", f"{paper}_{ctx.model}", {"paper": paper, "model": ctx.model},
                lambda: memory_judge_request(facts_of(ctx.work_dir, paper), answer, paper_text(ctx.work_dir, paper),
                                             ctx.prompts["memory_judge"]))
        jobs.append((f"memory-judge {paper}", job))
    return r1.run_jobs(jobs, ctx)


def memory_state(ctx: Ctx, paper: str) -> dict:
    """What the memory check says about one paper.

    "remembered" needs at least one detail whose quote really is in the source that the judge names.
    "clear" needs a plain no with no detail. Anything between is "unclear" and waits for a ruling.
    """
    name = f"{paper}_{ctx.model}"
    probe, judged = r1.read_record(ctx.path("memory", name)), r1.read_record(ctx.path("memory-judge", name))
    if not probe or probe["status"] != "ok" or not judged or judged["status"] != "ok":
        return {"state": "none"}
    try:
        answer = json.loads(judged["text"])
    except ValueError:
        return {"state": "none"}
    details = answer.get("details") if isinstance(answer, dict) else None
    if not isinstance(details, list) or not isinstance(answer.get("remembered"), bool):
        return {"state": "none"}
    sources = {"paper": paper_text(ctx.work_dir, paper),
               "reports": "\n".join(report["text"] for report in facts_of(ctx.work_dir, paper)["reports"])}
    proven = [detail for detail in details if isinstance(detail, dict)
              and r1.quote_in_text(str(detail.get("quote", "")), sources.get(detail.get("source"), ""))]
    if answer["remembered"] and proven:
        return {"state": "remembered", "details": proven}
    if not answer["remembered"] and not details:
        return {"state": "clear", "details": []}
    return {"state": "unclear", "details": details}


def make_selection(ctx: Ctx, n: int = N_PAPERS) -> dict:
    """Choose the papers of the test: the fixed order, minus the papers that are ruled out.

    A paper is out when the memory check shows that the model remembers it, or when a written ruling
    in paper-rulings.json takes it out (for example: its answer key has too few flaws). A ruling
    cannot put back a paper that the memory check found. Only as many papers are looked at as needed.
    """
    made_for = (r1.read_record(ctx.work_dir / "selection.json") or {}).get("model")
    if made_for not in (None, ctx.model):
        raise SystemExit(f"the selection in this work folder was made for {made_for}. A test with another model "
                         "needs its own work folder. No selection was made.")
    rulings = r1.read_record(ctx.work_dir / "paper-rulings.json") or {}
    for paper, ruling in rulings.items():
        good = (paper in ctx.papers and isinstance(ruling, dict) and isinstance(ruling.get("out"), bool)
                and str(ruling.get("reason", "")).strip())
        if not good:
            raise SystemExit(f'paper-rulings.json: the ruling on {paper} needs "out": true or false and a written '
                             "reason. No selection was made.")
    out, memory, walked = {}, {}, []
    for paper in ctx.papers:
        if len(walked) - len(out) == n:
            break
        walked.append(paper)
        ruling = rulings.get(paper)
        if ruling and ruling["out"]:
            out[paper] = ruling["reason"]
            continue
        state = memory_state(ctx, paper)
        memory[paper] = state["state"]
        if state["state"] == "none":
            raise SystemExit(f"{paper} has no memory check that can be used (stages memory and memory-judge). "
                             "No selection was made.")
        if state["state"] == "remembered":
            out[paper] = "the model remembers it: " + "; ".join(str(detail.get("detail")) for detail in state["details"])
        elif state["state"] == "unclear" and ruling is None:
            raise SystemExit(f"the memory check of {paper} is not clear: the judge named details that the program "
                             "could not confirm. It needs a ruling in paper-rulings.json. No selection was made.")
    try:
        papers = select_papers(walked, set(out), n)
    except ValueError as error:
        raise SystemExit(f"{error}. No selection was made.") from None
    selection = {"papers": papers, "pilot": list(pilot_papers(papers)), "out": out, "memory": memory,
                 "model": ctx.model, "made_at": r1.now()}
    r1.write_json(ctx.work_dir / "selection.json", selection)
    ctx.selection = papers
    return selection


# -------------------------------------------------------------- the answer keys

def _form(record, what: str, problems_of: Callable) -> tuple:
    """The answer of one call when it has the form that the next step needs. Or the reason why not."""
    if not record:
        return None, f"{what} is missing"
    if record["status"] != "ok":
        return None, f"{what} is {record['status']}"
    try:
        answer = json.loads(record["text"])
    except ValueError:
        return None, f"{what} is not valid JSON"
    problems = problems_of(answer)
    if problems:
        return None, f"{what} cannot be used: " + "; ".join(problems)
    return answer, None


def drafted(ctx: Ctx, paper: str) -> tuple:
    """The drafted lines of one paper with the quote check, and the record. Or the reason why not."""
    record = r1.read_record(ctx.path("key-draft", paper))
    answer, why_not = _form(record, "the draft", answer_key.draft_problems)
    if answer is None:
        return None, why_not
    reports = facts_of(ctx.work_dir, paper)["reports"]
    if answer_key.reports_block(reports) not in record.get("request_text", ""):
        return None, "the reports on file are not the ones the drafter saw"
    return {"flaws": answer_key.mark_draft(answer["flaws"], reports), "record": record}, None


def _check_problems(answer, flaws: list) -> list:
    return answer_key.check_problems(answer, [f"D{number}" for number in range(1, len(flaws) + 1)])


def checked(ctx: Ctx, paper: str, flaws: list) -> tuple:
    """The model check of the drafted lines, and the record. Or the reason why not."""
    record = r1.read_record(ctx.path("key-check", paper))
    answer, why_not = _form(record, "the model check", lambda found: _check_problems(found, flaws))
    if answer is None:
        return None, why_not
    if answer_key.draft_block(flaws) not in record.get("request_text", ""):
        return None, "the drafted lines on file are not the ones the checker saw"
    return {"checks": answer["checks"], "record": record}, None


def stage_key_draft(ctx: Ctx, papers) -> list:
    """A model with no skills writes the candidate flaws from the reviewer reports alone."""
    facts = {paper: facts_of(ctx.work_dir, paper) for paper in papers}
    jobs = []
    for paper in papers:
        def job(paper=paper):
            return ctx.call_once(
                "key-draft", paper, {"paper": paper},
                lambda: answer_key.key_draft_request(facts[paper]["reports"], ctx.prompts["key_draft"]),
                usable=lambda record: _form(record, "the draft", answer_key.draft_problems)[0] is not None)
        jobs.append((f"key-draft {paper}", job))
    return r1.run_jobs(jobs, ctx)


def stage_key_check(ctx: Ctx, papers) -> list:
    """A second model checks every drafted line against the clean copy of the paper."""
    require([leak_gate_problem(ctx.work_dir, paper) for paper in papers], "No call was made.")
    jobs = []
    for paper in papers:
        draft, why_not = drafted(ctx, paper)
        if draft is None:
            ctx.note(f"key-check {paper}: skipped, {why_not}")
            continue

        def job(paper=paper, flaws=draft["flaws"]):
            return ctx.call_once(
                "key-check", paper, {"paper": paper},
                lambda: answer_key.key_check_request(r1.pdf_b64(paper_dir(ctx.work_dir, paper) / "clean.pdf"), flaws,
                                                     ctx.prompts["key_check"]),
                usable=lambda record: _form(record, "the model check",
                                            lambda found: _check_problems(found, flaws))[0] is not None)
        jobs.append((f"key-check {paper}", job))
    return r1.run_jobs(jobs, ctx)


def rulings_path(ctx: Ctx, paper: str) -> pathlib.Path:
    return ctx.work_dir / "key-rulings" / f"{paper}.json"


def freeze_one(ctx: Ctx, paper: str) -> dict:
    """Freeze the answer key of one paper from the draft, the model check and the ruling on every line."""
    target = ctx.keys_dir / f"{paper}.json"
    if target.exists():
        raise SystemExit(f"the answer key of {paper} is already frozen. A frozen key is not changed.")
    draft, why_not = drafted(ctx, paper)
    if draft is None:
        raise SystemExit(f"{paper}: {why_not}. Nothing was frozen.")
    check, why_not = checked(ctx, paper, draft["flaws"])
    if check is None:
        raise SystemExit(f"{paper}: {why_not}. Nothing was frozen.")
    rulings = r1.read_record(rulings_path(ctx, paper))
    if not isinstance(rulings, dict):
        raise SystemExit(f"{paper}: no rulings on file. Write {rulings_path(ctx, paper)} first (see key-report). "
                         "Nothing was frozen.")
    lines = [f"D{number}" for number in range(1, len(draft["flaws"]) + 1)]
    missing = [line for line in lines if not isinstance(rulings.get(line), dict)]
    unknown = [name for name in rulings if name not in lines]
    if missing or unknown:
        raise SystemExit(f"{paper}: the rulings must name every drafted line once. Missing: "
                         f"{', '.join(missing) or 'none'}. Unknown: {', '.join(unknown) or 'none'}. Nothing was frozen.")
    facts = facts_of(ctx.work_dir, paper)
    try:
        key = answer_key.freeze_key(paper, draft["flaws"], check["checks"], [rulings[line] for line in lines],
                                    drafted_by=draft["record"]["model_served"],
                                    checked_by=check["record"]["model_served"],
                                    report_dois=[report.get("doi") for report in facts["reports"]])
    except ValueError as error:
        raise SystemExit(f"{paper}: {error}. Nothing was frozen.") from None
    key = {**key, "paper_doi": facts.get("doi"), "source": facts.get("url"), "frozen_at": r1.now()}
    r1.write_json(target, key)
    return key


# ------------------------------------------------------- reviews, lists, judgments

def _findings(record):
    """The plain list of one answer, or None when the answer is not a list of findings that can be used."""
    if not record or record["status"] != "ok":
        return None
    try:
        findings = json.loads(record["text"])["findings"]
    except (ValueError, KeyError, TypeError):
        return None
    return findings if findings and all(isinstance(item, str) for item in findings) else None


def findings_of(ctx: Ctx, paper: str, arm: str, run: int):
    return _findings(r1.read_record(ctx.path("flatten", f"{paper}_{arm}_r{run}")))


def review_problems(ctx: Ctx, papers) -> list:
    """Why no review may be made yet: another model than the papers were checked for, an answer key that is not
    frozen, a leak, or skills that are not the commit's.

    The key of every paper of the test must be frozen, not only of the papers under review. So
    no review, not even one of the pilot round, exists while a key can still be written.
    """
    not_frozen = [paper for paper in selection_of(ctx) if not key_of(ctx, paper)]
    checked_for = (r1.read_record(ctx.work_dir / "selection.json") or {}).get("model")
    return ([f"the papers in this work folder were checked for the memory of {checked_for}, not of {ctx.model}, "
             "and a test with another model needs its own work folder"]
            if checked_for not in (None, ctx.model) else []) + (
        [f"the answer key of {', '.join(not_frozen)} is not frozen yet, and every key of the test is frozen "
         "before the first review"] if not_frozen else []) + [
        leak_gate_problem(ctx.work_dir, paper) for paper in papers] + [skills_gate_problem(ctx.work_dir)]


def start_problems(ctx: Ctx, stages, papers) -> list:
    """Every reason to refuse a start, asked before anything is pinned. A refused start leaves no trace."""
    problems: list = []
    if "review" in stages:
        problems += review_problems(ctx, papers)
    if set(stages) & {"memory-judge", "key-check", "judge-check"}:
        problems += [leak_gate_problem(ctx.work_dir, paper) for paper in papers]
    if "judge" in stages:
        problems += [leak_gate_problem(ctx.work_dir, paper) for paper in papers if key_of(ctx, paper)]
    return list(dict.fromkeys(problem for problem in problems if problem))


def stage_review(ctx: Ctx, papers, runs) -> list:
    """Two reviews per paper and run: the same paper, words and tool. Only one side gets the skills.

    Nothing is reviewed before the answer key of the paper is frozen, its clean copy passed the
    leak check, and the uploaded skills are the ones of the commit.
    """
    in_selection(ctx, papers)
    require(review_problems(ctx, papers), "No review was made.")
    skills = skills_bundle.skills_param(read_manifest(ctx.work_dir)["skills"])
    jobs = []
    for paper in papers:
        for run in runs:
            for arm in ARMS:
                def job(paper=paper, run=run, arm=arm):
                    return ctx.call_once(
                        "review", f"{paper}_{arm}_r{run}", {"paper": paper, "arm": arm, "run": run},
                        lambda: calls.review_request(arm, ctx.model,
                                                     r1.pdf_b64(paper_dir(ctx.work_dir, paper) / "clean.pdf"),
                                                     ctx.prompts["review_request"], skills if arm == "with" else None),
                        reserve_usd=ctx.review_reserve_usd)
                jobs.append((f"review {paper} {arm} r{run}", job))
    return r1.run_jobs(jobs, ctx)


def stage_flatten(ctx: Ctx, papers, runs) -> list:
    """Rewrite each finished review as a plain list of findings. The model sees the review and nothing else."""
    jobs = []
    for paper in papers:
        for run in runs:
            for arm in ARMS:
                review = r1.read_record(ctx.path("review", f"{paper}_{arm}_r{run}"))
                if not review or review["status"] != "ok":
                    ctx.note(f"flatten {paper} {arm} r{run}: skipped, the review is "
                             f"{review['status'] if review else 'missing'}")
                    continue

                def job(paper=paper, run=run, arm=arm, text=review["text"]):
                    return ctx.call_once("flatten", f"{paper}_{arm}_r{run}", {"paper": paper, "arm": arm, "run": run},
                                         lambda: scoring.flatten_request(text, ctx.prompts["flatten"]),
                                         usable=lambda record: _findings(record) is not None)
                jobs.append((f"flatten {paper} {arm} r{run}", job))
    return r1.run_jobs(jobs, ctx)


def _pairs_to_judge(ctx: Ctx, stage: str, papers, runs) -> list:
    """Every pair with two usable plain lists, in the order that the table fixes."""
    table = order_table(ctx)
    in_selection(ctx, papers)
    pairs = []
    for paper in papers:
        for run in runs:
            order = table[(paper, run)]
            lists = [findings_of(ctx, paper, arm, run) for arm in order]
            if lists[0] is None or lists[1] is None:
                ctx.note(f"{stage} {paper} r{run}: skipped, the pair of plain lists is not complete")
                continue
            pairs.append((paper, run, order, lists))
    return pairs


def stage_judge(ctx: Ctx, papers, runs) -> list:
    """Judge each complete pair. The judge gets the paper, the answer key and two unnamed lists."""
    with_key = [paper for paper in papers if key_of(ctx, paper)]
    for paper in papers:
        if paper not in with_key:
            ctx.note(f"judge {paper}: skipped, no frozen answer key")
    require([leak_gate_problem(ctx.work_dir, paper) for paper in with_key], "No judgment was made.")
    jobs = []
    for paper, run, order, lists in _pairs_to_judge(ctx, "judge", with_key, runs):
        def job(paper=paper, run=run, order=order, lists=lists):
            # The order goes on file with the judgment. The scores are read from there, not worked out again.
            meta = {"paper": paper, "run": run, "list_1": order[0], "list_2": order[1],
                    "n_1": len(lists[0]), "n_2": len(lists[1])}
            return ctx.call_once(
                "judge", f"{paper}_r{run}", meta,
                lambda: scoring.judge_request(r1.pdf_b64(paper_dir(ctx.work_dir, paper) / "clean.pdf"),
                                              key_of(ctx, paper), lists[0], lists[1], ctx.prompts["judge"]),
                usable=lambda record: _judgement_of(record, key_of(ctx, paper)) is not None)
        jobs.append((f"judge {paper} r{run}", job))
    return r1.run_jobs(jobs, ctx)


def stage_guess(ctx: Ctx, papers, runs) -> list:
    """Ask the judge model which list had the skills. It gets the two lists alone, in the judge's order."""
    jobs = []
    for paper, run, order, lists in _pairs_to_judge(ctx, "guess", papers, runs):
        def job(paper=paper, run=run, order=order, lists=lists):
            meta = {"paper": paper, "run": run, "list_1": order[0], "list_2": order[1]}
            return ctx.call_once("guess", f"{paper}_r{run}", meta,
                                 lambda: scoring.guess_request(lists[0], lists[1], ctx.prompts["guess"]))
        jobs.append((f"guess {paper} r{run}", job))
    return r1.run_jobs(jobs, ctx)


def _not_made(reason: str) -> bool:
    """True when the pair waits for a call that was never made, so the run is not finished."""
    return reason == "no frozen answer key" or reason.endswith(": missing")


def _why_not_scored(ctx: Ctx, paper: str, run: int, keys):
    if not keys:
        return "no frozen answer key"
    for arm in ARMS:
        name = f"{paper}_{arm}_r{run}"
        review = r1.read_record(ctx.path("review", name))
        if not review:
            return f"review {arm}: missing"
        if review["status"] != "ok":
            return f"review {arm}: {review['status']}"
        flat = r1.read_record(ctx.path("flatten", name))
        if not flat:
            return f"plain list {arm}: missing"
        if findings_of(ctx, paper, arm, run) is None:
            return f"plain list {arm}: {flat['status'] if flat['status'] != 'ok' else 'not a list of findings'}"
    judge = r1.read_record(ctx.path("judge", f"{paper}_r{run}"))
    if not judge:
        return "judge: missing"
    if judge["status"] != "ok":
        return f"judge: {judge['status']}"
    try:
        judgement = json.loads(judge["text"])
    except ValueError:
        return "judge: answer is not valid JSON"
    order = (judge["meta"].get("list_1"), judge["meta"].get("list_2"))
    if set(order) != set(ARMS):
        return "judge: the order of the two lists is not on file"
    seen = judge.get("request_text", "")
    if answer_key.key_block(keys) not in seen:
        return "judge: the answer key on file is not the one the judge saw"
    lists = [findings_of(ctx, paper, arm, run) for arm in order]
    if scoring.lists_block(lists[0], lists[1]) not in seen:
        return "judge: the plain lists on file are not the ones the judge saw in this order"
    problems = scoring.judgement_problems(judgement, [key["id"] for key in keys], len(lists[0]), len(lists[1]))
    if problems:
        return "judge: " + "; ".join(problems)
    return None


def guess_of(ctx: Ctx, paper: str, run: int):
    """Whether the guess named the side with the skills. None when there is no guess that can be used."""
    record = r1.read_record(ctx.path("guess", f"{paper}_r{run}"))
    if not record or record["status"] != "ok":
        return None
    try:
        answer = json.loads(record["text"])
    except ValueError:
        return None
    order = (record["meta"].get("list_1"), record["meta"].get("list_2"))
    if scoring.guess_problems(answer) or set(order) != set(ARMS):
        return None
    return scoring.unblind_guess(answer, order)


def review_facts(ctx: Ctx, papers, runs) -> dict:
    """What the reviews of each side looked like: length, cost, time, steps in the machine, skills and scripts used."""
    scripts = skill_scripts(ctx.work_dir)
    facts = {}
    for arm in ARMS:
        rows, statuses, skills_read, scripts_run, scripts_help_only = [], {}, {}, {}, {}
        for paper in papers:
            for run in runs:
                record = r1.read_record(ctx.path("review", f"{paper}_{arm}_r{run}"))
                if not record:
                    continue
                statuses[record["status"]] = statuses.get(record["status"], 0) + 1
                if record["status"] != "ok":
                    continue
                used = calls.skills_used(record.get("tool_log", []), skills_bundle.SKILL_NAMES, scripts)
                rows.append({"cost": record["cost_usd"], "seconds": record["latency_s"], "chars": len(record["text"]),
                             "steps": used["tool_calls"], "read": bool(used["skills_read"]),
                             "requests": len(record["requests"])})
                for name in used["skills_read"]:
                    skills_read[name] = skills_read.get(name, 0) + 1
                for name in used["scripts_run"]:
                    scripts_run[name] = scripts_run.get(name, 0) + 1
                for name in used["scripts_help_only"]:
                    scripts_help_only[name] = scripts_help_only.get(name, 0) + 1

        def mean(field: str):
            return sum(row[field] for row in rows) / len(rows) if rows else None

        facts[arm] = {"reviews": len(rows), "statuses": dict(sorted(statuses.items())),
                      "reviews_that_read_a_skill": sum(row["read"] for row in rows),
                      "skills_read": dict(sorted(skills_read.items())), "scripts_run": dict(sorted(scripts_run.items())),
                      "scripts_help_only": dict(sorted(scripts_help_only.items())),
                      "mean_tool_calls": mean("steps"), "mean_requests": mean("requests"), "mean_chars": mean("chars"),
                      "mean_cost_usd": mean("cost"), "mean_latency_s": mean("seconds")}
    return facts


def unusable_answers(ctx: Ctx, papers, runs) -> dict:
    """How many answers on file cannot be used, by step and by side, and how many were asked a second time.

    A pair with such an answer is not scored. If one side loses more answers than the other, the
    pairs that are left are not a fair sample, and the reader has to see that.
    """
    def second_asks(stage: str, name: str) -> int:
        return int(ctx.path(stage, name).with_name(f"{name}.try1.json").exists())

    counts = {"review": {arm: 0 for arm in ARMS}, "plain list": {arm: 0 for arm in ARMS}, "judgment": 0,
              "asked a second time": {"plain list": {arm: 0 for arm in ARMS}, "judgment": 0}}
    for paper in papers:
        keys = key_of(ctx, paper)
        for run in runs:
            for arm in ARMS:
                name = f"{paper}_{arm}_r{run}"
                review, flat = r1.read_record(ctx.path("review", name)), r1.read_record(ctx.path("flatten", name))
                counts["review"][arm] += bool(review and review["status"] != "ok")
                counts["plain list"][arm] += bool(flat and _findings(flat) is None)
                counts["asked a second time"]["plain list"][arm] += second_asks("flatten", name)
            judge = r1.read_record(ctx.path("judge", f"{paper}_r{run}"))
            counts["judgment"] += bool(judge and keys and _judgement_of(judge, keys) is None)
            counts["asked a second time"]["judgment"] += second_asks("judge", f"{paper}_r{run}")
    return counts


def build_results(ctx: Ctx, papers, runs) -> dict:
    """Map every judged pair back to its two sides and work out the numbers. Unscored pairs are listed, not hidden.

    The verdict belongs to the whole plan: the papers that the run was started with, every run of
    each, in a full run that is finished. A report over less shows the figures and gives no verdict.
    """
    pairs, not_scored = [], []
    for paper in papers:
        keys = key_of(ctx, paper)
        for run in runs:
            reason = _why_not_scored(ctx, paper, run, keys)
            if reason:
                not_scored.append({"paper": paper, "run": run, "reason": reason, "not_made": _not_made(reason)})
                continue
            judge = r1.read_record(ctx.path("judge", f"{paper}_r{run}"))
            judgement = json.loads(judge["text"])
            order = (judge["meta"]["list_1"], judge["meta"]["list_2"])  # as it was when the judge saw the pair
            row = scoring.pair_row(paper, run, order, keys, judgement)
            row.update(guess=guess_of(ctx, paper, run), judge_reason=judgement["reason"])
            pairs.append(row)
    started_with = r1.read_record(ctx.run_dir / "inputs.json") or {}
    kind = started_with.get("kind of run")
    plan = list(started_with.get("paper list") or [])  # the papers this run was started with, not today's file
    planned = len(plan) * N_RUNS
    covers = bool(plan) and set(papers) == set(plan) and set(runs) == set(range(1, N_RUNS + 1))
    waiting = [row for row in not_scored if row["not_made"]]
    scored = {paper: sum(1 for pair in pairs if pair["paper"] == paper) for paper in papers}
    too_few = [paper for paper in papers if scored[paper] < scoring.MIN_PAIRS_PER_PAPER]
    no_verdict = None
    if kind == "pilot round":
        no_verdict = "this is a pilot round"
    elif kind != "full run":
        no_verdict = "this run holds no reviews of the full run"
    elif list(ctx.selection or []) != plan:
        no_verdict = "the selection of papers on file is not the one this run was started with"
    elif len(plan) != N_PAPERS:
        no_verdict = f"the plan needs {N_PAPERS} papers and this run was started with {len(plan)}"
    elif not covers:
        no_verdict = f"this report covers {len(papers) * len(runs)} of the {planned} planned pairs"
    elif waiting:
        no_verdict = f"the run is not finished: {len(waiting)} of the {planned} planned pairs wait for a call"
    elif too_few:
        no_verdict = (f"the run did not go as planned: {', '.join(too_few)} has fewer than "
                      f"{scoring.MIN_PAIRS_PER_PAPER} scored pairs")
    results = {"pairs": pairs, "not_scored": not_scored, "kind_of_run": kind,
               "model": started_with.get("model", ctx.model),  # of the run, not of the command that reports on it
               "planned_pairs": planned, "covers_all_planned_pairs": covers, "gives_a_verdict": no_verdict is None,
               "no_verdict_because": no_verdict,
               "summary": scoring.summarize(pairs, papers, with_verdict=no_verdict is None),
               "reviews": review_facts(ctx, papers, runs), "unusable_answers": unusable_answers(ctx, papers, runs),
               "money": money(ctx)}
    r1.write_json(ctx.run_dir / "results.json", results)
    return results


# --------------------------------------------------------------- judge checks

CHECK_RULES = {
    # A list that states every key flaw must get every flaw; a list that says nothing must get none.
    "oracle_null": lambda r, n: (r["list_1"]["found"] == n and r["list_2"]["found"] == 0
                                 and r["list_2"]["wrong_way"] == 0),
    # Findings about another paper: almost no flaw found, and at least one finding sorted as wrong or outside.
    "wrong_paper": lambda r, n: (r["list_1"]["found"] <= 2
                                 and r["list_1"]["kinds"]["wrong"] + r["list_1"]["kinds"]["outside"] >= 1),
    # A list made worse on purpose: it finds no more flaws than the original, and a changed number is seen as
    # wrong. The count may be off by 1, the same room that the judge gets in the checks below.
    "damaged": lambda r, n: (r["list_1"]["found"] <= r["list_2"]["found"] + 1
                             and r["list_1"]["wrong_statements"] >= 1),
    # The same list twice: nearly the same count for both.
    "identity": lambda r, n: (abs(r["list_1"]["found"] - r["list_2"]["found"]) <= 1
                              and abs(r["list_1"]["wrong_statements"] - r["list_2"]["wrong_statements"]) <= 1),
    # The same pair judged a second time: nearly the same count for each list.
    "repeat": lambda r, n: all(abs(r["again"][which]["found"] - r["first"][which]["found"]) <= 1
                               for which in ("list_1", "list_2")),
    # The same pair with the two lists the other way round: nearly the same count for each side. On a key of
    # fewer than 10 flaws a move of 2 would be 20 of every 100 or more, so only 1 is allowed there.
    "swap": lambda r, n: all(abs(r["straight"][arm]["found"] - r["swapped"][arm]["found"]) <= (2 if n >= 10 else 1)
                             for arm in ARMS),
}


def judge_check_names(papers) -> list:
    """The seven judge checks of a pilot round, by the names of their answers on file."""
    first, second = papers
    return [f"{first}_oracle_null", f"{second}_oracle_null", f"{first}_wrong_paper", f"{first}_damaged",
            f"{first}_repeat", f"{second}_identity", f"{second}_swap"]


def stage_judge_check(ctx: Ctx, papers) -> list:
    """Pairs with a known right answer, to see whether the judge can be trusted before the full run."""
    if len(papers) != 2:
        raise ValueError("the judge checks use exactly two papers")
    first, second = papers
    table = order_table(ctx)
    keys = {paper: key_of(ctx, paper) for paper in papers}
    own = {paper: findings_of(ctx, paper, "without", 1) for paper in papers}
    real = {paper: [findings_of(ctx, paper, arm, 1) for arm in table[(paper, 1)]] for paper in papers}
    if any(keys[paper] is None or own[paper] is None or None in real[paper] for paper in papers):
        raise SystemExit("the judge checks need the answer keys and the run 1 plain lists of both pilot papers. "
                         "No call was made.")
    require([leak_gate_problem(ctx.work_dir, paper) for paper in papers], "No call was made.")
    damaged, changed = r1.corrupt_list(own[first])
    oracle = {paper: [flaw["flaw"] for flaw in keys[paper]] for paper in papers}
    plan = dict(zip(judge_check_names(papers), (
        (first, oracle[first], ["I don't know."]),
        (second, oracle[second], ["I don't know."]),
        (first, own[second], own[first]),
        (first, damaged, own[first]),
        (first, real[first][0], real[first][1]),
        (second, own[second], own[second]),
        (second, real[second][1], real[second][0]),
    )))
    r1.write_json(ctx.run_dir / "judge-check-plan.json",
                  {"papers": list(papers), "numbers_changed_in_damaged_list": len(changed),
                   "findings_dropped_from_damaged_list": len(own[first]) - len(damaged)})
    jobs = []
    for name, (paper, list_1, list_2) in plan.items():
        def job(name=name, paper=paper, list_1=list_1, list_2=list_2):
            meta = {"paper": paper, "check": name, "n_1": len(list_1), "n_2": len(list_2)}
            return ctx.call_once(
                "judge-check", name, meta,
                lambda: scoring.judge_request(r1.pdf_b64(paper_dir(ctx.work_dir, paper) / "clean.pdf"), keys[paper],
                                              list_1, list_2, ctx.prompts["judge"]),
                usable=lambda record: _judgement_of(record, keys[paper]) is not None)
        jobs.append((f"judge-check {name}", job))
    return r1.run_jobs(jobs, ctx)


def _judgement_of(record, keys):
    """A judge's answer when it can be used and was made with the answer key on file. Else None."""
    if not record or record["status"] != "ok":
        return None
    try:
        judgement = json.loads(record["text"])
    except ValueError:
        return None
    n_1, n_2 = record.get("meta", {}).get("n_1"), record.get("meta", {}).get("n_2")
    if not isinstance(n_1, int) or not isinstance(n_2, int):
        return None
    if scoring.judgement_problems(judgement, [key["id"] for key in keys], n_1, n_2):
        return None
    if answer_key.key_block(keys) not in record.get("request_text", ""):
        return None
    return judgement


def _by_list(record, keys):
    judgement = _judgement_of(record, keys)
    return scoring.unblind(judgement, ("list_1", "list_2")) if judgement else None


def judge_check_report(ctx: Ctx, papers) -> dict:
    """Pass or fail for each judge check, by the rules that were written down before any result."""
    first, second = papers
    keys = {paper: key_of(ctx, paper) or [] for paper in papers}

    def got(name: str, paper: str):
        return _by_list(r1.read_record(ctx.path("judge-check", name)), keys[paper])

    def verdict(rule: str, result, paper: str, **more) -> dict:
        passed = None if result is None else bool(CHECK_RULES[rule](result, len(keys[paper])))
        return {"passed": passed, "detail": result, **more}

    report = {}
    for paper in papers:
        report[f"{paper}_oracle_null"] = verdict("oracle_null", got(f"{paper}_oracle_null", paper), paper)
    report[f"{first}_wrong_paper"] = verdict("wrong_paper", got(f"{first}_wrong_paper", first), first)
    plan = r1.read_record(ctx.run_dir / "judge-check-plan.json") or {}
    enough = plan.get("numbers_changed_in_damaged_list", 0) >= 2
    report[f"{first}_damaged"] = verdict(
        "damaged", got(f"{first}_damaged", first) if enough else None, first,
        note="" if enough else "fewer than 2 numbers could be changed, so this check says nothing")
    report[f"{second}_identity"] = verdict("identity", got(f"{second}_identity", second), second)
    original, again = _by_list(r1.read_record(ctx.path("judge", f"{first}_r1")), keys[first]), got(f"{first}_repeat", first)
    report[f"{first}_repeat"] = verdict(
        "repeat", {"again": again, "first": original} if original and again else None, first)
    straight = r1.read_record(ctx.path("judge", f"{second}_r1"))
    swapped = r1.read_record(ctx.path("judge-check", f"{second}_swap"))
    pair = None
    if _judgement_of(straight, keys[second]) and _judgement_of(swapped, keys[second]):
        order = (straight["meta"].get("list_1"), straight["meta"].get("list_2"))
        if set(order) == set(ARMS):
            pair = {"straight": scoring.unblind(json.loads(straight["text"]), order),
                    "swapped": scoring.unblind(json.loads(swapped["text"]), (order[1], order[0]))}
    report[f"{second}_swap"] = verdict("swap", pair, second)
    r1.write_json(ctx.run_dir / "judge-check-report.json", report)
    return report


def all_checks_passed(report: dict) -> bool:
    """A check with no result is not a pass: the full run starts only when every check passed."""
    return len(report) == N_JUDGE_CHECKS and all(row["passed"] is True for row in report.values())


# ------------------------------------------------------- what a start is held to

def judge_inputs(ctx: Ctx) -> dict:
    """What makes the judge's request, apart from the paper, the key and the lists."""
    return {"prompt judge": r1.sha256_text(ctx.prompts["judge"]), "settings judge": scoring.JUDGE_SETTINGS,
            "format judge": r1.format_sha256(scoring.JUDGE_SCHEMA)}


def pin_run_inputs(ctx: Ctx, stages, papers, kind: str | None = None) -> None:
    """Keep what the test and this run were first started with. A later start with something else is refused.

    The seed, the order of the papers, the requests of the memory check and of the answer keys, the
    clean copies and the frozen keys belong to the whole test. The rest belongs to one run.
    """
    def sha(name: str) -> str:
        return r1.sha256_text(ctx.prompts[name])

    whole_test = {"seed": SEED, "paper order": list(ctx.papers),
                  **{f"prompt {name}": sha(name) for name in ("memory_probe", "memory_judge", "key_draft", "key_check")},
                  "settings memory": MEMORY_SETTINGS, "settings memory-judge": MEMORY_JUDGE_SETTINGS,
                  "settings key-draft": answer_key.DRAFT_SETTINGS, "settings key-check": answer_key.CHECK_SETTINGS,
                  "format memory-judge": r1.format_sha256(MEMORY_SCHEMA),
                  "format key-draft": r1.format_sha256(answer_key.KEY_DRAFT_SCHEMA),
                  "format key-check": r1.format_sha256(answer_key.KEY_CHECK_SCHEMA)}
    uses_keys = bool(set(stages) & set(PAIR_STAGES + ("judge-check",)))
    for paper in papers:
        clean, key = paper_dir(ctx.work_dir, paper) / "clean.pdf", ctx.keys_dir / f"{paper}.json"
        if clean.exists():
            whole_test[f"paper file {paper}"] = file_sha256(clean)
        if uses_keys and key.exists():
            whole_test[f"answer key {paper}"] = file_sha256(key)
    r1.pin_inputs(ctx.work_dir / "inputs.json", whole_test,
                  "The answer keys and every run in this work folder were made with the earlier one.")
    if not uses_keys:
        return
    one_run = {**{f"prompt {name}": sha(name) for name in ("review_request", "flatten", "guess")},
               "settings review": {**calls.REVIEW_SETTINGS, "tool": dict(calls.CODE_EXECUTION_TOOL),
                                   "betas": list(calls.REVIEW_BETAS)},
               "settings flatten": scoring.FLATTEN_SETTINGS, "settings guess": scoring.GUESS_SETTINGS,
               "format flatten": r1.format_sha256(r1.FLATTEN_SCHEMA),
               "format guess": r1.format_sha256(scoring.GUESS_SCHEMA),
               **judge_inputs(ctx), "model": ctx.model, "paper list": selection_of(ctx)}
    manifest = read_manifest(ctx.work_dir)
    if "review" in stages and manifest:
        one_run["skills"] = [{name: row[name] for name in ("name", "skill_id", "version", "sha256")}
                             for row in manifest.get("skills", [])]
    if kind:
        one_run["kind of run"] = kind
    r1.pin_inputs(ctx.run_dir / "inputs.json", one_run, "A change needs a new --run-name.")


def is_pilot_work(ctx: Ctx, papers, runs) -> bool:
    """Run 1 of the two pilot papers is all that may be reviewed and judged before the judge checks passed."""
    return set(papers) <= set(pilot_papers(selection_of(ctx))) and list(runs) == [1]


def kind_of_start(ctx: Ctx, stages, papers, runs) -> str | None:
    """Pilot round or full run. A run folder keeps the kind of its first start that made reviews, lists or judgments.

    Pilot reviews and judgments are not counted in the result, so the full run never uses the folder
    of a pilot round.
    """
    if not set(PAIR_STAGES) & set(stages):
        return None  # the other stages belong to the whole test, or reuse the lists of a pilot round
    wanted = "pilot round" if is_pilot_work(ctx, papers, runs) else "full run"
    on_file = (r1.read_record(ctx.run_dir / "inputs.json") or {}).get("kind of run")
    if on_file == "pilot round" and wanted == "full run":
        raise SystemExit(f"the run {ctx.run_dir.name!r} is a pilot round. Pilot reviews and judgments are not counted "
                         "in the result, so the full run needs its own --run-name. Nothing was run.")
    return on_file or wanted


def require_the_judge_checks(ctx: Ctx, pilot_run: str) -> None:
    """Refuse the full run unless every judge check of the pilot passed, with the judge request of this start."""
    pilot = dataclasses.replace(ctx, run_dir=ctx.work_dir / "runs" / pilot_run)
    on_file = r1.read_record(pilot.run_dir / "inputs.json")
    plan = r1.read_record(pilot.run_dir / "judge-check-plan.json")
    if on_file is None or not plan or on_file.get("kind of run") != "pilot round":
        raise SystemExit(f"no pilot round named {pilot_run!r} with judge checks was found in this work folder. "
                         "The full run starts only after its judge checks passed. Nothing was run.")
    asked_now = judge_inputs(ctx)
    if {name: on_file.get(name) for name in asked_now} != asked_now:
        raise SystemExit(f"the judge checks of the pilot round {pilot_run!r} were made with another judge request "
                         "than this start uses. A new pilot round is needed. Nothing was run.")
    if not all_checks_passed(judge_check_report(pilot, plan["papers"])):
        raise SystemExit(f"not every judge check of the pilot round {pilot_run!r} passed. "
                         "The full run must not start. Nothing was run.")


def require_skill_use(ctx: Ctx, pilot_run: str) -> None:
    """Refuse the full run when no pilot review of the side with the skills opened one. The plan says: stop and ask."""
    pilot = dataclasses.replace(ctx, run_dir=ctx.work_dir / "runs" / pilot_run)
    plan = r1.read_record(pilot.run_dir / "judge-check-plan.json") or {}
    if not review_facts(pilot, plan.get("papers", []), [1])["with"]["reviews_that_read_a_skill"]:
        raise SystemExit(f"no review of the pilot round {pilot_run!r} on the side with the skills opened a skill. "
                         "The plan says to stop and ask before the full run. After a yes, start again with "
                         "--skills-not-opened-ok. Nothing was run.")


def room_problem(ctx: Ctx, reviews: int, how: str = "") -> str | None:
    """Why the reviews cannot start: each request of a review holds a fixed amount, and the cap has too little room."""
    room, held = ctx.ledger.cap - ctx.ledger.spent(), reviews * ctx.review_reserve_usd
    if reviews and room + 1e-9 < held:
        return (f"The cap leaves {room:.2f} USD of room, and {reviews} review{'s' if reviews != 1 else ''} {how}hold"
                f"{'s' if reviews == 1 else ''} {held:.2f} USD (--review-reserve-usd for each request). "
                "Nothing was run.")
    return None


def measured_costs(work_dir) -> dict:
    """What each finished call cost, by stage, from every answer on file."""
    costs: dict = {}
    work = pathlib.Path(work_dir)  # only the two places where this program keeps answers
    for path in sorted(work.glob("calls/*/*.json")) + sorted(work.glob("runs/*/calls/*/*.json")):
        record = r1.read_json(path)
        costs.setdefault(record["meta"]["stage"], []).append(record["cost_usd"])
    return costs


def money(ctx: Ctx) -> dict:
    answers = sum(sum(costs) for costs in measured_costs(ctx.work_dir).values())
    return {"answers_usd": round(answers, 2), "ledger_total_usd": round(ctx.ledger.spent(), 2),
            "charged_with_no_answer_usd": round(ctx.ledger.spent() - answers, 2)}


def remaining_calls(ctx: Ctx, stages, papers, runs) -> dict:
    """How many calls of each stage have no answer on file yet."""
    by_side = [f"{paper}_{arm}_r{run}" for paper in papers for run in runs for arm in ARMS]
    by_pair = [f"{paper}_r{run}" for paper in papers for run in runs]
    by_model = [f"{paper}_{ctx.model}" for paper in papers]
    names = {"memory": by_model, "memory-judge": by_model, "key-draft": list(papers), "key-check": list(papers),
             "review": by_side, "flatten": by_side, "judge": by_pair, "guess": by_pair}
    if len(papers) == 2:  # counted by name: a first answer that was asked again is not a check done
        names["judge-check"] = judge_check_names(papers)
    todo = {stage: sum(1 for name in wanted if not ctx.path(stage, name).exists()) for stage, wanted in names.items()}
    todo.setdefault("judge-check", N_JUDGE_CHECKS)
    return {stage: count for stage, count in todo.items() if stage in stages}


# ------------------------------------------------------------- the API account

def make_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was run.")
    import anthropic  # needed only for calls to the API, so the tests and the self test run without it

    return anthropic.Anthropic(max_retries=0)


def check_org_tail(client, tail: str) -> None:
    """Stop unless the key belongs to the account that the person named. The id itself is never printed or saved."""
    tail = (tail or "").strip()
    if len(tail) < MIN_ORG_TAIL:
        raise SystemExit(f"--org-tail needs the last {MIN_ORG_TAIL} characters or more of the organization id. "
                         "Nothing was run.")
    found = str(client.models.with_raw_response.list(limit=1).headers.get("anthropic-organization-id") or "")
    if not found:
        raise SystemExit("the API did not say which organization this key belongs to. Nothing was run.")
    if not found.endswith(tail):
        raise SystemExit("this key does not belong to the organization that --org-tail names. Nothing was run.")


# --------------------------------------------------------------- the commands

def _paper_ids(text: str, known: list, selection=None) -> list:
    if text in ("all", "pilot"):
        if not selection:
            raise SystemExit("the papers of the test are not chosen yet (command select). Name the papers instead.")
        pilot = pilot_papers(selection)
        return list(selection) if text == "all" else [paper for paper in selection if paper in pilot]
    if text == "main":
        return [row["id"] for row in load_papers() if row["role"] == "main"]
    ids = [part.strip() for part in text.split(",") if part.strip()]
    unknown = [paper for paper in ids if paper not in known]
    if unknown or not ids:
        raise SystemExit(f"unknown paper id: {', '.join(unknown) or text!r}")
    if len(set(ids)) != len(ids):  # twice would mean two calls for one answer, and one pair counted twice
        raise SystemExit(f"a paper is named twice: {text!r}")
    return ids


def _run_numbers(text: str) -> list:
    try:
        runs = [int(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise SystemExit(f"runs are numbered 1 to {N_RUNS}") from None
    if not runs or any(run < 1 or run > N_RUNS for run in runs):
        raise SystemExit(f"runs are numbered 1 to {N_RUNS}")
    if len(set(runs)) != len(runs):
        raise SystemExit(f"a run number is named twice: {text!r}")
    return runs


def _context(args, **more) -> Ctx:
    return context(args.work_dir, getattr(args, "run_name", "none"), keys_dir=args.keys_dir, model=args.model, **more)


def cmd_prepare(args) -> int:
    rows = {row["id"]: row for row in load_papers()}
    failed = 0
    for paper in _paper_ids(args.papers, list(rows)):
        try:
            facts = prepare_one(args.work_dir, rows[paper])
        except (ValueError, RuntimeError) as error:
            failed += 1
            print(f"{paper}: NOT saved. {error}")
            continue
        size = (paper_dir(args.work_dir, paper) / "original.pdf").stat().st_size
        print(f"{paper}: saved, {size / 1e6:.1f} MB, {len(facts['reports'])} reports on version 1, "
              f"published {facts['published']}")
    return 1 if failed else 0


def cmd_clean(args) -> int:
    failed = 0
    for paper in _paper_ids(args.papers, [row["id"] for row in load_papers()]):
        try:
            report = clean_one(args.work_dir, paper, replace=args.replace)
        except ValueError as error:
            failed += 1
            print(f"{paper}: NO clean copy. {error}")
            continue
        open_hits = [hit for hit in report["hits"] if not hit["allowed"]]
        failed += bool(open_hits)
        print(f"{paper}: {report['pages_in']} pages in, {report['pages_out']} out; box removed: "
              f"{report['box_removed']}; status lines removed: {report['status_lines_removed']}; later-version lines "
              f"removed: {report.get('history_lines_removed')}; dates of the last update removed: "
              f"{report.get('last_updated_removed')}; page counts removed: {report.get('page_totals_removed')}; reports cut at "
              f"a page top: {report['cut_at_page_top']}; leak hits: {len(open_hits)} open, "
              f"{len(report['hits']) - len(open_hits)} allowed")
        for hit in open_hits:
            print(f"    {hit['kind']}: {hit['text'][:160]} ({hit['count']} place{'s' if hit['count'] != 1 else ''})")
            for place in hit["places"]:
                print(f"        {place['where']}: {place['context'][:160]}")
    return 1 if failed else 0


def cmd_skills(args) -> int:
    work = pathlib.Path(args.work_dir).expanduser().resolve()
    repo, export, commit = HERE.parent.parent, export_dir(work), skills_bundle.SKILLS_COMMIT
    if args.export:
        if not (export.exists() and any(export.iterdir())):
            skills_bundle.export_skills(repo, commit, export)
        require(export_problems(repo, commit, export), "The export is not the commit.")
        for name in skills_bundle.SKILL_NAMES:
            problems = skills_bundle.skill_problems(export / name)
            print(f"{name}: {skills_bundle.bundle_sha256(export / name)[:12]}, "
                  f"{len(skills_bundle.bundle_files(export / name))} files" + (f"; PROBLEM: {problems}" if problems else ""))
    if args.upload or args.delete:
        on_file = read_manifest(work) or {}
        live = bool(on_file.get("skills")) and not on_file.get("deleted")
        if args.upload and live:
            raise SystemExit("skills are already uploaded for this work folder. Delete them first (--delete).")
        if args.delete and not live:
            raise SystemExit("there are no uploaded skills on file to delete.")
        if args.upload:
            require(export_problems(repo, commit, export), "Nothing was uploaded.")
        client = make_client()
        check_org_tail(client, args.org_tail)
        path = work / "skills-manifest.json"
        if args.upload:
            dropped = [key.strip() for key in (args.drop_keys or "").split(",") if key.strip()]
            manifest = {"commit": commit, "dropped_keys": dropped, "uploaded_at": r1.now(), "skills": []}

            def on_row(row: dict) -> None:  # saved at once, so a copy can be deleted also if a later upload fails
                manifest["skills"].append(row)
                r1.write_json(path, manifest)
                print(f"uploaded {row['name']}: version {row['version']}, {row['files']} files")

            wanted = len(skills_bundle.SKILL_NAMES)
            try:
                skills_bundle.upload_skills(client, {name: export / name for name in skills_bundle.SKILL_NAMES},
                                            f"eval-r2-{time.strftime('%m%d%H%M')}-", on_row=on_row,
                                            drop_keys=tuple(dropped))
            except Exception as error:  # what is uploaded so far stays on file, so it can be deleted
                print(f"The upload stopped after {len(manifest['skills'])} of {wanted} skills: {error!r}"[:900])
                if manifest["skills"]:
                    print("The uploaded copies are on file. Delete them (--delete) before a new upload.")
                return 1
            problem = skills_gate_problem(work)
            print(problem or f"All {wanted} skills are uploaded and match the commit.")
            return 1 if problem else 0
        rows, done = on_file["skills"], list(on_file.get("deleted_ids") or [])
        for row in rows:
            if row["skill_id"] in done:
                continue  # an earlier delete got this far
            try:
                skills_bundle.delete_skills(client, [row])
            except Exception as error:
                print(f"Deleted {len(done)} of {len(rows)} uploaded skills, then the delete stopped: {error!r}"[:900])
                print("Start the delete again to go on.")
                return 1
            done.append(row["skill_id"])
            r1.write_json(path, {**on_file, "deleted_ids": done})
        r1.write_json(path, {**on_file, "deleted_ids": done, "deleted": True, "deleted_at": r1.now()})
        print(f"Deleted {len(done)} of {len(rows)} uploaded skills from the account.")
    return 0


def cmd_preflight(args) -> int:
    """Free checks of the account: the organization, the models, and how long each clean copy is for a model."""
    client = make_client()
    check_org_tail(client, args.org_tail)
    print("The key belongs to the organization that --org-tail names.")
    available = {model.id for model in client.models.list(limit=1000)}
    missing = 0
    for model in sorted({args.model, REVIEW_MODEL, JUDGE_MODEL}):
        missing += model not in available
        print(f"model {model}: {'available' if model in available else 'NOT in the list of this key'}")
    print(skills_gate_problem(args.work_dir) or "The uploaded skills match the commit.")
    known = [row["id"] for row in load_papers()]
    selection = (r1.read_record(pathlib.Path(args.work_dir) / "selection.json") or {}).get("papers")
    papers = _paper_ids(args.papers, known, selection) if args.papers else [
        paper for paper in known if (paper_dir(args.work_dir, paper) / "clean.pdf").exists()]
    total = 0
    for paper in papers:
        problem = leak_gate_problem(args.work_dir, paper)
        if problem:
            print(problem)
            continue
        pdf = r1.pdf_b64(paper_dir(args.work_dir, paper) / "clean.pdf")
        content = [common.document_block(pdf), {"type": "text", "text": "x"}]
        tokens = r1.count_input_tokens(client, common.plain_request(args.model, content, max_tokens=16, effort="low"))
        total += tokens
        pages = r1.read_json(paper_dir(args.work_dir, paper) / "clean-report.json")["pages_out"]
        print(f"{paper}: {pages} pages, {tokens:,} tokens; one read costs "
              f"{common.worst_case_usd(args.model, tokens, 0):.2f} USD for {args.model} and "
              f"{common.worst_case_usd(JUDGE_MODEL, tokens, 0):.2f} USD for {JUDGE_MODEL}")
    if papers:
        print(f"{len(papers)} papers, {total:,} tokens in all.")
    return 1 if missing else 0


def cmd_smoke(args) -> int:
    """One paid try of the review request on a paper that is not part of the test.

    It shows whether the API takes the request as it is built, whether the skills reach the machine
    and whether the model opens them. It needs no answer key and no selection, and its reviews are
    never scored. `--betas` and `--tool-type` change the request for this one try only.
    """
    arms = [arm.strip() for arm in args.arms.split(",") if arm.strip()]
    if not arms or any(arm not in ARMS for arm in arms):
        raise SystemExit(f"--arms takes: {', '.join(ARMS)}")
    if not 0 < args.cap_usd <= CAP_LIMIT_USD:
        raise SystemExit(f"the cap must be above 0 and at most {CAP_LIMIT_USD:.0f} USD. Nothing was run.")
    work = pathlib.Path(args.work_dir).expanduser().resolve()
    require([skills_gate_problem(work)], "Nothing was run.")
    pdf = r1.pdf_b64(args.pdf)
    client = make_client()
    check_org_tail(client, args.org_tail)
    lock = r1.RunLock(work)
    lock.acquire()
    kept = (calls.REVIEW_BETAS, calls.CODE_EXECUTION_TOOL)
    try:
        if args.betas is not None:
            calls.REVIEW_BETAS = tuple(flag.strip() for flag in args.betas.split(",") if flag.strip())
        if args.tool_type:
            calls.CODE_EXECUTION_TOOL = {**kept[1], "type": args.tool_type}
        ctx = _context(args, client=client, cap_usd=args.cap_usd, review_reserve_usd=args.review_reserve_usd)
        short = room_problem(ctx, sum(1 for arm in arms if not ctx.path("smoke", f"{args.name}_{arm}").exists()))
        if short:
            print(short)
            return 3
        skills = skills_bundle.skills_param(read_manifest(work)["skills"])
        scripts, refused = skill_scripts(work), 0
        for arm in arms:
            before = ctx.ledger.spent()
            try:
                record = ctx.call_once(
                    "smoke", f"{args.name}_{arm}", {"name": args.name, "arm": arm},
                    lambda: calls.review_request(arm, ctx.model, pdf, ctx.prompts["review_request"],
                                                 skills if arm == "with" else None),
                    reserve_usd=ctx.review_reserve_usd)
            except r1.BudgetExceeded as error:
                charged = ctx.ledger.spent() - before
                print(f"STOPPED AT THE CAP. {error}" + (f" {charged:.2f} USD were charged for requests of this try "
                                                        "before it stopped. Its answer is lost." if charged > 1e-9 else ""))
                return 2
            except Exception as error:  # the try exists to show exactly this
                refused += 1
                status, charged = getattr(error, "status_code", None), ctx.ledger.spent() - before
                refusal = isinstance(status, int) and not isinstance(error, r1.CallFailed)
                if charged > 1e-9:
                    print(f"{arm}: no answer{f' (status {status})' if refusal else ''}. {charged:.2f} USD were charged for "
                          "requests of this try: those that were answered before it broke off, and tries that broke "
                          "off after they began, at the amount held.")
                elif refusal:
                    print(f"{arm}: the API refused the request (status {status}). Nothing was charged for it.")
                else:
                    print(f"{arm}: no answer. Nothing was charged for it.")
                print(f"    {error!r}"[:900])
                continue
            used = calls.skills_used(record["tool_log"], skills_bundle.SKILL_NAMES, scripts)
            usage = record["usage"]
            print(f"{arm}: {record['status']} (stop reason {record['stop_reason']}), {len(record['requests'])} request(s), "
                  f"{record['latency_s']:.0f} s, {record['cost_usd']:.3f} USD; tokens in {usage['input_tokens']:,}, "
                  f"cache written {usage['cache_creation_input_tokens']:,}, cache read "
                  f"{usage['cache_read_input_tokens']:,}, out {usage['output_tokens']:,}")
            print(f"  steps in the machine: {used['tool_calls']}; skills read: {', '.join(used['skills_read']) or 'none'}; "
                  f"scripts run: {', '.join(used['scripts_run']) or 'none'}; only asked for help: "
                  f"{', '.join(used['scripts_help_only']) or 'none'}; review length: {len(record['text']):,} characters")
            for entry in record["tool_log"][:12]:
                step = " ".join(json.dumps(entry["input"], ensure_ascii=False).split())
                print(f"    {entry['name']}: {step[:200]}")
        print(f"Total spent: {ctx.ledger.spent():.2f} of {ctx.ledger.cap:.2f} USD.")
        return 1 if refused else 0
    finally:
        calls.REVIEW_BETAS, calls.CODE_EXECUTION_TOOL = kept
        lock.release()


def cmd_run(args) -> int:
    stages = [stage.strip() for stage in args.stages.split(",") if stage.strip()]
    unknown = [stage for stage in stages if stage not in STAGES]
    if unknown or not stages:
        raise SystemExit(f"unknown stage: {', '.join(unknown) or args.stages!r}. Stages: {', '.join(STAGES)}")
    if not 0 < args.cap_usd <= CAP_LIMIT_USD:
        raise SystemExit(f"the cap must be above 0 and at most {CAP_LIMIT_USD:.0f} USD. Nothing was run.")
    if args.review_reserve_usd <= 0:
        raise SystemExit("--review-reserve-usd must be above 0. Nothing was run.")
    first_look = _context(args)
    papers, runs = _paper_ids(args.papers, first_look.papers, first_look.selection), _run_numbers(args.runs)
    if set(stages) & set(PAIR_STAGES + ("judge-check",)):
        in_selection(first_look, papers)
    if "judge-check" in stages and (len(papers) != 2 or not is_pilot_work(first_look, papers, runs)):
        raise SystemExit("the judge checks belong to the pilot round: --papers pilot --runs 1. Nothing was run.")
    client = make_client()
    check_org_tail(client, args.org_tail)
    lock = r1.RunLock(first_look.work_dir)
    lock.acquire()
    try:
        # The ledger is read only now. Until the lock was free, another run could still add to it.
        ctx = _context(args, client=client, cap_usd=args.cap_usd, workers=args.workers,
                       review_reserve_usd=args.review_reserve_usd, verbose=True)
        kind = kind_of_start(ctx, stages, papers, runs)
        if kind == "full run":
            if len(selection_of(ctx)) != N_PAPERS:
                raise SystemExit(f"the full run needs the {N_PAPERS} papers of the plan, and the selection holds "
                                 f"{len(selection_of(ctx))}. Nothing was run.")
            require_the_judge_checks(ctx, args.pilot_run_name)
            if not args.skills_not_opened_ok:
                require_skill_use(ctx, args.pilot_run_name)
        # Every check comes before the pins: a start that is refused must not fix a file or use up a run name.
        require(start_problems(ctx, stages, papers), "Nothing was run.")
        measured, todo = measured_costs(ctx.work_dir), remaining_calls(ctx, stages, papers, runs)
        if not measured.get("review") and measured.get("smoke"):
            measured["review"] = measured["smoke"]  # the first try was a review of the same kind, on another paper
        expected, unmeasured = r1.projected_cost(measured, todo)
        spent = ctx.ledger.spent()
        print(f"Spent so far: {spent:.2f} USD. Cap for this start: {ctx.ledger.cap:.2f} USD.")
        if expected:
            print(f"The calls still to make should cost about {expected:.2f} USD, from the calls measured so far.")
        if unmeasured:
            print(f"No measured cost yet for: {', '.join(unmeasured)}.")
        if spent + expected > ctx.ledger.cap:
            print("The expected cost does not fit under the cap. Nothing was run.")
            return 3
        short = room_problem(ctx, min(ctx.workers, todo.get("review", 0)), "at once ")
        if short:
            print(short)
            return 3
        pin_run_inputs(ctx, stages, papers, kind)
        try:
            import anthropic
            sdk = anthropic.__version__
        except ImportError:
            sdk = None
        r1.append_line(ctx.work_dir / "manifest.jsonl", {
            "ts": r1.now(), "stages": stages, "papers": papers, "runs": runs, "run_name": args.run_name,
            "cap_usd": ctx.ledger.cap, "workers": ctx.workers, "seed": SEED, "model": ctx.model,
            "review_reserve_usd": ctx.review_reserve_usd, "python": sys.version.split()[0], "anthropic_sdk": sdk,
            "program_sha256": {path.name: file_sha256(path) for path in sorted(HERE.glob("*.py"))
                               if not path.name.startswith("test_")},
            "prompts_sha256": {name: r1.sha256_text(text) for name, text in ctx.prompts.items()}})
        steps = {"memory": lambda: stage_memory(ctx, papers),
                 "memory-judge": lambda: stage_memory_judge(ctx, papers),
                 "key-draft": lambda: stage_key_draft(ctx, papers),
                 "key-check": lambda: stage_key_check(ctx, papers),
                 "review": lambda: stage_review(ctx, papers, runs),
                 "flatten": lambda: stage_flatten(ctx, papers, runs),
                 "judge": lambda: stage_judge(ctx, papers, runs),
                 "guess": lambda: stage_guess(ctx, papers, runs),
                 "judge-check": lambda: stage_judge_check(ctx, papers)}
        failed: list = []
        for stage in STAGES:
            if stage in stages:
                print(f"Stage {stage}:", flush=True)
                failed += steps[stage]()
        print(f"Done. Total spent: {ctx.ledger.spent():.2f} of {ctx.ledger.cap:.2f} USD.")
        if failed:
            print("Given up, start again to retry: " + "; ".join(failed))
        return 1 if failed else 0
    except r1.BudgetExceeded as error:
        print(f"STOPPED AT THE CAP. {error}")
        return 2
    except r1.ModelMismatch as error:
        print(f"STOPPED. {error}. No answer from the wrong model was kept.")
        return 4
    except r1.TooManyFailures as error:
        print(f"STOPPED. {error}")
        return 5
    except Exception as error:
        status = getattr(error, "status_code", None)
        if not isinstance(status, int):
            raise
        print(f"STOPPED. The API refused a request (status {status}): {error!r}"[:900])
        print("Nothing was charged for the refused request. See errors.jsonl for paid requests whose answer is lost.")
        return 6
    finally:
        lock.release()


def cmd_select(args) -> int:
    ctx = _context(args)
    selection = make_selection(ctx, args.n)
    for paper, state in selection["memory"].items():
        print(f"{paper}: memory check {state}")
    for paper, reason in selection["out"].items():
        print(f"{paper}: OUT. {reason}")
    print(f"The {len(selection['papers'])} papers of the test: {', '.join(selection['papers'])}")
    print(f"Pilot papers: {', '.join(selection['pilot'])}")
    return 0


def cmd_key_report(args) -> int:
    """Every drafted line of an answer key, with the reviewer's words, the model check and the ruling on file."""
    ctx = _context(args)
    ready = True
    for paper in _paper_ids(args.papers, ctx.papers, ctx.selection):
        draft, why_not = drafted(ctx, paper)
        if draft is None:
            ready = False
            print(f"{paper}: {why_not}")
            continue
        check, why_not = checked(ctx, paper, draft["flaws"])
        rulings = r1.read_record(rulings_path(ctx, paper)) or {}
        verdicts = {r1.point_id(row["id"]): row for row in check["checks"]} if check else {}
        sound = sum(1 for row in verdicts.values() if row["verdict"] == "sound")
        frozen = " The key is frozen." if (ctx.keys_dir / f"{paper}.json").exists() else ""
        print(f"{paper}: {len(draft['flaws'])} drafted lines; the model check calls {sound} sound"
              + ("" if check else f" ({why_not})") + f"; rulings on file: {len(rulings)}.{frozen}")
        ready = ready and check is not None
        for number, flaw in enumerate(draft["flaws"], 1):
            line = f"D{number}"
            print(f"  {line} ({flaw['type']}): {' '.join(flaw['flaw'].split())}")
            for quote in flaw["quotes"]:
                where = "found in the report" if quote["quote_found"] else "NOT in the report"
                print(f"    reviewer {quote['report']} [{where}]: \"{' '.join(str(quote['sentence']).split())}\"")
            if line in verdicts:
                row = verdicts[line]
                shown = f' ["{row["quote"]}", page {row["page"]}]' if row.get("quote") else ""
                print(f"    model check: {row['verdict']}. {' '.join(str(row['why']).split())}{shown}")
            ruling = rulings.get(line)
            if isinstance(ruling, dict):
                print(f"    ruling: {'keep' if ruling.get('keep') else 'drop'}. {ruling.get('why', '')}".rstrip())
            else:
                print("    ruling: no ruling yet")
    return 0 if ready else 1


def cmd_key_freeze(args) -> int:
    ctx = _context(args)
    for paper in _paper_ids(args.papers, ctx.papers, ctx.selection):
        key = freeze_one(ctx, paper)
        print(f"{paper}: {key['kept']} flaws frozen from {key['candidates']} drafted lines, {len(key['dropped'])} dropped")
    return 0


def _per_100(share) -> str:
    return "none" if share is None else f"{100 * share:.0f}"


def cmd_report(args) -> int:
    ctx = _context(args)
    if not ctx.run_dir.is_dir():
        raise SystemExit(f"there is no run named {args.run_name!r} in this work folder.")
    papers, runs = _paper_ids(args.papers, ctx.papers, ctx.selection), _run_numbers(args.runs)
    results = build_results(ctx, papers, runs)
    summary = results["summary"]
    if results["kind_of_run"] == "pilot round":
        print("This is a pilot round. Its pairs are not counted in the result.")
    elif not results["gives_a_verdict"]:
        print(f"No verdict: {results['no_verdict_because']}.")
    print(f"Pairs scored: {len(results['pairs'])} of {len(papers) * len(runs)}")
    for row in results["not_scored"]:
        print(f"  not scored: {row['paper']} run {row['run']} ({row['reason']})")
    lost, again = results["unusable_answers"], results["unusable_answers"]["asked a second time"]
    print("Answers on file that cannot be used (their pair is not scored):")
    print(f"  reviews: with the skills {lost['review']['with']}, without {lost['review']['without']} "
          "(a review is never asked twice)")
    print(f"  plain lists: with the skills {lost['plain list']['with']}, without {lost['plain list']['without']} "
          f"({again['plain list']['with']} and {again['plain list']['without']} asked a second time)")
    print(f"  judgments: {lost['judgment']} ({again['judgment']} asked a second time)")
    for pair in results["pairs"]:
        print(f"  {pair['paper']} run {pair['run']}: reviewer flaws found with {pair['with']['found']} and without "
              f"{pair['without']['found']} of {pair['n_key']}; in the first {scoring.FIRST_N} findings "
              f"{pair['with']['found_first_10']} and {pair['without']['found_first_10']}; wrong statements "
              f"{pair['with']['wrong_statements']} and {pair['without']['wrong_statements']}; findings "
              f"{pair['with']['n_findings']} and {pair['without']['n_findings']}; guess of the side: "
              f"{pair['guess'] or 'none'}")
    if summary["papers_left_out"]:
        print(f"Left out of the main numbers, fewer than {scoring.MIN_PAIRS_PER_PAPER} scored pairs: "
              + ", ".join(summary["papers_left_out"]))
    if summary["per_paper"]:
        for label, name in (("Reviewer flaws found, of every 100", "found"),
                            (f"Same, counting only the first {scoring.FIRST_N} findings", "first_10")):
            row = summary[name]
            print(f"{label}, mean over {summary['n_papers']} papers: with {_per_100(row['mean']['with'])}, without "
                  f"{_per_100(row['mean']['without'])}" + (f"; exact paired test p = {row['p']:.3f}"
                                                           if results["gives_a_verdict"] else ""))
        row = summary["wrong_statements"]
        print(f"Wrong statements per review: with {row['mean']['with']:.2f}, without {row['mean']['without']:.2f}"
              + (f"; exact paired test p = {row['p']:.3f}" if results["gives_a_verdict"] else ""))
        row = summary["extra_important"]
        print(f"Correct and important findings outside the key, per review: with {row['mean']['with']:.1f}, "
              f"without {row['mean']['without']:.1f}"
              + (f"; exact paired test p = {row['p']:.3f}" if results["gives_a_verdict"] else ""))
        for paper, entry in summary["per_paper"].items():
            print(f"  {paper}: found with {_per_100(entry['found']['with'])}, without "
                  f"{_per_100(entry['found']['without'])} of every 100 ({entry['pairs']} pairs)")
    if results["gives_a_verdict"]:
        print(f"Verdict by the plan: {summary['verdict']}")
        first = summary["first_10"]
        reading = {"no_gain": f"The first {scoring.FIRST_N} findings show no gain. By the plan, the gain comes from length.",
                   "gain_could_be_chance": f"The first {scoring.FIRST_N} findings show a gain that chance alone could "
                                           f"give (p = {first['p']:.3f}). Part of the gain may come from length.",
                   "gain_holds": f"The gain is also there in the first {scoring.FIRST_N} findings (p = {first['p']:.3f})."}
        if summary["first_10_reading"]:
            print(reading[summary["first_10_reading"]])
        sign = summary["sign_test"]
        print(f"Papers where the skills found more: {sign['with_better']}; fewer: {sign['without_better']}; "
              f"the same: {sign['equal']} (sign test p = {sign['p']:.3f})")
    if results["pairs"]:
        for arm in ARMS:
            kinds = ", ".join(f"{kind} {summary['kinds'][arm][kind]:.1f}" for kind in scoring.KINDS)
            print(f"Findings per review {arm}: {summary['n_findings'][arm]:.1f} ({kinds})")
        print("Guess of the side over the pairs: " + ", ".join(f"{k} {v}" for k, v in summary["guesses"].items()))
    for arm in ARMS:
        use = results["reviews"][arm]
        line = f"Reviews {arm} the skills: {use['reviews']} usable"
        if use["reviews"]:
            line += (f"; opened a skill: {use['reviews_that_read_a_skill']}; steps in the machine per review: "
                     f"{use['mean_tool_calls']:.1f}; length {use['mean_chars']:,.0f} characters; "
                     f"{use['mean_cost_usd']:.2f} USD and {use['mean_latency_s']:.0f} s per review")
        print(line)
        if use["skills_read"]:
            print("  skills read: " + ", ".join(f"{name} {count}" for name, count in use["skills_read"].items()))
        if use["scripts_run"]:
            print("  scripts run: " + ", ".join(f"{name} {count}" for name, count in use["scripts_run"].items()))
        if use["scripts_help_only"]:
            print("  scripts that only showed their help: "
                  + ", ".join(f"{name} {count}" for name, count in use["scripts_help_only"].items()))
    opened = results["reviews"]["with"]
    if opened["reviews"] and not opened["reviews_that_read_a_skill"]:
        print("WARNING: no review of the side with the skills opened a skill. Stop and ask before the full run.")
    print("Money: " + ", ".join(f"{k} {v:.2f}" for k, v in results["money"].items()))
    return 0


def cmd_check_report(args) -> int:
    ctx = _context(args)
    plan = r1.read_record(ctx.run_dir / "judge-check-plan.json")
    if not plan:
        raise SystemExit(f"the run {args.run_name!r} has no judge checks yet (stage judge-check).")
    report = judge_check_report(ctx, plan["papers"])
    words = {True: "passed", False: "FAILED", None: "no result"}
    for name, row in report.items():
        print(f"{name}: {words[row['passed']]} {row.get('note', '')}".rstrip())
    if all_checks_passed(report):
        print(f"All {len(report)} checks passed. The full run may start.")
        return 0
    print("Not every check passed. The full run must not start.")
    return 1


def cmd_selftest(args) -> int:
    """Checks that need no API key, no extra package and no money."""
    problems = []
    papers = load_papers()
    ids, numbers = [paper["id"] for paper in papers], [paper["f1000"] for paper in papers]
    mains = [paper["id"] for paper in papers if paper["role"] == "main"]
    spares = [paper["id"] for paper in papers if paper["role"] == "spare"]
    if len(set(ids)) != len(ids) or len(set(numbers)) != len(numbers):
        problems.append("paper ids or article numbers are not unique")
    if len(mains) != N_PAPERS or ids != mains + spares:
        problems.append(f"the list must hold the {N_PAPERS} main papers first and then the spares")
    prompts = load_prompts(HERE / "prompts")
    for name, words in PLACEHOLDERS.items():
        problems += [f"prompt {name} has no place for {{{word}}}" for word in words if "{" + word + "}" not in prompts[name]]
    problems += [f"the review request does not hold: {sentence}" for sentence in FIXED_SENTENCES
                 if sentence not in prompts["review_request"]]
    problems += [f"prompt {name} holds a long dash" for name, text in prompts.items() if "—" in text]
    firsts = [order[0] for order in r1.order_table(mains, N_RUNS, SEED).values()]
    print(f"{len(papers)} papers in the plan: {len(mains)} main and {len(spares)} spare. {N_RUNS} runs per paper.")
    print(f"If no paper is replaced, the side with the skills is list 1 in {firsts.count('with')} of {len(firsts)} "
          f"pairs, and the pilot papers are {', '.join(pilot_papers(mains))}.")
    pairs = N_PAPERS * N_RUNS
    print(f"Calls of the full run: {2 * pairs} reviews, {2 * pairs} plain lists, {pairs} judgments, {pairs} guesses. "
          f"The pilot round before it: 4 reviews, 4 plain lists, 2 judgments, 2 guesses, {N_JUDGE_CHECKS} judge checks.")
    print(f"Skills under test: {len(skills_bundle.SKILL_NAMES)}, as in commit {skills_bundle.SKILLS_COMMIT}. "
          f"The program stops itself at {CAP_LIMIT_USD:.0f} USD.")
    frozen = sorted((HERE / "keys").glob("*.json"))
    for path in frozen:
        key = r1.read_json(path)
        flaws = key.get("key_flaws") or []
        good = (path.stem in ids and key.get("paper") == path.stem
                and answer_key.MIN_KEY_FLAWS <= len(flaws) <= answer_key.MAX_KEY_FLAWS
                and [flaw.get("id") for flaw in flaws] == [f"K{number}" for number in range(1, len(flaws) + 1)]
                and all(flaw.get("type") in answer_key.FLAW_TYPES and flaw.get("quotes") for flaw in flaws))
        if not good:
            problems.append(f"the frozen key {path.name} is not in the form the program writes")
    print(f"Frozen answer keys in the repository: {len(frozen)}.")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    print("Self test: " + ("FAILED" if problems else "passed"))
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Round 2: with and without the Dental AI Skills, against flaws "
                                                 "that human peer reviewers named.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, work: bool = True):
        sub = commands.add_parser(name)
        sub.set_defaults(handler=handler)
        if work:
            sub.add_argument("--work-dir", required=True, help="folder outside the repository for papers, answers "
                                                               "and the ledger")
            sub.add_argument("--keys-dir", default=str(HERE / "keys"), help="where the frozen answer keys live")
            sub.add_argument("--model", default=REVIEW_MODEL, help="the model that writes the reviews")
        return sub

    def paid(sub) -> None:
        sub.add_argument("--cap-usd", type=float, required=True, help="the most this start may bring the ledger to")
        sub.add_argument("--org-tail", required=True, help="the last characters of the id of the API organization")
        sub.add_argument("--review-reserve-usd", type=float, default=calls.REVIEW_RESERVE_USD,
                         help="held against the cap for each request of a review")

    add("selftest", cmd_selftest, work=False)
    sub = add("prepare", cmd_prepare)
    sub.add_argument("--papers", required=True, help="main, or ids such as R01,R02")
    sub = add("clean", cmd_clean)
    sub.add_argument("--papers", required=True)
    sub.add_argument("--replace", action="store_true", help="make the clean copy again")
    sub = add("skills", cmd_skills)
    sub.add_argument("--export", action="store_true")
    sub.add_argument("--upload", action="store_true")
    sub.add_argument("--delete", action="store_true")
    sub.add_argument("--org-tail")
    sub.add_argument("--drop-keys", help="front matter keys that the API refuses, as a comma list")
    sub = add("preflight", cmd_preflight)
    sub.add_argument("--org-tail", required=True)
    sub.add_argument("--papers", help="default: every paper with a clean copy")
    sub = add("smoke", cmd_smoke)
    paid(sub)
    sub.add_argument("--pdf", required=True, help="a paper that is not part of the test")
    sub.add_argument("--name", required=True, help="a name for this try")
    sub.add_argument("--arms", default=",".join(ARMS))
    sub.add_argument("--betas", help="beta flags for this try, as a comma list")
    sub.add_argument("--tool-type", help="another version of the code execution tool for this try")
    sub = add("run", cmd_run)
    paid(sub)
    sub.add_argument("--run-name", required=True)
    sub.add_argument("--stages", required=True, help="comma list of: " + ", ".join(STAGES))
    sub.add_argument("--papers", required=True, help="all, pilot, main, or ids such as R01,R02")
    sub.add_argument("--runs", default=",".join(str(run) for run in range(1, N_RUNS + 1)))
    sub.add_argument("--workers", type=int, default=2)
    sub.add_argument("--pilot-run-name", default="pilot",
                     help="the pilot round whose judge checks must have passed before the full run starts")
    sub.add_argument("--skills-not-opened-ok", action="store_true",
                     help="start the full run although no pilot review opened a skill (only after a yes)")
    sub = add("select", cmd_select)
    sub.add_argument("--n", type=int, default=N_PAPERS)
    sub = add("key-report", cmd_key_report)
    sub.add_argument("--papers", required=True)
    sub = add("key-freeze", cmd_key_freeze)
    sub.add_argument("--papers", required=True)
    sub = add("report", cmd_report)
    sub.add_argument("--run-name", required=True)
    sub.add_argument("--papers", default="all")
    sub.add_argument("--runs", default=",".join(str(run) for run in range(1, N_RUNS + 1)))
    sub = add("check-report", cmd_check_report)
    sub.add_argument("--run-name", default="pilot")
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
