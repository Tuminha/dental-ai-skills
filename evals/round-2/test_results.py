#!/usr/bin/env python3
"""The published scores must follow from the published sorting of the judge and the frozen answer keys."""
import csv
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scoring  # noqa: E402

RESULTS = HERE / "results"


def rebuilt_pairs() -> list:
    pairs = []
    for row in json.loads((RESULTS / "judgments.json").read_text()):
        key_flaws = json.loads((HERE / "keys" / f"{row['paper']}.json").read_text())["key_flaws"]
        judgement = {"key_flaws": row["key_flaws"], "reason": ""}
        for which in ("list_1", "list_2"):
            judgement[f"{which}_findings"] = [{"n": n, "kind": kind, "why": ""}
                                              for n, kind in enumerate(row[f"{which}_kinds"], 1)]
        pairs.append(scoring.pair_row(row["paper"], row["run"], (row["list_1"], row["list_2"]), key_flaws, judgement,
                                      {"guess": row["guess"]}))
    return pairs


class PublishedResultTests(unittest.TestCase):
    def setUp(self):
        self.scores = json.loads((RESULTS / "scores.json").read_text())
        self.pairs = rebuilt_pairs()

    def test_every_planned_pair_is_there(self):
        self.assertEqual(len(self.pairs), 30)
        self.assertEqual(self.scores["not_scored"], [])

    def test_the_pairs_follow_from_the_sorting(self):
        published = [{k: v for k, v in pair.items() if k != "judge_reason"} for pair in self.scores["pairs"]]
        self.assertEqual(json.loads(json.dumps(self.pairs)), published)

    def test_the_summary_and_the_verdict_follow_from_the_pairs(self):
        papers = sorted({pair["paper"] for pair in self.pairs})
        self.assertEqual(json.loads(json.dumps(scoring.summarize(self.pairs, papers))), self.scores["summary"])
        self.assertEqual(self.scores["summary"]["verdict"], "Not shown")

    def test_the_calls_add_up_to_the_cost_of_the_answers(self):
        with (RESULTS / "calls.csv").open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 180)
        self.assertAlmostEqual(sum(float(row["cost_usd"]) for row in rows), 89.92, places=1)


if __name__ == "__main__":
    unittest.main()
