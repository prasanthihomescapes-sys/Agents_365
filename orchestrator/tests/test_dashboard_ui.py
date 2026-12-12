from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest


REPO_ROOT = Path(__file__).resolve().parents[2]


class TestDashboardUi(unittest.TestCase):
    def test_dashboard_renders_wrapped_follow_up_email_block(self):
        app = AppTest.from_file(str(REPO_ROOT / "streamlit_app.py"), default_timeout=90).run()
        self.assertFalse(app.exception)

        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertGreaterEqual(len(app.code), 1)
        for code_block in app.code:
            self.assertTrue(code_block.proto.wrap_lines)
            self.assertEqual(code_block.proto.language, "plaintext")
            self.assertIn("Draft meeting follow-up", code_block.value)


if __name__ == "__main__":
    unittest.main()
