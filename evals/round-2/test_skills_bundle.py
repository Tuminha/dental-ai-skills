#!/usr/bin/env python3
"""Offline tests for skills_bundle.py. The skills and the git repository below are made up in a temp folder."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import skills_bundle  # noqa: E402
from fakes import StatusError  # noqa: E402

GOOD = """---
name: tooth-critic
description: >-
  Use when the user asks to appraise a paper
  about teeth. Not for other papers.
when_to_use: User asks "is this paper any good?"
effort: high
---

# Tooth Critic

Body text: keep me.
"""


def write_skill(folder: Path, text: str = GOOD, extra: dict | None = None) -> Path:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text)
    for name, content in (extra or {}).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(content)
    return folder


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout.strip()


class Folder(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        self.folder = Path(self._folder.name)


class FrontMatterTests(unittest.TestCase):
    def test_one_line_and_folded_values_are_read(self):
        found = skills_bundle.front_matter(GOOD)
        self.assertEqual(found["name"], "tooth-critic")
        self.assertEqual(found["description"], "Use when the user asks to appraise a paper about teeth. Not for other papers.")
        self.assertEqual(found["when_to_use"], 'User asks "is this paper any good?"')
        self.assertEqual(found["effort"], "high")

    def test_quotes_around_a_value_are_dropped(self):
        self.assertEqual(skills_bundle.front_matter('---\nname: "a-b"\ndescription: \'x: y\'\n---\nbody')["description"], "x: y")

    def test_a_file_without_front_matter_has_none(self):
        self.assertEqual(skills_bundle.front_matter("# Title\nname: x\n"), {})

    def test_keys_can_be_dropped_and_the_rest_stays_as_it_is(self):
        text = skills_bundle.drop_front_matter_keys(GOOD, ["when_to_use", "effort"])
        self.assertEqual(sorted(skills_bundle.front_matter(text)), ["description", "name"])
        self.assertEqual(skills_bundle.front_matter(text)["description"], skills_bundle.front_matter(GOOD)["description"])
        self.assertTrue(text.endswith("---\n\n# Tooth Critic\n\nBody text: keep me.\n"))
        self.assertEqual(skills_bundle.drop_front_matter_keys(GOOD, []), GOOD)

    def test_a_folded_value_can_be_dropped_with_all_its_lines(self):
        text = skills_bundle.drop_front_matter_keys(GOOD, ["description"])
        self.assertNotIn("about teeth", text.split("---")[1])
        self.assertEqual(sorted(skills_bundle.front_matter(text)), ["effort", "name", "when_to_use"])


class ProblemTests(Folder):
    def test_a_good_skill_has_no_problem(self):
        self.assertEqual(skills_bundle.skill_problems(write_skill(self.folder / "tooth-critic")), [])

    def test_a_folder_without_the_skill_file(self):
        (self.folder / "tooth-critic").mkdir()
        self.assertEqual(skills_bundle.skill_problems(self.folder / "tooth-critic"), ["no SKILL.md"])

    def test_the_name_must_be_the_folder_name(self):
        problems = skills_bundle.skill_problems(write_skill(self.folder / "other-name"))
        self.assertEqual(len(problems), 1)
        self.assertIn("tooth-critic", problems[0])

    def test_the_name_must_fit_the_rules_of_the_api(self):
        for name, word in (("Tooth_Critic", "lowercase"), ("a" * 65, "64"), ("claude-critic", "claude"),
                           ("anthropic-critic", "anthropic")):
            folder = write_skill(self.folder / name, GOOD.replace("tooth-critic", name))
            problems = skills_bundle.skill_problems(folder)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(word, problems[0])

    def test_the_description_must_be_there_and_fit(self):
        empty = GOOD.replace(">-\n  Use when the user asks to appraise a paper\n  about teeth. Not for other papers.", '""')
        self.assertIn("empty", skills_bundle.skill_problems(write_skill(self.folder / "a" / "tooth-critic", empty))[0])
        long_one = GOOD.replace("about teeth.", "about teeth. " + "x" * 1024)
        self.assertIn("1024", skills_bundle.skill_problems(write_skill(self.folder / "b" / "tooth-critic", long_one))[0])

    def test_a_folder_over_the_size_limit(self):
        folder = write_skill(self.folder / "tooth-critic", extra={"references/big.md": "x" * 5000})
        self.assertEqual(skills_bundle.skill_problems(folder), [])
        self.assertIn("bytes", skills_bundle.skill_problems(folder, max_bytes=4000)[0])


class BundleTests(Folder):
    def test_the_files_are_named_from_the_skill_folder_down_and_sorted(self):
        folder = write_skill(self.folder / "tooth-critic", extra={"scripts/calc.py": "print(1)\n", "agents/openai.yaml": "a: 1\n"})
        files = skills_bundle.bundle_files(folder)
        self.assertEqual([name for name, _ in files],
                         ["tooth-critic/SKILL.md", "tooth-critic/agents/openai.yaml", "tooth-critic/scripts/calc.py"])
        self.assertEqual(files[2][1], b"print(1)\n")

    def test_the_hash_changes_with_one_byte_and_not_with_the_place_of_the_folder(self):
        first = write_skill(self.folder / "one" / "tooth-critic", extra={"scripts/calc.py": "print(1)\n"})
        same = write_skill(self.folder / "two" / "tooth-critic", extra={"scripts/calc.py": "print(1)\n"})
        other = write_skill(self.folder / "three" / "tooth-critic", extra={"scripts/calc.py": "print(2)\n"})
        self.assertEqual(skills_bundle.bundle_sha256(first), skills_bundle.bundle_sha256(same))
        self.assertNotEqual(skills_bundle.bundle_sha256(first), skills_bundle.bundle_sha256(other))
        self.assertEqual(len(skills_bundle.bundle_sha256(first)), 64)

    def test_a_file_moved_to_another_name_changes_the_hash(self):
        first = write_skill(self.folder / "one" / "tooth-critic", extra={"a.md": "x"})
        other = write_skill(self.folder / "two" / "tooth-critic", extra={"b.md": "x"})
        self.assertNotEqual(skills_bundle.bundle_sha256(first), skills_bundle.bundle_sha256(other))

    def test_the_hash_of_a_list_of_files_is_the_hash_of_the_folder(self):
        folder = write_skill(self.folder / "tooth-critic", extra={"scripts/calc.py": "print(1)\n"})
        self.assertEqual(skills_bundle.files_sha256(skills_bundle.bundle_files(folder)),
                         skills_bundle.bundle_sha256(folder))

    def test_keys_can_be_left_out_of_the_skill_file_that_is_sent(self):
        # If the API refuses a key of the front matter, the copy that is sent goes without it.
        folder = write_skill(self.folder / "tooth-critic", extra={"notes/SKILL.md": GOOD, "scripts/calc.py": "print(1)\n"})
        files = dict(skills_bundle.bundle_files(folder, drop_keys=("when_to_use", "effort")))
        sent = files["tooth-critic/SKILL.md"].decode()
        self.assertNotIn("when_to_use", sent)
        self.assertNotIn("effort: high", sent)
        self.assertIn("name: tooth-critic", sent)
        self.assertIn("Body text: keep me.", sent)
        self.assertEqual(files["tooth-critic/notes/SKILL.md"], GOOD.encode())  # only the skill's own file is shortened
        self.assertEqual(files["tooth-critic/scripts/calc.py"], b"print(1)\n")
        self.assertEqual((folder / "SKILL.md").read_text(), GOOD)  # the folder itself is not changed

    def test_the_hash_follows_the_copy_that_is_sent(self):
        folder = write_skill(self.folder / "tooth-critic")
        whole, short = skills_bundle.bundle_sha256(folder), skills_bundle.bundle_sha256(folder, drop_keys=("effort",))
        self.assertNotEqual(whole, short)
        self.assertEqual(short, skills_bundle.files_sha256(skills_bundle.bundle_files(folder, drop_keys=("effort",))))
        self.assertEqual(skills_bundle.bundle_sha256(folder, drop_keys=("no_such_key",)), whole)


class ExportTests(Folder):
    def setUp(self):
        super().setUp()
        self.repo = self.folder / "repo"
        write_skill(self.repo / "tooth-critic", extra={"scripts/calc.py": "print('first')\n"})
        write_skill(self.repo / "gum-critic", GOOD.replace("tooth-critic", "gum-critic"))
        (self.repo / "README.md").write_text("readme\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "first")
        self.first = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "tooth-critic" / "scripts" / "calc.py").write_text("print('second')\n")
        git(self.repo, "commit", "-q", "-am", "second")
        (self.repo / "tooth-critic" / "scripts" / "calc.py").write_text("print('not committed')\n")
        (self.repo / "tooth-critic" / "notes.txt").write_text("not committed\n")

    def test_the_export_takes_the_files_of_the_named_commit(self):
        folders = skills_bundle.export_skills(self.repo, self.first, self.folder / "out", names=["tooth-critic", "gum-critic"])
        self.assertEqual(sorted(folders), ["gum-critic", "tooth-critic"])
        self.assertEqual((folders["tooth-critic"] / "scripts" / "calc.py").read_text(), "print('first')\n")
        self.assertFalse((folders["tooth-critic"] / "notes.txt").exists())
        self.assertFalse((self.folder / "out" / "README.md").exists())

    def test_the_export_of_the_later_commit_differs(self):
        folders = skills_bundle.export_skills(self.repo, "HEAD", self.folder / "out", names=["tooth-critic"])
        self.assertEqual((folders["tooth-critic"] / "scripts" / "calc.py").read_text(), "print('second')\n")

    def test_the_export_refuses_a_folder_that_is_not_empty(self):
        (self.folder / "out").mkdir()
        (self.folder / "out" / "old.txt").write_text("stale")
        with self.assertRaises(ValueError):
            skills_bundle.export_skills(self.repo, self.first, self.folder / "out", names=["tooth-critic"])

    def test_a_skill_that_the_commit_does_not_have_is_an_error(self):
        with self.assertRaises(ValueError):
            skills_bundle.export_skills(self.repo, self.first, self.folder / "out", names=["no-such-skill"])


class FakeVersions:
    def __init__(self, log):
        self.log = log

    def list(self, skill_id):
        self.log.append(("versions.list", skill_id))
        return [SimpleNamespace(id="1700000000000001"), SimpleNamespace(id="1700000000000002")]

    def delete(self, version, *, skill_id):
        self.log.append(("versions.delete", skill_id, version))


class FakeSkills:
    def __init__(self):
        self.log = []
        self.versions = FakeVersions(self.log)
        self.sent = {}

    def create(self, *, files, display_name):
        number = sum(1 for row in self.log if row[0] == "create") + 1
        self.log.append(("create", display_name, [name for name, _ in files]))
        self.sent[display_name] = dict(files)
        return SimpleNamespace(id=f"skill_0{number}", latest_version_id=f"17000000000000{number}")

    def delete(self, skill_id):
        self.log.append(("delete", skill_id))


class UploadTests(Folder):
    def setUp(self):
        super().setUp()
        self.folders = {
            "tooth-critic": write_skill(self.folder / "tooth-critic", extra={"scripts/calc.py": "print(1)\n"}),
            "gum-critic": write_skill(self.folder / "gum-critic", GOOD.replace("tooth-critic", "gum-critic")),
        }
        self.client = SimpleNamespace(skills=FakeSkills())

    def test_each_skill_is_uploaded_once_and_its_version_is_kept(self):
        manifest = skills_bundle.upload_skills(self.client, self.folders, "eval-r2-")
        self.assertEqual([row["name"] for row in manifest], ["gum-critic", "tooth-critic"])
        self.assertEqual(manifest[1], {"name": "tooth-critic", "skill_id": "skill_02", "version": "170000000000002",
                                       "display_name": "eval-r2-tooth-critic",
                                       "sha256": skills_bundle.bundle_sha256(self.folders["tooth-critic"]), "files": 2})
        self.assertEqual(self.client.skills.log[1],
                         ("create", "eval-r2-tooth-critic", ["tooth-critic/SKILL.md", "tooth-critic/scripts/calc.py"]))

    def test_each_uploaded_skill_is_reported_at_once(self):
        # If a later upload fails, the earlier ones must already be on file, so they can be deleted.
        seen = []
        skills_bundle.upload_skills(self.client, self.folders, "eval-r2-", on_row=seen.append)
        self.assertEqual([row["skill_id"] for row in seen], ["skill_01", "skill_02"])

    def test_a_skill_with_a_problem_stops_the_upload_before_any_call(self):
        write_skill(self.folder / "x" / "Bad_Name", GOOD.replace("tooth-critic", "Bad_Name"))
        self.folders["Bad_Name"] = self.folder / "x" / "Bad_Name"
        with self.assertRaises(ValueError):
            skills_bundle.upload_skills(self.client, self.folders, "eval-r2-")
        self.assertEqual(self.client.skills.log, [])

    def test_an_upload_without_some_keys_sends_and_hashes_the_shortened_copy(self):
        manifest = skills_bundle.upload_skills(self.client, self.folders, "eval-r2-", drop_keys=("when_to_use", "effort"))
        sent = self.client.skills.sent["eval-r2-tooth-critic"]
        self.assertNotIn(b"when_to_use", sent["tooth-critic/SKILL.md"])
        self.assertIn(b"name: tooth-critic", sent["tooth-critic/SKILL.md"])
        self.assertEqual(sent["tooth-critic/scripts/calc.py"], b"print(1)\n")
        self.assertEqual(manifest[1]["sha256"],
                         skills_bundle.bundle_sha256(self.folders["tooth-critic"], drop_keys=("when_to_use", "effort")))
        self.assertNotEqual(manifest[1]["sha256"], skills_bundle.bundle_sha256(self.folders["tooth-critic"]))

    def test_the_request_names_each_uploaded_skill_with_its_fixed_version(self):
        manifest = skills_bundle.upload_skills(self.client, self.folders, "eval-r2-")
        self.assertEqual(skills_bundle.skills_param(manifest),
                         [{"type": "custom", "skill_id": "skill_01", "version": "170000000000001"},
                          {"type": "custom", "skill_id": "skill_02", "version": "170000000000002"}])

    ROW = [{"name": "tooth-critic", "skill_id": "skill_02", "version": "170000000000002"}]

    def test_a_skill_is_deleted_in_one_call_when_the_api_takes_its_versions_with_it(self):
        self.assertEqual(skills_bundle.delete_skills(self.client, self.ROW), ["skill_02"])
        self.assertEqual(self.client.skills.log, [("delete", "skill_02")])

    def refuse_until_the_versions_are_gone(self, last_version_stays=False):
        skills, versions = self.client.skills, self.client.skills.versions
        delete, delete_version, gone = skills.delete, versions.delete, []

        def delete_skill(skill_id):
            if len(gone) < (1 if last_version_stays else 2):
                raise StatusError(400)
            return delete(skill_id)

        def delete_one(version, *, skill_id):
            if last_version_stays and gone:
                raise StatusError(400)  # the API does not delete the only version that is left
            gone.append(version)
            return delete_version(version, skill_id=skill_id)

        skills.delete, versions.delete = delete_skill, delete_one

    def test_the_versions_go_first_when_the_api_asks_for_that(self):
        self.refuse_until_the_versions_are_gone()
        self.assertEqual(skills_bundle.delete_skills(self.client, self.ROW), ["skill_02"])
        self.assertEqual(self.client.skills.log, [("versions.list", "skill_02"),
                                                  ("versions.delete", "skill_02", "1700000000000001"),
                                                  ("versions.delete", "skill_02", "1700000000000002"),
                                                  ("delete", "skill_02")])

    def test_a_last_version_that_cannot_go_alone_does_not_stop_the_delete(self):
        self.refuse_until_the_versions_are_gone(last_version_stays=True)
        self.assertEqual(skills_bundle.delete_skills(self.client, self.ROW), ["skill_02"])
        self.assertEqual(self.client.skills.log[-1], ("delete", "skill_02"))

    def test_a_skill_that_is_already_gone_counts_as_deleted(self):
        def gone(skill_id):
            raise StatusError(404)

        self.client.skills.delete = gone
        self.assertEqual(skills_bundle.delete_skills(self.client, self.ROW), ["skill_02"])
        self.assertEqual(self.client.skills.log, [])

    def test_any_other_error_stops_the_delete(self):
        def busy(skill_id):
            raise StatusError(503)

        self.client.skills.delete = busy
        with self.assertRaises(StatusError):
            skills_bundle.delete_skills(self.client, self.ROW)
        self.assertEqual(self.client.skills.log, [])

    def test_the_nine_skills_of_the_repository_are_named(self):
        self.assertEqual(len(skills_bundle.SKILL_NAMES), 9)
        self.assertIn("research-critic", skills_bundle.SKILL_NAMES)
        self.assertIn("dental-statistical-forensics", skills_bundle.SKILL_NAMES)
        repo = HERE.parent.parent
        self.assertEqual(sorted(skills_bundle.SKILL_NAMES),
                         sorted(path.parent.name for path in repo.glob("*/SKILL.md")))


if __name__ == "__main__":
    unittest.main()
