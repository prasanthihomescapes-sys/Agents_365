"""Verify the local review UI uses the packaged campaign scope and receipt logic."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from studio_packages.campaign_workbench import FEEDBACK, RUN
from studio_packages.recipes.campaign_evidence import digest
from studio_packages.recipes.campaign_team import render_report

ROOT = Path(__file__).resolve().parents[2]


class CampaignWorkbenchTests(unittest.TestCase):
    def build(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=35).run()
        app.radio(key="studio_workflow").set_value("Build an agent").run()
        app.selectbox[0].set_value("campaign-brief-team@1").run()
        for widget, value in zip(app.text_input, ("Pilot campaign", "Example operators", "example/team",
                                                  "workbench-tenant", "workbench-campaign")):
            widget.set_value(value)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        return app

    def record_feedback(self, app):
        app.text_input(key="studio_campaign_reviewer").set_value("Fictional reviewer")
        app.selectbox(key="studio_campaign_decision").set_value("request_changes")
        app.text_input(key="studio_campaign_reason").set_value("Confirm the campaign offer.")
        app.run().button(key="studio_campaign_record").click().run()
        self.assertFalse(app.exception)
        return json.loads(app.session_state[FEEDBACK][1])

    def test_example_csv_to_cited_draft_and_unsigned_feedback_with_no_cli(self):
        app = self.build()
        app.radio(key="studio_campaign_format").set_value("csv").run()
        app.button(key="studio_campaign_prepare").click().run()
        report = app.session_state[RUN][1]
        self.assertEqual(report["scope"], {"tenant": "workbench-tenant", "campaign": "workbench-campaign"})
        self.assertEqual(report["source_adapter"], "campaign.csv@1")
        self.assertEqual([x["status"] for x in report["review_history"]],
                         ["request_repair", "ready_for_human_review"])
        receipt = self.record_feedback(app)
        self.assertEqual(receipt["input_sha256"], report["input_sha256"])
        self.assertEqual(receipt["report_sha256"], sha256(render_report(report)).hexdigest())
        self.assertEqual(receipt["draft_sha256"], digest(report["draft"]))
        self.assertFalse(receipt["release_authorized"] or receipt["execution_authorized"])
        self.assertEqual(receipt["reviewer_identity"], "self_declared_not_verified")
        self.assertEqual(self.record_feedback(app), receipt)
        app.text_input(key="studio_campaign_reason").set_value("A different note.").run()
        self.assertNotIn(FEEDBACK, app.session_state)
        self.assertIn(RUN, app.session_state)
        app.radio(key="studio_campaign_format").set_value("json").run()
        self.assertNotIn(RUN, app.session_state)
        self.assertNotIn(FEEDBACK, app.session_state)
        app.button(key="studio_campaign_prepare").click().run()
        self.assertIn(RUN, app.session_state)
        app.text_input[4].set_value("new-campaign").run()
        self.assertNotIn(RUN, app.session_state)
        app.button[0].click().run()
        app.button(key="studio_campaign_prepare").click().run()
        self.assertIn(RUN, app.session_state)
        app.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        self.assertNotIn(RUN, app.session_state)

    def test_upload_rejects_changed_scope_and_missing_evidence_without_stale_feedback(self):
        app = self.build()
        with ZipFile(BytesIO(app.session_state["studio_agent_package_file"])) as bundle:
            expected = json.loads(bundle.read("example.json"))

        def upload(value):
            data = json.dumps(value).encode()
            return SimpleNamespace(size=len(data), getvalue=lambda: data)

        with patch("studio_packages.campaign_workbench._local_upload_enabled", return_value=True), \
             patch("studio_packages.campaign_workbench.st.file_uploader", return_value=upload(expected)) as file:
            app.radio(key="studio_campaign_mode").set_value("Upload a file").run()
            app.button(key="studio_campaign_prepare").click().run()
            self.assertEqual(self.record_feedback(app)["status"], "feedback_recorded")
            wrong = json.loads(json.dumps(expected))
            wrong["records"][0]["scope"]["tenant"] = "other-tenant"
            file.return_value = upload(wrong)
            app.run()
            self.assertNotIn(FEEDBACK, app.session_state)
            app.button(key="studio_campaign_prepare").click().run()
            self.assertNotIn(RUN, app.session_state)
            self.assertTrue(any("could not be verified" in x.value for x in app.error))
            expected["records"].pop()
            file.return_value = upload(expected)
            app.run().button(key="studio_campaign_prepare").click().run()
            self.assertTrue(any("Missing sections:" in x.value for x in app.warning))
            self.assertNotIn(FEEDBACK, app.session_state)
            self.assertFalse(any(x.key == "studio_campaign_record" for x in app.button))

    def test_nonlocal_workbench_refuses_upload(self):
        app = self.build()
        with patch("studio_packages.campaign_workbench._local_upload_enabled", return_value=False), \
             patch("studio_packages.campaign_workbench.st.file_uploader") as upload:
            app.radio(key="studio_campaign_mode").set_value("Upload a file").run()
            upload.assert_not_called()
        self.assertTrue(any("requires Studio to bind to localhost" in x.value for x in app.warning))
        self.assertNotIn(RUN, app.session_state)
        self.assertNotIn(FEEDBACK, app.session_state)
