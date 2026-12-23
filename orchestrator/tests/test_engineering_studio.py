import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Orchestrator
from engineering_roles import DATA_TYPE, ROLES, normalize
from engineering_studio import run_studio, sample_brief

ROOT = Path(__file__).resolve().parents[2]


def open_studio():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()


def submit_sample_brief(app):
    app.text_input[0].set_value("CSV export")
    app.text_area[0].set_value("Export rows as a CSV")
    app.text_area[1].set_value("Includes columns in the documented order")
    return app.button(key="FormSubmitter:engineering_brief-Create review packet").click().run()


def brief():
    return normalize("Export button", "New feature", "Let the owner download a CSV.",
                     "CSV contains current rows\nEmpty results have a useful message",
                     "No backend writes")


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_custom_intake_yields_traceable_drafts_without_running_code(self):
        with patch("engineering_studio.run_fixture", side_effect=AssertionError("not allowed")):
            packet = run_studio(self.root, brief())
        result = {role["evidence"]["role"]: role["evidence"]["result"] for role in packet["roles"]}
        self.assertEqual(tuple(result), ROLES)
        self.assertEqual(packet["status"], "planning_ready_for_owner_review")
        self.assertEqual([i["criterion"] for i in result["requirements"]["items"]], ["AC-01", "AC-02"])
        self.assertEqual(result["build"]["status"], "blocked")
        self.assertEqual(result["qa"]["status"], "draft")
        self.assertFalse(packet["release_authorized"])
        self.assertIsNone(packet["fixture"])

    def test_specialists_cover_distinct_responsibilities_without_provisioning(self):
        packet = run_studio(self.root, brief())
        results = {row["evidence"]["role"]: row["evidence"]["result"] for row in packet["roles"]}
        self.assertEqual(len(results), 15)
        marker = {
            "infrastructure": "infrastructure-as-code", "network": "DNS/TLS",
            "security": "threat boundaries", "build_systems": "dependency inventory",
            "code_review": "separate reviewer",
        }
        for role, phrase in marker.items():
            with self.subTest(role=role):
                self.assertEqual(results[role]["status"], "draft")
                self.assertTrue(any(phrase in row["work"] for row in results[role]["items"]))
        self.assertFalse(packet["release_authorized"])

    def test_built_in_sample_runs_patch_and_checks_without_release(self):
        packet = run_studio(self.root, sample_brief(), sample=True)
        self.assertIn("+    return units * unit_cents", packet["fixture"]["patch"])
        self.assertEqual([r["actual"] for r in packet["fixture"]["checks"]], [375, 0, 0])
        states = {r["evidence"]["role"]: r["evidence"]["result"]["status"] for r in packet["roles"]}
        self.assertEqual(states["qa"], "fixture_complete")
        self.assertEqual(states["infrastructure"], "not_applicable")
        self.assertEqual(states["network"], "not_applicable")
        self.assertEqual(states["release"], "blocked")
        self.assertFalse(packet["release_authorized"])

    def test_duplicate_intake_reuses_tasks_receipts_and_packet(self):
        packet = run_studio(self.root, brief())
        self.assertEqual(run_studio(self.root, brief()), packet)
        with sqlite3.connect(self.root / packet["job_id"] / "studio.sqlite") as db:
            for table in ("tasks", "studio_receipts"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], len(ROLES))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 0)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM studio_receipts")

    def test_edit_creates_new_job_and_prior_evidence_cannot_be_reused(self):
        packet = run_studio(self.root, brief())
        change = brief()
        change["criteria"] = ["CSV contains owner-selected rows"]
        changed = run_studio(self.root, change)
        self.assertNotEqual(packet["job_id"], changed["job_id"])
        self.assertNotEqual(packet["roles"][0]["receipt_sha256"], changed["roles"][0]["receipt_sha256"])

    def test_tampered_role_cannot_be_reused(self):
        packet = run_studio(self.root, brief())
        with sqlite3.connect(self.root / packet["job_id"] / "studio.sqlite") as db:
            task_id, serial = db.execute("SELECT id,output FROM tasks WHERE kind='studio.requirements'").fetchone()
            output = json.loads(serial)
            output["summary"] = "Unverified edit"
            db.execute("UPDATE tasks SET output=? WHERE id=?", (json.dumps(output), task_id))
        with self.assertRaisesRegex(RuntimeError, "Sealed role evidence changed"):
            run_studio(self.root, brief())

    def test_restricted_and_spoofed_fixture_requests_are_denied(self):
        with self.assertRaisesRegex(ValueError, "Restricted"):
            normalize("Title", "Bug fix", "Goal", "Criterion", data_class=DATA_TYPE[1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            normalize("Title", "Bug fix", "Goal", "Same\nSame")
        with self.assertRaisesRegex(ValueError, "Only the built-in"):
            run_studio(self.root, brief(), sample=True)
        with self.assertRaisesRegex(ValueError, "acceptance criteria"):
            normalize("Title", "Bug fix", "Goal", "")

    def test_streamlit_short_form_and_sample(self):
        from streamlit.testing.v1 import AppTest
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
            self.assertFalse(app.exception)
            app.text_input[0].set_value("CSV export")
            app.text_area[0].set_value("Export rows as a CSV")
            app.text_area[1].set_value("Includes columns in the documented order")
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any("Planning packet ready" in element.value for element in app.warning))
            self.assertTrue(any("Software engineer" in element.label for element in app.expander))
            app.button[1].click().run()
            self.assertFalse(app.exception)
            self.assertIn("+    return units * unit_cents", app.code[0].value)
            self.assertTrue(any("owner review" in element.value for element in app.success))


    def test_streamlit_status_refresh_does_not_execute_roles(self):
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = submit_sample_brief(open_studio())
            self.assertFalse(app.exception)
            self.assertTrue(any("All role receipts verified" in x.value for x in app.text))
            self.assertTrue(any("Last verified: Release coordinator" in x.value for x in app.text))
            self.assertTrue(any("15 of 15 roles verified" in x.value for x in app.caption))
            with patch("engineering_studio.run_studio", side_effect=AssertionError("unexpected rerun")) as runner:
                app.button(key="studio_refresh_status").click().run()
            runner.assert_not_called()
            self.assertTrue(any("All role receipts verified" in x.value for x in app.text))

    def test_streamlit_identical_brief_has_separate_session_ledgers(self):
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            first = submit_sample_brief(open_studio())
            second = open_studio()
            self.assertFalse(any(x.value == "Run timeline" for x in second.subheader))
            second = submit_sample_brief(second)
            self.assertFalse(first.exception or second.exception)
            self.assertEqual(first.session_state["studio_job"], second.session_state["studio_job"])
            self.assertNotEqual(first.session_state["studio_home"], second.session_state["studio_home"])
            for session in (first, second):
                home = Path(session.session_state["studio_home"])
                self.assertEqual(home.parent, self.root)
                self.assertTrue((home / session.session_state["studio_job"] / "studio.sqlite").is_file())

    def test_streamlit_interruption_shows_verified_prefix_not_raw_error(self):
        original = Orchestrator.run_one

        def stop_worker(instance):
            row = instance.db.execute("SELECT id,kind FROM tasks WHERE status='queued'").fetchone()
            if row["kind"] == "studio.requirements":
                return original(instance)
            instance.db.execute("UPDATE tasks SET status='running',lease='fixture',expires=0,attempts=1,"
                                "error='private-error-sentinel' WHERE id=?", (row["id"],))
            raise RuntimeError("private-error-sentinel")

        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            with patch.object(Orchestrator, "run_one", stop_worker):
                app = submit_sample_brief(open_studio())
        self.assertFalse(app.exception)
        self.assertTrue(any("Interrupted: the worker lease expired" in x.value for x in app.text))
        self.assertTrue(any("Last verified: Requirements analyst" in x.value for x in app.text))
        self.assertFalse(any("private-error-sentinel" in x.value for x in [*app.text, *app.error]))
        self.assertFalse(any(x.value == "Review packet" for x in app.subheader))

    def test_streamlit_old_packet_hidden_if_ledger_is_no_longer_verified(self):
        with patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": str(self.root)}):
            app = submit_sample_brief(open_studio())
            self.assertTrue(any(x.value == "Review packet" for x in app.subheader))
            path = Path(app.session_state["studio_home"]) / app.session_state["studio_job"] / "studio.sqlite"
            with sqlite3.connect(path) as db:
                db.execute("UPDATE tasks SET output='{}' WHERE kind='studio.requirements'")
            app.button(key="studio_refresh_status").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Evidence could not be verified" in x.value for x in app.text))
        self.assertFalse(any(x.value == "Review packet" for x in app.subheader))


if __name__ == "__main__":
    unittest.main()
