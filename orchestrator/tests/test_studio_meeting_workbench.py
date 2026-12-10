"""Exercise paste-to-draft in the actual Studio form, under local-only policy."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import streamlit as st
from streamlit.testing.v1 import AppTest

from studio_packages.archive import doc
from studio_packages.meeting_workbench import NOTES, PREPARE, RUN
from studio_packages.recipes.meeting_team import RECIPE, run

ROOT = Path(__file__).resolve().parents[2]
NOTES_TEXT = ("ACTION | A-22 | Noor | 2027-01-13 | Send the sample list.\n"
              "AMEND | A-22 | Noor | 2027-01-14 | Send the corrected list.")
ORIGINAL_OPTION = st.get_option


def bind(address):
    return patch("streamlit.get_option",
                 side_effect=lambda name: address if name == "server.address" else ORIGINAL_OPTION(name))


def build():
    app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
    app.radio[0].set_value("Build an agent").run()
    app.selectbox[0].set_value(RECIPE).run()
    for field, value in zip(app.text_input, ("Meeting", "Operations", "fictional/repo", "tenant-a", "meeting-1")):
        field.set_value(value)
    app.button[0].click().run()
    return app


class MeetingWorkbenchTests(unittest.TestCase):
    def test_pastes_notes_and_invalidates_draft_when_input_or_scope_changes(self):
        with bind("127.0.0.1"):
            app = build()
            self.assertFalse(app.exception)
            pkg = app.session_state["studio_agent_package_file"]
            key = NOTES + "_" + hashlib.sha256(pkg).hexdigest()
            self.assertEqual(app.text_area(key=key).value, "")
            self.assertTrue(app.button(key=PREPARE).disabled)
            app.text_area(key=key).set_value(NOTES_TEXT).run()
            app.button(key=PREPARE).click().run()
            self.assertFalse(app.exception)
            report = app.session_state[RUN][1]
            self.assertEqual(report["draft"][0]["due"], "2027-01-14")
            self.assertEqual([r["line"] for r in report["draft"][0]["sources"]], [1, 2])
            with ZipFile(BytesIO(pkg)) as z:
                contract = json.loads(z.read("contract.json"))
            source = doc({"repository": "fictional/repo", "scope": contract["application_scope"], "notes": NOTES_TEXT})
            self.assertEqual(run(contract, source), report)
            self.assertTrue(any(x.value == "Owner: Noor · Due: 2027-01-14" for x in app.text))
            self.assertEqual(len(app.get("download_button")), 3)
            app.text_area(key=key).set_value(NOTES_TEXT + "\nLoose note.").run()
            self.assertNotIn(RUN, app.session_state)
            self.assertEqual(len(app.get("download_button")), 1)
            app.button(key=PREPARE).click().run()
            self.assertIn("Line 3: unrecognized line", [x.value for x in app.text])
            self.assertEqual(len(app.get("download_button")), 1)
            app.text_input[4].set_value("meeting-2").run()
            self.assertNotIn(RUN, app.session_state)
            app.button[0].click().run()
            self.assertEqual(app.text_area[0].value, "")

    def test_public_binding_hides_the_notes_editor_and_discards_prior_draft(self):
        with bind("::1"):
            app = build()
            app.text_area[0].set_value(NOTES_TEXT).run()
            app.button(key=PREPARE).click().run()
            self.assertIn(RUN, app.session_state)
        with bind("0.0.0.0"), patch("studio_packages.meeting_workbench.run") as runner:
            app.run()
            runner.assert_not_called()
            self.assertFalse(app.text_area)
            self.assertNotIn(RUN, app.session_state)
            self.assertEqual(len(app.get("download_button")), 1)
            self.assertTrue(any("localhost" in x.value for x in app.info))
