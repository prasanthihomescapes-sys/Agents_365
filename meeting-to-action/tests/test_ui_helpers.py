import ast
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import ui_helpers


REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DEMO = REPO_ROOT / "meeting-to-action" / "public_demo.py"
LOCAL_APP = REPO_ROOT / "meeting-to-action" / "app.py"
DASHBOARD = REPO_ROOT / "orchestrator" / "dashboard.py"


def _find_calls(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    st_code_calls = []
    helper_calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "code"
            and isinstance(func.value, ast.Name)
            and func.value.id == "st"
        ):
            st_code_calls.append(node)
        elif (
            (isinstance(func, ast.Name) and func.id == "render_plain_text_block")
            or (
                isinstance(func, ast.Attribute)
                and func.attr == "render_plain_text_block"
            )
        ):
            helper_calls.append(node)
    return st_code_calls, helper_calls


class TestUiHelpers(unittest.TestCase):
    def test_render_plain_text_block_passes_wrap_lines_and_no_language(self):
        with patch.object(ui_helpers.st, "code", return_value="rendered") as mock_code:
            result = ui_helpers.render_plain_text_block("Sample plain text")
        mock_code.assert_called_once_with(
            "Sample plain text", language=None, wrap_lines=True
        )
        self.assertEqual(result, "rendered")

    def test_apps_do_not_call_unwrapped_st_code(self):
        for app_path in (PUBLIC_DEMO, LOCAL_APP, DASHBOARD):
            st_code_calls, _ = _find_calls(app_path)
            self.assertEqual(
                st_code_calls,
                [],
                f"{app_path.relative_to(REPO_ROOT)} should use render_plain_text_block instead of st.code",
            )

        _, demo_helper_calls = _find_calls(PUBLIC_DEMO)
        self.assertGreaterEqual(len(demo_helper_calls), 2)

        _, dashboard_helper_calls = _find_calls(DASHBOARD)
        self.assertGreaterEqual(len(dashboard_helper_calls), 1)

    def test_public_demo_renders_wrapped_plain_text_blocks(self):
        app = AppTest.from_file(str(PUBLIC_DEMO), default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.code), 1)
        self.assertTrue(app.code[0].proto.wrap_lines)
        self.assertEqual(app.code[0].proto.language, "plaintext")

        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.code), 2)
        for code_block in app.code:
            self.assertTrue(code_block.proto.wrap_lines)
            self.assertEqual(code_block.proto.language, "plaintext")


if __name__ == "__main__":
    unittest.main()
