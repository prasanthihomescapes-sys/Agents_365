"""Public fictional demo. No private inputs, credentials or persistent client data."""
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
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
if st.session_state.get("edition")!=edition:
    st.session_state["edition"]=edition
    st.session_state["disabled"]=[]
    st.session_state["results"]={}
    st.session_state["grades"]={}
disabled=st.session_state["disabled"]
st.subheader("Agent availability")
cols=st.columns(3)
for i,name in enumerate(EDITIONS[edition]):
    with cols[i%3]:
        enabled=st.checkbox(name.replace("-"," ").title(),value=name not in disabled,key=edition+":"+name)
        if not enabled and name not in disabled:disabled.append(name)
        if enabled and name in disabled:disabled.remove(name)
if st.button("Run fictional golden transactions",type="primary"):
    results={}; grades={}
    with st.spinner("Running registered adapters and independent grading…"):
        with tempfile.TemporaryDirectory() as root:
            c=Client(root,"public-demo",edition)
            try:
                tasks={}
                for name in EDITIONS[edition]:
                    d,k,p,expected=CASES[name]
                    o=c.domains[d]
                    if name in disabled:o.set_adapter(name+"@1",False,"demo-owner","sandbox simulation")
                    t=c.publish(d,"fixture",str(uuid4()),k,p)
                    tasks[name]=(d,t)
                if c.domains:
                    with ThreadPoolExecutor(max_workers=min(2,len(c.domains))) as pool:
                        futures=[pool.submit(o.run_concurrent,2) for o in c.domains.values()]
                        for future in futures:future.result()
                for name in EDITIONS[edition]:
                    d,t=tasks[name]
                    row=c.domains[d].get(t)
                    results[name]={"state":row["status"],"result":json.loads(row["output"]) if row["output"] else None,"error":row["error"]}
                    grades[name]=json.loads(row["evaluation"]) if row["evaluation"] else None
            finally:c.close()
    st.session_state["results"]=results;st.session_state["grades"]=grades
results=st.session_state["results"]
if results:
    st.caption("Last run results. Toggle controls and rerun to demonstrate isolation.")
    a,b,c=st.columns(3)
    a.metric("Evaluated drafts",sum(x["state"]=="review" for x in results.values()))
    b.metric("Blocked adapters",sum(x["state"]=="blocked" for x in results.values()))
    c.metric("Other outcomes",sum(x["state"] not in ("review","blocked") for x in results.values()))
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
