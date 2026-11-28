"""Public fictional demo. No private inputs, credentials or persistent client data."""
from uuid import uuid4
import os
import logging
import streamlit as st
from evals.golden_domains import CASES
from domain_contracts import EDITIONS
from inference_broker import enabled as live_enabled
from access_policy import POLICY,Denied,verified_principal,administrator
from demo_service import DEMO
from resource_policy import ResourceBusy
from public_view import public_outcome

st.set_page_config(page_title="Agents_365",page_icon="📋",layout="wide")
st.title("Agents_365")
st.caption("Personal and business productivity · Independent evaluation · Draft-only")
try:
    oidc_configured="auth" in st.secrets
except (FileNotFoundError,KeyError):
    oidc_configured=False
principal=None
if oidc_configured and st.user.is_logged_in:
    principal=verified_principal(st.user.to_dict(),True)
if "access_session" not in st.session_state:
    st.session_state["access_session"]=uuid4().hex
session=st.session_state["access_session"]
if not principal and not st.session_state.get("guest_entered"):
    st.subheader("Welcome to Agents_365")
    st.write("Try six agents using fictional data. Live inference requires verified sign-in and explicit super-admin approval.")
    if oidc_configured:
        if st.user.is_logged_in:
            st.warning("Identity expired or could not be verified. Sign out and sign in again.")
            st.button("Sign out",on_click=st.logout,key="expired_logout")
        else:
            st.button("Sign in with Google",on_click=st.login,key="google_login")
    else:
        st.caption("Google sign-in is not configured. Test mode is available.")
    if st.button("Continue as test user",key="guest_login",type="primary"):
        st.session_state["guest_entered"]=True
        st.rerun()
    st.stop()
if principal:
    st.caption("Role: Super admin" if administrator(principal) else "Role: Signed-in test user")
    if st.button("Sign out",key="signed_logout"):
        POLICY.logout(principal,session)
        st.session_state.clear()
        st.logout()
else:
    st.caption("Role: Test user — deterministic mode only")
    if st.button("Return to login",key="guest_logout"):
        st.session_state.clear()
        st.rerun()
    if oidc_configured and not st.user.is_logged_in:
        st.button("Sign in with Google",on_click=st.login,key="guest_google")

st.info("Public sandbox: fictional fixtures only. Default runs use deterministic transport. Optional guarded live inference is explicitly labelled. No account access or external actions.")
st.caption("Reviewed fictional outcomes and draft suggestions. No external actions.")
edition=st.selectbox("Edition",list(EDITIONS),index=3)
if st.session_state.get("edition")!=edition:
    st.session_state["edition"]=edition
    st.session_state["disabled"]=[]
    st.session_state["results"]={}
disabled=st.session_state["disabled"]
st.subheader("Agent availability")
cols=st.columns(3)
for i,name in enumerate(EDITIONS[edition]):
    with cols[i%3]:
        enabled=st.checkbox(name.replace("-"," ").title(),value=name not in disabled,key=edition+":"+name)
        if not enabled and name not in disabled:disabled.append(name)
        if enabled and name in disabled:disabled.remove(name)
rid=st.session_state.get("live_request")
status=POLICY.status(principal,session,rid)
live=False
if principal and live_enabled() and "executive-operations" in EDITIONS[edition]:
    st.caption("Live mode: one approved run, five-minute maximum approval window; no customer data.")
    if status in ("pending","approved","running","claimed"):
        st.text("Live request: "+status)
        if os.getenv("AGENTS365_BUDGET_BACKEND")=="postgres":
            st.text("Request reference: "+rid)
            st.caption("Share this reference only with the designated approver. It does not grant access.")
        st.button("Refresh request status",key="refresh_request")
    elif st.button("Request live demo",key="request_live"):
        try:
            st.session_state["live_request"]=POLICY.request(principal,session)
            st.rerun()
        except Denied:
            st.error("Request unavailable. Try after your existing request expires.")
    if status=="approved" and "executive-operations" not in disabled:
        live=st.button("Run approved live demo",key="run_live")
elif principal:
    st.caption("Live inference is not enabled for this deployment or edition.")
deterministic=st.button("Run fictional golden transactions",key="run_fixture",type="primary")
if deterministic or live:
    try:
        with st.spinner("Preparing fictional drafts and independent grades…"):
            outcome=DEMO.run(edition,disabled,session=session,principal=principal,
                             live=live,request_id=rid)
        st.session_state["results"]=public_outcome(outcome)
        st.session_state["fixture_cached"]=outcome["cached"]
        st.session_state["live_requested"]=live
    except ResourceBusy as exc:
        st.warning(f"Demo busy or request limit reached. Try again in {exc.retry_after} seconds. No new run started; any results below are from your last completed run.")
    except Denied:
        st.error("Request unavailable. Please request approval again if needed.")
    except Exception:
        logging.getLogger("agents365.public").error("Demo request failed")
        st.error("Unable to complete the request. Please try again later.")
results=st.session_state["results"]
if results:
    st.caption("Last run: guarded live executive inference requested." if st.session_state.get("live_requested") else "Last run: deterministic fixtures. Toggle controls and rerun to demonstrate isolation.")
    if st.session_state.get("fixture_cached"):
        st.caption("Reused verified fictional fixture results; no new agent execution.")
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
                    st.write("Status:",{"review":"Draft ready","blocked":"Unavailable by selection","unavailable":"Unable to complete"}[row["state"]])
                    for label,value in row["metrics"]:
                        st.text(f"{label}: {value}")
                    if row["drafts"]:
                        st.markdown("**Fictional meeting follow-up draft**")
                        for line in row["drafts"]:st.text(line)
    st.caption("Results remain drafts. This sandbox does not auto-approve outputs.")
