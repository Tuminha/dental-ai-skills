#!/usr/bin/env python3
"""Offline tests for calls.py: no network call and no API key needed."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import calls  # noqa: E402
import common  # noqa: E402
from fakes import (FABLE, OPUS, FakeClient, FakeStream, StatusError, bash_result, fake_message, read_lines,  # noqa: E402
                   request_for, text_block, thinking_block, tool_error, tool_use, view_result)

r1 = common.r1
SKILLS = [{"type": "custom", "skill_id": "skill_01", "version": "1700"}]
META = {"stage": "review", "paper": "R01", "arm": "with", "run": 1}


class ReviewRequestTests(unittest.TestCase):
    def test_the_without_side_gets_the_paper_the_words_and_the_tool(self):
        request = calls.review_request("without", OPUS, "QUJD", "Appraise the paper.")
        self.assertEqual(request["model"], OPUS)
        self.assertEqual(request["max_tokens"], 64000)
        self.assertEqual(request["thinking"], {"type": "adaptive"})
        self.assertEqual(request["output_config"], {"effort": "medium"})
        self.assertEqual(request["tools"], [{"type": "code_execution_20260521", "name": "code_execution"}])
        document, text = request["messages"][0]["content"]
        self.assertEqual(document["source"]["data"], "QUJD")
        self.assertEqual(document["cache_control"], {"type": "ephemeral"})
        self.assertEqual(text, {"type": "text", "text": "Appraise the paper."})
        for absent in ("container", "system", "betas"):
            self.assertNotIn(absent, request)

    def test_the_only_difference_of_the_with_side_is_the_list_of_skills(self):
        without = calls.review_request("without", OPUS, "QUJD", "Appraise the paper.")
        with_skills = calls.review_request("with", OPUS, "QUJD", "Appraise the paper.", SKILLS)
        self.assertEqual(with_skills.pop("container"), {"skills": SKILLS})
        self.assertEqual(with_skills, without)

    def test_the_sides_cannot_be_mixed_up(self):
        with self.assertRaises(ValueError):
            calls.review_request("with", OPUS, "QUJD", "x")
        with self.assertRaises(ValueError):
            calls.review_request("with", OPUS, "QUJD", "x", [])
        with self.assertRaises(ValueError):
            calls.review_request("without", OPUS, "QUJD", "x", SKILLS)
        with self.assertRaises(ValueError):
            calls.review_request("both", OPUS, "QUJD", "x")

    def test_a_beta_flag_goes_to_both_sides_when_one_is_set(self):
        with mock.patch.object(calls, "REVIEW_BETAS", ("code-execution-2025-08-25",)):
            self.assertEqual(calls.review_request("without", OPUS, "QUJD", "x")["betas"], ["code-execution-2025-08-25"])
            self.assertEqual(calls.review_request("with", OPUS, "QUJD", "x", SKILLS)["betas"], ["code-execution-2025-08-25"])


class ToolLogTests(unittest.TestCase):
    BLOCKS = [
        thinking_block(),
        text_block("I will read the skill first."),
        tool_use("t1", "bash_code_execution", command="cat /skills/research-critic/SKILL.md"),
        bash_result("t1", stdout="# Research Critic\n" + "x" * 30000),
        tool_use("t2", "text_editor_code_execution", command="view",
                 path="/skills/dental-statistical-forensics/references/core-numerical-audit.md"),
        view_result("t2", "file text of 21 chars"),
        tool_use("t3", "bash_code_execution",
                 command="cd /skills/dental-statistical-forensics/scripts && python3 stats_forensics_calculator.py ci --mean 1"),
        bash_result("t3", stdout="CI 0.1 to 0.9", return_code=0),
        tool_use("t4", "bash_code_execution", command="python missing.py"),
        tool_error("t4", "unavailable"),
        text_block("The appraisal."),
        tool_use("t5", "bash_code_execution", command="echo still running"),
    ]

    def test_each_tool_call_is_logged_with_its_result(self):
        log = calls.tool_log(self.BLOCKS)
        self.assertEqual([entry["id"] for entry in log], ["t1", "t2", "t3", "t4", "t5"])
        self.assertEqual(log[0]["name"], "bash_code_execution")
        self.assertEqual(log[0]["input"], {"command": "cat /skills/research-critic/SKILL.md"})
        self.assertEqual(log[2]["result"], {"type": "bash_code_execution_result", "return_code": 0,
                                            "stdout": "CI 0.1 to 0.9", "stderr": ""})
        self.assertEqual(log[1]["result"], {"type": "text_editor_code_execution_view_result", "chars": 21,
                                            "head": "file text of 21 chars"})
        self.assertEqual(log[3]["result"], {"type": "bash_code_execution_tool_result_error", "error_code": "unavailable"})

    def test_long_output_is_cut_and_a_call_without_result_is_marked(self):
        log = calls.tool_log(self.BLOCKS)
        self.assertEqual(len(log[0]["result"]["stdout"]), calls.OUTPUT_LIMIT)
        self.assertIsNone(log[4]["result"])

    def test_the_text_of_a_turn_is_all_its_text_with_a_gap_where_a_tool_ran(self):
        self.assertEqual(calls.turn_text(self.BLOCKS), "I will read the skill first.\n\nThe appraisal.")
        self.assertEqual(calls.turn_text([text_block("One. "), text_block("Two.")]), "One. Two.")
        self.assertEqual(calls.turn_text([tool_use("t1", "bash_code_execution", command="ls")]), "")

    def test_skills_and_scripts_that_were_used_are_named(self):
        names = ["research-critic", "dental-statistical-forensics", "dental-paper-fetch"]
        scripts = ["dental-statistical-forensics/scripts/stats_forensics_calculator.py",
                   "dental-paper-fetch/scripts/paper_fetch.py"]
        used = calls.skills_used(calls.tool_log(self.BLOCKS), names, scripts)
        self.assertEqual(used, {
            "skills_read": ["research-critic"],
            "skill_files": ["dental-statistical-forensics/references/core-numerical-audit.md", "research-critic/SKILL.md"],
            "scripts_run": ["dental-statistical-forensics/scripts/stats_forensics_calculator.py"],
            "scripts_help_only": [], "tool_calls": 5})

    def test_reading_a_script_is_not_running_it(self):
        log = calls.tool_log([tool_use("t1", "bash_code_execution",
                                       command="cat /skills/dental-paper-fetch/scripts/paper_fetch.py | head")])
        used = calls.skills_used(log, ["dental-paper-fetch"], ["dental-paper-fetch/scripts/paper_fetch.py"])
        self.assertEqual(used["scripts_run"], [])
        self.assertEqual(used["skill_files"], ["dental-paper-fetch/scripts/paper_fetch.py"])
        self.assertEqual(used["skills_read"], [])

    def test_listing_the_skills_folder_reads_no_skill(self):
        log = calls.tool_log([tool_use("t1", "bash_code_execution", command="ls /skills /skills/research-critic")])
        self.assertEqual(calls.skills_used(log, ["research-critic"], [])["skills_read"], [])

    CALC = "dental-statistical-forensics/scripts/stats_forensics_calculator.py"

    def used(self, command, **more):
        log = calls.tool_log([tool_use("t1", "bash_code_execution", command=command, **more)])
        return calls.skills_used(log, ["research-critic", "dental-statistical-forensics"], [self.CALC])

    def test_a_skill_is_found_wherever_the_machine_keeps_the_skills(self):
        self.assertEqual(self.used("cat /mnt/skills/user/research-critic/SKILL.md")["skills_read"], ["research-critic"])
        self.assertEqual(self.used("cat research-critic/SKILL.md")["skills_read"], ["research-critic"])

    def test_a_longer_folder_name_is_not_taken_for_a_skill(self):
        self.assertEqual(self.used("cat /tmp/my-research-critic/SKILL.md")["skills_read"], [])

    def test_a_script_counts_as_run_however_it_is_started(self):
        for command in ("python3 /skills/dental-statistical-forensics/scripts/stats_forensics_calculator.py ci --mean 1",
                        "cd /skills/dental-statistical-forensics/scripts; ./stats_forensics_calculator.py ci",
                        "/skills/dental-statistical-forensics/scripts/stats_forensics_calculator.py ci",
                        "cd scripts && python -m stats_forensics_calculator ci",
                        "PYTHONPATH=/skills/x python3.11 stats_forensics_calculator.py",
                        "python3 -c 'import stats_forensics_calculator as calc; print(calc)'",
                        'python3 - <<EOF\nimport subprocess\nsubprocess.run(["python3", "stats_forensics_calculator.py", "ci"])\nEOF',
                        "python3 stats_forensics_calculator.py ci --mean 1  # see --help for the options",
                        "python3 -c \"exec(open('stats_forensics_calculator.py').read())\" ci --mean 1",
                        "python3 -c \"import runpy; runpy.run_path('/skills/dental-statistical-forensics/scripts/"
                        "stats_forensics_calculator.py', run_name='__main__')\"",
                        'python3 - <<EOF\nimport subprocess\nprint("# calculator output", subprocess.check_output('
                        '["python3", "stats_forensics_calculator.py", "ci"]))\nEOF',
                        "echo '# R04'; python3 stats_forensics_calculator.py ci --label '#1 of 3' --mean 1"):
            used = self.used(command)
            self.assertEqual((used["scripts_run"], used["scripts_help_only"]), ([self.CALC], []), command)

    def test_looking_at_a_script_is_not_running_it(self):
        for command in ("cat /skills/dental-statistical-forensics/scripts/stats_forensics_calculator.py",
                        "grep -n def scripts/stats_forensics_calculator.py | head",
                        "ls -la stats_forensics_calculator.py; python3 other.py",
                        "python3 other.py; wc -l stats_forensics_calculator.py",
                        "python3 -c \"print(open('/skills/dental-statistical-forensics/scripts/"
                        "stats_forensics_calculator.py').read())\"",
                        "python3 -I -c \"print(len(open('stats_forensics_calculator.py').read()))\"",
                        "# python3 stats_forensics_calculator.py ci --mean 1\nls /skills",
                        "# python3 -c \"exec(open('stats_forensics_calculator.py').read())\"\nls /skills",
                        "python3 - <<EOF\n# import stats_forensics_calculator\nprint(1)  # from stats_forensics_calculator "
                        "import main\nEOF",
                        "find /skills -name '*.py' -exec wc -l stats_forensics_calculator.py \\;"):
            used = self.used(command)
            self.assertEqual((used["scripts_run"], used["scripts_help_only"]), ([], []), command)

    def test_a_script_that_only_showed_its_help_is_listed_apart(self):
        for command in ("cd /skills/dental-statistical-forensics; python3 scripts/stats_forensics_calculator.py --help 2>&1 | head -50",
                        "cd scripts; python3 stats_forensics_calculator.py binary --help | head -30",
                        "/skills/dental-statistical-forensics/scripts/stats_forensics_calculator.py -h",
                        "python -m stats_forensics_calculator --help",
                        "python3 stats_forensics_calculator.py --help  # what can it do"):
            used = self.used(command)
            self.assertEqual((used["scripts_run"], used["scripts_help_only"]), ([], [self.CALC]), command)

    def test_a_script_that_showed_its_help_and_then_worked_counts_as_run(self):
        used = self.used("python3 stats_forensics_calculator.py --help | head; "
                         "python3 stats_forensics_calculator.py binary --events-a 8 --n-a 83 --events-b 4 --n-b 83")
        self.assertEqual((used["scripts_run"], used["scripts_help_only"]), ([self.CALC], []))
        log = calls.tool_log([tool_use("t1", "bash_code_execution", command="python3 stats_forensics_calculator.py -h"),
                              tool_use("t2", "bash_code_execution", command="python3 stats_forensics_calculator.py ci")])
        used = calls.skills_used(log, ["dental-statistical-forensics"], [self.CALC])
        self.assertEqual((used["scripts_run"], used["scripts_help_only"]), ([self.CALC], []))

    FRONT = "---\nname: {name}\ndescription: Use when a paper is appraised.\n---\n\n# A skill\n"

    def read(self, *blocks):
        return calls.skills_used(calls.tool_log(list(blocks)), ["research-critic", "dental-statistical-forensics"], [])

    def test_a_viewed_file_keeps_its_first_characters_and_its_length(self):
        log = calls.tool_log([tool_use("t1", "text_editor_code_execution", command="view", path="/skills/a/notes.md"),
                              view_result("t1", "abc" * 1000)])
        self.assertEqual((log[0]["result"]["chars"], len(log[0]["result"]["head"])), (3000, calls.HEAD_LIMIT))

    def test_a_skill_that_was_opened_without_its_name_in_the_command_is_found_by_its_first_lines(self):
        text = self.FRONT.format(name="research-critic")
        used = self.read(tool_use("t1", "bash_code_execution", command="cd /skills/research-critic && cat SKILL.md"),
                         bash_result("t1", stdout=text))
        self.assertEqual(used["skills_read"], ["research-critic"])
        used = self.read(tool_use("t1", "text_editor_code_execution", command="view", path="/skills/skill_01abc/SKILL.md"),
                         view_result("t1", text))
        self.assertEqual(used["skills_read"], ["research-critic"])
        used = self.read(tool_use("t1", "bash_code_execution", command="head -50 /skills/*/SKILL.md"),
                         bash_result("t1", stdout="==> /skills/a/SKILL.md <==\n" + text))
        self.assertEqual(used["skills_read"], ["research-critic"])

    def test_every_skill_of_one_long_output_is_found_also_past_the_cut(self):
        both = (self.FRONT.format(name="research-critic") + "x" * (2 * calls.OUTPUT_LIMIT) + "\n"
                + self.FRONT.format(name="dental-statistical-forensics"))
        used = self.read(tool_use("t1", "bash_code_execution", command="for d in /skills/*; do cat $d/SKILL.md; done"),
                         bash_result("t1", stdout=both))
        self.assertEqual(used["skills_read"], ["dental-statistical-forensics", "research-critic"])
        log = calls.tool_log([tool_use("t1", "bash_code_execution", command="x"), bash_result("t1", stdout=both)])
        self.assertEqual(len(log[0]["result"]["stdout"]), calls.OUTPUT_LIMIT)

    def test_a_list_of_names_or_of_files_is_not_a_skill_that_was_opened(self):
        for command, output in (("grep -h '^name:' /skills/*/SKILL.md", "name: research-critic\nname: dental-statistical-forensics\n"),
                                ("find /skills -name '*.md'", "/skills/research-critic/SKILL.md\n"),
                                ("grep -r name: /skills", "/skills/research-critic/SKILL.md:name: research-critic\n")):
            used = self.read(tool_use("t1", "bash_code_execution", command=command), bash_result("t1", stdout=output))
            self.assertEqual(used["skills_read"], [], command)

    def test_a_run_with_no_tool_call(self):
        self.assertEqual(calls.skills_used([], ["research-critic"], []),
                         {"skills_read": [], "skill_files": [], "scripts_run": [], "scripts_help_only": [],
                          "tool_calls": 0})


class Folder(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.folder = Path(self._folder.name)
        self.ledger = common.Ledger(self.folder / "ledger.jsonl", 20.0)
        self.out = self.folder / "calls" / "review" / "R01-with-r1.json"
        self.errors = self.folder / "errors.jsonl"
        self.slept = []

    def call(self, client, request=None, **more):
        return calls.call(client, self.ledger, self.out, META, request or request_for(), errors_path=self.errors,
                          sleep=self.slept.append, **more)


class PlainCallTests(Folder):
    def test_an_answer_is_saved_and_not_asked_for_twice(self):
        client = FakeClient([fake_message("the answer")])
        record = self.call(client)
        self.assertEqual((record["status"], record["text"], record["stop_reason"]), ("ok", "the answer", "end_turn"))
        self.assertEqual(record["meta"], META)
        self.assertEqual((record["model_requested"], record["model_served"]), (OPUS, OPUS))
        self.assertEqual(len(record["requests"]), 1)
        self.assertEqual(self.call(client), record)
        self.assertEqual(len(client.requests), 1)

    def test_the_cost_uses_the_cache_prices(self):
        client = FakeClient([fake_message(input_tokens=1000, output_tokens=1000, cache_write=10000, cache_read=100000)])
        record = self.call(client)
        expected = (1000 * 4 + 10000 * 1.25 * 4 + 100000 * 0.05 * 4 + 1000 * 20) / 1e6
        self.assertAlmostEqual(record["cost_usd"], expected)
        self.assertAlmostEqual(self.ledger.spent(), expected)
        self.assertEqual(record["usage"]["cache_read_input_tokens"], 100000)

    def test_the_worst_case_is_reserved_from_the_free_token_count(self):
        client = FakeClient([fake_message()], counted_tokens=10000)
        self.call(client, request_for(max_tokens=2000))
        opened = [row for row in read_lines(self.folder / "ledger.jsonl") if row.get("kind") == "open"]
        worst = (r1.padded_input(10000) * 4 + 2000 * 20) / 1e6
        self.assertAlmostEqual(opened[0]["reserve_usd"], worst, places=5)
        self.assertEqual(len(client.counted), 1)

    def test_a_fixed_reserve_needs_no_token_count(self):
        client = FakeClient([fake_message()])
        self.call(client, reserve_usd=5.0)
        opened = [row for row in read_lines(self.folder / "ledger.jsonl") if row.get("kind") == "open"]
        self.assertEqual(opened[0]["reserve_usd"], 5.0)
        self.assertEqual(client.counted, [])

    def test_a_call_that_could_pass_the_cap_is_not_sent(self):
        client = FakeClient([fake_message()])
        with self.assertRaises(r1.BudgetExceeded):
            self.call(client, reserve_usd=20.5)
        self.assertEqual(client.requests, [])
        self.assertFalse(self.out.exists())

    def test_a_busy_api_is_asked_again_at_no_cost(self):
        client = FakeClient([FakeStream(StatusError(429, retry_after=3), fails_at_start=True), fake_message("late")])
        record = self.call(client)
        self.assertEqual((record["text"], record["attempts"]), ("late", 2))
        self.assertEqual(len(self.slept), 1)
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])
        self.assertEqual(read_lines(self.errors)[0]["class"], "rate_limited")

    def test_a_request_the_api_refuses_is_not_tried_again(self):
        client = FakeClient([FakeStream(StatusError(400), fails_at_start=True)])
        with self.assertRaises(StatusError):
            self.call(client)
        self.assertEqual(self.ledger.spent(), 0.0)
        self.assertFalse(self.out.exists())

    def test_a_stream_that_breaks_is_charged_at_the_reserve_and_tried_again(self):
        client = FakeClient([FakeStream(RuntimeError("connection lost")), fake_message("second try")])
        record = self.call(client, reserve_usd=2.0)
        self.assertEqual(record["attempts"], 2)
        self.assertAlmostEqual(self.ledger.spent(), 2.0 + record["cost_usd"])
        self.assertEqual(read_lines(self.errors)[0]["charged_usd"], 2.0)

    def test_three_broken_tries_give_the_call_up(self):
        client = FakeClient([FakeStream(RuntimeError("lost")) for _ in range(3)])
        with self.assertRaises(r1.CallFailed):
            self.call(client, reserve_usd=1.0)
        self.assertAlmostEqual(self.ledger.spent(), 3.0)
        self.assertFalse(self.out.exists())

    def test_an_answer_from_another_model_stops_the_run_and_is_not_saved(self):
        client = FakeClient([fake_message(model=FABLE)])
        with self.assertRaises(r1.ModelMismatch):
            self.call(client, reserve_usd=1.5)
        self.assertFalse(self.out.exists())
        self.assertAlmostEqual(self.ledger.spent(), 1.5)

    def test_a_dated_model_name_is_the_same_model(self):
        self.assertEqual(self.call(FakeClient([fake_message(model=OPUS + "-20261001")]))["status"], "ok")

    def test_a_run_that_is_stopping_starts_no_call(self):
        client = FakeClient([fake_message()])
        with self.assertRaises(r1.RunStopping):
            self.call(client, should_stop=lambda: True)
        self.assertEqual(client.requests, [])

    def test_other_ways_an_answer_can_end(self):
        for stop_reason, text, status in (("refusal", "", "refusal"), ("max_tokens", "cut", "truncated"),
                                          ("end_turn", "  ", "empty"), ("stop_sequence", "x", "other")):
            self.out = self.folder / f"{stop_reason}-{status}.json"
            record = self.call(FakeClient([fake_message(text, stop_reason=stop_reason)]))
            self.assertEqual(record["status"], status)

    def test_a_request_with_a_beta_flag_goes_to_the_beta_api(self):
        client = FakeClient([fake_message(), fake_message()])
        self.call(client, {**request_for(), "betas": ["code-execution-2025-08-25"]})
        self.out = self.folder / "second.json"
        self.call(client)
        self.assertEqual(client.routes, ["beta", "stable"])

    def test_a_cost_above_the_fixed_reserve_is_counted_in_full_and_noted(self):
        client = FakeClient([fake_message(input_tokens=1_000_000, output_tokens=0)])
        record = self.call(client, reserve_usd=1.0)
        self.assertAlmostEqual(self.ledger.spent(), 4.0)
        self.assertAlmostEqual(record["cost_usd"], 4.0)
        self.assertEqual(read_lines(self.errors)[0]["class"], "cost_above_reserve")


class ToolCallTests(Folder):
    def review(self, arm="with"):
        return calls.review_request(arm, OPUS, "QUJD", "Appraise the paper.", SKILLS if arm == "with" else None)

    def test_a_paused_turn_is_continued_in_the_same_container(self):
        first = fake_message(blocks=[thinking_block(), text_block("Reading."),
                                     tool_use("t1", "bash_code_execution", command="cat /skills/research-critic/SKILL.md")],
                             stop_reason="pause_turn", container="container_1", input_tokens=2000, output_tokens=300,
                             cache_write=40000)
        second = fake_message(blocks=[bash_result("t1", stdout="# Research Critic"), text_block("The appraisal.")],
                              container="container_1", input_tokens=500, output_tokens=4000, cache_read=42000)
        client = FakeClient([first, second])
        record = self.call(client, self.review("with"), reserve_usd=5.0)
        self.assertEqual((record["status"], record["stop_reason"]), ("ok", "end_turn"))
        self.assertEqual(record["text"], "Reading.\n\nThe appraisal.")
        self.assertEqual(record["container_id"], "container_1")
        self.assertEqual(len(record["requests"]), 2)
        self.assertEqual(record["usage"]["input_tokens"], 2500)
        self.assertEqual(record["usage"]["output_tokens"], 4300)
        self.assertEqual(record["usage"]["cache_read_input_tokens"], 42000)
        self.assertAlmostEqual(record["cost_usd"], sum(row["cost_usd"] for row in record["requests"]))
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])
        self.assertEqual([entry["id"] for entry in record["tool_log"]], ["t1"])
        self.assertEqual(record["tool_log"][0]["result"]["stdout"], "# Research Critic")
        sent = client.requests[1]
        self.assertEqual(sent["container"], {"id": "container_1", "skills": SKILLS})
        self.assertEqual([message["role"] for message in sent["messages"]], ["user", "assistant"])
        self.assertEqual(sent["messages"][0], client.requests[0]["messages"][0])
        self.assertEqual(sent["messages"][1]["content"], first.content)
        self.assertEqual(sent["tools"], client.requests[0]["tools"])

    def test_the_without_side_continues_in_its_container_with_no_skills(self):
        first = fake_message(blocks=[tool_use("t1", "bash_code_execution", command="python -c 'print(1)'")],
                             stop_reason="pause_turn", container="container_9")
        client = FakeClient([first, fake_message("done", container="container_9")])
        self.call(client, self.review("without"), reserve_usd=5.0)
        self.assertEqual(client.requests[1]["container"], {"id": "container_9"})
        self.assertNotIn("container", client.requests[0])

    def paused(self, tool_id="t1", **more):
        return fake_message(blocks=[tool_use(tool_id, "bash_code_execution", command="sleep 1")],
                            stop_reason="pause_turn", container="c1", **more)

    def test_a_second_pause_sends_each_paused_answer_as_its_own_message_unchanged(self):
        one, two = self.paused("t1"), self.paused("t2")
        client = FakeClient([one, two, fake_message("done", container="c1")])
        record = self.call(client, self.review("without"), reserve_usd=1.0)
        sent = client.requests[2]["messages"]
        self.assertEqual([message["role"] for message in sent], ["user", "assistant", "assistant"])
        self.assertEqual((sent[1]["content"], sent[2]["content"]), (one.content, two.content))
        self.assertEqual(len(record["requests"]), 3)
        self.assertEqual([entry["id"] for entry in record["tool_log"]], ["t1", "t2"])

    def test_a_review_that_has_begun_goes_on_when_the_run_is_stopping(self):
        client = FakeClient([self.paused(), fake_message("done", container="c1")])
        asked = []

        def should_stop():
            asked.append(1)
            return len(asked) > 1  # the run has to stop while the first request is out

        record = self.call(client, self.review("without"), reserve_usd=1.0, should_stop=should_stop)
        self.assertEqual((record["status"], len(client.requests)), ("ok", 2))
        self.assertTrue(self.out.exists())

    def test_a_busy_api_is_counted_for_each_request_of_a_review(self):
        def busy():
            return [FakeStream(StatusError(429), fails_at_start=True) for _ in range(r1.MAX_FREE_TRIES - 1)]
        client = FakeClient(busy() + [self.paused()] + busy() + [fake_message("done", container="c1")])
        record = self.call(client, self.review("without"), reserve_usd=1.0)
        self.assertEqual(record["status"], "ok")
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])

    def test_a_review_that_breaks_after_a_paid_request_leaves_a_line_with_the_money(self):
        first = self.paused(input_tokens=100_000, output_tokens=0)
        client = FakeClient([first, FakeStream(StatusError(400), fails_at_start=True)])
        with self.assertRaises(StatusError):
            self.call(client, self.review("without"), reserve_usd=1.0)
        self.assertFalse(self.out.exists())
        lost = [row for row in read_lines(self.errors) if row["class"] == "paid_requests_lost"]
        self.assertEqual(len(lost), 1)
        self.assertEqual((lost[0]["paid_requests"], lost[0]["paid_usd"]), (1, 0.4))
        self.assertEqual({name: lost[0][name] for name in META}, META)
        self.assertAlmostEqual(self.ledger.spent(), 0.4)

    def test_a_call_that_fails_before_any_paid_request_leaves_no_such_line(self):
        client = FakeClient([FakeStream(StatusError(400), fails_at_start=True)])
        with self.assertRaises(StatusError):
            self.call(client, self.review("without"), reserve_usd=1.0)
        self.assertEqual([row["class"] for row in read_lines(self.errors)], ["api_error"])

    def test_a_turn_that_keeps_pausing_is_stopped_and_kept_as_not_usable(self):
        def responder(request):
            return fake_message(blocks=[tool_use("t", "bash_code_execution", command="sleep 1")],
                                stop_reason="pause_turn", container="c1")
        client = FakeClient(responder=responder)
        record = self.call(client, self.review("without"), reserve_usd=0.5)
        self.assertEqual(record["status"], "paused_out")
        self.assertEqual(len(client.requests), 1 + calls.MAX_CONTINUATIONS)
        self.assertTrue(self.out.exists())
        self.assertAlmostEqual(self.ledger.spent(), record["cost_usd"])

    def test_tool_calls_with_no_text_are_an_empty_answer(self):
        blocks = [tool_use("t1", "bash_code_execution", command="ls"), bash_result("t1", stdout="x")]
        record = self.call(FakeClient([fake_message(blocks=blocks, container="c1")]), self.review("without"), reserve_usd=1.0)
        self.assertEqual(record["status"], "empty")

    def test_the_cap_also_stops_a_continuation(self):
        first = fake_message(blocks=[tool_use("t1", "bash_code_execution", command="ls")], stop_reason="pause_turn",
                             container="c1", input_tokens=1_000_000, output_tokens=0)
        client = FakeClient([first, fake_message("never sent")])
        self.ledger = common.Ledger(self.folder / "ledger.jsonl", 6.0)
        with self.assertRaises(r1.BudgetExceeded):
            self.call(client, self.review("without"), reserve_usd=3.0)
        self.assertEqual(len(client.requests), 1)
        self.assertAlmostEqual(self.ledger.spent(), 4.0)
        self.assertFalse(self.out.exists())
        lost = [row for row in read_lines(self.errors) if row["class"] == "paid_requests_lost"]
        self.assertEqual([(row["paid_requests"], row["paid_usd"]) for row in lost], [(1, 4.0)])

    def test_the_record_says_what_was_asked(self):
        record = self.call(FakeClient([fake_message("x", container="c1")]), self.review("with"), reserve_usd=1.0)
        self.assertEqual(record["request_text"], "Appraise the paper.")
        self.assertEqual((record["max_tokens"], record["effort"]), (64000, "medium"))
        self.assertEqual(record["skills"], SKILLS)
        self.assertEqual(record["tools"], ["code_execution_20260521"])
        self.assertEqual(record["tool_log"], [])


if __name__ == "__main__":
    unittest.main()
