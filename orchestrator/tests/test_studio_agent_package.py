import ast
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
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
        with ZipFile(io.BytesIO(app.session_state["studio_agent_package_file"])) as built:
            receipt = json.loads(built.read("build_receipt.json"))
            self.assertEqual(len(receipt["roles"]), 15)
            self.assertFalse(receipt["publication_authorized"])
            self.assertEqual(receipt["independent_qa"], "not_run")
        app.text_input[2].set_value("https://other.invalid").run()
        self.assertNotIn("studio_agent_package_file", app.session_state)
        app.button[0].click().run()
        self.assertTrue(any("Package not built" in x.value for x in app.error))

    def test_package_runs_outside_checkout_and_keeps_contract(self):
        package = export_package(*BRIEF)
        with TemporaryDirectory() as directory, ZipFile(io.BytesIO(package)) as archive:
            self.assertEqual(set(archive.namelist()),
                             {"README.md", "agent.py", "build_receipt.json", "contract.json", "example.json", "manifest.json", "test_agent.py"})
            manifest = json.loads(archive.read("manifest.json"))
            self.assertFalse(manifest["publication_authorized"])
            receipt = json.loads(archive.read("build_receipt.json"))
            self.assertEqual(len(set(receipt["role_receipt_sha256"])), 15)
            self.assertTrue(all(row["real_project_status"] == "not_run" for row in receipt["acceptance_checklist"]))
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

    def test_second_recipe_runs_standalone_and_binds_receipt(self):
        recipe = "release-readiness@1"
        package = export_package("Readiness", BRIEF[1], BRIEF[2], recipe)
        with TemporaryDirectory() as directory, ZipFile(io.BytesIO(package)) as archive:
            for filename in ("contract.json", "manifest.json", "build_receipt.json"):
                self.assertEqual(json.loads(archive.read(filename))["recipe"], recipe)
            archive.extractall(directory)
            check = subprocess.run([sys.executable, "-I", "agent.py", "example.json"], cwd=directory,
                                   capture_output=True, text=True, timeout=15)
            self.assertEqual(check.returncode, 0, check.stderr)
            result = json.loads(check.stdout)
            self.assertEqual([row["state"] for row in result["checks"]], ["pending", "missing", "missing"])
            self.assertFalse(result["release_authorized"])
            tests = subprocess.run([sys.executable, "-m", "unittest", "-v"], cwd=directory,
                                   capture_output=True, text=True, timeout=15)
            self.assertEqual(tests.returncode, 0, tests.stderr)
            self.assertIn("Ran 6 tests", tests.stderr)

    def test_review_workflow_export_includes_both_components(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio[0].set_value("Build an agent").run()
        app.selectbox[0].set_value("release-review@1").run()
        for field, value in zip(app.text_input, ("Release Review", *BRIEF[1:])):
            field.set_value(value)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        package = app.session_state["studio_agent_package_file"]
        with TemporaryDirectory() as directory, ZipFile(io.BytesIO(package)) as archive:
            steps = ["release-readiness@1", "release-notes@1"]
            for path in ("build_receipt.json", "contract.json"):
                self.assertEqual(json.loads(archive.read(path))["components"], steps)
            manifest = json.loads(archive.read("manifest.json"))
            for path in ("release_readiness.py", "release_notes.py", "decision.py"):
                self.assertEqual(manifest["files"][path], hashlib.sha256(archive.read(path)).hexdigest())
            archive.extractall(directory)
            run = subprocess.run([sys.executable, "-E", "-s", "agent.py", "example.json"], cwd=directory,
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["status"], "blocked")
            self.assertEqual(report["steps"][1]["status"], "not_run")
            self.assertFalse(report["release_authorized"])
            tests = subprocess.run([sys.executable, "-E", "-s", "-m", "unittest", "-v"], cwd=directory,
                                   capture_output=True, text=True, timeout=15)
            self.assertEqual(tests.returncode, 0, tests.stderr)
            self.assertIn("Ran 8 tests", tests.stderr)

    def test_release_review_from_ui_and_invalidates_old_feedback(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio[0].set_value("Release Review").run()
        repo = BRIEF[2]
        candidate = "a" * 40
        checks = [
            {"name": name, "repository": repo, "head_sha": candidate,
             "status": "completed", "conclusion": "success", "run_id": index}
            for index, name in enumerate(("Orchestrator CI", "Studio Docker smoke", "Meeting-to-Action CI"), 1)
        ]
        evidence = {"repository": repo, "commit": candidate, "milestone": "Test candidate", "checks": checks,
                    "changes": [{"commit": candidate, "summary": "Selected change.", "include": True}]}
        app.text_input(key="review_repo").set_value(repo)
        app.text_area(key="review_raw").set_value(json.dumps(evidence))
        app.button(key="release_review_run").click().run()
        self.assertFalse(app.exception)
        self.assertIn("Draft ready", app.success[0].value)
        run = app.session_state["studio_release_review_run"]
        with ZipFile(io.BytesIO(run.download())) as bundle:
            self.assertEqual(bundle.read("release-review.json"), run.report)
            self.assertEqual(bundle.read("input.json"), json.dumps(evidence).encode())
            self.assertEqual(len(json.loads(bundle.read("build_receipt.json"))["roles"]), 15)
        app.text_input(key="review_feedback_reviewer").set_value("Fictional Reviewer")
        app.selectbox(key="review_feedback_decision").set_value("acknowledge")
        app.text_input(key="review_feedback_reason").set_value("Reviewed this exact draft.")
        app.button(key="review_feedback_record").click().run()
        receipt = json.loads(app.session_state["studio_release_review_feedback"])
        self.assertEqual(receipt["report_sha256"], hashlib.sha256(run.report).hexdigest())
        self.assertFalse(receipt["release_authorized"])
        evidence["checks"].pop()
        app.text_area(key="review_raw").set_value(json.dumps(evidence)).run()
        self.assertNotIn("studio_release_review_feedback", app.session_state)
        self.assertNotIn("studio_release_review_run", app.session_state)
        app.button(key="release_review_run").click().run()
        self.assertIn("evidence is incomplete", app.warning[0].value)
        self.assertEqual(app.selectbox(key="review_feedback_decision").value, "request_changes")
        self.assertEqual(app.text_input(key="review_feedback_reason").value, "")
        app.text_input(key="review_repo").set_value("wrong/repo")
        app.button(key="release_review_run").click().run()
        self.assertTrue(app.error)
        self.assertNotIn("studio_release_review_run", app.session_state)

    def test_recipe_switch_clears_old_download(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio[0].set_value("Build an agent").run()
        for field, value in zip(app.text_input, BRIEF):
            field.set_value(value)
        app.button[0].click().run()
        self.assertIn("studio_agent_package_file", app.session_state)
        app.selectbox[0].set_value("release-readiness@1").run()
        self.assertNotIn("studio_agent_package_file", app.session_state)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        with ZipFile(io.BytesIO(app.session_state["studio_agent_package_file"])) as built:
            self.assertEqual(json.loads(built.read("contract.json"))["recipe"], "release-readiness@1")

    def test_unknown_recipe_is_rejected_before_planning(self):
        with patch("studio_packages.service.run_studio") as studio:
            with self.assertRaises(ValueError):
                export_package(*BRIEF, "../../arbitrary-module")
            studio.assert_not_called()

    def test_invalid_scope_rejected_before_package(self):
        with self.assertRaises(ValueError):
            export_package("Release notes", "Engineering", "https://example.com/a")
        with self.assertRaises(ValueError):
            export_package("Release\nnotes", "Engineering", "example/agents-365")


    def test_unverified_studio_plan_cannot_produce_archive(self):
        with patch("studio_packages.service.review_snapshot", return_value={"status": "unverified"}), \
                patch("studio_packages.service.build_archive") as writer:
            with self.assertRaises(ValueError):
                export_package(*BRIEF)
            writer.assert_not_called()

    def test_packaging_module_dependency_boundaries(self):
        package = ROOT / "orchestrator" / "studio_packages"
        for relative in ("archive.py", "recipes/release_notes.py", "recipes/release_notes_tests.py",
                         "recipes/release_readiness.py", "recipes/release_readiness_tests.py",
                         "recipes/release_review.py", "recipes/release_review_tests.py",
                         "recipes/release_review_decision.py"):
            tree = ast.parse((package / relative).read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    allowed = sys.stdlib_module_names
                    if relative == "recipes/release_review.py":
                        allowed |= {"release_notes", "release_readiness"}
                    self.assertTrue(all(n.name.split(".")[0] in allowed for n in node.names))
                elif isinstance(node, ast.ImportFrom):
                    allowed = (sys.stdlib_module_names | {"agent"} if relative.endswith("_tests.py")
                               else sys.stdlib_module_names)
                    if relative == "recipes/release_review_tests.py":
                        allowed |= {"release_readiness", "decision"}
                    if relative == "recipes/release_review_decision.py":
                        allowed |= {"agent", "release_notes"}
                    if node.level:
                        self.assertEqual(node.level, 1)
                        expected = {"recipes/release_review.py": {None},
                                    "recipes/release_review_decision.py": {"release_review", "release_notes"}}
                        self.assertIn(node.module, expected.get(relative, set()))
                        if node.module is None:
                            self.assertEqual({name.name for name in node.names}, {"release_notes", "release_readiness"})
                    else:
                        self.assertIn(node.module.split(".")[0], allowed)
        service = ast.parse((package / "service.py").read_text())
        imports = {node.module for node in ast.walk(service) if isinstance(node, ast.ImportFrom)}
        self.assertNotIn("streamlit", imports)
        self.assertIn("engineering_studio", imports)
