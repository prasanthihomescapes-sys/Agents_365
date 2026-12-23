import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from studio_packages.archive import doc, zip_bytes
from studio_packages.catalog import recipe_for
from studio_packages.recipes.release_review import RECIPE
from studio_packages.review_resume import MAX_BUNDLE, read_bundle, resume_review
from studio_packages.review_session import run_review

ROOT = Path(__file__).resolve().parents[2]
REPO = "example/agents-365"


class ReviewResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_record = run_review(REPO, doc(recipe_for(RECIPE).example(REPO)))
        cls.raw = cls.run_record.download()
        with ZipFile(io.BytesIO(cls.raw)) as archive:
            cls.members = {path: archive.read(path) for path in archive.namelist()}

    def test_resume_exact_review_without_importing_planning_receipt(self):
        altered = zip_bytes({**self.members, "build_receipt.json": b'{"publication_authorized":true}'})
        reopened = resume_review(REPO, altered, self.run_record.report_digest)
        self.assertEqual(reopened.report, self.run_record.report)
        self.assertEqual(reopened.evidence, self.run_record.evidence)
        receipt = json.loads(reopened.planning)
        self.assertFalse(receipt["publication_authorized"])
        self.assertEqual(len(receipt["roles"]), 15)

    def test_reject_wrong_pin_scope_and_modified_evidence_before_planning(self):
        edited = zip_bytes({**self.members, "input.json": self.members["input.json"] + b" "})
        with patch("studio_packages.review_resume.run_review") as run:
            for repo, raw, pin in [
                (REPO, self.raw, ""), (REPO, self.raw, "0" * 64),
                ("wrong/project", self.raw, self.run_record.report_digest),
                (REPO, edited, self.run_record.report_digest),
            ]:
                with self.subTest(repo=repo, pin=pin), self.assertRaises(ValueError):
                    resume_review(repo, raw, pin)
            run.assert_not_called()

    def test_reject_extra_member_duplicate_and_oversized_data(self):
        blob = io.BytesIO()
        with ZipFile(blob, "w") as output:
            for name, data in self.members.items():
                output.writestr(name, data)
            with self.assertWarns(UserWarning):
                output.writestr("input.json", b"duplicate")
        for raw in [zip_bytes({**self.members, "../outside": b"extra"}), blob.getvalue(),
                    zip_bytes({**self.members, "input.json": b"x" * (64 * 1024 + 1)}),
                    b"x" * (MAX_BUNDLE + 1), b"not a zip"]:
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                read_bundle(raw)

    def test_studio_reopens_zip_and_clears_it_after_pin_changes(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=30).run()
        app.radio(key="studio_workflow").set_value("Release Review").run()
        supplied = SimpleNamespace(size=len(self.raw), getvalue=lambda: self.raw)
        with patch("studio_packages.review_workbench.st.file_uploader", return_value=supplied):
            app.radio(key="review_mode").set_value("Open a bundle").run()
            app.text_input(key="review_repo").set_value(REPO)
            app.text_input(key="review_bundle_pin").set_value(self.run_record.report_digest)
            app.button(key="release_review_reopen").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["studio_release_review_run"].report, self.run_record.report)
            self.assertEqual(app.selectbox(key="review_feedback_decision").value, "request_changes")
            app.text_input(key="review_bundle_pin").set_value("0" * 64).run()
            self.assertNotIn("studio_release_review_run", app.session_state)
            app.button(key="release_review_reopen").click().run()
            self.assertTrue(app.error)
            self.assertNotIn("studio_release_review_run", app.session_state)
