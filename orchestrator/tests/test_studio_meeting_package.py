"""Exercise the real Studio form and generated Meeting Follow-up ZIP."""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest
from studio_packages.recipes.meeting_team import RECIPE, STEPS
from studio_packages.service import export_package

ROOT = Path(__file__).resolve().parents[2]


class MeetingPackageTests(unittest.TestCase):
    def test_scope_is_required_before_planning(self):
        for scope in (None, ("tenant",), ("tenant", "meeting", ("audience",)),
                      ("tenant", ""), ("tenant", "../not-local")):
            with self.subTest(scope=scope), patch("studio_packages.service.run_studio") as planner:
                with self.assertRaises(ValueError):
                    export_package("Meeting", "Ops", "fictional/repo", RECIPE, application=scope)
                planner.assert_not_called()

    def test_form_export_runs_in_fresh_directory_without_network_access(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio[0].set_value("Build an agent").run()
        app.selectbox[0].set_value(RECIPE).run()
        for field, value in zip(app.text_input, ("Handoff meeting", "Operations", "fictional/repo",
                                                 "fictional-tenant", "kickoff")):
            field.set_value(value)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        zip_bytes = app.session_state["studio_agent_package_file"]
        app.text_input[4].set_value("changed-meeting").run()
        self.assertNotIn("studio_agent_package_file", app.session_state)
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(zip_bytes)) as archive:
            folder = Path(tmp)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["files"], {
                n: hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()
                if n != "manifest.json"})
            contract = json.loads(archive.read("contract.json"))
            self.assertEqual(contract["application_scope"], {"tenant": "fictional-tenant", "meeting": "kickoff"})
            receipt = json.loads(archive.read("build_receipt.json"))
            self.assertEqual(len(set(receipt["role_receipt_sha256"])), 15)
            self.assertEqual(receipt["components"], list(STEPS))
            self.assertFalse(receipt["publication_authorized"])
            archive.extractall(folder)
            # A Python audit hook blocks socket activity in the fresh child, even when tracing is enabled in its env.
            guard = ('import runpy,sys\n'
                     'def offline(event, args):\n'
                     '    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:\n'
                     '        raise RuntimeError("network activity is prohibited")\n'
                     'sys.addaudithook(offline)\n'
                     'sys.argv = ["agent.py", "example.json"]\n'
                     'runpy.run_path("agent.py", run_name="__main__")\n')
            env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
            env["LANGSMITH_TRACING"] = "true"
            cli = subprocess.run([sys.executable, "-E", "-s", "-c", guard], cwd=folder,
                                 env=env, capture_output=True, text=True, timeout=25)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            report = json.loads(cli.stdout)
            self.assertEqual(report["draft"][0]["due"], "2026-12-16")
            self.assertEqual(report["input_sha256"], hashlib.sha256(archive.read("example.json")).hexdigest())
            suite = subprocess.run([sys.executable, "-E", "-s", "-m", "unittest", "-v"], cwd=folder,
                                   capture_output=True, text=True, timeout=25)
            self.assertEqual(suite.returncode, 0, suite.stderr)
            self.assertIn("Ran 5 tests", suite.stderr)
