import json
from pathlib import Path
import unittest

import agent
from campaign_evidence import digest
from campaign_draft import compose

ROOT = Path(__file__).resolve().parent


class CampaignTeamTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads((ROOT / "contract.json").read_bytes())
        self.data = json.loads((ROOT / "example.json").read_bytes())
        self.sections = self.contract["required_sections"]

    def run_case(self, **kwargs):
        return agent.run(self.contract, json.dumps(self.data).encode(), **kwargs)

    def test_three_skills_one_repair_and_exact_cited_output(self):
        report = self.run_case()
        self.assertEqual(report["status"], "ready_for_human_review")
        self.assertEqual(report["attempts"], 2)
        self.assertEqual(report["source_reads"], 1)
        self.assertEqual([r["section"] for r in report["draft"]], self.sections)
        self.assertEqual([r["source_row_sha256"] for r in report["draft"]],
                         [digest(row) for row in self.data["records"]])
        self.assertEqual(report["review_history"][0], {"status": "request_repair", "missing": self.sections[1:]})
        self.assertEqual([r["role"] for r in report["role_receipts"]], [*agent.STEPS, *agent.STEPS[1:]])
        previous = None
        for row in report["role_receipts"]:
            self.assertEqual(row["previous_receipt_sha256"], previous)
            self.assertEqual(row["input_sha256"], report["input_sha256"])
            self.assertEqual(row["contract_sha256"], report["contract_sha256"])
            previous = row["receipt_sha256"]
        self.assertFalse(report["execution_authorized"] or report["release_authorized"])
        self.assertEqual(self.run_case(), report)

    def test_missing_source_does_not_retry_or_publish(self):
        self.data["records"].pop()
        report = self.run_case()
        self.assertEqual(report["status"], "blocked_missing_evidence")
        self.assertEqual(report["missing_sections"], self.sections[-1:])
        self.assertEqual(report["attempts"], 1)
        self.assertIsNone(report["draft"])

    def test_mixed_tenant_or_campaign_and_duplicate_evidence_rejected(self):
        snapshot = json.loads(json.dumps(self.data))
        for key in ("tenant", "campaign"):
            self.data = json.loads(json.dumps(snapshot))
            self.data["records"][0]["scope"][key] = "outside-scope"
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_case()
        self.data = snapshot
        self.data["records"].append(dict(self.data["records"][0]))
        with self.assertRaises(ValueError):
            self.run_case()

    def test_reviewer_rejects_invented_values_and_caps_repair(self):
        def invented(records, selected):
            first = compose(records, selected)
            first[0]["value"] = "Unsupported claim."
            return first

        def incomplete(records, selected):
            return compose(records, selected[:1])

        for adapter, status, attempts in (
                (invented, "blocked_invalid_draft", 1), (incomplete, "blocked_repair_exhausted", 2)):
            with self.subTest(status=status):
                report = self.run_case(compose=adapter)
                self.assertEqual(report["status"], status)
                self.assertEqual(report["attempts"], attempts)
                self.assertIsNone(report["draft"])
