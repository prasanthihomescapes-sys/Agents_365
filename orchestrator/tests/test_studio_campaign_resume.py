"""Prove exact-byte cross-session review and fail-closed Workbench restore."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from studio_packages.archive import doc
from studio_packages.campaign_resume import MAX_ENVELOPE, CampaignReview, pack_review, resume_review
from studio_packages.campaign_workbench import FEEDBACK, RESUMED, RUN
from studio_packages.recipes.campaign_evidence import parse
from studio_packages.recipes.campaign_team import RECIPE, render_report, run
from studio_packages.service import export_package

ROOT = Path(__file__).resolve().parents[2]


def pinned(raw):
    return sha256(raw).hexdigest()


class CampaignResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = export_package("Example review", "Local reviewer", "example/team", RECIPE,
                             application=("review-tenant", "pilot-a", ("audience", "objective")))
        with ZipFile(BytesIO(raw)) as package:
            cls.contract = package.read("contract.json")
            cls.sources = {fmt: package.read(f"example.{fmt}") for fmt in ("json", "csv")}

    def build(self, fmt):
        source = self.sources[fmt]
        report = run(parse(self.contract), source, source_format=fmt)
        return CampaignReview(self.contract, source, fmt, report)

    def test_resume_preserves_exact_json_and_csv_without_building_an_agent(self):
        for fmt in ("json", "csv"):
            original = self.build(fmt)
            raw = pack_review(original)
            with self.subTest(fmt=fmt), patch("studio_packages.service.plan_package",
                                              side_effect=AssertionError("must not rebuild")):
                resumed = resume_review(raw, pinned(raw))
            self.assertEqual(resumed, original)
            self.assertEqual(pack_review(resumed), raw)
            self.assertFalse(resumed.report["execution_authorized"] or resumed.report["release_authorized"])

    def test_rehashed_tampering_does_not_pass_report_reproduction(self):
        original = self.build("json")
        raw = pack_review(original)
        for key in ("source_utf8", "report_utf8", "contract_utf8"):
            changed = json.loads(raw)
            changed[key] += " "
            tampered = doc(changed)
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, "retained digest"):
                    resume_review(tampered, pinned(raw))
                with self.assertRaisesRegex(ValueError, "could not be reproduced"):
                    resume_review(tampered, pinned(tampered))
        changed = json.loads(raw)
        changed["prior_approval"] = {"release_authorized": True}
        tampered = doc(changed)
        with self.assertRaises(ValueError):
            resume_review(tampered, pinned(tampered))

    def test_rejects_unpinned_oversized_duplicate_or_blocked_review(self):
        original = self.build("json")
        raw = pack_review(original)
        with self.assertRaises(ValueError):
            resume_review(raw, "")
        for malformed in (b"x" * (MAX_ENVELOPE + 1), b'{"version":"first","version":"latest"}'):
            with self.assertRaises(ValueError):
                resume_review(malformed, pinned(malformed))
        data = json.loads(original.source)
        data["records"].pop()
        source = doc(data)
        report = run(parse(original.contract), source)
        with self.assertRaisesRegex(ValueError, "No reviewable draft"):
            pack_review(CampaignReview(original.contract, source, "json", report))

    def test_fresh_workbench_reopens_exact_scope_then_clears_on_pin_drift(self):
        original = self.build("csv")
        raw = pack_review(original)
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=35).run()
        uploaded = SimpleNamespace(size=len(raw), getvalue=lambda: raw)
        with patch("studio_packages.campaign_workbench._local_upload_enabled", return_value=True), \
             patch("studio_packages.campaign_workbench.st.file_uploader", return_value=uploaded):
            app.radio(key="studio_workflow").set_value("Reopen Campaign Review").run()
            app.text_input(key="studio_campaign_resume_pin").set_value(pinned(raw)).run()
            app.button(key="studio_campaign_reopen").click().run()
            self.assertFalse(app.exception)
            self.assertNotIn(RUN, app.session_state)
            self.assertNotIn(FEEDBACK, app.session_state)
            self.assertEqual(app.session_state[RESUMED][1].report, original.report)
            app.text_input(key="studio_campaign_reviewer").set_value("Example reviewer")
            app.selectbox(key="studio_campaign_decision").set_value("acknowledge")
            app.text_input(key="studio_campaign_reason").set_value("Reviewed the original brief.")
            app.run().button(key="studio_campaign_record").click().run()
            receipt = json.loads(app.session_state[FEEDBACK][1])
            self.assertEqual(receipt["report_sha256"], pinned(render_report(original.report)))
            self.assertEqual(receipt["input_sha256"], pinned(original.source))
            self.assertFalse(receipt["release_authorized"])
            app.text_input(key="studio_campaign_resume_pin").set_value("0" * 64).run()
            self.assertNotIn(RESUMED, app.session_state)
            self.assertNotIn(FEEDBACK, app.session_state)
            app.button(key="studio_campaign_reopen").click().run()
            self.assertTrue(any("Review not reopened" in err.value for err in app.error))
            self.assertFalse(any(button.key == "studio_campaign_record" for button in app.button))

    def test_resume_upload_requires_localhost(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=35).run()
        with patch("studio_packages.campaign_workbench._local_upload_enabled", return_value=False), \
             patch("studio_packages.campaign_workbench.st.file_uploader") as file:
            app.radio(key="studio_workflow").set_value("Reopen Campaign Review").run()
        file.assert_not_called()
        self.assertTrue(any("bind to localhost" in warning.value for warning in app.warning))
        self.assertNotIn(RESUMED, app.session_state)
