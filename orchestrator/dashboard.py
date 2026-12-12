"""Public fictional demo. No private inputs, credentials or persistent client data."""
import json
import tempfile
from uuid import uuid4
import streamlit as st
from signal_bus import Client
from evals.golden_domains import CASES
from domain_contracts import EDITIONS

st.set_page_config(page_title="Agents_365 | Owner dashboard",page_icon="📋",layout="wide")
st.title("Agents_365")
st.caption("Personal and business productivity · Independent evaluation · Draft-only")
st.info("Public sandbox: fictional fixtures only. LangGraph and LangChain LCEL execute with deterministic transport, not live LLM inference. No account access or external actions.")
st.caption("Executive workflow: LangChain prompt → transport → JSON parser | LangGraph extract → verify → retry or draft | independent rubric and owner review.")
edition=st.selectbox("Edition",list(EDITIONS),index=3)
previous_edition=st.session_state.get("edition")
if previous_edition!=edition:
    st.session_state["edition"]=edition
    st.session_state["disabled"]=[]
    st.session_state["results"]={}
    st.session_state["grades"]={}
    if previous_edition is not None:
        st.session_state["edition_status"]=f"Switched to {edition} edition. Agent availability and previous results were reset."
    else:
        st.session_state["edition_status"]=""
if st.session_state.get("edition_status"):
    st.info(st.session_state["edition_status"])
disabled=st.session_state["disabled"]
st.subheader("Agent availability")
cols=st.columns(3)
for i,name in enumerate(EDITIONS[edition]):
    with cols[i%3]:
        enabled=st.checkbox(name.replace("-"," ").title(),value=name not in disabled,key=edition+":"+name)
        if not enabled and name not in disabled:disabled.append(name)
        if enabled and name in disabled:disabled.remove(name)
def _clear_edition_status():
    st.session_state["edition_status"]=""
if st.button("Run fictional golden transactions",type="primary",on_click=_clear_edition_status):
    st.session_state["edition_status"]=""
    results={}; grades={}
    with st.spinner("Running registered adapters and independent grading…"):
        with tempfile.TemporaryDirectory() as root:
            c=Client(root,"public-demo",edition)
            try:
                for name in EDITIONS[edition]:
                    d,k,p,expected=CASES[name]
                    o=c.domains[d]
                    if name in disabled:o.set_adapter(name+"@1",False,"demo-owner","sandbox simulation")
                    t=c.publish(d,"fixture",str(uuid4()),k,p)
                    o.run_one()
                    row=o.get(t)
                    results[name]={"state":row["status"],"result":json.loads(row["output"]) if row["output"] else None,"error":row["error"]}
                    grades[name]=json.loads(row["evaluation"]) if row["evaluation"] else None
            finally:c.close()
    st.session_state["results"]=results;st.session_state["grades"]=grades
results=st.session_state["results"]
if results:
    evaluated=sum(x["state"]=="review" for x in results.values())
    blocked=sum(x["state"]=="blocked" for x in results.values())
    other=sum(x["state"] not in ("review","blocked") for x in results.values())
    status_message=f"Run complete for {edition} edition: {evaluated} evaluated drafts, {blocked} blocked adapters, {other} other outcomes."
    if other==0 and evaluated>0:
        st.success(status_message)
    else:
        st.info(status_message)
    st.caption("Last run results. Toggle controls and rerun to demonstrate isolation.")
    a,b,c=st.columns(3)
    a.metric("Evaluated drafts",evaluated)
    b.metric("Blocked adapters",blocked)
    c.metric("Other outcomes",other)
    personal,business=st.tabs(["Personal","Business"])
    for domain,tab in [("personal",personal),("business",business)]:
        with tab:
            for name,row in results.items():
                if CASES[name][0]!=domain:continue
                with st.expander(name.replace("-"," ").title(),expanded=True):
                    st.write("State:",row["state"])
                    if row["result"] is not None:
                        if name=="executive-operations":
                            meeting=row["result"]["meeting"]
                            st.markdown("**Draft meeting minutes**")
                            st.markdown(meeting["minutes"],unsafe_allow_html=False)
                            st.markdown("**Draft follow-up email**")
                            st.code(meeting["email"],language=None)
                        st.json(row["result"])
                    if row["error"]:st.write("Reason:",row["error"])
                    if st.session_state["grades"][name]:st.json(st.session_state["grades"][name])
    st.caption("Results remain drafts. This sandbox does not auto-approve outputs.")
st.markdown("[Source and architecture](https://github.com/prasanthihomescapes-sys/Agents_365)")
