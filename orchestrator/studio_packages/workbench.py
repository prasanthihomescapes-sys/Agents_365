"""Streamlit adapter for Studio agent packaging. No business decisions here."""
import streamlit as st

from .service import export_package


def render_package_workflow():
    st.subheader("Build an agent")
    st.caption("Release Notes v1 turns selected commits into a draft. No login, model API, or publication.")
    with st.container():
        package_name = st.text_input("Agent name", max_chars=80)
        package_audience = st.text_input("Audience", max_chars=100)
        package_repo = st.text_input("Repository (owner/name)", max_chars=140)
        package_submit = st.button("Build runnable agent", type="primary")
    package_brief = (package_name, package_audience, package_repo)
    if st.session_state.get("studio_agent_package_brief") != package_brief:
        st.session_state.pop("studio_agent_package_file", None)
    if package_submit:
        try:
            file = export_package(*package_brief)
        except (OSError, ValueError, RuntimeError):
            st.session_state.pop("studio_agent_package_file", None)
            st.error("Package not built. Check the brief or verified Studio planning evidence.")
        else:
            st.session_state.studio_agent_package_brief = package_brief
            st.session_state.studio_agent_package_file = file
    if file := st.session_state.get("studio_agent_package_file"):
        st.success("Runnable agent ready. Includes a contract, example and tests.")
        st.download_button("Download agent ZIP", file, file_name="studio-release-notes-agent.zip",
                           mime="application/zip")
        st.code("python -m unittest -v\npython agent.py example.json", language="bash")
