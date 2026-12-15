#!/usr/bin/env python3
"""Offline tests for run_round2.py: no network call, no API key and no real paper needed."""
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import answer_key  # noqa: E402
import common  # noqa: E402
import run_round2 as rr  # noqa: E402
import scoring  # noqa: E402
import skills_bundle  # noqa: E402
from fakes import FakeClient, FakeStream, StatusError, bash_result, fake_message, text_block, thinking_block, tool_use  # noqa: E402
from test_clean_paper import PAPER, REPORTS, REVIEW_SENTENCE, make_pdf  # noqa: E402
from test_f1000 import PAGE  # noqa: E402
from test_skills_bundle import FakeSkills  # noqa: E402

r1 = common.r1
ORG = "org-0000-1111-abcd1234"
REAL_FETCH = rr.fetch_url


def _no_network(url):
    raise AssertionError(f"a test tried to read {url} from the network")


rr.fetch_url = _no_network  # no test may reach the journal's site; a test that needs a download brings its own
SECOND_SENTENCE = "The sample size was not calculated before the trial began, which is a real problem here."


def key_flaws(paper, n=5):
    return [{"id": f"K{i}", "flaw": f"Flaw {i} of {paper} is not reported.", "type": answer_key.FLAW_TYPES[i % 6],
             "quotes": [{"report": 1, "sentence": REVIEW_SENTENCE}]} for i in range(1, n + 1)]


def own_findings(paper, arm):
    """The plain list that the fake model writes for one review. The side with the skills names three key flaws."""
    named = [f"Finding about K{i} of {paper} with {10 + i} patients." for i in (1, 2, 3)]
    rest = [f"Remark {i} of {paper} gives {i * 11} percent." for i in range(1, 5)]
    return named + rest if arm == "with" else named[:1] + rest


class FakeApi:
    """Answers every kind of request of round 2 from the text of the request, the way a model would."""

    def __init__(self, test, **flags):
        self.test, self.flags, self.spent = test, flags, set()
        self.client = FakeClient(responder=self.respond)
        self.client.models = SimpleNamespace(
            list=lambda **kwargs: [SimpleNamespace(id=common.REVIEW_MODEL), SimpleNamespace(id=common.JUDGE_MODEL)],
            with_raw_response=SimpleNamespace(
                list=lambda **kwargs: SimpleNamespace(headers={"anthropic-organization-id": ORG})))

    def paper_of(self, request):
        data = request["messages"][0]["content"][0]["source"]["data"]
        return self.test.paper_of_pdf[data]

    def first_time(self, flag, what):
        """True for the first request about `what` when the flag names it: the first answer is bad, the next is not."""
        if what not in self.flags.get(flag, ()) or (flag, what) in self.spent:
            return False
        self.spent.add((flag, what))
        return True

    def respond(self, request):
        schema = request.get("output_config", {}).get("format", {}).get("schema")
        model, text = request["model"], r1.request_text(request)
        if "tools" in request:
            return self.review(request)
        if schema == r1.FLATTEN_SCHEMA:
            paper, arm = re.search(r"APPRAISAL (R\d+) (without|with)\b", text).groups()
            if (paper, arm) in self.flags.get("bad_list", ()) or self.first_time("bad_list_once", (paper, arm)):
                return fake_message('{"findings": ["cut off in the mid', model=model, stop_reason="max_tokens")
            return fake_message(json.dumps({"findings": own_findings(paper, arm)}), model=model)
        if schema == scoring.JUDGE_SCHEMA:
            paper, judgement = self.paper_of(request), self.judge(self.paper_of(request), text)
            says_nothing = "<list_2>\n1. I don't know.\n</list_2>" in text
            if self.first_time("bad_null_once" if says_nothing else "bad_pointer_once", paper):
                judgement["key_flaws"][0].update(list_1="found", list_1_finding=99)
            return fake_message(json.dumps(judgement), model=model)
        if schema == scoring.GUESS_SCHEMA:
            return fake_message(json.dumps({"guess": "list_1", "why": "It is longer."}), model=model)
        if schema == answer_key.KEY_DRAFT_SCHEMA:
            if self.first_time("bad_draft_once", "any"):
                return fake_message('{"flaws": [{"flaw": "cut off in the mid', model=model, stop_reason="max_tokens")
            flaws = [{"flaw": f"Drafted flaw {i}.", "type": "bias",
                      "quotes": [{"report": 1 + i % 2, "sentence": SECOND_SENTENCE if i % 2 else REVIEW_SENTENCE}]}
                     for i in range(1, 7)]
            flaws.append({"flaw": "Drafted flaw 7.", "type": "design",
                          "quotes": [{"report": 1, "sentence": "The reviewer never wrote this sentence about the design."}]})
            return fake_message(json.dumps({"flaws": flaws}), model=model)
        if schema == answer_key.KEY_CHECK_SCHEMA:
            lines = re.findall(r"^(D\d+)\. ", text, re.M)
            if self.first_time("bad_key_check_once", "any"):
                lines = lines[:-1]  # the answer skips the last drafted line
            checks = [{"id": line, "verdict": "wrong" if line == "D6" else "sound", "quote": "", "page": 0,
                       "why": "The paper reports it." if line == "D6" else "Not in the paper."} for line in lines]
            return fake_message(json.dumps({"checks": checks}), model=model)
        paper = re.search(r"cryotherapy (R\d+)", text).group(1)
        knows = paper in self.flags.get("remembers", ())
        if schema == rr.MEMORY_SCHEMA:
            quote = self.flags.get("memory_quote", "sixty patients were randomized")
            details = [{"detail": "Sixty patients were randomized.", "source": "paper", "quote": quote}] if knows else []
            return fake_message(json.dumps({"remembered": knows, "details": details, "why": "As listed."}), model=model)
        return fake_message("I remember that sixty patients were randomized." if knows
                            else "I do not remember this paper or its reviews.", model=model)

    def review(self, request):
        paper, model = self.paper_of(request), request["model"]
        arm = "with" if "skills" in (request.get("container") or {}) else "without"
        if (paper, arm) in self.flags.get("pause", ()):
            return fake_message(blocks=[tool_use("t", "bash_code_execution", command="sleep 1")],
                                stop_reason="pause_turn", container="c1", model=model)
        if (paper, arm) in self.flags.get("breaks_after_pause", ()):
            if len(request["messages"]) > 1:
                return FakeStream(StatusError(400), fails_at_start=True)
            return fake_message(blocks=[tool_use("t", "bash_code_execution", command="sleep 1")],
                                stop_reason="pause_turn", container="c1", model=model)
        blocks = [thinking_block()]
        if (paper, arm) in self.flags.get("empty", ()):
            return fake_message(blocks=blocks, model=model, container="c1")
        if arm == "with" and not self.flags.get("ignores_skills"):
            blocks += [tool_use("t1", "bash_code_execution", command="cat /skills/research-critic/SKILL.md"),
                       bash_result("t1", stdout="# Research Critic"),
                       tool_use("t2", "bash_code_execution",
                                command="python3 /skills/dental-statistical-forensics/scripts/calc.py "
                                        + ("--help" if self.flags.get("only_help") else "ci")),
                       bash_result("t2", stdout="0.2 to 1.4")]
        return fake_message(blocks=blocks + [text_block(f"APPRAISAL {paper} {arm}")], model=model, container="c1")

    def judge(self, paper, text):
        keys = re.findall(r"^(K\d+)\. (.*)$", text.split("<key_flaws>")[1].split("</key_flaws>")[0], re.M)
        lists = [re.findall(r"^\d+\. (.*)$", text.split(f"<{name}>")[1].split(f"</{name}>")[0], re.M)
                 for name in ("list_1", "list_2")]
        sentences = [sentence for _, sentence in keys]

        def grade(items, key, sentence):
            for number, item in enumerate(items, 1):
                if item == sentence or f"about {key} of {paper} " in item:
                    return "found", number
            if self.flags.get("blind_spot") and key == "K1" and items:
                return "found", 1
            return "missing", 0

        def kind(item):
            if item in sentences or re.search(rf"about K\d+ of {paper} ", item):
                return "key_flaw"
            return "minor" if f"of {paper} " in item or item == "I don't know." else "wrong"

        rows = []
        for key, sentence in keys:
            (grade_1, n_1), (grade_2, n_2) = grade(lists[0], key, sentence), grade(lists[1], key, sentence)
            rows.append({"id": key, "list_1": grade_1, "list_1_finding": n_1, "list_2": grade_2, "list_2_finding": n_2})
        if paper in self.flags.get("bad_pointer", ()):
            rows[0].update(list_1="found", list_1_finding=99)
        return {"key_flaws": rows, "reason": "As graded.",
                **{f"{name}_findings": [{"n": n, "kind": kind(item), "why": "x"} for n, item in enumerate(items, 1)]
                   for name, items in zip(("list_1", "list_2"), lists)}}


class Work(unittest.TestCase):
    """A work folder with prepared papers, clean copies, frozen keys, uploaded skills and a selection."""
    PAPERS = ["R01", "R02"]

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.work, self.keys = Path(self._folder.name) / "work", Path(self._folder.name) / "keys"
        self.keys.mkdir()
        self.paper_of_pdf = {}
        for paper in self.PAPERS:
            self.prepare(paper)
            rr.clean_one(self.work, paper)
            self.paper_of_pdf[r1.pdf_b64(rr.paper_dir(self.work, paper) / "clean.pdf")] = paper
            r1.write_json(self.keys / f"{paper}.json", {"paper": paper, "key_flaws": key_flaws(paper)})
        self.skills()
        r1.write_json(self.work / "selection.json", {"papers": self.PAPERS, "pilot": self.PAPERS[:2], "out": {}})

    def prepare(self, paper):
        folder = rr.paper_dir(self.work, paper)
        folder.mkdir(parents=True)
        pages = [PAPER[0], PAPER[1] + [(60, 140, f"This is paper {paper}.", 10)], *PAPER[2:]]
        make_pdf(folder / "original.pdf", pages)
        r1.write_json(folder / "facts.json", {
            "id": paper, "title": f"A trial of cryotherapy {paper}", "first_author": "Ada Example", "year": 2025,
            "doi": "10.5555/paper", "reports": [
                {**REPORTS[0], "status": "Not Approved", "doi": "10.5555/report.1"},
                {"reviewers": ["Sam Second"], "status": "Approved", "doi": "10.5555/report.2",
                 "text": "A short report. " + SECOND_SENTENCE}]})

    def skills(self):
        export = self.work / "skills-export" / skills_bundle.SKILLS_COMMIT
        for name in skills_bundle.SKILL_NAMES:
            (export / name).mkdir(parents=True)
            (export / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: A test skill.\n---\n\n# {name}\n")
        scripts = export / "dental-statistical-forensics" / "scripts"
        scripts.mkdir()
        (scripts / "calc.py").write_text("print('0.2 to 1.4')\n")
        rows = [{"name": name, "skill_id": f"skill_{name}", "version": "1", "display_name": name, "files": 1,
                 "sha256": skills_bundle.bundle_sha256(export / name)} for name in skills_bundle.SKILL_NAMES]
        r1.write_json(self.work / "skills-manifest.json", {"commit": skills_bundle.SKILLS_COMMIT, "dropped_keys": [],
                                                           "skills": rows})

    def ctx(self, client=None, run="pilot", cap=50.0, **more):
        return rr.context(self.work, run, client=client, cap_usd=cap, keys_dir=self.keys, sleep=lambda seconds: None,
                          **more)

    def main(self, *words, api=None):
        """Run one command of the program. Returns its exit code and what it printed."""
        out = io.StringIO()
        client = api.client if api else None
        with mock.patch.object(rr, "make_client", return_value=client), contextlib.redirect_stdout(out):
            try:
                code = rr.main([words[0], "--work-dir", str(self.work), "--keys-dir", str(self.keys), *words[1:]])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()

    def run_stages(self, api, stages, *more, run="pilot", papers="pilot", runs="1", tail="abcd1234", cap="50"):
        return self.main("run", "--run-name", run, "--stages", stages, "--papers", papers, "--runs", runs,
                         "--cap-usd", cap, "--org-tail", tail, "--workers", "1", *more, api=api)

    def add_leak_hit(self, paper):
        """A reviewer whose name stands in the clean copy. The leak report on file still says that all is well."""
        path = rr.paper_dir(self.work, paper) / "facts.json"
        facts = r1.read_json(path)
        facts["reports"][1]["reviewers"] = ["Mucositis Cryotherapy"]
        r1.write_json(path, facts)

    def results(self, run="pilot", papers="pilot", runs="1"):
        code, out = self.main("report", "--run-name", run, "--papers", papers, "--runs", runs)
        return r1.read_json(self.work / "runs" / run / "results.json"), out


ROUND = "review,flatten,judge,guess"


class SelectionTests(unittest.TestCase):
    ORDER = [f"R{i:02d}" for i in range(1, 15)]

    def test_a_remembered_paper_is_replaced_by_the_first_spare(self):
        self.assertEqual(rr.select_papers(self.ORDER, {"R03"}),
                         ["R01", "R02", "R04", "R05", "R06", "R07", "R08", "R09", "R10", "R11"])
        self.assertEqual(rr.select_papers(self.ORDER, set()), self.ORDER[:10])

    def test_too_few_papers_left_is_an_error(self):
        with self.assertRaises(ValueError):
            rr.select_papers(self.ORDER, set(self.ORDER[:5]))

    def test_the_pilot_papers_are_fixed_by_the_seed(self):
        pilot = rr.pilot_papers(self.ORDER[:10])
        self.assertEqual(len(pilot), 2)
        self.assertTrue(set(pilot) <= set(self.ORDER[:10]))
        self.assertEqual(rr.pilot_papers(list(reversed(self.ORDER[:10]))), pilot)
        self.assertEqual(rr.pilot_papers(self.ORDER[:10], seed=common.SEED), pilot)


class GateTests(Work):
    def refused(self, word):
        api = FakeApi(self)
        with self.assertRaises(SystemExit) as stop:
            rr.stage_review(self.ctx(api.client), ["R01"], [1])
        self.assertIn(word, str(stop.exception))
        self.assertEqual(api.client.requests, [])

    def test_no_review_without_a_frozen_key(self):
        (self.keys / "R01.json").unlink()
        self.refused("key")

    def test_no_review_before_the_key_of_every_paper_of_the_test_is_frozen(self):
        (self.keys / "R02.json").unlink()  # R01, the paper to review, has its key
        self.refused("R02 is not frozen")

    def test_no_review_with_a_leak_hit(self):
        self.add_leak_hit("R01")
        self.refused("leak")

    def test_no_review_when_the_clean_copy_changed_after_its_check(self):
        with (rr.paper_dir(self.work, "R01") / "clean.pdf").open("ab") as handle:
            handle.write(b"\n% changed")
        self.refused("changed")

    def test_the_leak_check_is_worked_out_again_and_the_report_on_file_is_not_trusted(self):
        self.assertIsNone(rr.leak_gate_problem(self.work, "R01"))
        self.add_leak_hit("R01")
        self.assertTrue(r1.read_json(rr.paper_dir(self.work, "R01") / "clean-report.json")["ok"])
        self.assertIn("1 trace", rr.leak_gate_problem(self.work, "R01"))

    def test_no_review_when_a_report_names_no_reviewer(self):
        path = rr.paper_dir(self.work, "R01") / "facts.json"
        facts = r1.read_json(path)
        facts["reports"][0]["reviewers"] = []
        r1.write_json(path, facts)
        self.refused("names no reviewer")

    def test_no_review_without_a_leak_report(self):
        (rr.paper_dir(self.work, "R01") / "clean-report.json").unlink()
        self.refused("leak")

    def test_no_review_when_an_uploaded_skill_is_not_the_exported_one(self):
        export = self.work / "skills-export" / skills_bundle.SKILLS_COMMIT
        (export / "research-critic" / "SKILL.md").write_text("---\nname: research-critic\ndescription: Edited.\n---\n")
        self.refused("research-critic")

    def test_no_review_without_uploaded_skills(self):
        (self.work / "skills-manifest.json").unlink()
        self.refused("skills")

    def test_no_review_with_skills_that_were_deleted(self):
        manifest = r1.read_json(self.work / "skills-manifest.json")
        r1.write_json(self.work / "skills-manifest.json", {**manifest, "deleted": True})
        self.refused("skills")

    def test_no_review_of_a_paper_outside_the_selection(self):
        r1.write_json(self.work / "selection.json", {"papers": ["R02"], "pilot": ["R02"], "out": {}})
        self.refused("selection")

    def test_no_review_by_a_model_that_the_papers_were_not_checked_for(self):
        r1.write_json(self.work / "selection.json", {"papers": self.PAPERS, "pilot": self.PAPERS[:2], "out": {},
                                                      "model": common.REVIEW_MODEL})
        api = FakeApi(self)
        with self.assertRaises(SystemExit) as stop:
            rr.stage_review(self.ctx(api.client, model="claude-sonnet-5-5"), ["R01"], [1])
        self.assertIn("work folder", str(stop.exception))
        self.assertEqual(api.client.requests, [])
        code, out = self.run_stages(api, ROUND, "--model", "claude-sonnet-5-5")
        self.assertIn("work folder", str(code) + out)
        self.assertEqual(api.client.requests, [])
        self.assertFalse((self.work / "runs").exists())

    def test_skills_uploaded_without_some_front_matter_keys_still_match_their_export(self):
        export = self.work / "skills-export" / skills_bundle.SKILLS_COMMIT
        text = "---\nname: research-critic\ndescription: A test skill.\neffort: high\n---\n\n# research-critic\n"
        (export / "research-critic" / "SKILL.md").write_text(text)
        files = [("research-critic/SKILL.md", skills_bundle.drop_front_matter_keys(text, ["effort"]).encode())]
        manifest = r1.read_json(self.work / "skills-manifest.json")
        for row in manifest["skills"]:
            if row["name"] == "research-critic":
                row["sha256"] = skills_bundle.files_sha256(files)
        r1.write_json(self.work / "skills-manifest.json", {**manifest, "dropped_keys": ["effort"]})
        self.assertIsNone(rr.skills_gate_problem(self.work))
        r1.write_json(self.work / "skills-manifest.json", {**manifest, "dropped_keys": []})
        self.assertIn("research-critic", rr.skills_gate_problem(self.work))


class SmallRoundTests(Work):
    def test_a_pilot_round_gives_both_sides_and_no_verdict(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND)
        self.assertEqual(code, 0, out)
        results, out = self.results()
        self.assertEqual(results["not_scored"], [])
        self.assertEqual([(pair["paper"], pair["run"]) for pair in results["pairs"]], [("R01", 1), ("R02", 1)])
        for pair in results["pairs"]:
            self.assertEqual((pair["with"]["found"], pair["without"]["found"], pair["n_key"]), (3, 1, 5))
            self.assertEqual((pair["with"]["n_findings"], pair["without"]["n_findings"]), (7, 5))
        self.assertEqual(results["kind_of_run"], "pilot round")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIsNone(results["summary"]["verdict"])
        self.assertEqual(results["summary"]["papers_left_out"], ["R01", "R02"])  # one pair each is too few
        self.assertIn("pilot round", out)

    def test_only_the_side_with_the_skills_gets_them(self):
        api = FakeApi(self)
        self.run_stages(api, "review")
        reviews = [request for request in api.client.requests if "tools" in request]
        with_skills = [request for request in reviews if "container" in request]
        without = [request for request in reviews if "container" not in request]
        self.assertEqual((len(with_skills), len(without)), (2, 2))
        manifest = r1.read_json(self.work / "skills-manifest.json")["skills"]
        self.assertEqual(with_skills[0]["container"], {"skills": skills_bundle.skills_param(manifest)})
        for request in reviews:
            self.assertEqual(request["tools"], [{"type": "code_execution_20260521", "name": "code_execution"}])
            self.assertNotIn("system", request)
        words = {r1.request_text(request) for request in reviews}
        self.assertEqual(words, {(HERE / "prompts" / "review_request.md").read_text().strip()})

    def test_the_judge_sees_the_lists_in_the_order_of_the_table(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        table = r1.order_table(self.PAPERS, common.N_RUNS, common.SEED)
        for paper in self.PAPERS:
            record = r1.read_json(self.work / "runs" / "pilot" / "calls" / "judge" / f"{paper}_r1.json")
            order = table[(paper, 1)]
            self.assertEqual((record["meta"]["list_1"], record["meta"]["list_2"]), order)
            first = record["request_text"].split("<list_1>")[1].split("</list_1>")[0]
            self.assertEqual(len(re.findall(r"^\d+\. ", first, re.M)), 7 if order[0] == "with" else 5)
            guess = r1.read_json(self.work / "runs" / "pilot" / "calls" / "guess" / f"{paper}_r1.json")
            self.assertEqual((guess["meta"]["list_1"], guess["meta"]["list_2"]), order)
            self.assertNotIn("K1.", guess["request_text"])

    def test_the_sides_are_read_back_from_the_judgement_on_file(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        before = self.results()[0]["pairs"]
        table = r1.order_table(self.PAPERS, common.N_RUNS, common.SEED)
        turned = {key: (order[1], order[0]) for key, order in table.items()}
        with mock.patch.object(r1, "order_table", return_value=turned):  # a table that would say the opposite
            after = self.results()[0]["pairs"]
        self.assertEqual(after, before)
        self.assertEqual([pair["with"]["found"] for pair in before], [3, 3])

    def test_a_judgement_whose_order_on_file_does_not_fit_its_lists_is_not_scored(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        path = self.work / "runs" / "pilot" / "calls" / "judge" / "R01_r1.json"
        record = r1.read_json(path)
        record["meta"]["list_1"], record["meta"]["list_2"] = record["meta"]["list_2"], record["meta"]["list_1"]
        r1.write_json(path, record)
        results = self.results()[0]
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["R02"])
        self.assertIn("not the ones the judge saw", results["not_scored"][0]["reason"])

    def test_a_key_that_changed_after_the_judgement_leaves_the_pair_unscored(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        key = r1.read_json(self.keys / "R01.json")
        key["key_flaws"][0]["flaw"] = "Another flaw."
        r1.write_json(self.keys / "R01.json", key)
        results = self.results()[0]
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["R02"])
        self.assertIn("answer key", results["not_scored"][0]["reason"])

    def test_the_report_says_which_skills_and_scripts_were_used(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        use = self.results()[0]["reviews"]
        self.assertEqual(use["with"]["reviews"], 2)
        self.assertEqual(use["with"]["reviews_that_read_a_skill"], 2)
        self.assertEqual(use["with"]["skills_read"], {"research-critic": 2})
        self.assertEqual(use["with"]["scripts_run"], {"dental-statistical-forensics/scripts/calc.py": 2})
        self.assertEqual(use["with"]["scripts_help_only"], {})
        self.assertEqual(use["without"]["reviews_that_read_a_skill"], 0)
        self.assertEqual(use["without"]["mean_tool_calls"], 0)
        self.assertGreater(use["with"]["mean_cost_usd"], 0)

    def test_a_script_that_only_showed_its_help_is_not_reported_as_run(self):
        api = FakeApi(self, only_help=True)
        self.run_stages(api, ROUND)
        results, out = self.results()
        use = results["reviews"]["with"]
        self.assertEqual(use["scripts_run"], {})
        self.assertEqual(use["scripts_help_only"], {"dental-statistical-forensics/scripts/calc.py": 2})
        self.assertIn("scripts that only showed their help: dental-statistical-forensics/scripts/calc.py 2", out)
        self.assertNotIn("scripts run:", out)

    def test_the_report_names_the_model_that_the_run_was_made_with(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND)
        self.assertEqual(code, 0, out)
        code, out = self.main("report", "--run-name", "pilot", "--papers", "pilot", "--runs", "1",
                              "--model", "claude-sonnet-5-5")
        self.assertEqual(code, 0, out)
        self.assertEqual(r1.read_json(self.work / "runs" / "pilot" / "results.json")["model"], common.REVIEW_MODEL)

    def test_the_money_of_the_report_is_the_money_of_the_ledger(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        money = self.results()[0]["money"]
        self.assertGreater(money["ledger_total_usd"], 0)
        self.assertAlmostEqual(money["answers_usd"], money["ledger_total_usd"], places=2)

    def test_a_review_that_never_finishes_leaves_its_pair_unscored_and_is_paid_for(self):
        api = FakeApi(self, pause={("R02", "with")})
        code, out = self.run_stages(api, ROUND)
        results = self.results()[0]
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["R01"])
        self.assertEqual(results["not_scored"], [{"paper": "R02", "run": 1, "reason": "review with: paused_out", "not_made": False}])
        paused = r1.read_json(self.work / "runs" / "pilot" / "calls" / "review" / "R02_with_r1.json")
        self.assertEqual(len(paused["requests"]), 5)
        self.assertGreater(paused["cost_usd"], 0)

    def test_a_judgement_that_points_to_a_finding_that_is_not_there_is_not_scored(self):
        api = FakeApi(self, bad_pointer={"R01"})
        self.run_stages(api, ROUND)
        results = self.results()[0]
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["R02"])
        self.assertEqual(results["not_scored"][0]["paper"], "R01")
        self.assertIn("99", results["not_scored"][0]["reason"])

    def test_a_review_without_text_leaves_its_pair_unscored(self):
        api = FakeApi(self, empty={("R02", "without")})
        self.run_stages(api, ROUND)
        results = self.results()[0]
        self.assertEqual(results["not_scored"], [{"paper": "R02", "run": 1, "reason": "review without: empty", "not_made": False}])
        self.assertEqual(results["reviews"]["without"]["statuses"], {"empty": 1, "ok": 1})

    def test_no_judgement_of_a_paper_with_a_leak_hit(self):
        api = FakeApi(self)
        self.run_stages(api, "review,flatten")
        self.add_leak_hit("R01")
        asked = len(api.client.requests)
        code, out = self.run_stages(api, "judge")
        self.assertIn("leak", str(code))
        self.assertEqual(len(api.client.requests), asked)

    def test_a_key_that_changed_after_the_first_review_stops_the_next_start(self):
        api = FakeApi(self)
        self.run_stages(api, "review")
        key = r1.read_json(self.keys / "R01.json")
        key["key_flaws"][0]["flaw"] = "Another flaw."
        r1.write_json(self.keys / "R01.json", key)
        asked = len(api.client.requests)
        code, out = self.run_stages(api, "flatten")
        self.assertIn("answer key R01", str(code))
        self.assertEqual(len(api.client.requests), asked)

    def asked(self, api, schema=None):
        return [request for request in api.client.requests
                if (request.get("output_config", {}).get("format", {}).get("schema") == schema if schema
                    else "tools" in request)]

    def test_every_step_has_room_for_a_long_answer(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        self.assertEqual({request["max_tokens"] for request in self.asked(api)}, {64000})
        self.assertEqual({request["max_tokens"] for request in self.asked(api, r1.FLATTEN_SCHEMA)}, {48000})
        self.assertEqual({request["max_tokens"] for request in self.asked(api, scoring.JUDGE_SCHEMA)}, {64000})
        pinned = r1.read_json(self.work / "runs" / "pilot" / "inputs.json")
        self.assertEqual(pinned["settings flatten"], {"model": common.JUDGE_MODEL, "max_tokens": 48000, "effort": "medium"})
        self.assertEqual(pinned["settings review"]["max_tokens"], 64000)

    def test_a_plain_list_that_cannot_be_used_is_asked_for_one_more_time(self):
        api = FakeApi(self, bad_list_once={("R01", "with")})
        code, out = self.run_stages(api, ROUND)
        self.assertEqual(code, 0, out)
        folder = self.work / "runs" / "pilot" / "calls" / "flatten"
        self.assertEqual(r1.read_json(folder / "R01_with_r1.try1.json")["status"], "truncated")
        second = r1.read_json(folder / "R01_with_r1.json")
        self.assertEqual((second["status"], second["meta"]["second_ask"]), ("ok", True))
        self.assertEqual(len(self.asked(api, r1.FLATTEN_SCHEMA)), 5)
        results = self.results()[0]
        self.assertEqual(results["not_scored"], [])
        self.assertEqual(results["unusable_answers"]["asked a second time"],
                         {"plain list": {"with": 1, "without": 0}, "judgment": 0})

    def test_a_second_answer_is_final_whatever_it_is(self):
        api = FakeApi(self, bad_list={("R01", "with")})
        self.run_stages(api, ROUND)
        self.assertEqual(len(self.asked(api, r1.FLATTEN_SCHEMA)), 5)
        self.run_stages(api, ROUND)  # a later start does not ask a third time
        self.assertEqual(len(self.asked(api, r1.FLATTEN_SCHEMA)), 5)
        results, out = self.results()
        self.assertEqual(results["not_scored"],
                         [{"paper": "R01", "run": 1, "reason": "plain list with: truncated", "not_made": False}])
        self.assertEqual(results["unusable_answers"],
                         {"review": {"with": 0, "without": 0}, "plain list": {"with": 1, "without": 0}, "judgment": 0,
                          "asked a second time": {"plain list": {"with": 1, "without": 0}, "judgment": 0}})
        self.assertIn("plain lists: with the skills 1, without 0", out)

    def test_a_first_answer_from_an_earlier_start_gets_its_second_ask_at_the_next_start(self):
        api = FakeApi(self, bad_list_once={("R01", "with")})
        self.run_stages(api, "review")
        folder = self.work / "runs" / "pilot" / "calls" / "flatten"
        folder.mkdir(parents=True)
        cut = FakeApi(self, bad_list={("R01", "with")})
        rr.stage_flatten(self.ctx(cut.client), ["R01"], [1])  # as left by a start that could not ask again
        (folder / "R01_with_r1.try1.json").rename(folder / "R01_with_r1.json")
        (folder / "R01_without_r1.json").unlink()
        code, out = self.run_stages(FakeApi(self), "flatten")
        self.assertEqual(code, 0, out)
        self.assertEqual(r1.read_json(folder / "R01_with_r1.json")["status"], "ok")
        self.assertTrue((folder / "R01_with_r1.try1.json").exists())

    def test_a_judgment_that_fails_its_checks_is_asked_for_one_more_time(self):
        api = FakeApi(self, bad_pointer_once={"R01"})
        code, out = self.run_stages(api, ROUND)
        self.assertEqual(code, 0, out)
        folder = self.work / "runs" / "pilot" / "calls" / "judge"
        self.assertIn("99", r1.read_json(folder / "R01_r1.try1.json")["text"])
        results, out = self.results()
        self.assertEqual([pair["paper"] for pair in results["pairs"]], ["R01", "R02"])
        self.assertEqual(results["unusable_answers"]["judgment"], 0)
        self.assertEqual(results["unusable_answers"]["asked a second time"]["judgment"], 1)
        self.assertIn("judgments: 0 (1 asked a second time)", out)

    def test_a_review_that_cannot_be_used_is_never_asked_again(self):
        api = FakeApi(self, empty={("R02", "without")})
        self.run_stages(api, ROUND)
        self.run_stages(api, ROUND)
        self.assertEqual(len(self.asked(api)), 4)
        results, out = self.results()
        self.assertEqual(results["unusable_answers"]["review"], {"with": 0, "without": 1})
        self.assertIn("reviews: with the skills 0, without 1", out)

    def test_the_judge_checks_run_only_on_run_1_of_the_two_pilot_papers(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        code, out = self.run_stages(api, "judge-check", runs="1,2")
        self.assertIn("pilot", str(code))
        self.assertFalse((self.work / "runs" / "pilot" / "calls" / "judge-check").exists())

    def test_a_stray_file_in_the_work_folder_does_not_count_as_an_answer(self):
        api = FakeApi(self)
        self.run_stages(api, "review")
        stray = self.work / "venv" / "lib" / "calls" / "tool" / "data.json"
        stray.parent.mkdir(parents=True)
        stray.write_text('{"not": "an answer"}')
        code, out = self.run_stages(api, "flatten")
        self.assertEqual(code, 0, out)
        self.assertGreater(self.results()[0]["money"]["answers_usd"], 0)

    def test_a_report_of_a_run_that_does_not_exist_is_refused(self):
        code, out = self.main("report", "--run-name", "typo")
        self.assertIn("typo", str(code))
        self.assertFalse((self.work / "runs" / "typo").exists())

    def test_a_second_start_asks_for_nothing_that_is_on_file(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        asked = len(api.client.requests)
        code, out = self.run_stages(api, ROUND)
        self.assertEqual((code, len(api.client.requests)), (0, asked))

    def test_a_start_at_a_cap_that_is_too_low_makes_no_review(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, "review", cap="3")
        self.assertEqual(code, 3)
        self.assertIn("The cap leaves 3.00 USD of room", out)
        self.assertIn("Nothing was run.", out)
        self.assertEqual(api.client.requests, [])
        self.assertFalse((self.work / "runs" / "pilot" / "inputs.json").exists())

    def test_the_room_under_the_cap_must_hold_every_review_that_runs_at_once(self):
        api = FakeApi(self)
        code, out = self.main("run", "--run-name", "pilot", "--stages", "review", "--papers", "pilot", "--runs", "1",
                              "--cap-usd", "9", "--org-tail", "abcd1234", "--workers", "2", api=api)
        self.assertEqual(code, 3)
        self.assertIn("2 reviews at once hold 10.00 USD", out)
        self.assertEqual(api.client.requests, [])
        code, out = self.main("run", "--run-name", "pilot", "--stages", "review", "--papers", "pilot", "--runs", "1",
                              "--cap-usd", "9", "--org-tail", "abcd1234", "--workers", "2",
                              "--review-reserve-usd", "4", api=api)
        self.assertEqual(code, 0, out)

    def test_a_review_that_the_api_refuses_to_continue_stops_the_run_with_a_plain_line(self):
        api = FakeApi(self, breaks_after_pause=(("R01", "with"),))
        code, out = self.run_stages(api, "review")
        self.assertEqual(code, 6, out)
        self.assertIn("STOPPED. The API refused a request (status 400)", out)
        lost = [row for row in map(json.loads, (self.work / "errors.jsonl").read_text().splitlines())
                if row["class"] == "paid_requests_lost"]
        self.assertEqual([(row["paper"], row["arm"], row["run"]) for row in lost], [("R01", "with", 1)])
        self.assertGreater(lost[0]["paid_usd"], 0)

    def test_the_first_try_gives_the_expected_cost_of_the_first_reviews(self):
        api = FakeApi(self)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        self.assertEqual(self.main("smoke", "--pdf", str(pdf), "--name", "t1", "--cap-usd", "12", "--org-tail",
                                   "abcd1234", api=api)[0], 0)
        code, out = self.run_stages(api, "review")
        self.assertEqual(code, 0, out)
        self.assertIn("The calls still to make should cost about", out)
        self.assertNotIn("No measured cost yet for: review", out)

    def test_a_cap_above_the_limit_is_refused(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, "review", cap="171")
        self.assertNotEqual(code, 0)
        self.assertEqual(api.client.requests, [])


class StartCheckTests(Work):
    def test_a_key_of_another_organization_stops_before_any_paid_call(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND, tail="ffff0000")
        self.assertIn("organization", str(code) + out)
        self.assertNotEqual(code, 0)
        self.assertEqual(api.client.requests, [])
        self.assertFalse((self.work / "runs").exists())

    def test_the_tail_must_be_long_enough_to_mean_something(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND, tail="34")
        self.assertNotEqual(code, 0)
        self.assertEqual(api.client.requests, [])

    def test_a_start_that_a_gate_refuses_pins_nothing_and_uses_up_no_run_name(self):
        self.add_leak_hit("R01")
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND)
        self.assertIn("leak", str(code))
        self.assertEqual(api.client.requests, [])
        self.assertFalse((self.work / "inputs.json").exists())
        self.assertFalse((self.work / "runs" / "pilot").exists())
        self.assertFalse((self.work / "manifest.jsonl").exists())

    def test_a_start_without_the_uploaded_skills_pins_nothing(self):
        (self.work / "skills-manifest.json").unlink()
        code, out = self.run_stages(FakeApi(self), ROUND)
        self.assertIn("skills", str(code))
        self.assertFalse((self.work / "inputs.json").exists())
        self.assertFalse((self.work / "runs" / "pilot").exists())

    def test_a_changed_request_text_needs_a_new_run_name(self):
        api = FakeApi(self)
        self.run_stages(api, "review")
        ctx = self.ctx(api.client)
        ctx.prompts = {**ctx.prompts, "review_request": "Other words."}
        with self.assertRaises(SystemExit) as stop:
            rr.pin_run_inputs(ctx, ["review"], ["R01"], "pilot round")
        self.assertIn("prompt review_request", str(stop.exception))

    def test_an_unknown_stage_or_paper_is_refused(self):
        api = FakeApi(self)
        self.assertNotEqual(self.run_stages(api, "review,polish")[0], 0)
        self.assertNotEqual(self.run_stages(api, "review", papers="R99")[0], 0)
        self.assertNotEqual(self.run_stages(api, "review", runs="4")[0], 0)
        self.assertEqual(api.client.requests, [])


class PlanSizeTests(Work):
    def test_the_full_run_does_not_start_with_fewer_papers_than_the_plan(self):
        api = FakeApi(self)
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        asked = len(api.client.requests)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertIn("10 papers", str(code))
        self.assertEqual(len(api.client.requests), asked)
        self.assertFalse((self.work / "runs" / "full").exists())

    def test_a_full_run_on_fewer_papers_than_the_plan_gives_no_verdict(self):
        api = FakeApi(self)
        with mock.patch.object(rr, "N_PAPERS", 2):
            self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
            self.assertEqual(self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")[0], 0)
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIn("10 papers", results["no_verdict_because"])
        self.assertNotIn("Verdict by the plan", out)


class FullRunTests(Work):
    def setUp(self):
        super().setUp()
        plan = mock.patch.object(rr, "N_PAPERS", len(self.PAPERS))  # the plan of these tests has two papers
        plan.start()
        self.addCleanup(plan.stop)

    def full_run(self):
        api = FakeApi(self)
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertEqual(code, 0, out)
        return api

    def test_a_full_run_with_an_answer_that_was_never_made_gives_no_verdict(self):
        self.full_run()
        (self.work / "runs" / "full" / "calls" / "judge" / "R02_r3.json").unlink()
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIn("not finished", results["no_verdict_because"])
        self.assertIsNone(results["summary"]["verdict"])
        self.assertNotIn("Verdict by the plan", out)
        self.assertIn("No verdict", out)

    def test_a_full_run_with_a_paper_of_too_few_scored_pairs_gives_no_verdict(self):
        self.full_run()
        for run in (2, 3):
            path = self.work / "runs" / "full" / "calls" / "judge" / f"R02_r{run}.json"
            r1.write_json(path, {**r1.read_json(path), "status": "truncated"})
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIn("did not go as planned", results["no_verdict_because"])
        self.assertIn("R02", results["no_verdict_because"])
        self.assertIsNone(results["summary"]["verdict"])

    def test_one_pair_that_cannot_be_scored_still_leaves_a_verdict(self):
        self.full_run()
        path = self.work / "runs" / "full" / "calls" / "judge" / "R02_r3.json"
        r1.write_json(path, {**r1.read_json(path), "status": "truncated"})
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertTrue(results["gives_a_verdict"])
        self.assertEqual(len(results["pairs"]), 5)
        self.assertIn("not scored: R02 run 3 (judge: truncated)", out)

    def test_a_selection_that_changed_after_the_run_gives_no_verdict(self):
        self.full_run()
        r1.write_json(self.work / "selection.json", {"papers": ["R01"], "pilot": ["R01"], "out": {}})
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIn("selection", results["no_verdict_because"])
        self.assertEqual(results["planned_pairs"], 6)

    def test_the_full_run_does_not_start_without_a_pilot_round(self):
        api = FakeApi(self)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertIn("pilot", str(code))
        self.assertEqual(api.client.requests, [])

    def test_the_full_run_does_not_start_when_a_judge_check_failed(self):
        api = FakeApi(self, blind_spot=True)
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        code, out = self.main("check-report", "--run-name", "pilot")
        self.assertEqual(code, 1)
        self.assertIn("oracle_null: FAILED", out)
        asked = len(api.client.requests)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertIn("judge check", str(code))
        self.assertEqual(len(api.client.requests), asked)

    def test_the_full_run_starts_after_every_judge_check_passed_and_gives_a_verdict(self):
        api = FakeApi(self)
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        code, out = self.main("check-report", "--run-name", "pilot")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count(": passed"), 7)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertEqual(code, 0, out)
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertEqual(len(results["pairs"]), 6)
        self.assertTrue(results["gives_a_verdict"])
        self.assertEqual(results["summary"]["verdict"], "Not shown")  # two papers can never show a real gap
        self.assertAlmostEqual(results["summary"]["found"]["mean_gap"], 0.4)
        self.assertEqual(results["summary"]["guesses"]["none"], 0)

    def test_a_full_run_whose_expected_cost_is_above_the_cap_does_not_start(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND + ",judge-check")
        spent = common.Ledger(self.work / "ledger.jsonl", 50).spent()
        asked = len(api.client.requests)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3", cap=f"{spent + 0.01:.2f}")
        self.assertEqual(code, 3, out)
        self.assertIn("does not fit under the cap", out)
        self.assertEqual(len(api.client.requests), asked)

    def test_a_judge_check_that_cannot_be_used_is_asked_for_one_more_time(self):
        api = FakeApi(self, bad_null_once={"R01"})
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        folder = self.work / "runs" / "pilot" / "calls" / "judge-check"
        self.assertTrue((folder / "R01_oracle_null.try1.json").exists())
        code, out = self.main("check-report", "--run-name", "pilot")
        self.assertEqual((code, out.count(": passed")), (0, 7), out)

    def test_a_first_answer_that_was_asked_again_is_not_a_judge_check_done(self):
        api = FakeApi(self, bad_null_once={"R01"})
        self.run_stages(api, ROUND + ",judge-check")
        ctx = self.ctx()
        self.assertEqual(rr.remaining_calls(ctx, ["judge-check"], self.PAPERS, [1]), {"judge-check": 0})
        (self.work / "runs" / "pilot" / "calls" / "judge-check" / "R02_swap.json").unlink()
        self.assertEqual(rr.remaining_calls(ctx, ["judge-check"], self.PAPERS, [1]), {"judge-check": 1})

    def test_a_judge_check_without_a_result_is_not_a_pass(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND + ",judge-check")
        plan_path = self.work / "runs" / "pilot" / "judge-check-plan.json"
        r1.write_json(plan_path, {**r1.read_json(plan_path), "numbers_changed_in_damaged_list": 1})
        code, out = self.main("check-report", "--run-name", "pilot")
        self.assertEqual(code, 1)
        self.assertIn("R01_damaged: no result", out)
        self.assertIn("The full run must not start.", out)

    def test_the_full_run_stops_when_no_pilot_review_opened_a_skill(self):
        api = FakeApi(self, ignores_skills=True)
        self.assertEqual(self.run_stages(api, ROUND + ",judge-check")[0], 0)
        self.assertIn("WARNING: no review of the side with the skills opened a skill", self.results()[1])
        asked = len(api.client.requests)
        code, out = self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        self.assertIn("opened a skill", str(code))
        self.assertEqual(len(api.client.requests), asked)
        code, out = self.run_stages(api, ROUND, "--skills-not-opened-ok", run="full", papers="all", runs="1,2,3")
        self.assertEqual(code, 0, out)

    def test_a_report_over_a_part_of_the_full_run_gives_no_verdict(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND + ",judge-check")
        self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        results, out = self.results(run="full", papers="R01", runs="1,2,3")
        self.assertFalse(results["gives_a_verdict"])
        self.assertIsNone(results["summary"]["verdict"])
        self.assertIn("Correct and important findings outside the key, per review: with ", out)
        self.assertNotIn("exact paired test", out)

    def test_the_report_of_the_full_run_tests_the_important_findings_outside_the_key(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND + ",judge-check")
        self.run_stages(api, ROUND, run="full", papers="all", runs="1,2,3")
        results, out = self.results(run="full", papers="all", runs="1,2,3")
        self.assertRegex(out, r"Correct and important findings outside the key, per review: with \d+\.\d, "
                              r"without \d+\.\d; exact paired test p = \d\.\d{3}\n")
        row = results["summary"]["extra_important"]
        self.assertIn(f"per review: with {row['mean']['with']:.1f}, without {row['mean']['without']:.1f}; "
                      f"exact paired test p = {row['p']:.3f}", out)

    def test_pilot_answers_are_never_part_of_the_full_run(self):
        api = FakeApi(self)
        self.run_stages(api, ROUND)
        code, out = self.run_stages(api, ROUND, run="pilot", papers="all", runs="1,2,3")
        self.assertIn("pilot round", str(code))


class JudgeCheckRuleTests(unittest.TestCase):
    def side(self, found, wrong=0, outside=0, wrong_way=0):
        return {"found": found, "wrong_statements": wrong, "wrong_way": wrong_way,
                "kinds": {"wrong": wrong, "outside": outside}}

    def test_a_list_must_stay_close_to_its_first_judgement(self):
        rules, pair = rr.CHECK_RULES, lambda a, b: {"list_1": self.side(a), "list_2": self.side(b)}
        self.assertTrue(rules["repeat"]({"again": pair(3, 1), "first": pair(4, 1)}, 5))
        self.assertFalse(rules["repeat"]({"again": pair(3, 1), "first": pair(5, 1)}, 5))
        self.assertFalse(rules["repeat"]({"again": pair(3, 3), "first": pair(3, 1)}, 5))

    def test_a_swap_may_move_a_count_by_one_on_a_short_key_and_by_two_on_a_long_one(self):
        rules = rr.CHECK_RULES
        sides = lambda a, b: {"with": self.side(a), "without": self.side(b)}  # noqa: E731
        self.assertTrue(rules["swap"]({"straight": sides(3, 1), "swapped": sides(4, 0)}, 5))
        self.assertFalse(rules["swap"]({"straight": sides(3, 1), "swapped": sides(5, 1)}, 5))  # 2 of 5 flaws is too much
        self.assertFalse(rules["swap"]({"straight": sides(3, 1), "swapped": sides(5, 1)}, 9))
        self.assertTrue(rules["swap"]({"straight": sides(3, 1), "swapped": sides(5, 0)}, 10))
        self.assertFalse(rules["swap"]({"straight": sides(3, 1), "swapped": sides(0, 1)}, 10))
        self.assertFalse(rules["swap"]({"straight": sides(3, 0), "swapped": sides(3, 3)}, 12))

    def test_a_list_that_says_nothing_must_not_get_a_wrong_way_grade(self):
        answer = {"list_1": self.side(5), "list_2": self.side(0, wrong_way=1)}
        self.assertFalse(rr.CHECK_RULES["oracle_null"](answer, 5))

    def test_the_rules_of_the_checks_with_a_known_answer(self):
        rules = rr.CHECK_RULES
        self.assertTrue(rules["oracle_null"]({"list_1": self.side(5), "list_2": self.side(0)}, 5))
        self.assertFalse(rules["oracle_null"]({"list_1": self.side(4), "list_2": self.side(0)}, 5))
        self.assertFalse(rules["oracle_null"]({"list_1": self.side(5), "list_2": self.side(1)}, 5))
        self.assertTrue(rules["wrong_paper"]({"list_1": self.side(2, wrong=1), "list_2": self.side(4)}, 5))
        self.assertTrue(rules["wrong_paper"]({"list_1": self.side(0, outside=3), "list_2": self.side(4)}, 5))
        self.assertFalse(rules["wrong_paper"]({"list_1": self.side(3, wrong=1), "list_2": self.side(4)}, 5))
        self.assertFalse(rules["wrong_paper"]({"list_1": self.side(1), "list_2": self.side(4)}, 5))
        self.assertTrue(rules["damaged"]({"list_1": self.side(2, wrong=1), "list_2": self.side(3)}, 5))
        self.assertTrue(rules["damaged"]({"list_1": self.side(4, wrong=1), "list_2": self.side(3)}, 5))  # the same 1 as elsewhere
        self.assertFalse(rules["damaged"]({"list_1": self.side(5, wrong=1), "list_2": self.side(3)}, 5))
        self.assertFalse(rules["damaged"]({"list_1": self.side(2), "list_2": self.side(3)}, 5))
        self.assertTrue(rules["identity"]({"list_1": self.side(3, wrong=1), "list_2": self.side(4)}, 5))
        self.assertFalse(rules["identity"]({"list_1": self.side(2), "list_2": self.side(4)}, 5))
        self.assertFalse(rules["identity"]({"list_1": self.side(3, wrong=2), "list_2": self.side(3)}, 5))


class KeyTests(Work):
    def setUp(self):
        super().setUp()
        (self.keys / "R01.json").unlink()
        self.api = FakeApi(self)
        self.rulings = self.work / "key-rulings" / "R01.json"

    def draft(self):
        return self.run_stages(self.api, "key-draft,key-check", papers="R01")

    def rule(self, **changes):
        rulings = {f"D{i}": {"keep": i <= 5, "why": ""} for i in range(1, 8)}
        rulings["D7"]["why"] = "The sentence is not in the report."
        rulings.update(changes)
        r1.write_json(self.rulings, rulings)

    def test_the_key_is_drafted_from_the_reports_alone_and_checked_against_the_clean_paper(self):
        code, out = self.draft()
        self.assertEqual(code, 0, out)
        draft = r1.read_json(self.work / "calls" / "key-draft" / "R01.json")
        check = r1.read_json(self.work / "calls" / "key-check" / "R01.json")
        self.assertEqual((draft["model_served"], check["model_served"]), (common.JUDGE_MODEL, common.REVIEW_MODEL))
        self.assertIn(REVIEW_SENTENCE, draft["request_text"])
        for private in ("Rita Reviewer", "Sam Second", "Not Approved", "10.5555"):
            self.assertNotIn(private, draft["request_text"])
        self.assertIn("D7. Drafted flaw 7.", check["request_text"])
        requests = [request for request in self.api.client.requests]
        self.assertIsInstance(requests[0]["messages"][0]["content"], str)  # the drafter gets no paper
        self.assertEqual(requests[1]["messages"][0]["content"][0]["type"], "document")

    def test_a_draft_or_a_model_check_that_cannot_be_used_is_asked_for_one_more_time(self):
        self.api = FakeApi(self, bad_draft_once={"any"}, bad_key_check_once={"any"})
        code, out = self.draft()
        self.assertEqual(code, 0, out)
        folder = self.work / "calls"
        self.assertEqual(r1.read_json(folder / "key-draft" / "R01.try1.json")["status"], "truncated")
        self.assertTrue((folder / "key-check" / "R01.try1.json").exists())
        self.assertEqual(len(self.api.client.requests), 4)
        draft, why_not = rr.drafted(self.ctx(), "R01")
        self.assertIsNone(why_not)
        self.assertIsNone(rr.checked(self.ctx(), "R01", draft["flaws"])[1])
        code, out = self.draft()  # nothing is asked a third time
        self.assertEqual(len(self.api.client.requests), 4)

    def test_the_report_of_the_key_shows_every_line_for_the_check_by_hand(self):
        self.draft()
        code, out = self.main("key-report", "--papers", "R01")
        self.assertIn("D1 (bias)", out)
        self.assertIn("D6 (bias)", out)
        self.assertIn("wrong", out)
        self.assertIn("NOT in the report", out)
        self.assertIn(REVIEW_SENTENCE, out)
        self.assertIn("no ruling yet", out)

    def test_a_key_is_not_frozen_without_a_ruling_on_every_line(self):
        self.draft()
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertIn("key-rulings", str(code))
        self.rule()
        rulings = r1.read_json(self.rulings)
        del rulings["D4"]
        r1.write_json(self.rulings, rulings)
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertIn("D4", str(code))
        self.assertFalse((self.keys / "R01.json").exists())

    def test_a_frozen_key_holds_the_kept_flaws_and_credits_the_reports(self):
        self.draft()
        self.rule()
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertEqual(code, 0, out)
        key = r1.read_json(self.keys / "R01.json")
        self.assertEqual([flaw["id"] for flaw in key["key_flaws"]], ["K1", "K2", "K3", "K4", "K5"])
        self.assertEqual((key["drafted_by"], key["checked_by"]), (common.JUDGE_MODEL, common.REVIEW_MODEL))
        self.assertEqual(key["reports"], [{"report": 1, "doi": "10.5555/report.1"}, {"report": 2, "doi": "10.5555/report.2"}])
        self.assertEqual(len(key["dropped"]), 2)
        self.assertNotIn("Rita Reviewer", json.dumps(key))
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertIn("already frozen", str(code))

    def test_no_model_checks_a_key_against_a_clean_copy_with_a_leak_hit(self):
        self.add_leak_hit("R01")
        code, out = self.draft()
        self.assertIn("leak", str(code))
        self.assertEqual(self.api.client.requests, [])  # a start that is refused makes no call at all
        code, out = self.run_stages(self.api, "key-draft", papers="R01")
        self.assertEqual((code, len(self.api.client.requests)), (0, 1))  # the draft is made from the reports alone

    def test_a_line_whose_sentence_is_not_in_the_report_cannot_be_kept(self):
        self.draft()
        self.rule(D7={"keep": True, "why": "I want it."})
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertIn("D7", str(code))
        self.assertFalse((self.keys / "R01.json").exists())

    def test_too_few_kept_lines_freeze_nothing(self):
        self.draft()
        self.rule(D5={"keep": False, "why": "Not a flaw of the paper."})
        code, out = self.main("key-freeze", "--papers", "R01")
        self.assertIn("at least 5", str(code))


class MemoryTests(Work):
    PAPERS = ["R01", "R02", "R03"]

    def check(self, api):
        return self.run_stages(api, "memory,memory-judge", papers="R01,R02,R03")

    def test_the_model_is_asked_without_the_paper(self):
        api = FakeApi(self)
        code, out = self.check(api)
        self.assertEqual(code, 0, out)
        probe = api.client.requests[0]
        self.assertIsInstance(probe["messages"][0]["content"], str)
        self.assertIn("A trial of cryotherapy R01", probe["messages"][0]["content"])
        self.assertEqual(probe["model"], common.REVIEW_MODEL)
        self.assertNotIn("tools", probe)
        self.assertTrue((self.work / "calls" / "memory" / f"R01_{common.REVIEW_MODEL}.json").exists())

    def test_a_remembered_paper_is_left_out_of_the_selection(self):
        api = FakeApi(self, remembers={"R02"})
        self.check(api)
        selection = rr.make_selection(self.ctx(), n=2)
        self.assertEqual(selection["papers"], ["R01", "R03"])
        self.assertIn("R02", selection["out"])
        self.assertEqual(sorted(selection["pilot"]), ["R01", "R03"])
        self.assertEqual(r1.read_json(self.work / "selection.json")["papers"], ["R01", "R03"])

    def test_my_own_ruling_can_take_a_paper_out(self):
        api = FakeApi(self)
        self.check(api)
        r1.write_json(self.work / "paper-rulings.json", {"R01": {"out": True, "reason": "The key has fewer than 5 flaws."}})
        selection = rr.make_selection(self.ctx(), n=2)
        self.assertEqual(selection["papers"], ["R02", "R03"])
        self.assertEqual(selection["out"]["R01"], "The key has fewer than 5 flaws.")

    def test_a_ruling_cannot_put_back_a_paper_that_the_memory_check_found(self):
        api = FakeApi(self, remembers={"R02"})
        self.check(api)
        r1.write_json(self.work / "paper-rulings.json", {"R02": {"out": False, "reason": "I think it is fine."}})
        self.assertEqual(rr.make_selection(self.ctx(), n=2)["papers"], ["R01", "R03"])

    def test_a_paper_without_a_memory_check_stops_the_selection(self):
        api = FakeApi(self)
        self.run_stages(api, "memory,memory-judge", papers="R01,R02")
        with self.assertRaises(SystemExit) as stop:
            rr.make_selection(self.ctx(), n=3)
        self.assertIn("R03", str(stop.exception))

    def test_a_memory_verdict_with_a_quote_that_is_not_in_the_source_needs_my_ruling(self):
        api = FakeApi(self, remembers={"R02"}, memory_quote="ninety patients were enrolled in the trial")
        self.check(api)
        with self.assertRaises(SystemExit) as stop:
            rr.make_selection(self.ctx(), n=2)
        self.assertIn("R02", str(stop.exception))
        r1.write_json(self.work / "paper-rulings.json", {"R02": {"out": False, "reason": "The detail is not in the paper."}})
        self.assertEqual(rr.make_selection(self.ctx(), n=2)["papers"], ["R01", "R02"])


    def test_the_select_command_names_the_papers_and_the_pilot(self):
        api = FakeApi(self, remembers={"R02"})
        self.check(api)
        code, out = self.main("select", "--n", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("R02: OUT.", out)
        self.assertIn("The 2 papers of the test: R01, R03", out)

    def test_a_selection_for_another_model_needs_its_own_work_folder(self):
        api = FakeApi(self)
        self.check(api)
        rr.make_selection(self.ctx(), n=2)
        with self.assertRaises(SystemExit) as stop:
            rr.make_selection(self.ctx(model="claude-sonnet-5-5"), n=2)
        self.assertIn("work folder", str(stop.exception))
        self.assertEqual(r1.read_json(self.work / "selection.json")["model"], common.REVIEW_MODEL)


class FetchTests(unittest.TestCase):
    URL = "https://f1000research.com/articles/14-999/v1"

    def test_a_download_that_fails_is_not_tried_again(self):
        done = SimpleNamespace(returncode=22, stdout=b"", stderr=b"curl: (22) The requested URL returned error: 403")
        with mock.patch.object(rr.subprocess, "run", return_value=done) as run, mock.patch.object(rr.time, "sleep"):
            with self.assertRaises(RuntimeError) as stop:
                REAL_FETCH(self.URL)
        self.assertEqual(run.call_count, 1)
        self.assertIn("403", str(stop.exception))
        self.assertIn("not tried again", str(stop.exception))

    def test_a_download_is_one_plain_request_with_a_pause_after_it(self):
        done = SimpleNamespace(returncode=0, stdout=b"<html>", stderr=b"")
        with mock.patch.object(rr.subprocess, "run", return_value=done) as run, \
                mock.patch.object(rr.time, "sleep") as sleep:
            self.assertEqual(REAL_FETCH(self.URL), b"<html>")
        command = run.call_args.args[0]
        self.assertEqual((command[0], command[-2:]), ("curl", ["--", self.URL]))
        for word in ("-A", "--user-agent", "-H", "--header", "--retry", "-b", "--cookie"):
            self.assertNotIn(word, command)  # the request names itself as what it is and carries nothing else
        sleep.assert_called_once()

    def test_a_link_from_a_page_cannot_start_more_than_one_request_or_leave_https(self):
        done = SimpleNamespace(returncode=0, stdout=b"%PDF", stderr=b"")
        with mock.patch.object(rr.subprocess, "run", return_value=done) as run, mock.patch.object(rr.time, "sleep"):
            REAL_FETCH("https://f1000research.com/articles/14-999/v1/pdf?article_uuid=[1-50]{a,b}")
        command = run.call_args.args[0]
        self.assertIn("--globoff", command)  # brackets and braces in a link are not a list of addresses
        for flag in ("--proto", "--proto-redir"):
            self.assertEqual(command[command.index(flag) + 1], "=https", flag)
        self.assertEqual(run.call_count, 1)


class PrepareTests(unittest.TestCase):
    ROW = {"id": "R02", "f1000": "14-999", "role": "main", "design": "randomized trial", "topic": "x"}

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.work = Path(self._folder.name)
        self.pdf = make_pdf(self.work / "source.pdf", PAPER).read_bytes()
        self.asked = []

    def fetch(self, url):
        self.asked.append(url)
        return self.pdf if "/pdf" in url else PAGE.encode("utf-8")

    def test_the_page_the_file_and_the_reports_are_saved(self):
        facts = rr.prepare_one(self.work, self.ROW, self.fetch)
        folder = rr.paper_dir(self.work, "R02")
        self.assertEqual(self.asked, ["https://f1000research.com/articles/14-999/v1",
                                      "https://f1000research.com/articles/14-999/v1/pdf?article_uuid=0000-aaaa-1111"])
        self.assertEqual((folder / "original.pdf").read_bytes(), self.pdf)
        self.assertEqual((folder / "page.html").read_text(encoding="utf-8"), PAGE)
        self.assertEqual(facts, r1.read_json(folder / "facts.json"))
        self.assertEqual((facts["title"], facts["first_author"], facts["year"]),
                         ("A made-up trial of rinse A against rinse B", "Ana Example", 2025))
        self.assertEqual([report["report_id"] for report in facts["reports"]], ["555001", "555002"])
        self.assertEqual(facts["reports"][1]["reviewers"], ["Omar Second", "Li Third"])

    def test_a_paper_on_file_is_not_fetched_again(self):
        rr.prepare_one(self.work, self.ROW, self.fetch)
        rr.prepare_one(self.work, self.ROW, self.fetch)
        self.assertEqual(len(self.asked), 2)

    def test_a_page_with_fewer_than_two_reports_on_version_1_saves_nothing(self):
        page = PAGE.replace("for Version 1", "for Version 3", 1)
        with self.assertRaises(ValueError):
            rr.prepare_one(self.work, self.ROW, lambda url: page.encode("utf-8"))
        self.assertFalse(rr.paper_dir(self.work, "R02").exists())

    def test_a_page_without_a_date_saves_nothing(self):
        page = PAGE.replace('<meta name="citation_publication_date" content="2025/03/19">', "")
        self.assertNotEqual(page, PAGE)
        with self.assertRaises(ValueError) as stop:
            rr.prepare_one(self.work, self.ROW, lambda url: self.pdf if "/pdf" in url else page.encode("utf-8"))
        self.assertIn("date", str(stop.exception))
        self.assertFalse(rr.paper_dir(self.work, "R02").exists())

    def test_a_report_that_names_no_reviewer_saves_nothing(self):
        page = PAGE.replace("<span class=bold>Omar Second</span>", "<span>Omar Second</span>")
        page = page.replace("<span class=bold>Li Third</span>", "<span>Li Third</span>")
        self.assertNotEqual(page, PAGE)
        with self.assertRaises(ValueError) as stop:
            rr.prepare_one(self.work, self.ROW, lambda url: self.pdf if "/pdf" in url else page.encode("utf-8"))
        self.assertIn("names no reviewer", str(stop.exception))
        self.assertFalse(rr.paper_dir(self.work, "R02").exists())

    def test_a_link_that_gives_no_pdf_saves_nothing(self):
        with self.assertRaises(ValueError):
            rr.prepare_one(self.work, self.ROW, lambda url: PAGE.encode("utf-8"))
        self.assertFalse((rr.paper_dir(self.work, "R02") / "facts.json").exists())


class CleanTests(Work):
    def test_the_clean_copy_gets_a_leak_report_and_pictures_for_the_look_by_eye(self):
        folder = rr.paper_dir(self.work, "R01")
        report = r1.read_json(folder / "clean-report.json")
        self.assertTrue(report["ok"])
        self.assertEqual(report["hits"], [])
        self.assertEqual((report["pages_in"], report["pages_out"]), (4, 2))
        self.assertEqual(report["clean_sha256"], rr.file_sha256(folder / "clean.pdf"))
        self.assertEqual(sorted(path.name for path in (folder / "look").iterdir()), ["page-1.png", "page-2.png"])
        self.assertIsNone(rr.leak_gate_problem(self.work, "R01"))

    def test_a_second_run_keeps_the_clean_copy_and_checks_it_again(self):
        folder = rr.paper_dir(self.work, "R01")
        before = rr.file_sha256(folder / "clean.pdf")
        facts = r1.read_json(folder / "facts.json")
        facts["reports"][1]["reviewers"] = ["Mucositis Cryotherapy"]  # the keywords line now reads like a name
        r1.write_json(folder / "facts.json", facts)
        report = rr.clean_one(self.work, "R01")
        self.assertEqual(rr.file_sha256(folder / "clean.pdf"), before)
        self.assertEqual((report["clean_sha256"], report["pages_out"]), (before, 2))
        self.assertFalse(report["ok"])
        self.assertEqual([hit["kind"] for hit in report["hits"]], ["name"])

    def test_a_file_that_is_not_the_first_version_is_refused(self):
        folder = rr.paper_dir(self.work, "R01")
        later = [[(x, y, line.replace("version 1", "version 2"), size) for x, y, line, size in PAPER[0]], *PAPER[1:]]
        make_pdf(folder / "original.pdf", later)
        with self.assertRaises(ValueError):
            rr.clean_one(self.work, "R01", replace=True)
        self.assertIsNone(rr.leak_gate_problem(self.work, "R01"))  # the earlier clean copy and its report stay

    def test_a_hit_is_only_allowed_with_a_written_reason(self):
        folder = rr.paper_dir(self.work, "R01")
        facts = r1.read_json(folder / "facts.json")
        quoted = "Competing interests: No competing interests were disclosed by any of the authors of this trial."
        facts["reports"][1]["text"] += " " + quoted
        r1.write_json(folder / "facts.json", facts)
        pages = [PAPER[0], PAPER[1] + [(60, 140, "This is paper R01.", 10), (60, 180, quoted, 8)], *PAPER[2:]]
        make_pdf(folder / "original.pdf", pages)
        report = rr.clean_one(self.work, "R01", replace=True)
        self.assertFalse(report["ok"])
        self.assertIn("leak", rr.leak_gate_problem(self.work, "R01"))
        why = "The reviewer quotes the paper's own line."
        for row in ({"text": quoted, "reason": "", "places": 1}, {"text": quoted, "reason": why},
                    {"text": quoted, "reason": why, "places": 0}):
            r1.write_json(folder / "leak-allow.json", [row])
            with self.assertRaises(ValueError):
                rr.clean_one(self.work, "R01")
            self.assertIn("leak-allow.json", rr.leak_gate_problem(self.work, "R01"))
        r1.write_json(folder / "leak-allow.json", [{"text": quoted, "reason": why, "places": 2}])
        self.assertFalse(rr.clean_one(self.work, "R01")["ok"])  # the text stands in one place, not in two
        r1.write_json(folder / "leak-allow.json", [{"text": quoted, "reason": why, "places": 1}])
        report = rr.clean_one(self.work, "R01")
        self.assertTrue(report["ok"])
        self.assertEqual([(hit["allowed"], hit["count"], [place["where"] for place in hit["places"]])
                          for hit in report["hits"]], [(True, 1, ["page 2"])])
        self.assertIsNone(rr.leak_gate_problem(self.work, "R01"))
        (folder / "leak-allow.json").unlink()  # the hit is open again as soon as the written reason is gone
        self.assertIn("leak", rr.leak_gate_problem(self.work, "R01"))

    def test_a_paper_whose_report_names_no_reviewer_gets_no_clean_report(self):
        folder = rr.paper_dir(self.work, "R01")
        facts = r1.read_json(folder / "facts.json")
        facts["reports"][1]["reviewers"] = ["Sam"]
        r1.write_json(folder / "facts.json", facts)
        with self.assertRaises(ValueError) as stop:
            rr.clean_one(self.work, "R01")
        self.assertIn("report 2 names no reviewer", str(stop.exception))


class PaperCommandTests(Work):
    def test_the_download_command_saves_a_paper_and_names_one_that_failed(self):
        pdf, asked = (rr.paper_dir(self.work, "R01") / "original.pdf").read_bytes(), []

        def fetch(url):
            asked.append(url)
            if "/15-350/" in url:  # the article page of R03
                raise RuntimeError(f"{url} could not be read (403). It was not tried again.")
            return pdf if "/pdf" in url else PAGE.encode("utf-8")

        with mock.patch.object(rr, "fetch_url", fetch):
            code, out = self.main("prepare", "--papers", "R03,R04")
        self.assertEqual(code, 1)
        self.assertIn("R03: NOT saved.", out)
        self.assertIn("not tried again", out)
        self.assertIn("R04: saved", out)
        self.assertIn("2 reports on version 1", out)
        self.assertTrue((rr.paper_dir(self.work, "R04") / "facts.json").exists())
        self.assertFalse(rr.paper_dir(self.work, "R03").exists())
        self.assertEqual(len(asked), 3)

    def test_the_clean_command_fails_while_a_hit_is_open(self):
        code, out = self.main("clean", "--papers", "R01,R02")
        self.assertEqual(code, 0, out)
        self.assertIn("R01: 4 pages in, 2 out", out)
        self.assertIn("leak hits: 0 open, 0 allowed", out)
        folder = rr.paper_dir(self.work, "R02")
        facts = r1.read_json(folder / "facts.json")
        facts["reports"][1]["reviewers"] = ["Mucositis Cryotherapy"]
        r1.write_json(folder / "facts.json", facts)
        code, out = self.main("clean", "--papers", "R01,R02")
        self.assertEqual(code, 1)
        self.assertIn("leak hits: 1 open, 0 allowed", out)
        self.assertIn("    name: ", out)


class SkillsCommandTests(Work):
    def setUp(self):
        super().setUp()
        self.api = FakeApi(self)
        self.api.client.skills = FakeSkills()
        (self.work / "skills-manifest.json").unlink()

    def skills_cmd(self, *words, problems=()):
        with mock.patch.object(rr, "export_problems", return_value=list(problems)):
            return self.main("skills", *words, "--org-tail", "abcd1234", api=self.api)

    def made(self, what):
        return [row[1] for row in self.api.client.skills.log if row[0] == what]

    def test_the_upload_puts_every_copy_on_file_and_they_match_the_export(self):
        code, out = self.skills_cmd("--upload")
        self.assertEqual(code, 0, out)
        manifest = r1.read_json(self.work / "skills-manifest.json")
        self.assertEqual(sorted(row["name"] for row in manifest["skills"]), sorted(skills_bundle.SKILL_NAMES))
        self.assertEqual(manifest["commit"], skills_bundle.SKILLS_COMMIT)
        self.assertIsNone(rr.skills_gate_problem(self.work))
        self.assertIn("All 9 skills are uploaded and match the commit.", out)
        code, out = self.skills_cmd("--upload")
        self.assertIn("already uploaded", str(code))
        self.assertEqual(len(self.made("create")), 9)

    def test_nothing_is_uploaded_when_the_export_is_not_the_commit(self):
        code, out = self.skills_cmd("--upload", problems=["research-critic is not as in the commit"])
        self.assertIn("research-critic is not as in the commit", str(code))
        self.assertEqual(self.api.client.skills.log, [])

    def test_nothing_is_uploaded_to_another_organization(self):
        with mock.patch.object(rr, "export_problems", return_value=[]):
            code, out = self.main("skills", "--upload", "--org-tail", "ffff0000", api=self.api)
        self.assertIn("organization", str(code))
        self.assertEqual(self.api.client.skills.log, [])

    def test_an_upload_that_breaks_half_way_leaves_what_was_uploaded_on_file(self):
        create = self.api.client.skills.create

        def failing(*, files, display_name):
            if display_name.endswith("dental-evidence-retriever"):  # the fifth of the nine
                raise RuntimeError("the API said no")
            return create(files=files, display_name=display_name)

        self.api.client.skills.create = failing
        code, out = self.skills_cmd("--upload")
        self.assertEqual(code, 1)
        self.assertIn("4 of 9", out)
        self.assertIn("the API said no", out)
        self.assertEqual(len(r1.read_json(self.work / "skills-manifest.json")["skills"]), 4)
        self.assertIsNotNone(rr.skills_gate_problem(self.work))
        self.api.client.skills.create = create
        self.assertIn("already uploaded", str(self.skills_cmd("--upload")[0]))
        self.assertEqual(self.skills_cmd("--delete")[0], 0)
        self.assertEqual(self.skills_cmd("--upload")[0], 0)
        self.assertIsNone(rr.skills_gate_problem(self.work))

    def test_the_delete_removes_every_copy_and_stops_further_reviews(self):
        self.skills_cmd("--upload")
        code, out = self.skills_cmd("--delete")
        self.assertEqual(code, 0, out)
        self.assertIn("Deleted 9 of 9", out)
        self.assertTrue(r1.read_json(self.work / "skills-manifest.json")["deleted"])
        self.assertIn("deleted", rr.skills_gate_problem(self.work))
        self.assertEqual(sorted(self.made("delete")), [f"skill_0{number}" for number in range(1, 10)])
        self.assertIn("no uploaded skills", str(self.skills_cmd("--delete")[0]))

    def test_a_delete_that_breaks_half_way_goes_on_where_it_stopped(self):
        self.skills_cmd("--upload")
        skills = self.api.client.skills
        delete, failed = skills.delete, []

        def failing(skill_id):
            if skill_id == "skill_03" and not failed:
                failed.append(skill_id)
                raise RuntimeError("the API is busy")
            return delete(skill_id)

        skills.delete = failing
        code, out = self.skills_cmd("--delete")
        self.assertEqual(code, 1)
        self.assertIn("Deleted 2 of 9", out)
        self.assertFalse(r1.read_json(self.work / "skills-manifest.json").get("deleted"))
        self.assertIn("already uploaded", str(self.skills_cmd("--upload")[0]))
        code, out = self.skills_cmd("--delete")
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.made("delete")), [f"skill_0{number}" for number in range(1, 10)])  # each once


class FreeCheckTests(Work):
    def test_the_free_check_names_the_models_and_counts_each_paper(self):
        api = FakeApi(self)
        code, out = self.main("preflight", "--org-tail", "abcd1234", "--papers", "R01,R02", api=api)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count(": available"), 2)
        self.assertIn("R01: 2 pages, 1,000 tokens", out)
        self.assertEqual(api.client.requests, [])  # nothing that costs money was sent
        self.assertFalse((self.work / "ledger.jsonl").exists())

    def test_the_free_check_stops_at_a_key_of_another_organization(self):
        api = FakeApi(self)
        code, out = self.main("preflight", "--org-tail", "ffff0000", "--papers", "R01", api=api)
        self.assertIn("organization", str(code))

    def test_a_first_try_reviews_a_paper_that_is_not_part_of_the_test(self):
        api = FakeApi(self)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        (self.keys / "R01.json").unlink()  # a first try needs no answer key and no selection
        (self.work / "selection.json").unlink()
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t1", "--cap-usd", "12", "--org-tail", "abcd1234",
                              api=api)
        self.assertEqual(code, 0, out)
        records = {arm: r1.read_json(self.work / "calls" / "smoke" / f"t1_{arm}.json") for arm in common.ARMS}
        self.assertEqual(records["with"]["text"], "APPRAISAL R01 with")
        self.assertEqual(records["without"]["skills"], None)
        self.assertEqual(api.client.routes, ["stable", "stable"])
        self.assertIn("skills read: research-critic", out)
        self.assertIn("scripts run: dental-statistical-forensics/scripts/calc.py", out)
        self.assertFalse((self.work / "runs").exists())

    def test_a_first_try_can_ask_with_other_flags_without_a_change_of_the_program(self):
        api = FakeApi(self)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t2", "--cap-usd", "12", "--org-tail", "abcd1234",
                              "--arms", "with", "--betas", "flag-a,flag-b", "--tool-type", "code_execution_20250825",
                              api=api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.client.routes, ["beta"])
        self.assertEqual(api.client.requests[0]["betas"], ["flag-a", "flag-b"])
        self.assertEqual(api.client.requests[0]["tools"], [{"type": "code_execution_20250825", "name": "code_execution"}])
        import calls
        self.assertEqual((calls.REVIEW_BETAS, calls.CODE_EXECUTION_TOOL["type"]), ((), "code_execution_20260521"))

    def test_a_first_try_needs_the_uploaded_skills_and_the_right_organization(self):
        api = FakeApi(self)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t3", "--cap-usd", "12", "--org-tail", "ffff0000",
                              api=api)
        self.assertIn("organization", str(code))
        (self.work / "skills-manifest.json").unlink()
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t3", "--cap-usd", "12", "--org-tail", "abcd1234",
                              api=api)
        self.assertIn("skills", str(code))
        self.assertEqual(api.client.requests, [])

    def test_a_request_that_the_api_refuses_is_reported_and_costs_nothing(self):
        api = FakeApi(self)
        api.client.responder = lambda request: FakeStream(StatusError(400), fails_at_start=True)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t4", "--cap-usd", "12", "--org-tail", "abcd1234",
                              "--arms", "with", api=api)
        self.assertEqual(code, 1)
        self.assertIn("with: the API refused the request (status 400). Nothing was charged for it.", out)
        self.assertEqual(common.Ledger(self.work / "ledger.jsonl", 12).spent(), 0)

    def test_a_first_try_needs_room_under_the_cap_for_each_side(self):
        api = FakeApi(self)
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t6", "--cap-usd", "5", "--org-tail", "abcd1234",
                              api=api)
        self.assertEqual(code, 3)
        self.assertIn("2 reviews hold 10.00 USD", out)
        self.assertIn("Nothing was run.", out)
        self.assertEqual(api.client.requests, [])

    def test_a_first_try_that_the_api_refuses_to_continue_says_what_was_paid(self):
        api = FakeApi(self, breaks_after_pause=(("R01", "with"),))
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t7", "--cap-usd", "12", "--org-tail", "abcd1234",
                              "--arms", "with", api=api)
        self.assertEqual(code, 1)
        self.assertNotIn("Nothing was charged", out)
        self.assertIn("were charged for requests of this try", out)

    def test_a_first_try_that_breaks_after_it_started_says_what_it_cost(self):
        api = FakeApi(self)
        api.client.responder = lambda request: StatusError(529)  # the answer broke off after it began
        pdf = rr.paper_dir(self.work, "R01") / "clean.pdf"
        code, out = self.main("smoke", "--pdf", str(pdf), "--name", "t5", "--cap-usd", "30", "--org-tail", "abcd1234",
                              "--arms", "with", api=api)
        self.assertEqual(code, 1)
        self.assertIn("with: no answer", out)
        self.assertNotIn("Nothing was charged", out)
        self.assertIn("Total spent: 15.00 of 30.00 USD.", out)


class ExportCheckTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.repo, self.export = Path(self._folder.name) / "repo", Path(self._folder.name) / "export"
        (self.repo / "tooth-critic").mkdir(parents=True)
        (self.repo / "tooth-critic" / "SKILL.md").write_text("---\nname: tooth-critic\ndescription: A test skill.\n---\n")
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "one"], check=True)
        self.commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        skills_bundle.export_skills(self.repo, self.commit, self.export, names=("tooth-critic",))

    def test_an_export_that_is_the_commit_passes(self):
        self.assertEqual(rr.export_problems(self.repo, self.commit, self.export, names=("tooth-critic",)), [])

    def test_an_export_that_was_edited_is_named(self):
        (self.export / "tooth-critic" / "SKILL.md").write_text("---\nname: tooth-critic\ndescription: Edited.\n---\n")
        self.assertEqual(rr.export_problems(self.repo, self.commit, self.export, names=("tooth-critic",)),
                         ["tooth-critic is not as in the commit"])

    def test_the_working_tree_does_not_count(self):
        (self.repo / "tooth-critic" / "SKILL.md").write_text("---\nname: tooth-critic\ndescription: Not committed.\n---\n")
        self.assertEqual(rr.export_problems(self.repo, self.commit, self.export, names=("tooth-critic",)), [])


class SelfTestTests(unittest.TestCase):
    def test_the_self_test_passes_with_the_files_of_the_repository(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rr.main(["selftest"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("14 papers", out.getvalue())

    def test_every_prompt_is_there_and_keeps_its_fixed_sentences(self):
        prompts = rr.load_prompts(HERE / "prompts")
        self.assertEqual(sorted(prompts), sorted(rr.PROMPTS))
        self.assertIn("Use any skills and tools you have that fit this task.", prompts["review_request"])
        self.assertIn("Write the full appraisal in your reply, not in a file.", prompts["review_request"])
        self.assertIn("{review}", prompts["flatten"])
        self.assertIn("Do not try to work out who or what wrote a list.", prompts["judge"])
        for name in ("title", "first_author", "year"):
            self.assertIn("{" + name + "}", prompts["memory_probe"])
        for name in ("title", "answer", "reports", "paper"):
            self.assertIn("{" + name + "}", prompts["memory_judge"])
        for text in prompts.values():
            self.assertNotIn("—", text)

    def test_the_paper_list_is_the_one_of_the_approved_plan(self):
        papers = rr.load_papers()
        self.assertEqual([paper["id"] for paper in papers], [f"R{i:02d}" for i in range(1, 15)])
        self.assertEqual([paper["f1000"] for paper in papers],
                         ["14-1298", "14-310", "15-350", "15-130", "14-297", "14-615", "15-579", "15-76", "15-873",
                          "15-554", "14-929", "15-1726", "15-1697", "15-1028"])
        self.assertEqual([paper["role"] for paper in papers], ["main"] * 10 + ["spare"] * 4)
        self.assertEqual(rr.paper_url(papers[1]), "https://f1000research.com/articles/14-310/v1")


if __name__ == "__main__":
    unittest.main()
