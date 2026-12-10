"""Verify that a local meeting handoff exports only selected draft actions."""
import csv
from copy import deepcopy
from io import StringIO
import unittest
from unittest.mock import patch

from studio_packages.meeting_handoff import draft_csv
from studio_packages.meeting_workbench import PREPARE, RUN
from test_studio_meeting_workbench import bind, build

NOTES = ("ACTION | A | Noor | 2027-02-03 | Close, then archive.\n"
         "ACTION | B | Emi | 2027-02-04 | Send sample.\n"
         "AMEND | A | Noor | 2027-02-05 | Close, then archive.")


def parse(raw):
    return list(csv.DictReader(StringIO(raw.decode("utf-8"))))


class MeetingHandoffTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "status": "ready_for_human_review", "human_review_required": True,
            "execution_authorized": False, "release_authorized": False,
            "input_sha256": "a" * 64, "scope": {"tenant": "t", "meeting": "m"},
            "draft": [{"id": "A", "owner": "  ＠Noor", "due": "2027-02-05",
                       "task": "=text, with quotes \"inside\"", "sources": [{"line": 1}, {"line": 3}]},
                      {"id": "B", "owner": "Emi", "due": "2027-02-04", "task": "Send",
                       "sources": [{"line": 2}]}],
        }

    def test_selected_draft_is_text_only_and_retains_exact_provenance(self):
        actual = parse(draft_csv(self.report, ("A",)))
        self.assertEqual(actual, [{
            "action_id": "A", "owner": "'  ＠Noor", "due_date": "2027-02-05",
            "action": "'=text, with quotes \"inside\"", "tenant_id": "t", "meeting_id": "m",
            "source_lines": "1;3", "input_sha256": "a" * 64, "status": "draft_human_review_required",
        }])
        self.assertEqual(draft_csv(self.report, ["B", "A"]), draft_csv(self.report, ["A", "B"]))
        self.assertEqual(self.report["draft"][0]["owner"], "  ＠Noor")

    def test_missing_scope_evidence_or_invalid_selection_fails_closed(self):
        for selection in ([], ["A", "A"], ["unknown"]):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                draft_csv(self.report, selection)
        for patch_values in ({"input_sha256": ""}, {"status": "blocked"},
                             {"execution_authorized": True}, {"human_review_required": False}):
            with self.subTest(values=patch_values), self.assertRaises(ValueError):
                draft_csv({**self.report, **patch_values}, ["A"])
        invalid = deepcopy(self.report)
        invalid["draft"][0]["sources"] = []
        with self.assertRaises(ValueError):
            draft_csv(invalid, ["A"])

    def test_workbench_exposes_csv_only_after_selection_and_never_for_stale_notes(self):
        with bind("127.0.0.1"), patch("studio_packages.meeting_workbench.draft_csv", wraps=draft_csv) as writer:
            app = build()
            app.text_area[0].set_value(NOTES).run()
            app.button(key=PREPARE).click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.multiselect[0].value, [])
            self.assertEqual(len(app.get("download_button")), 3)
            writer.assert_not_called()
            app.multiselect[0].set_value(["A"]).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("download_button")), 4)
            report, selection = writer.call_args.args
            self.assertEqual(report, app.session_state[RUN][1])
            self.assertEqual(selection, ["A"])
            result = parse(draft_csv(report, selection))
            self.assertEqual([(row["action_id"], row["due_date"], row["source_lines"]) for row in result],
                             [("A", "2027-02-05", "1;3")])
            app.text_area[0].set_value(NOTES + "\nChanged input.").run()
            self.assertNotIn(RUN, app.session_state)
            self.assertFalse(app.multiselect)
            self.assertEqual(len(app.get("download_button")), 1)
