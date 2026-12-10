"""Local UI for the exact Meeting Follow-up recipe just built in Studio."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import streamlit as st

from .archive import doc
from .meeting_action_form import clear_meeting_form, render_meeting_form
from .meeting_handoff import draft_csv
from .recipes.local_evidence import LIMIT, parse
from .recipes.meeting_team import run

RUN = "studio_meeting_draft"
NOTES = "studio_meeting_notes"
PREPARE = "studio_meeting_prepare"


def clear_meeting_preview():
    st.session_state.pop(RUN, None)


def clear_meeting_session():
    clear_meeting_form()
    clear_meeting_preview()


def review_meeting(package):
    st.subheader("Draft meeting actions")
    if st.get_option("server.address") not in ("127.0.0.1", "::1", "localhost"):
        clear_meeting_session()
        st.info("Pasting notes requires Studio to bind to localhost. No notes were processed.")
        return
    # Only the just-built archive supplies the contract, never operator input.
    with ZipFile(BytesIO(package)) as bundle:
        contract = parse(bundle.read("contract.json"))
    scope = contract["application_scope"]
    st.text(f"Tenant: {scope['tenant']} · Meeting: {scope['meeting']}")
    st.caption("Use fictional or non-sensitive notes. Nothing is sent or scheduled.")
    package_pin = sha256(package).hexdigest()
    mode = st.radio("How to enter meeting actions", ("Paste structured notes", "Use action-entry form"),
                    key=f"studio_meeting_mode_{package_pin}")
    if mode == "Use action-entry form":
        notes = render_meeting_form(package_pin)
    else:
        st.code("ACTION | M-17 | Nila | 2026-12-14 | Send the sample list.\n"
                "AMEND | M-17 | Nila | 2026-12-16 | Send the sample list.", language=None)
        notes = st.text_area("Structured meeting notes", max_chars=24000, key=f"{NOTES}_{package_pin}",
                             help="Use ACTION to create an item and AMEND to replace its current details.")
    source = doc({"repository": contract["repository"], "scope": scope, "notes": notes})
    valid = bool(notes.strip()) and len(source) <= LIMIT
    if notes and len(source) > LIMIT:
        st.warning("The encoded notes exceed 32 KB. Shorten them before preparing a draft.")
    pin = (package_pin, mode, sha256(source).hexdigest()) if valid else None
    if st.session_state.get(RUN, (None,))[0] != pin:
        clear_meeting_preview()
    if st.button("Prepare meeting actions", disabled=not valid, key=PREPARE):
        clear_meeting_preview()
        try:
            report = run(contract, source)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError, RecursionError):
            st.error("No draft. Check that the notes are plain text and within the size and line limits.")
        else:
            st.session_state[RUN] = (pin, report)

    snapshot = st.session_state.get(RUN)
    if not snapshot:
        return
    report = snapshot[1]
    if report["status"] != "ready_for_human_review":
        st.warning("No reviewable draft. Fix the issues below and try again.")
        for item in report["unresolved"]:
            label = f"Line {item['line']}: " if "line" in item else ""
            st.text(label + item["reason"].replace("_", " "))
        return

    st.success("Meeting actions ready for human review. Nothing was sent.")
    for action in report["draft"]:
        st.text(f"{action['id']}: {action['task']}")
        st.text(f"Owner: {action['owner']} · Due: {action['due']}")
        with st.expander(f"Source lines for {action['id']}"):
            for ref in action["sources"]:
                st.text(f"Line {ref['line']}: {ref['quote']}")
    render = (json.dumps(report, sort_keys=True) + "\n").encode()
    st.download_button("Download meeting actions", render, "meeting-follow-up.json",
                       mime="application/json", key="studio_meeting_download")
    st.caption("Keep this input private. It contains the exact notes used to reproduce the draft.")
    st.download_button("Download exact notes input", source, "meeting-input.json",
                       mime="application/json", key="studio_meeting_download_input")

    st.subheader("Draft handoff CSV")
    st.caption("Select only the actions you want in the handoff. Nothing is sent, approved, or imported.")
    selected = st.multiselect("Actions to include", [action["id"] for action in report["draft"]],
                              key=f"studio_meeting_handoff_{sha256(render).hexdigest()}")
    if selected:
        try:
            handoff = draft_csv(report, selected)
        except (KeyError, TypeError, ValueError):
            st.error("No CSV was prepared. Select actions from the current verified draft.")
        else:
            st.download_button("Download selected actions CSV", handoff, "meeting-actions-draft.csv",
                               mime="text/csv", key="studio_meeting_handoff_download")
