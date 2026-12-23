"""Installed-package behavior checks, shipped alongside the agent."""
import json
from pathlib import Path
import unittest

from agent import draft, parse


class InstalledAgentTests(unittest.TestCase):
    def setUp(self):
        self.contract = parse(Path("contract.json").read_bytes())
        self.source = parse(Path("example.json").read_bytes())

    def render(self):
        return draft(self.contract, json.dumps(self.source).encode())

    def test_only_selected_records_appear(self):
        output = self.render()
        self.assertIn("Draft for human review", output)
        self.assertIn(self.source["changes"][0]["commit"], output)
        self.assertNotIn(self.source["changes"][1]["commit"], output)
        self.assertIn("Included: 1. Not selected: 1.", output)

    def test_wrong_repository_is_blocked(self):
        self.source["repository"] = "different/repository"
        with self.assertRaises(ValueError):
            self.render()

    def test_empty_selection_does_not_invent_progress(self):
        self.source["changes"] = []
        self.assertIn("No changes were selected", self.render())

    def test_missing_or_duplicate_provenance_is_blocked(self):
        self.source["changes"][0]["commit"] = "bad"
        with self.assertRaises(ValueError):
            self.render()
        with self.assertRaises(ValueError):
            draft(self.contract, b'{"repository":"a/b","repository":"c/d"}')

    def test_no_authority_expansion(self):
        self.contract["capabilities"].append("publish_release")
        with self.assertRaises(ValueError):
            self.render()
