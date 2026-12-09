"""Use the Studio entry point, then run the exported product outside the checkout."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from core import fingerprint
from streamlit.testing.v1 import AppTest
from studio_packages.service import export_package

ROOT = Path(__file__).resolve().parents[2]
RECIPE = "campaign-brief-team@1"


class StudioCampaignTeamTests(unittest.TestCase):
    def test_ui_build_and_runtime_preserve_custom_scope_and_close_one_review_loop(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.radio[0].set_value("Build an agent").run()
        app.selectbox[0].set_value(RECIPE).run()
        for field, value in zip(app.text_input, ("Draft team", "Local marketing", "example/agents365",
                                                 "test-tenant", "spring-pilot")):
            field.set_value(value)
        app.multiselect[0].select("blockers")
        app.button[0].click().run()
        self.assertFalse(app.exception)
        raw = app.session_state["studio_agent_package_file"]
        with TemporaryDirectory() as root, ZipFile(BytesIO(raw)) as bundle:
            contract = json.loads(bundle.read("contract.json"))
            scope = {"application_scope": {"tenant": "test-tenant", "campaign": "spring-pilot"},
                     "required_sections": ["audience", "objective", "offer", "blockers"]}
            self.assertEqual({key: contract[key] for key in scope}, scope)
            receipt = json.loads(bundle.read("build_receipt.json"))
            self.assertEqual(len(receipt["roles"]), 15)
            self.assertEqual(receipt["application_contract_sha256"], fingerprint(scope))
            self.assertEqual(receipt["independent_qa"], "not_run")
            index = json.loads(bundle.read("manifest.json"))
            self.assertEqual(index["files"], {name: sha256(bundle.read(name)).hexdigest()
                                              for name in bundle.namelist() if name != "manifest.json"})
            bundle.extractall(root)
            cmd = [sys.executable, "-E", "-s"]
            suite = subprocess.run([*cmd, "-m", "unittest", "-v"], cwd=root,
                                   capture_output=True, text=True, check=True, timeout=30)
            self.assertIn("Ran 10 tests", suite.stderr)
            result = subprocess.run([*cmd, "agent.py", "example.json"], cwd=root,
                                    capture_output=True, check=True, timeout=30)
            output = json.loads(result.stdout)
            self.assertEqual(output["status"], "ready_for_human_review")
            self.assertEqual(output["scope"], scope["application_scope"])
            self.assertEqual({section["section"] for section in output["draft"]}, set(scope["required_sections"]))
            self.assertFalse(output["release_authorized"])
            result = subprocess.run([*cmd, "agent.py", "example.csv", "--source-format", "csv"], cwd=root,
                                    capture_output=True, check=True, timeout=30)
            (Path(root) / "brief.json").write_bytes(result.stdout)
            feedback = subprocess.run(
                [*cmd, "decision.py", "--input", "example.csv", "--source-format", "csv",
                 "--report", "brief.json", "--report-sha256", sha256(result.stdout).hexdigest(),
                 "--reviewer", "Local reviewer", "--decision", "acknowledge", "--reason", "Read."],
                cwd=root, capture_output=True, check=True, timeout=30)
            decision = json.loads(feedback.stdout)
            self.assertEqual(decision["status"], "feedback_recorded")
            self.assertFalse(decision["release_authorized"])
            csv_output = json.loads(result.stdout)
            self.assertEqual(csv_output["draft"], output["draft"])
            self.assertEqual(csv_output["source_adapter"], "campaign.csv@1")
            self.assertEqual(csv_output["input_sha256"], sha256(bundle.read("example.csv")).hexdigest())
        app.text_input[4].set_value("different-campaign").run()
        self.assertNotIn("studio_agent_package_file", app.session_state)

    def test_export_requires_explicit_scope_and_cannot_grant_release(self):
        for application in (None, ("tenant", "campaign", ("offer", "offer")),
                            ("other/path", "campaign", ("offer", "audience"))):
            with self.subTest(application=application), self.assertRaises(ValueError):
                export_package("Draft team", "Local marketing", "example/agents365", RECIPE,
                               application=application)
