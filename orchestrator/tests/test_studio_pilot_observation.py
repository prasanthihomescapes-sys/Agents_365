"""Scripted tests for recording observations, not an actual human trial."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from studio_packages.archive import zip_bytes
from studio_packages.pilot_observation import CHECKS, record_observation, verify_pilot
from studio_packages.pilot_observation_workbench import RECORD, VERIFIED

ROOT = Path(__file__).resolve().parents[2]


def pin(raw):
    return sha256(raw).hexdigest()


class StudioPilotObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as directory:
            target = Path(directory)
            env = {**os.environ, "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false"}
            subprocess.run([sys.executable, str(ROOT / "scripts/studio_operator_pilot.py"),
                            "--output", str(target / "pilot.json"), "--bundle", str(target / "pilot.zip")],
                           cwd=ROOT, capture_output=True, check=True, timeout=60, env=env)
            cls.raw = (target / "pilot.zip").read_bytes()
            cls.proof = json.loads((target / "pilot.json").read_bytes())
        cls.evidence = verify_pilot(cls.raw, pin(cls.raw))

    def record(self, outcomes, **overrides):
        return record_observation(self.evidence, **{"operator": "Fictional tester", "outcomes": outcomes,
                                                   "elapsed_seconds": 120, "file_edits": 0, "note": "",
                                                   "attested": True, **overrides})

    def test_self_report_requires_attestation_and_never_grants_authority(self):
        outcomes = dict.fromkeys(CHECKS, "Passed")
        with self.assertRaisesRegex(ValueError, "attest"):
            self.record(outcomes, attested=False)
        result = self.record(outcomes)
        self.assertEqual(result["status"], "operator_reported_pass")
        self.assertEqual(result["source_commit"], self.proof["source_commit"])
        self.assertEqual(result["pilot_bundle_sha256"], pin(self.raw))
        self.assertFalse(result["independent_operator_verification"])
        self.assertFalse(result["release_authorized"] or result["execution_authorized"])
        self.assertEqual(self.record(outcomes), result)

    def test_defaults_and_blockers_cannot_become_a_pass(self):
        result = self.record(dict.fromkeys(CHECKS, "Not observed"))
        self.assertEqual(result["status"], "operator_reported_incomplete")
        self.assertEqual(result["not_observed"], list(CHECKS))
        outcomes = dict.fromkeys(CHECKS, "Passed")
        with self.assertRaisesRegex(ValueError, "blocker"):
            self.record(outcomes, file_edits=1)
        self.assertEqual(self.record(outcomes, file_edits=1, note="Adjusted a field.")["status"],
                         "operator_reported_fail")
        outcomes["citations"] = "Failed"
        self.assertEqual(self.record(outcomes, note="Missing citation.")["failed"], ["citations"])
        with self.assertRaises(ValueError):
            self.record({"fresh_session": "Passed"})

    def test_refuses_wrong_pin_modified_files_and_extra_members(self):
        with self.assertRaisesRegex(ValueError, "retained digest"):
            verify_pilot(self.raw, "0" * 64)
        with ZipFile(BytesIO(self.raw)) as z:
            files = {name: z.read(name) for name in z.namelist()}
        changed = zip_bytes({**files, "campaign-source.csv": b"other"})
        with self.assertRaisesRegex(ValueError, "automated pilot evidence"):
            verify_pilot(changed, pin(changed))
        changed_files = {**files, "campaign-source.csv": b"other"}
        rewritten = json.loads(files["acceptance.json"])
        rewritten["files"]["campaign-source.csv"] = pin(changed_files["campaign-source.csv"])
        changed_files["acceptance.json"] = json.dumps(rewritten).encode()
        changed = zip_bytes(changed_files)
        with self.assertRaisesRegex(ValueError, "draft, source, and receipt"):
            verify_pilot(changed, pin(changed))
        changed = zip_bytes({**files, "../extra": b"unexpected"})
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            verify_pilot(changed, pin(changed))

    def test_ui_does_not_prepopulate_and_invalidation_hides_download(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=35).run()
        mock_upload = SimpleNamespace(size=len(self.raw), getvalue=lambda: self.raw)
        with patch("studio_packages.pilot_observation_workbench._local_upload_enabled", return_value=True), \
             patch("studio_packages.pilot_observation_workbench.st.file_uploader", return_value=mock_upload):
            app.radio(key="studio_workflow").set_value("Record Pilot Observations").run()
            app.text_input(key="studio_pilot_pin").set_value(pin(self.raw)).run()
            app.button(key="studio_pilot_verify").click().run()
            self.assertFalse(app.exception)
            self.assertIn(VERIFIED, app.session_state)
            self.assertNotIn(RECORD, app.session_state)
            self.assertTrue(app.button(key="studio_pilot_record").disabled)
            self.assertTrue(all(app.selectbox(key="studio_pilot_" + k).value == "Not observed" for k in CHECKS))
            app.text_input(key="studio_pilot_operator").set_value("Fictional tester")
            app.number_input(key="studio_pilot_elapsed").set_value(120)
            app.number_input(key="studio_pilot_edits").set_value(0)
            app.checkbox(key="studio_pilot_attest").check()
            app.run().button(key="studio_pilot_record").click().run()
            self.assertEqual(app.session_state[RECORD][1]["status"], "operator_reported_incomplete")
            for k in CHECKS:
                app.selectbox(key="studio_pilot_" + k).set_value("Passed")
            app.run().button(key="studio_pilot_record").click().run()
            self.assertEqual(app.session_state[RECORD][1]["status"], "operator_reported_pass")
            app.text_input(key="studio_pilot_pin").set_value("f" * 64).run()
            self.assertNotIn(RECORD, app.session_state)
            self.assertNotIn(VERIFIED, app.session_state)

    def test_nonlocal_workbench_never_reads_pilot_upload(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=35).run()
        with patch("studio_packages.pilot_observation_workbench._local_upload_enabled", return_value=False), \
             patch("studio_packages.pilot_observation_workbench.st.file_uploader") as file:
            app.radio(key="studio_workflow").set_value("Record Pilot Observations").run()
        file.assert_not_called()
        self.assertTrue(any("require Studio to bind to localhost" in x.value for x in app.warning))
        self.assertNotIn(VERIFIED, app.session_state)
