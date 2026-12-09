from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]


class ProductCheckpointAppTests(TestCase):
    def test_short_form_displays_checkpoint_and_wrong_retained_pin_halts_build(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {
            "AGENTS365_STUDIO_HOME": tmp, "AGENTS365_STUDIO_REPOSITORY": "",
            "AGENTS365_STUDIO_ALLOWED_PATHS": "", "AGENTS365_ACCEPTANCE_RECORD": "",
        }):
            app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
            app.checkbox[0].check()
            app.text_input[0].set_value("Reject stale review")
            app.text_area[0].set_value("Use only an independently pinned requirement.")
            app.text_area[1].set_value("Do not prepare a build for changed requirements.")
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any("Intake checkpoint verified" in item.value for item in app.caption))
            self.assertTrue(any(item.label == "Download intake checkpoint" for item in app.get("download_button")))
            app.session_state["studio_requirements_pin"] = "0" * 64
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(any("Intake checkpoint blocked" in item.value for item in app.warning))
            self.assertFalse(any(item.label == "Download intake checkpoint" for item in app.get("download_button")))
