"""Public demo: fictional fixture only, no arbitrary input or live model."""
import sys
from pathlib import Path
import streamlit as st
from agent import SAMPLE, build_graph

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from streamlit_theme import apply_caption_contrast_styles

st.set_page_config(page_title="Agents 365 | Meeting-to-Action", page_icon="📋")
apply_caption_contrast_styles()
st.title("Meeting-to-Action")
st.caption("Agents 365 • LangGraph • Human-controlled workflow")
st.info("Public demonstration: fictional transcript and deterministic extraction. The actual LangGraph workflow runs; no live LLM or private data is used.")
st.code(SAMPLE, language=None)
if st.button("Run LangGraph workflow", type="primary"):
    st.session_state["public_result"] = build_graph().invoke({"transcript": SAMPLE, "demo": True})
if "public_result" in st.session_state:
    result = st.session_state["public_result"]
    st.success("Workflow finished — drafts only.")
    a,b,c = st.columns(3)
    a.metric("Decisions", sum(i["kind"]=="decision" for i in result["accepted"]))
    b.metric("Actions", sum(i["kind"]=="action" for i in result["accepted"]))
    c.metric("Open questions", sum(i["kind"]=="question" for i in result["accepted"]))
    st.markdown(result["minutes"])
    st.code(result["email"], language=None)
    st.download_button("Export draft minutes", result["minutes"], "minutes.md")
    st.caption("Exact quote checks do not establish semantic entailment. Human review required.")
st.markdown("[Source code](https://github.com/prasanthihomescapes-sys/Agents_365/tree/main/meeting-to-action)")
