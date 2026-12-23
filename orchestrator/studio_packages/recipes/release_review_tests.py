from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from agent import STEPS, canonical, review
from decision import record
from release_readiness import REQUIRED


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads(Path(__file__).with_name("contract.json").read_text())
        self.source = json.loads(Path(__file__).with_name("example.json").read_text())
        self.source["checks"] = [
            {"name": name, "repository": self.source["repository"], "head_sha": self.source["commit"],
             "status": "completed", "conclusion": "success", "run_id": i}
            for i, name in enumerate(REQUIRED, 1)
        ]

    def result(self):
        return review(self.contract, canonical(self.source))

    def test_complete_report_runs_both_in_order_without_authorizing(self):
        result = self.result()
        self.assertEqual(result["status"], "draft_for_human_review")
        self.assertEqual([step["recipe"] for step in result["steps"]], list(STEPS))
        self.assertEqual([step["status"] for step in result["steps"]], ["reported_checks_complete", "drafted"])
        self.assertTrue(result["human_review_required"])
        self.assertFalse(result["release_authorized"])
        self.assertFalse(result["readiness"]["release_authorized"])
        self.assertIn("A selected fictional change.", result["release_notes_markdown"])
        self.assertEqual(result["release_notes_sha256"],
                         sha256(result["release_notes_markdown"].encode()).hexdigest())
        self.assertEqual(result["input_sha256"], sha256(canonical(self.source)).hexdigest())
        self.assertEqual(self.result(), result)

    def test_incomplete_ci_stops_notes(self):
        self.source["checks"].pop()
        self.source["checks"][0]["head_sha"] = "b" * 40
        with patch("agent.notes.draft") as draft:
            result = self.result()
            draft.assert_not_called()
        self.assertEqual(result["blocking_reason"], "required_ci_evidence_incomplete")
        self.assertEqual(result["steps"][1]["status"], "not_run")
        self.assertIsNone(result["release_notes_markdown"])
        self.assertFalse(result["release_authorized"])

    def test_other_change_cannot_stand_in_for_candidate(self):
        self.source["changes"][0]["include"] = False
        self.source["changes"][1]["include"] = True
        result = self.result()
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["blocking_reason"], "candidate_commit_not_selected_for_notes")
        self.assertIsNone(result["release_notes_markdown"])

    def test_cross_repo_rejected(self):
        self.source["checks"][0]["repository"] = "unrelated/project"
        with self.assertRaises(ValueError):
            self.result()

    def test_reordered_contract_rejected(self):
        self.contract["components"].reverse()
        with self.assertRaises(ValueError):
            self.result()

    def decision(self, choice="acknowledge", report_edit=None, pin_edit=None, source_edit=None):
        source = canonical(self.source)
        report = (json.dumps(self.result(), indent=2, sort_keys=True) + "\n").encode()
        if report_edit:
            report = report_edit(report)
        pin = pin_edit or sha256(report).hexdigest()
        if source_edit:
            source = source_edit(source)
        return record(canonical(self.contract), source, report, pin, "Fictional reviewer", choice, "Sample feedback")

    def test_decision_binds_report_without_granting_authority(self):
        result = self.decision()
        self.assertEqual(result, self.decision())
        self.assertEqual(result["commit"], self.source["commit"])
        self.assertEqual(result["reviewer_identity"], "self_declared_not_verified")
        self.assertFalse(result["release_authorized"])

    def test_decision_rejects_new_pin_for_tampered_report_and_wrong_input(self):
        with self.assertRaises(ValueError):
            self.decision(report_edit=lambda raw: raw.replace(b'"release_authorized": false', b'"release_authorized": true'))
        with self.assertRaises(ValueError):
            self.decision(pin_edit="0" * 64)
        with self.assertRaises(ValueError):
            self.decision(source_edit=lambda raw: raw + b" ")

    def test_blocked_report_requires_request_for_changes(self):
        self.source["checks"].pop()
        with self.assertRaises(ValueError):
            self.decision()
        self.assertEqual(self.decision(choice="request_changes")["decision"], "request_changes")
