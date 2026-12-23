"""Streamlit adapter for Studio agent packaging. No business decisions here."""
import streamlit as st

from .campaign_workbench import clear_campaign_review, render_campaign_review
from .catalog import RECIPES
from .meeting_workbench import clear_meeting_session, review_meeting
from .service import export_package
from .recipes.campaign_evidence import FIELDS
from .recipes.campaign_team import RECIPE as CAMPAIGN_TEAM
from .recipes.meeting_team import RECIPE as MEETING_TEAM


def render_package_workflow():
    st.subheader("Build an agent")
    st.caption("Build an offline agent. No login, model API, or publication.")
    recipe_id = st.selectbox("Agent recipe", tuple(RECIPES), format_func=lambda key: RECIPES[key].label)
    st.caption(RECIPES[recipe_id].purpose)
    with st.container():
        package_name = st.text_input("Agent name", max_chars=80)
        package_audience = st.text_input("Audience", max_chars=100)
        package_repo = st.text_input("Repository (owner/name)", max_chars=140)
        application = None
        if recipe_id == CAMPAIGN_TEAM:
            tenant = st.text_input("Tenant ID", value="fictional-tenant", max_chars=64)
            campaign = st.text_input("Campaign ID", value="fictional-campaign", max_chars=64)
            sections = st.multiselect("Required brief sections", FIELDS, default=FIELDS[:3])
            application = (tenant, campaign, tuple(sections))
        if recipe_id == MEETING_TEAM:
            tenant = st.text_input("Tenant ID", max_chars=64)
            meeting = st.text_input("Meeting ID", max_chars=64)
            application = (tenant, meeting)
        package_submit = st.button("Build runnable agent", type="primary")
    package_brief = (package_name, package_audience, package_repo, recipe_id, application)
    if st.session_state.get("studio_agent_package_brief") != package_brief:
        st.session_state.pop("studio_agent_package_file", None)
        clear_campaign_review()
        clear_meeting_session()
    if package_submit:
        clear_campaign_review()
        clear_meeting_session()
        try:
            file = export_package(*package_brief[:4], application=application)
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
        if RECIPES[recipe_id].runtime_requirements:
            st.caption("The ZIP needs Python with the listed LangGraph dependencies already installed.")
        st.code("python -m unittest -v\npython agent.py example.json", language="bash")
        if recipe_id == CAMPAIGN_TEAM:
            render_campaign_review(file)
        if recipe_id == MEETING_TEAM:
            review_meeting(file)
