import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent import REQUIRED, assess, read


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads(Path(__file__).with_name("contract.json").read_text())
        self.source = json.loads(Path(__file__).with_name("example.json").read_text())
        repo, commit = self.source["repository"], self.source["commit"]
        self.source["checks"] = [
            {"name": name, "repository": repo, "head_sha": commit, "status": "completed",
             "conclusion": "success", "run_id": index}
            for index, name in enumerate(REQUIRED, 1)
        ]

    def report(self):
        raw = json.dumps(self.source).encode()
        return assess(self.contract, raw, self.source)

    def test_three_reported_successes_never_authorize(self):
        result = self.report()
        self.assertEqual(result["status"], "reported_checks_complete")
        self.assertFalse(result["release_authorized"])
        self.assertTrue(result["human_review_required"])
        self.assertIn("not_independently_verified", result["evidence_verification"])

    def test_empty_missing_and_wrong_commit_block(self):
        self.source["checks"].pop()
        self.source["checks"][1]["head_sha"] = "b" * 40
        result = self.report()
        self.assertEqual(result["status"], "blocked")
        self.assertEqual([x["state"] for x in result["checks"]], ["reported_success", "wrong_commit", "missing"])
        self.source["checks"] = []
        self.assertEqual(self.report()["status"], "blocked")

    def test_pending_and_failure_are_distinct(self):
        self.source["checks"][0].update(status="in_progress", conclusion=None)
        self.source["checks"][1]["conclusion"] = "failure"
        self.assertEqual([x["state"] for x in self.report()["checks"]], ["pending", "failure", "reported_success"])

    def test_duplicate_run_or_name_invalidates_input(self):
        self.source["checks"][1]["run_id"] = self.source["checks"][0]["run_id"]
        with self.assertRaises(ValueError):
            self.report()
        self.source["checks"][1].update(run_id=2, name=REQUIRED[0])
        with self.assertRaises(ValueError):
            self.report()

    def test_cross_repository_invalidates_input(self):
        self.source["checks"][0]["repository"] = "unrelated/project"
        with self.assertRaises(ValueError):
            self.report()

    def test_duplicate_json_fields_are_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text('{"duplicate":1,"duplicate":2}')
            with self.assertRaises(ValueError):
                read(path)
