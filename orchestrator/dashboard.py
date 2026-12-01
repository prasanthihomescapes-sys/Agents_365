"""Public fictional demo. No private inputs, credentials or persistent client data."""
from uuid import uuid4
import streamlit as st
from evals.golden_domains import CASES
from domain_contracts import EDITIONS
from inference_broker import enabled as live_enabled
from access_policy import POLICY,Denied,verified_principal,administrator
from demo_service import DEMO
from resource_policy import ResourceBusy
from tester_auth import TESTERS, TesterDenied
from neon_auth import NEON
from neon_login import login_form

st.set_page_config(page_title="Agents_365 | Owner dashboard",page_icon="📋",layout="wide")
st.title("Agents_365")
st.caption("Personal and business productivity · Independent evaluation · Draft-only")
try:
    oidc_configured="auth" in st.secrets
except (FileNotFoundError,KeyError):
    oidc_configured=False
neon_configured=NEON.configured()
if neon_configured:
    oidc_configured=False
principal=None
if oidc_configured and st.user.is_logged_in:
    principal=verified_principal(st.user.to_dict(),True)
if "access_session" not in st.session_state:
    st.session_state["access_session"]=uuid4().hex
session=st.session_state["access_session"]
neon_token=st.session_state.get("neon_token")
neon_identity=NEON.identity(neon_token,session)
if neon_token and not neon_identity:
    for key in ("neon_token","guest_entered","results","grades","live_request"):
        st.session_state.pop(key,None)
    neon_token=None
    st.info("Your email session ended. Sign in again.")
tester_token=st.session_state.get("tester_token")
tester=TESTERS.identity(tester_token,session)
tester_configured=TESTERS.configured()
if tester_token and not tester:
    for key in ("tester_token","guest_entered","results","grades"):
        st.session_state.pop(key,None)
    tester_token=None
    st.info("Your tester session ended. Sign in again.")
if not principal and not tester and not neon_identity and (neon_configured or tester_configured or not st.session_state.get("guest_entered")):
    st.subheader("Welcome to Agents_365")
    st.write("Try six agents using fictional data. Live inference requires verified sign-in and explicit super-admin approval.")
    if neon_configured:
        login_form(session)
    if oidc_configured:
        if st.user.is_logged_in:
            st.warning("Identity expired or could not be verified. Sign out and sign in again.")
            st.button("Sign out",on_click=st.logout,key="expired_logout")
        else:
            st.button("Sign in with Google",on_click=st.login,key="google_login")
    if tester_configured:
        st.caption("Use your tester username and access code. Tester accounts use fictional data only.")
        with st.form("tester_login",clear_on_submit=True):
            tester_name=st.text_input("Tester username",max_chars=32,key="tester_name")
            tester_code=st.text_input("Access code",type="password",max_chars=256,key="tester_code")
            submitted=st.form_submit_button("Sign in as tester")
        if submitted:
            try:
                st.session_state["tester_token"]=TESTERS.login(tester_name,tester_code,session)
                st.rerun()
            except (TesterDenied,ResourceBusy):
                st.error("Sign-in unavailable or details not accepted. Check your access code or try again in five minutes.")
    elif not neon_configured:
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
elif neon_identity:
    is_neon_admin=NEON.administrator(neon_identity)
    st.caption("Role: Super admin" if is_neon_admin else "Role: Verified account — administrator setup pending")
    if is_neon_admin:
        st.info("Financial approvals are handled separately on your trusted PC. Email sign-in currently provides fictional demo access only.")
    else:
        st.info("Your email is verified. The owner must confirm your account before administrator access is assigned.")
    if st.button("Sign out",key="neon_logout"):
        NEON.logout(neon_token,session)
        st.session_state.clear()
        st.rerun()
elif tester:
    st.caption("Tester: "+tester+" · Fictional demo only")
    if st.button("Sign out",key="tester_logout"):
        TESTERS.logout(tester_token,session)
        st.session_state.clear()
        st.rerun()
else:
    st.caption("Role: Test user — deterministic mode only")
    if st.button("Return to login",key="guest_logout"):
        st.session_state.clear()
        st.rerun()
    if oidc_configured and not st.user.is_logged_in:
        st.button("Sign in with Google",on_click=st.login,key="guest_google")
if administrator(principal):
    with st.expander("Super-admin approval queue",expanded=True):
        rows=POLICY.pending(principal)
        if not rows:st.caption("No active requests.")
        for req in rows:
            rid=req["id"]
            st.text(req["email"]+" · "+req["state"])
            left,right=st.columns(2)
            try:
                if req["state"]=="pending":
                    if left.button("Approve one live run",key="approve_"+rid):
                        POLICY.decide(principal,rid,True);st.rerun()
                    if right.button("Reject",key="reject_"+rid):
                        POLICY.decide(principal,rid,False);st.rerun()
                elif left.button("Revoke",key="revoke_"+rid):
                    POLICY.revoke(principal,rid);st.rerun()
            except Denied:
                st.error("Request is no longer actionable.")
        st.button("Refresh approval queue",key="refresh_admin")

st.info("Public sandbox: fictional fixtures only. Default runs use deterministic transport. Optional guarded live inference is explicitly labelled. No account access or external actions.")
st.caption("Executive workflow: LangChain prompt → transport → JSON parser | LangGraph extract → verify → retry or draft | independent rubric and owner review.")
edition=st.selectbox("Edition",list(EDITIONS),index=3)
if (st.session_state.get("edition")!=edition or
        any(key not in st.session_state for key in ("disabled","results","grades"))):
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
rid=st.session_state.get("live_request")
status=POLICY.status(principal,session,rid)
live=False
if principal and live_enabled() and "executive-operations" in EDITIONS[edition]:
    st.caption("Live mode: one approved run, five-minute maximum approval window; no customer data.")
    if status in ("pending","approved","running","claimed"):
        st.text("Live request: "+status)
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
                             live=live,request_id=rid,tester_token=tester_token,neon_token=neon_token)
        st.session_state["results"]=outcome["results"]
        st.session_state["grades"]=outcome["grades"]
        st.session_state["fixture_cached"]=outcome["cached"]
        st.session_state["live_requested"]=live
    except ResourceBusy as exc:
        st.warning(f"Demo busy or request limit reached. Try again in {exc.retry_after} seconds. No new run started; any results below are from your last completed run.")
    except Denied:
        st.error("Your session or approval is no longer valid. Sign in again before retrying.")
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
                    st.write("State:",row["state"])
                    if row["result"] is not None:
                        if name=="executive-operations":
                            meeting=row["result"]["meeting"]
                            st.markdown("**Draft meeting minutes**")
                            st.text(meeting["minutes"])
                            st.markdown("**Draft follow-up email**")
                            st.code(meeting["email"],language=None)
                        st.json(row["result"])
                    if row["error"]:st.text("Reason: "+str(row["error"]))
                    if st.session_state["grades"][name]:st.json(st.session_state["grades"][name])
    st.caption("Results remain drafts. This sandbox does not auto-approve outputs.")
st.markdown("[Source and architecture](https://github.com/prasanthihomescapes-sys/Agents_365)")
