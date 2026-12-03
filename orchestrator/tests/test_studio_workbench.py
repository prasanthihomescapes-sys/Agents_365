import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from studio_workbench import meeting_demo

ROOT = Path(__file__).resolve().parents[2]


class StudioWorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_real_workbench_paths_keep_results_separate(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.checkbox[0].check()
        app.button[1].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("LangGraph routing" in x.value for x in app.caption))
        self.assertTrue(any("15 of 15 roles verified" in x.value for x in app.caption))
        app.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        self.assertFalse(app.exception)
        self.assertFalse(any("Review packet" in x.value for x in app.subheader))
        app.button(key="studio_meeting_run").click().run()
        self.assertFalse(app.exception)
        values = {x.label: str(x.value) for x in app.metric}
        self.assertEqual(values, {"Decisions": "1", "Actions": "3", "Questions": "1"})
        self.assertTrue(any("Nothing was sent" in x.value for x in app.success))
        self.assertTrue(any("Subject: Draft meeting follow-up" in x.value for x in app.code))
        app.radio(key="studio_workflow").set_value("Engineering review").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("LangGraph routing" in x.value for x in app.caption))
        self.assertFalse(app.metric)
        second = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        second.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        self.assertFalse(second.metric)

    def test_unverified_meeting_cannot_export_previous_draft(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        app.button(key="studio_meeting_run").click().run()
        self.assertTrue(app.metric)
        with patch("studio_workbench.evaluate", return_value={"passed": False}):
            app.button(key="studio_meeting_run").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("could not be verified" in x.value for x in app.error))
        self.assertFalse(app.metric)
        self.assertFalse(app.code)

    def test_meeting_product_route_is_offline_even_with_ambient_tracing(self):
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
                                     "LANGSMITH_API_KEY": "synthetic-not-a-key"}):
            with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")) as connect:
                with patch("socket.getaddrinfo", side_effect=AssertionError("DNS forbidden")) as dns:
                    result = meeting_demo()
        connect.assert_not_called()
        dns.assert_not_called()
        self.assertEqual(result["authorization"], "none")
