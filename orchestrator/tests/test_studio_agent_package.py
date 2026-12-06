import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from studio_agent_package import export_package

ROOT = Path(__file__).resolve().parents[2]
BRIEF = ("Release Notes", "Engineering", "example/agents-365")


class AgentPackageTests(unittest.TestCase):
    def test_studio_short_form_builds_and_clears_stale_package(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio[0].set_value("Build an agent").run()
        for field, value in zip(app.text_input, BRIEF):
            field.set_value(value)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Runnable agent ready" in x.value for x in app.success))
        self.assertEqual(app.session_state["studio_agent_package_file"], export_package(*BRIEF))
        app.text_input[2].set_value("https://other.invalid").run()
        self.assertNotIn("studio_agent_package_file", app.session_state)
        app.button[0].click().run()
        self.assertTrue(any("Package not built" in x.value for x in app.error))

    def test_package_runs_outside_checkout_and_keeps_contract(self):
        package = export_package(*BRIEF)
        self.assertEqual(package, export_package(*BRIEF))
        with TemporaryDirectory() as directory, ZipFile(io.BytesIO(package)) as archive:
            self.assertEqual(set(archive.namelist()),
                             {"README.md", "agent.py", "contract.json", "example.json", "manifest.json", "test_agent.py"})
            manifest = json.loads(archive.read("manifest.json"))
            self.assertFalse(manifest["publication_authorized"])
            self.assertEqual(manifest["files"], {n: hashlib.sha256(archive.read(n)).hexdigest()
                                                 for n in archive.namelist() if n != "manifest.json"})
            archive.extractall(directory)
            check = subprocess.run([sys.executable, "-I", "agent.py", "example.json"], cwd=directory,
                                   capture_output=True, text=True, timeout=15)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertIn("A selected fictional change.", check.stdout)
            self.assertNotIn("A fictional change left out.", check.stdout)
            tests = subprocess.run([sys.executable, "-m", "unittest", "-v"], cwd=directory,
                                   capture_output=True, text=True, timeout=15)
            self.assertEqual(tests.returncode, 0, tests.stderr)
            self.assertIn("Ran 5 tests", tests.stderr)

    def test_invalid_scope_rejected_before_package(self):
        with self.assertRaises(ValueError):
            export_package("Release notes", "Engineering", "https://example.com/a")
        with self.assertRaises(ValueError):
            export_package("Release\nnotes", "Engineering", "example/agents-365")
