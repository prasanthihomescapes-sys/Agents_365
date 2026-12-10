"""Check no-syntax entry, amendment, and draft invalidation in the real Studio."""
from datetime import date
import unittest

from studio_packages.meeting_action_form import ROWS, add_row
from studio_packages.meeting_workbench import PREPARE, RUN
from test_studio_meeting_workbench import bind, build


def button(app, label):
    return next(widget for widget in app.button if widget.label == label)


def field(widgets, label):
    return next(widget for widget in widgets if widget.label == label)


class MeetingActionFormTests(unittest.TestCase):
    def test_missing_fields_ambiguous_content_and_unbound_corrections_fail(self):
        day = date(2027, 1, 14)
        for row in (
            ("ACTION", "ID", "Noor", None, "Task"),
            ("ACTION", "bad|ID", "Noor", day, "Task"),
            ("ACTION", "ID", "Noor", day, "Task | other"),
            ("ACTION", "ID", "Noor", day, "split\nline"),
            ("AMEND", "ID", "Noor", day, "Not bound"),
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                add_row((), *row)
        rows = add_row((), "ACTION", "ID", "Noor", day, "Task")
        with self.assertRaises(ValueError):
            add_row(rows, "ACTION", "ID", "Noor", day, "Duplicate")

    def test_entry_and_correction_reach_same_recipe_and_removal_invalidates_draft(self):
        with bind("127.0.0.1"):
            app = build()
            field(app.radio, "How to enter meeting actions").set_value("Use action-entry form").run()
            field(app.text_input, "Action ID").set_value("FL-22")
            field(app.text_input, "Action owner").set_value("Noor")
            field(app.date_input, "Due date").set_value(date(2027, 1, 13))
            field(app.text_area, "Action details").set_value("Send list")
            button(app, "Save entry").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.session_state[ROWS][1]), 1)
            app.button(key=PREPARE).click().run()
            self.assertEqual(app.session_state[RUN][1]["draft"][0]["due"], "2027-01-13")

            field(app.selectbox, "Entry type").set_value("AMEND")
            field(app.date_input, "Due date").set_value(date(2027, 1, 14))
            button(app, "Save entry").click().run()
            self.assertFalse(app.exception)
            self.assertNotIn(RUN, app.session_state)
            app.button(key=PREPARE).click().run()
            report = app.session_state[RUN][1]
            self.assertEqual(len(report["draft"]), 1)
            self.assertEqual(report["draft"][0]["due"], "2027-01-14")
            self.assertEqual(len(report["draft"][0]["sources"]), 2)
            self.assertFalse(report["execution_authorized"])
            button(app, "Remove last entry").click().run()
            self.assertNotIn(RUN, app.session_state)
            self.assertEqual(len(app.session_state[ROWS][1]), 1)

    def test_form_is_cleared_on_scope_change_and_unavailable_off_localhost(self):
        with bind("127.0.0.1"):
            app = build()
            field(app.radio, "How to enter meeting actions").set_value("Use action-entry form").run()
            field(app.text_input, "Action ID").set_value("S-01")
            field(app.text_input, "Action owner").set_value("Noor")
            field(app.date_input, "Due date").set_value(date(2027, 1, 13))
            field(app.text_area, "Action details").set_value("Send list")
            button(app, "Save entry").click().run()
            self.assertIn(ROWS, app.session_state)
            field(app.text_input, "Meeting ID").set_value("different-meeting").run()
            self.assertNotIn(ROWS, app.session_state)
        with bind("0.0.0.0"):
            button(app, "Build runnable agent").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(any(x.label == "How to enter meeting actions" for x in app.radio))
            self.assertFalse(any(x.label == "Save entry" for x in app.button))
