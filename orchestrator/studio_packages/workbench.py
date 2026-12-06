"""Streamlit adapter for Studio agent packaging. No business decisions here."""
import streamlit as st

from .catalog import RECIPES
from .service import export_package


def render_package_workflow():
    st.subheader("Build an agent")
    st.caption("Build an offline agent. No login, model API, or publication.")
    recipe_id = st.selectbox("Agent recipe", tuple(RECIPES), format_func=lambda key: RECIPES[key].label)
    st.caption(RECIPES[recipe_id].purpose)
    with st.container():
        package_name = st.text_input("Agent name", max_chars=80)
        package_audience = st.text_input("Audience", max_chars=100)
        package_repo = st.text_input("Repository (owner/name)", max_chars=140)
        package_submit = st.button("Build runnable agent", type="primary")
    package_brief = (package_name, package_audience, package_repo, recipe_id)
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
        st.download_button("Download agent ZIP", file, file_name=f"studio-{recipe_id.replace('@', '-v')}-agent.zip",
                           mime="application/zip")
        st.code("python -m unittest -v\npython agent.py example.json", language="bash")
