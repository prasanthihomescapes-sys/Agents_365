import sys
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import streamlit_theme


class StreamlitThemeTests(unittest.TestCase):
    def test_shared_config_toml_exists_and_matches_across_launch_dirs(self):
        config_paths = [
            REPO_ROOT / ".streamlit" / "config.toml",
            REPO_ROOT / "meeting-to-action" / ".streamlit" / "config.toml",
            REPO_ROOT / "orchestrator" / ".streamlit" / "config.toml",
        ]
        contents = []
        for path in config_paths:
            self.assertTrue(path.is_file(), f"Missing {path}")
            raw = path.read_text(encoding="utf-8")
            contents.append(raw)
            parsed = tomllib.loads(raw)
            self.assertEqual(
                parsed.get("theme"),
                {
                    "base": "light",
                    "backgroundColor": "#ffffff",
                    "textColor": "#111111",
                },
            )
        self.assertEqual(len(set(contents)), 1, "All .streamlit/config.toml files must stay identical")

    def test_caption_css_rules_and_forced_colors(self):
        css = streamlit_theme.CAPTION_CONTRAST_CSS
        self.assertIn('[data-testid="stCaptionContainer"]', css)
        self.assertIn("color: #52525b;", css)
        self.assertIn("opacity: 1;", css)
        self.assertIn("@media (forced-colors: active)", css)
        self.assertNotIn("!important", css)

    def test_apply_caption_contrast_styles_injects_css(self):
        with patch.object(streamlit_theme.st, "markdown") as mock_markdown:
            streamlit_theme.apply_caption_contrast_styles()
            mock_markdown.assert_called_once_with(
                streamlit_theme.CAPTION_CONTRAST_CSS,
                unsafe_allow_html=True,
            )

    def test_all_three_apps_render_with_style_and_captions(self):
        from streamlit.testing.v1 import AppTest

        app_specs = [
            (REPO_ROOT / "streamlit_app.py", 2),
            (REPO_ROOT / "meeting-to-action" / "app.py", 2),
            (REPO_ROOT / "meeting-to-action" / "public_demo.py", 1),
        ]
        for app_path, expected_captions in app_specs:
            with self.subTest(app=app_path.name):
                app = AppTest.from_file(str(app_path), default_timeout=90).run()
                self.assertFalse(app.exception, f"{app_path} raised exception: {app.exception}")
                self.assertEqual(len(app.caption), expected_captions)
                injected = any(
                    'data-agents365-caption-contrast="true"' in m.value
                    for m in app.markdown
                )
                self.assertTrue(injected, f"{app_path} did not inject caption contrast CSS")
