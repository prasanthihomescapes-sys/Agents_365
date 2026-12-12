import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest
from dashboard import group_agents_by_domain
from domain_contracts import EDITIONS

APP_PATH = str(Path(__file__).resolve().parents[2] / "streamlit_app.py")


class DashboardGroupingTests(unittest.TestCase):
    def test_group_agents_by_domain_all_editions(self):
        expected = {
            "personal": [
                ("personal", [("life-management", "personal-finance", "learning-growth")]),
            ],
            "executive": [
                ("personal", [("life-management", "personal-finance", "learning-growth")]),
                ("business", [("executive-operations",)]),
            ],
            "business": [
                ("business", [("executive-operations", "business-growth", "business-operations")]),
            ],
            "enterprise": [
                ("personal", [("life-management", "personal-finance", "learning-growth")]),
                ("business", [("executive-operations", "business-growth", "business-operations")]),
            ],
        }
        self.assertEqual(set(EDITIONS), set(expected))
        for edition, expected_groups in expected.items():
            with self.subTest(edition=edition):
                self.assertEqual(group_agents_by_domain(EDITIONS[edition]), expected_groups)

    def test_group_agents_by_domain_chunks_more_than_three(self):
        agents = (
            "life-management",
            "personal-finance",
            "learning-growth",
            "executive-operations",
            "business-growth",
            "business-operations",
        )
        self.assertEqual(
            group_agents_by_domain(agents, columns=2),
            [
                ("personal", [("life-management", "personal-finance"), ("learning-growth",)]),
                ("business", [("executive-operations", "business-growth"), ("business-operations",)]),
            ],
        )

    def test_rendered_enterprise_row_major_order_and_headings(self):
        at = AppTest.from_file(APP_PATH, default_timeout=90).run()
        self.assertFalse(at.exception)
        self.assertEqual(
            [cb.label for cb in at.checkbox],
            [
                "Life Management",
                "Personal Finance",
                "Learning Growth",
                "Executive Operations",
                "Business Growth",
                "Business Operations",
            ],
        )
        headings = [m.value for m in at.markdown if m.value.startswith("#### ")]
        self.assertEqual(headings, ["#### Personal", "#### Business"])

    def test_rendered_single_domain_and_executive_editions(self):
        cases = {
            "personal": (
                ["#### Personal"],
                ["Life Management", "Personal Finance", "Learning Growth"],
                1,
            ),
            "business": (
                ["#### Business"],
                ["Executive Operations", "Business Growth", "Business Operations"],
                1,
            ),
            "executive": (
                ["#### Personal", "#### Business"],
                ["Life Management", "Personal Finance", "Learning Growth", "Executive Operations"],
                2,
            ),
        }
        for edition, (expected_headings, expected_labels, expected_rows) in cases.items():
            with self.subTest(edition=edition):
                at = AppTest.from_file(APP_PATH, default_timeout=90).run()
                at.selectbox[0].select(edition).run()
                self.assertFalse(at.exception)
                headings = [m.value for m in at.markdown if m.value.startswith("#### ")]
                self.assertEqual(headings, expected_headings)
                self.assertEqual([cb.label for cb in at.checkbox], expected_labels)
                self.assertEqual(len(at.columns), expected_rows * 3)
                if edition == "executive":
                    # Business row uses 3 columns with Executive Operations in the first column.
                    self.assertEqual([cb.label for cb in at.columns[3].checkbox], ["Executive Operations"])
                    self.assertEqual(len(at.columns[4].checkbox), 0)
                    self.assertEqual(len(at.columns[5].checkbox), 0)

    def test_checkbox_disable_state_preserved(self):
        at = AppTest.from_file(APP_PATH, default_timeout=90).run()
        at.checkbox[1].uncheck().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["disabled"], ["personal-finance"])
        at.checkbox[1].check().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["disabled"], [])
