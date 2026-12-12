import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parents[2] / "streamlit_app.py")


class DashboardStatusTests(unittest.TestCase):
    def _load(self):
        app = AppTest.from_file(APP_PATH, default_timeout=90).run()
        self.assertFalse(app.exception)
        return app

    def test_initial_load_shows_only_static_sandbox_notice(self):
        app = self._load()
        self.assertEqual(len(app.info), 1)
        self.assertIn("Public sandbox", app.info[0].value)
        self.assertEqual(len(app.success), 0)

    def test_completed_batch_run_emits_success_banner(self):
        app = self._load()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.info), 1)
        self.assertEqual(len(app.success), 1)
        self.assertEqual(
            app.success[0].value,
            "Run complete for enterprise edition: 6 evaluated drafts, 0 blocked adapters, 0 other outcomes.",
        )

    def test_all_blocked_adapters_emits_info_banner(self):
        app = self._load()
        for checkbox in app.checkbox:
            checkbox.uncheck()
        app.run()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.success), 0)
        self.assertEqual(len(app.info), 2)
        self.assertEqual(
            app.info[1].value,
            "Run complete for enterprise edition: 0 evaluated drafts, 6 blocked adapters, 0 other outcomes.",
        )

    def test_edition_switch_emits_reset_banner_until_next_run(self):
        app = self._load()
        app.selectbox[0].select("personal").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.success), 0)
        self.assertEqual(len(app.info), 2)
        self.assertIn("personal edition", app.info[1].value)

        # Toggling an agent checkbox must keep the edition reset banner visible.
        app.checkbox[0].uncheck().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.info), 2)
        self.assertIn("personal edition", app.info[1].value)

        # Running a batch clears the edition reset banner and emits the run completion banner.
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.info), 1)
        self.assertEqual(len(app.success), 1)
        self.assertEqual(
            app.success[0].value,
            "Run complete for personal edition: 2 evaluated drafts, 1 blocked adapters, 0 other outcomes.",
        )
