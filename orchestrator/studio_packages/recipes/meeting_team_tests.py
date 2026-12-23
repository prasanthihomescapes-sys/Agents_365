"""Standalone checks bundled with the exported meeting application."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import agent
from local_evidence import digest


class MeetingTests(unittest.TestCase):
    def setUp(self):
        root = Path(agent.__file__).parent
        self.contract = json.loads((root / "contract.json").read_bytes())
        self.example = json.loads((root / "example.json").read_bytes())

    def run_example(self):
        return agent.run(self.contract, json.dumps(self.example).encode())

    def test_example_retains_both_sources_but_only_current_action(self):
        result = self.run_example()
        self.assertEqual(result["status"], "ready_for_human_review")
        self.assertEqual(len(result["draft"]), 1)
        action = result["draft"][0]
        self.assertEqual(action["due"], "2026-12-16")
        self.assertEqual([r["quote"] for r in action["sources"]], self.example["notes"].splitlines())
        self.assertEqual([r["line"] for r in action["sources"]], [1, 2])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["release_authorized"])
        self.assertEqual(result, self.run_example())
        previous = None
        for role, receipt in zip(agent.STEPS, result["role_receipts"], strict=True):
            raw = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
            self.assertEqual(receipt["role"], role)
            self.assertEqual(raw["previous_receipt_sha256"], previous)
            self.assertEqual(raw["input_sha256"], result["input_sha256"])
            self.assertEqual(raw["contract_sha256"], result["contract_sha256"])
            self.assertEqual(receipt["receipt_sha256"], digest(raw))
            previous = receipt["receipt_sha256"]

    def test_other_meeting_or_tenant_is_rejected_before_parsing_notes(self):
        for field in ("tenant", "meeting"):
            with self.subTest(field=field), patch.object(agent.reader, "extract") as parse:
                raw = {**self.example, "scope": {**self.example["scope"], field: "other"}}
                with self.assertRaises(ValueError):
                    agent.run(self.contract, json.dumps(raw).encode())
                parse.assert_not_called()

    def test_unrecognized_and_unbound_notes_are_not_silently_dropped(self):
        self.example["notes"] += (
            "\nAMEND | unknown | Nila | 2026-12-17 | Not linked to an action."
            "\nA loose note with no explicit commitment."
        )
        result = self.run_example()
        self.assertIsNone(result["draft"])
        self.assertEqual(result["unresolved"], [
            {"line": 3, "reason": "amendment_without_action"},
            {"line": 4, "reason": "unrecognized_line"},
        ])

    def test_missing_or_inconsistent_fields_block_release(self):
        for note, reason in (
            ("", "no_actions"),
            ("ACTION | Z | Nila | 2026-02-30 | Invalid date.", "invalid_action_fields"),
            ("ACTION | M-17 | Nila | 2026-12-14 | Duplicate.", "duplicate_action_id"),
        ):
            with self.subTest(note=note):
                actual = self.example["notes"]
                self.example["notes"] = actual + "\n" + note if "Duplicate" in note else note
                result = self.run_example()
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["unresolved"][0]["reason"], reason)
                self.example["notes"] = actual

    def test_independent_review_refuses_fabricated_draft(self):
        invented = {"actions": [{"id": "M-17", "owner": "Unknown"}], "unresolved": []}
        with patch.object(agent.author, "compose", return_value=invented):
            result = self.run_example()
        self.assertIsNone(result["draft"])
        self.assertEqual(result["unresolved"], [{"reason": "draft_mismatch"}])
