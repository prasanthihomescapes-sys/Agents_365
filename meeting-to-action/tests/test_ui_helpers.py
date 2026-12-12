import unittest
from agent import SAMPLE, draft, extract, verify
from ui_helpers import demote_markdown_headings


class TestDemoteMarkdownHeadings(unittest.TestCase):
    def test_shifts_atx_headings_to_min_level(self):
        source = "# Title\nIntro\n## Summary\nDetails\n### Subitem"
        expected = "## Title\nIntro\n### Summary\nDetails\n#### Subitem"
        self.assertEqual(demote_markdown_headings(source, min_level=2), expected)

    def test_caps_heading_levels_at_h6(self):
        source = "# Top\n#### Deep\n##### Deeper\n###### Max"
        expected = "#### Top\n###### Deep\n###### Deeper\n###### Max"
        self.assertEqual(demote_markdown_headings(source, min_level=4), expected)

    def test_strips_leading_h1_and_shifts_remaining(self):
        source = "# Draft meeting minutes\nReview note.\n## Summary\nBody\n## Decisions\n- Item"
        expected = "Review note.\n#### Summary\nBody\n#### Decisions\n- Item"
        self.assertEqual(
            demote_markdown_headings(source, min_level=4, strip_leading_h1=True),
            expected,
        )

    def test_strips_leading_h1_with_following_blank_line(self):
        source = "# Draft meeting minutes\n\n## Summary\nBody\n"
        expected = "#### Summary\nBody\n"
        self.assertEqual(
            demote_markdown_headings(source, min_level=4, strip_leading_h1=True),
            expected,
        )

    def test_strip_leading_h1_keeps_leading_h2(self):
        source = "## Summary\nBody"
        expected = "#### Summary\nBody"
        self.assertEqual(
            demote_markdown_headings(source, min_level=4, strip_leading_h1=True),
            expected,
        )

    def test_ignores_headings_inside_backtick_and_tilde_code_fences(self):
        source = (
            "# Title\n"
            "```python\n"
            "# Python comment\n"
            "## Not a heading\n"
            "```\n"
            "## Real Section\n"
            "~~~\n"
            "# Tilde fenced heading\n"
            "~~~\n"
            "````markdown\n"
            "```\n"
            "# Still inside four-backtick fence\n"
            "````\n"
            "### After Fence"
        )
        expected = (
            "## Title\n"
            "```python\n"
            "# Python comment\n"
            "## Not a heading\n"
            "```\n"
            "### Real Section\n"
            "~~~\n"
            "# Tilde fenced heading\n"
            "~~~\n"
            "````markdown\n"
            "```\n"
            "# Still inside four-backtick fence\n"
            "````\n"
            "#### After Fence"
        )
        self.assertEqual(demote_markdown_headings(source, min_level=2), expected)

    def test_does_not_strip_leading_h1_inside_fenced_code_block(self):
        source = "```\n# Not a document title\n```\n## Section"
        expected = "```\n# Not a document title\n```\n#### Section"
        self.assertEqual(
            demote_markdown_headings(source, min_level=4, strip_leading_h1=True),
            expected,
        )

    def test_preserves_hashtags_and_non_heading_lines(self):
        source = "# Title\nDiscuss #roadmap and #123\n    # Indented code block"
        expected = "## Title\nDiscuss #roadmap and #123\n    # Indented code block"
        self.assertEqual(demote_markdown_headings(source, min_level=2), expected)

    def test_does_not_promote_headings_already_deeper_than_min_level(self):
        source = "### Already H3\n#### Already H4"
        self.assertEqual(demote_markdown_headings(source, min_level=2), source)

    def test_rejects_invalid_min_level(self):
        for bad in (0, 7, -1, True):
            with self.assertRaises(ValueError):
                demote_markdown_headings("# Title", min_level=bad)

    def test_demo_minutes_contract_preserved_and_demoted(self):
        state = {"transcript": SAMPLE, "demo": True}
        state.update(extract(state))
        state.update(verify(state))
        state.update(draft(state))
        raw_minutes = state["minutes"]

        self.assertTrue(raw_minutes.startswith("# Draft meeting minutes"))

        app_rendered = demote_markdown_headings(raw_minutes, min_level=2)
        self.assertTrue(app_rendered.startswith("## Draft meeting minutes"))
        self.assertIn("\n### Summary\n", app_rendered)
        self.assertIn("\n### Source evidence\n", app_rendered)

        dashboard_rendered = demote_markdown_headings(
            raw_minutes, min_level=4, strip_leading_h1=True
        )
        self.assertFalse(dashboard_rendered.startswith("#"))
        self.assertNotIn("Draft meeting minutes", dashboard_rendered)
        self.assertIn("\n#### Summary\n", dashboard_rendered)
        self.assertIn("\n#### Source evidence\n", dashboard_rendered)

        # Raw minutes remains unchanged for exports and evaluators.
        self.assertTrue(raw_minutes.startswith("# Draft meeting minutes"))


if __name__ == "__main__":
    unittest.main()
