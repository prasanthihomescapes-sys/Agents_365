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

    def test_csv_produces_the_same_cited_draft_but_distinct_input_evidence(self):
        from hashlib import sha256

        raw = (ROOT / "example.csv").read_bytes()
        spreadsheet = agent.run(self.contract, raw, source_format="csv")
        original = self.run_case()
        self.assertEqual(spreadsheet["draft"], original["draft"])
        self.assertEqual(spreadsheet["review_history"], original["review_history"])
        self.assertEqual(spreadsheet["source_adapter"], "campaign.csv@1")
        self.assertEqual(original["source_adapter"], "campaign.json@1")
        self.assertEqual(spreadsheet["source_reads"], 1)
        self.assertEqual(spreadsheet["input_sha256"], sha256(raw).hexdigest())
        self.assertNotEqual(spreadsheet["role_receipts"][0]["receipt_sha256"],
                            original["role_receipts"][0]["receipt_sha256"])

    def test_csv_rejects_wrong_scope_even_in_an_unrequested_row(self):
        from campaign_csv import example

        for key in ("repository", "tenant", "campaign"):
            snapshot = json.loads(json.dumps(self.data))
            row = dict(snapshot["records"][0], scope=dict(snapshot["scope"]))
            row["section"] = "unrequested"
            if key == "repository":
                snapshot["repository"] = "outside/scope"
            else:
                row["scope"][key] = "outside-scope"
            snapshot["records"].append(row)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "outside the exported scope"):
                agent.run(self.contract, example(snapshot), source_format="csv")

    def test_csv_rejects_invalid_inputs_and_reports_missing_sections(self):
        from campaign_csv import example

        for raw in (b"", b"repository,tenant,tenant\r\n", b"x" * (32 * 1024 + 1),
                    b"\xff", example(self.data) + b'"unclosed', example(self.data) + b"extra\r\n"):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                agent.run(self.contract, raw, source_format="csv")
        raw = example(self.data)
        with self.assertRaises(ValueError):
            agent.run(self.contract, raw)  # no auto-detection or fallback
        self.data["records"].pop()
        report = agent.run(self.contract, example(self.data), source_format="csv")
        self.assertEqual(report["missing_sections"], self.sections[-1:])
        self.assertEqual(report["status"], "blocked_missing_evidence")
        self.assertIsNone(report["draft"])

    def test_feedback_binds_exact_draft_source_contract_and_replays(self):
        from hashlib import sha256
        from decision import record

        contract = (ROOT / "contract.json").read_bytes()
        source = (ROOT / "example.csv").read_bytes()
        draft = agent.run(self.contract, source, source_format="csv")
        raw = agent.render_report(draft)
        args = (contract, source, raw, sha256(raw).hexdigest(), "Reviewer", "request_changes", "Clarify the offer.")
        receipt = record(*args, source_format="csv")
        self.assertEqual(record(*args, source_format="csv"), receipt)
        self.assertEqual(receipt["draft_sha256"], digest(draft["draft"]))
        self.assertEqual(receipt["input_sha256"], sha256(source).hexdigest())
        self.assertEqual(receipt["contract_file_sha256"], sha256(contract).hexdigest())
        self.assertEqual(receipt["workflow_receipt_sha256"], draft["role_receipts"][-1]["receipt_sha256"])
        self.assertEqual(receipt["reviewer_identity"], "self_declared_not_verified")
        self.assertFalse(receipt["execution_authorized"] or receipt["release_authorized"])
        pin = receipt.pop("feedback_sha256")
        self.assertEqual(pin, digest(receipt))

    def test_feedback_rejects_edited_report_even_with_new_digest_and_changed_sources(self):
        from hashlib import sha256
        from decision import record

        contract = (ROOT / "contract.json").read_bytes()
        source = (ROOT / "example.json").read_bytes()
        draft = agent.run(self.contract, source)
        original = agent.render_report(draft)
        draft["draft"][0]["value"] = "Edited claim"
        changed_contract = dict(self.contract, audience="Different audience")
        for c, s, report in ((contract, source, agent.render_report(draft)),
                             (contract, source + b" ", original),
                             (json.dumps(changed_contract).encode(), source, original)):
            with self.assertRaisesRegex(ValueError, "does not reproduce"):
                record(c, s, report, sha256(report).hexdigest(), "Reviewer", "acknowledge", "Read.")
        with self.assertRaisesRegex(ValueError, "retained digest"):
            record(contract, source, original, "0" * 64, "Reviewer", "acknowledge", "Read.")

    def test_feedback_cannot_turn_a_blocked_report_into_a_reviewed_draft(self):
        from hashlib import sha256
        from decision import record

        self.data["records"].pop()
        source = json.dumps(self.data).encode()
        report = agent.render_report(agent.run(self.contract, source))
        for action in ("acknowledge", "request_changes"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "No reviewable draft"):
                record((ROOT / "contract.json").read_bytes(), source, report, sha256(report).hexdigest(),
                       "Reviewer", action, "Read.")
