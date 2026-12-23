"""Build deterministic structured notes from explicit operator-entered fields."""
from datetime import date

import streamlit as st

from .recipes.meeting_extract import ID

ROWS = "studio_meeting_form_rows"


def clear_meeting_form():
    st.session_state.pop(ROWS, None)


def add_row(rows, kind, item, owner, due, task):
    item, owner, task = (value.strip() for value in (item, owner, task))
    if (kind not in {"ACTION", "AMEND"} or not ID.fullmatch(item) or type(due) is not date
            or not all(0 < len(v) <= limit and v.isprintable() and "|" not in v
                       for v, limit in ((owner, 80), (task, 400)))):
        raise ValueError("Enter a valid item ID, owner, date and action without line breaks or pipes.")
    known = {line.split(" | ", 2)[1] for line in rows}
    if kind == "ACTION" and item in known:
        raise ValueError("This item ID already exists. Choose Correct an action.")
    if kind == "AMEND" and item not in known:
        raise ValueError("Add the original action before correcting it.")
    updated = (*rows, " | ".join((kind, item, owner, due.isoformat(), task)))
    if len(updated) > 200 or len("\n".join(updated)) > 24000:
        raise ValueError("The meeting note limit is reached. Remove an entry first.")
    return updated


def render_meeting_form(package_pin):
    saved = st.session_state.get(ROWS)
    rows = saved[1] if saved and saved[0] == package_pin else ()
    if not rows:
        clear_meeting_form()
    st.caption("Save each entry before preparing the draft. Only saved entries are used.")
    def key(field):
        return f"meeting_entry_{field}_{package_pin}"

    with st.form(f"meeting_fields_{package_pin}", clear_on_submit=False):
        kind = st.selectbox("Entry type", ("ACTION", "AMEND"),
                            format_func={"ACTION": "New action", "AMEND": "Correct an action"}.get,
                            key=key("kind"))
        item = st.text_input("Action ID", max_chars=64, key=key("id"),
                             help="Use the same ID when correcting an action.")
        owner = st.text_input("Action owner", max_chars=80, key=key("owner"))
        due = st.date_input("Due date", value=None, key=key("due"))
        task = st.text_area("Action details", max_chars=400, key=key("task"))
        submit = st.form_submit_button("Save entry")
    if submit:
        try:
            rows = add_row(rows, kind, item, owner, due, task)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state[ROWS] = (package_pin, rows)
    if rows and st.button("Remove last entry", key=key("remove")):
        rows = rows[:-1]
        st.session_state[ROWS] = (package_pin, rows)
    for index, line in enumerate(rows, 1):
        st.text(f"Entry {index}: {line}")
    return "\n".join(rows)
