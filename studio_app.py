"""Run locally with: streamlit run studio_app.py --server.address 127.0.0.1."""
import json
import os
import sys
import tempfile
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "orchestrator"))
from engineering_roles import CATALOG, DATA_TYPE, WORK_TYPES, normalize
from engineering_studio import run_studio, sample_brief
from studio_packet_verify import verify_packet

st.set_page_config(page_title="Agents_365 Engineering Studio", page_icon="🛠️", layout="centered")
st.title("Engineering Studio")
st.caption("Agents_365  /  Local pilot")
st.markdown("Describe the work once. Get an engineering plan, role-by-role deliverables, and a review packet.")
st.info("Use fictional or non-sensitive information only. This pilot cannot push code, spend money, or release software.")

if "studio_home" not in st.session_state:
    configured = os.environ.get("AGENTS365_STUDIO_HOME")
    st.session_state.studio_home = configured or tempfile.mkdtemp(prefix="agents365-studio-")

with st.form("engineering_brief"):
    name = st.text_input("Project or ticket title", max_chars=100, placeholder="Invoice line-total fix")
    kind = st.selectbox("Type of work", WORK_TYPES)
    goal = st.text_area("What should change?", max_chars=2000, placeholder="Describe the problem and the outcome you want.")
    criteria = st.text_area("How will we know it is done?", max_chars=2000,
                            placeholder="Put each acceptance criterion on its own line.")
    limits = st.text_input("Constraints (optional)", max_chars=600, placeholder="Keep existing API compatibility.")
    data_class = st.selectbox("Data sensitivity", DATA_TYPE)
    submitted = st.form_submit_button("Create review packet", type="primary")

fixture = st.button("Run the fictional invoice example", help="Generates a real fixture patch and checks it locally.")
if submitted or fixture:
    st.session_state.pop("studio_result", None)
    try:
        request = sample_brief() if fixture else normalize(name, kind, goal, criteria, limits, data_class)
        with st.spinner("Running the engineering handoffs…"):
            st.session_state.studio_result = run_studio(st.session_state.studio_home, request, sample=fixture)
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.error("The workflow stopped before completing its evidence checks. No release was authorized.")

packet = st.session_state.get("studio_result")
if packet:
    st.divider()
    st.subheader("Review packet")
    st.caption(f"Job {packet['job_id'][:12]}  ·  Local only")
    labels = {"draft": "Draft", "blocked": "Blocked", "not_applicable": "Not applicable",
              "fixture_complete": "Fixture verified"}
    if packet["status"] == "workflow_blocked":
        st.error("A role did not pass its evidence gate.")
    elif packet["fixture"]:
        st.success("Fixture patch and behavior checks are ready for owner review.")
    else:
        st.warning("Planning packet ready. No code was changed and no repository tests were run.")
    for role in packet["roles"]:
        result = role["evidence"]["result"]
        with st.expander(f"{role['name']}  ·  {labels[result['status']]}"):
            st.text(result["summary"])
            for entry in result["items"]:
                prefix = f"{entry['criterion']}: " if entry["criterion"] != "-" else ""
                st.text(prefix + entry["work"])
            for blocker in result["blockers"]:
                st.text("Gate: " + blocker)
            st.caption("Evidence " + role["receipt_sha256"][:16])
    if packet["fixture"]:
        st.subheader("Verified fixture patch")
        st.code(packet["fixture"]["patch"], language="diff")
        st.dataframe(packet["fixture"]["checks"], hide_index=True)
    if packet["status"] != "workflow_blocked":
        try:
            proof = verify_packet(packet)
        except ValueError:
            st.error("Review packet failed the offline evidence check. Download unavailable.")
        else:
            st.caption("Canonical packet SHA-256. Keep it separately for review.")
            st.code(proof["packet_sha256"], language=None)
            st.download_button("Download review packet", json.dumps(packet, indent=2),
                               file_name="agents365-review-packet.json", mime="application/json")
else:
    with st.expander("Engineering team"):
        for label in CATALOG.values():
            st.text(label)
