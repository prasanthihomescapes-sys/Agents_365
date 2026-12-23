import copy
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from engineering_roles import normalize
from engineering_studio import run_studio, sample_brief
from studio_build_brief import build_brief
from studio_run_status import review_snapshot, status

ROOT = Path(__file__).resolve().parents[2]


class StudioBuildBriefTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.request = normalize("CSV report", "New feature", "Show a CSV export.",
                                 "Exports selected columns\nEmpty views show a message", "No backend writes")

    def test_planning_handoff_is_scoped_and_not_executable(self):
        packet = run_studio(self.root, self.request)
        job = packet["job_id"]
        view = review_snapshot(self.root, job)
        handoff = build_brief(packet, view)
        self.assertEqual(handoff["mode"], "draft_project_plan")
        self.assertEqual([x["id"] for x in handoff["acceptance_checklist"]], ["AC-01", "AC-02"])
        self.assertTrue(all(x["real_project_status"] == "not_run" for x in handoff["acceptance_checklist"]))
        self.assertEqual(handoff["scope"]["approved_paths"], [])
        self.assertIsNone(handoff["scope"]["approved_repository"])
        self.assertFalse(handoff["execution_authorized"])
        self.assertFalse(handoff["release_authorized"])
        self.assertNotIn("role_receipt_sha256", status(self.root, job))

    def test_fixture_checks_do_not_count_for_real_project(self):
        packet = run_studio(self.root, sample_brief(), sample=True)
        handoff = build_brief(packet, review_snapshot(self.root, packet["job_id"]))
        self.assertEqual(handoff["mode"], "fictional_fixture_only")
        self.assertEqual(handoff["evidence"]["fixture_behavior_checks"], 3)
        self.assertFalse(handoff["evidence"]["real_project_checks_run"])
        self.assertTrue(all(x["real_project_status"] == "not_run" for x in handoff["acceptance_checklist"]))

    def test_wrong_or_changed_durable_receipts_fail_closed(self):
        packet = run_studio(self.root, self.request)
        job = packet["job_id"]
        view = review_snapshot(self.root, job)
        replaced = copy.deepcopy(view)
        replaced["role_receipt_sha256"][0] = "a" * 64
        for bad in (None, status(self.root, job), replaced, {**view, "job_id": "b" * 64}):
            with self.subTest(bad=type(bad)):
                with self.assertRaises(ValueError):
                    build_brief(packet, bad)
        path = self.root / job / "studio.sqlite"
        with sqlite3.connect(path) as db:
            db.execute("UPDATE tasks SET output='{}' WHERE kind='studio.requirements'")
        with self.assertRaises(ValueError):
            build_brief(packet, review_snapshot(self.root, job))

    def test_engineering_screen_shows_handoff_only_for_verified_own_run(self):
        from streamlit.testing.v1 import AppTest
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
            self.assertFalse(any(x.value == "Build handoff" for x in app.subheader))
            app.text_input[0].set_value("CSV report")
            app.text_area[0].set_value("Show a CSV export.")
            app.text_area[1].set_value("Exports selected columns")
            app.button(key="FormSubmitter:engineering_brief-Create review packet").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any(x.value == "Build handoff" for x in app.subheader))
            self.assertTrue(any("AC-01: Exports selected columns (not run on a real project)" in x.value for x in app.text))
            # A second browser session does not inherit the first review.
            second = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
            self.assertFalse(second.exception)
            self.assertFalse(any(x.value == "Build handoff" for x in second.subheader))
            path = Path(app.session_state["studio_home"]) / app.session_state["studio_job"] / "studio.sqlite"
            with sqlite3.connect(path) as db:
                db.execute("UPDATE tasks SET output='{}' WHERE kind='studio.requirements'")
            app.button(key="studio_refresh_status").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(any(x.value == "Build handoff" for x in app.subheader))
