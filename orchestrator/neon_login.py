"""Streamlit email forms; provider credentials never enter query strings or logs."""
import streamlit as st
from neon_auth import NEON, NeonDenied
from resource_policy import ResourceBusy


def login_form(browser):
    st.subheader("Administrator sign-in")
    st.caption("Use your Agents_365 email account. Tester access is separate.")
    with st.form("email_login", clear_on_submit=True):
        email = st.text_input("Email", max_chars=320, key="neon_email")
        password = st.text_input("Agents_365 password", type="password", max_chars=128, key="neon_password")
        submitted = st.form_submit_button("Sign in with email")
    if submitted:
        try:
            st.session_state["neon_token"] = NEON.login(email, password, browser)
            for key in ("tester_token", "guest_entered", "results", "grades", "live_request"):
                st.session_state.pop(key, None)
            st.rerun()
        except (NeonDenied, ResourceBusy):
            st.error("Sign-in unavailable or details not accepted. Verify your email and try again later.")
    try:
        cfg = NEON.config()
    except NeonDenied:
        st.warning("Email sign-in needs operator setup.")
        return
    if not cfg.enrollment or cfg.admin_id:
        return
    with st.expander("First-time account setup"):
        st.caption("Only the designated administrator can enroll. Use a new password of 12–128 characters.")
        with st.form("email_enroll", clear_on_submit=True):
            address = st.text_input("Account email", max_chars=320, key="enroll_email")
            secret = st.text_input("New Agents_365 password", type="password", max_chars=128, key="enroll_password")
            create = st.form_submit_button("Create account and send code")
        if create:
            try:
                NEON.enroll(address, secret, browser)
                st.success("Check your email for a verification code.")
            except (NeonDenied, ResourceBusy):
                st.error("Account setup unavailable. Check your details or contact the owner.")
        with st.form("email_verify", clear_on_submit=True):
            address = st.text_input("Verification email", max_chars=320, key="verify_email")
            code = st.text_input("Email verification code", type="password", max_chars=6, key="verify_code")
            verify = st.form_submit_button("Verify email")
            resend = st.form_submit_button("Send another code")
        if verify or resend:
            try:
                if verify:
                    NEON.verify_email(address, code, browser)
                    st.success("Email verified. Sign in above with your password.")
                else:
                    NEON.resend(address, browser)
                    st.success("If the account is eligible, a new code has been sent.")
            except (NeonDenied, ResourceBusy):
                st.error("Verification unavailable or code not accepted. Try again later.")
