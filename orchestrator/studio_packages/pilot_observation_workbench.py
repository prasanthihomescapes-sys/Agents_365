"""Local Streamlit entry point for pilot observations, separate from scripted results."""
from hashlib import sha256

import streamlit as st

from .archive import doc
from .campaign_workbench import _local_upload_enabled
from .pilot_observation import CHECKS, MAX_PILOT, OUTCOMES, record_observation, verify_pilot

VERIFIED = "studio_pilot_evidence"
RECORD = "studio_pilot_observation"


def clear_pilot():
    st.session_state.pop(VERIFIED, None)
    st.session_state.pop(RECORD, None)


def render_pilot_observation():
    st.subheader("Record pilot observations")
    st.caption("Record only what you observed. A scripted pass does not count as a human result or authorize release.")
    if not _local_upload_enabled():
        clear_pilot()
        st.warning("Pilot uploads require Studio to bind to localhost.")
        return
    picked = st.file_uploader("Studio operator pilot ZIP", type=["zip"], key="studio_pilot_zip")
    raw = picked.getvalue() if picked is not None and 0 < picked.size <= MAX_PILOT else None
    if picked is not None and not raw:
        st.warning("Choose a non-empty pilot ZIP no larger than 512 KB.")
    pin = st.text_input("Retained pilot ZIP SHA-256", max_chars=64, key="studio_pilot_pin")
    current = (sha256(raw).hexdigest(), pin) if raw else None
    if st.session_state.get(VERIFIED, (None,))[0] != current:
        clear_pilot()
    if st.button("Verify scripted pilot evidence", disabled=not raw or not pin, key="studio_pilot_verify"):
        clear_pilot()
        try:
            evidence = verify_pilot(raw, pin)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, RecursionError):
            st.error("Pilot packet did not verify. Check its retained digest and evidence.")
        else:
            st.session_state[VERIFIED] = (current, evidence)
    verified = st.session_state.get(VERIFIED)
    if not verified:
        return
    evidence = verified[1]
    st.text(f"Pilot commit: {evidence.commit}")
    st.text(f"Tenant: {evidence.scope[0]} · Campaign: {evidence.scope[1]}")
    operator = st.text_input("Operator name", max_chars=100, key="studio_pilot_operator")
    observed = {key: st.selectbox(label, OUTCOMES, key="studio_pilot_" + key) for key, label in CHECKS.items()}
    elapsed = st.number_input("Elapsed seconds", min_value=1, max_value=86400, value=None, step=1,
                              key="studio_pilot_elapsed")
    edits = st.number_input("Manual file edits", min_value=0, max_value=100, value=None, step=1, key="studio_pilot_edits")
    note = st.text_input("Blocker or note", max_chars=500, key="studio_pilot_note")
    attested = st.checkbox("These reflect my own observations of this pilot.", key="studio_pilot_attest")
    key = (current, operator, tuple(observed.items()), elapsed, edits, note, attested)
    if st.session_state.get(RECORD, (None,))[0] != key:
        st.session_state.pop(RECORD, None)
    if st.button("Record operator observations", key="studio_pilot_record", disabled=not attested):
        st.session_state.pop(RECORD, None)
        try:
            result = record_observation(evidence, operator=operator, outcomes=observed, elapsed_seconds=elapsed,
                                        file_edits=edits, note=note, attested=attested)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state[RECORD] = (key, result)
    if saved := st.session_state.get(RECORD):
        st.text(saved[1]["status"].replace("_", " ").capitalize())
        st.caption("Unsigned, self-reported observations. No release authority.")
        st.download_button("Download operator observations", doc(saved[1]), "operator-observations.json",
                           mime="application/json", key="studio_pilot_download")
