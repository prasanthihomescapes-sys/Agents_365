"""Local Studio view for the packaged campaign workflow and its unsigned feedback."""
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import streamlit as st

from .archive import doc
from .campaign_resume import CampaignReview, MAX_ENVELOPE, pack_review, resume_review
from .recipes.campaign_evidence import LIMIT, parse
from .recipes.campaign_review_decision import record
from .recipes.campaign_team import render_report, run

RUN = "studio_campaign_run"
FEEDBACK = "studio_campaign_feedback"
RESUMED = "studio_campaign_resumed"


def clear_campaign_review():
    for key in (RUN, RESUMED, FEEDBACK):
        st.session_state.pop(key, None)


def _local_upload_enabled():
    return st.get_option("server.address") in ("127.0.0.1", "::1", "localhost")


def render_campaign_review(package):
    st.subheader("Review campaign brief")
    st.caption("Uses this build’s tenant and campaign scope. This offline pilot does not publish or verify reviewer identity.")
    st.caption("Use fictional or non-sensitive evidence only.")
    mode = st.radio("Campaign evidence", ("Bundled example", "Upload a file"),
                    horizontal=True, key="studio_campaign_mode")
    source_format = st.radio("Campaign source format", ("json", "csv"),
                             horizontal=True, key="studio_campaign_format")
    # Only the Studio-generated ZIP supplies the contract and example. An uploaded
    # evidence file is data, not a package, configuration, or source of authority.
    with ZipFile(BytesIO(package)) as bundle:
        contract = bundle.read("contract.json")
        example = bundle.read(f"example.{source_format}") if mode == "Bundled example" else None
    if example is not None:
        source = example
    elif not _local_upload_enabled():
        clear_campaign_review()
        st.warning("File review requires Studio to bind to localhost. No source was processed.")
        return
    else:
        supplied = st.file_uploader("Campaign evidence file", type=[source_format], key="studio_campaign_upload")
        source = supplied.getvalue() if supplied is not None and 0 < supplied.size <= LIMIT else None
        if supplied is not None and source is None:
            st.warning("Choose a non-empty evidence file no larger than 32 KB.")
    pin = (sha256(package).hexdigest(), mode, source_format, sha256(source).hexdigest()) if source else None
    if st.session_state.get(RUN, (None,))[0] != pin:
        clear_campaign_review()
    if st.button("Prepare campaign brief", disabled=not source, key="studio_campaign_prepare"):
        clear_campaign_review()
        try:
            report = run(parse(contract), source, source_format=source_format)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, RecursionError):
            st.error("Campaign evidence could not be verified. Check file format and repository, tenant, and campaign scope.")
        else:
            st.session_state[RUN] = (pin, report)
    snapshot = st.session_state.get(RUN)
    if snapshot is None:
        return
    render_review(CampaignReview(contract, source, source_format, snapshot[1]))


def render_campaign_resume():
    st.subheader("Reopen campaign review")
    st.caption("Reopen the same local review without rebuilding the agent. Nothing is published or approved.")
    if not _local_upload_enabled():
        clear_campaign_review()
        st.warning("Reopening a review requires Studio to bind to localhost.")
        return
    uploaded = st.file_uploader("Campaign review file", type=["json"], key="studio_campaign_resume_file")
    source = uploaded.getvalue() if uploaded is not None and 0 < uploaded.size <= MAX_ENVELOPE else None
    if uploaded is not None and source is None:
        st.warning("Choose a non-empty campaign review file no larger than 256 KB.")
    pin = st.text_input("Original review SHA-256", max_chars=64, key="studio_campaign_resume_pin",
                        help="Use the digest retained separately when the file was exported.")
    current = (sha256(source).hexdigest(), pin) if source else None
    if st.session_state.get(RESUMED, (None,))[0] != current:
        clear_campaign_review()
    if st.button("Verify and reopen review", key="studio_campaign_reopen", disabled=not source or not pin):
        clear_campaign_review()
        try:
            restored = resume_review(source, pin)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, RecursionError):
            st.error("Review not reopened. The file and retained digest must match, and the draft must reproduce.")
        else:
            st.session_state[RESUMED] = (current, restored)
    if snapshot := st.session_state.get(RESUMED):
        st.info("Verified against the saved input and draft. No previous feedback or approval was imported.")
        render_review(snapshot[1])


def render_review(item):
    report, contract, source, source_format = item.report, item.contract, item.source, item.source_format
    if report["status"] != "ready_for_human_review":
        missing = report["missing_sections"]
        detail = " Missing sections: " + ", ".join(missing) + "." if missing else ""
        st.warning("No reviewable draft." + detail)
        return
    st.success("Campaign brief ready for human review. Nothing was sent.")
    st.text(f"Tenant: {report['scope']['tenant']} · Campaign: {report['scope']['campaign']}")
    for row in report["draft"]:
        st.text(f"{row['section'].title()}: {row['value']}")
        st.caption(f"Source: {row['source_id']} · {row['source_version']}")
    raw = render_report(report)
    report_pin = sha256(raw).hexdigest()
    st.code(f"Report SHA-256: {report_pin}", language=None)
    st.download_button("Download campaign brief", raw, "campaign-brief.json", mime="application/json",
                       key="studio_campaign_download")
    try:
        envelope = pack_review(item)
    except ValueError:
        st.warning("This review is too large to save as a portable file.")
    else:
        st.caption("This file contains the source evidence. Keep it local and retain the digest separately.")
        st.code(f"Review file SHA-256: {sha256(envelope).hexdigest()}", language=None)
        st.download_button("Save review for another session", envelope, "campaign-review-session.json",
                           mime="application/json", key="studio_campaign_save_session")
    st.subheader("Record campaign feedback")
    st.caption("This creates an unsigned receipt. It cannot approve release or change the draft.")
    reviewer = st.text_input("Campaign reviewer", max_chars=100, key="studio_campaign_reviewer")
    choice = st.selectbox("Campaign feedback decision", ("acknowledge", "request_changes"), index=None,
                          format_func=lambda value: value.replace("_", " ").title(),
                          key="studio_campaign_decision")
    reason = st.text_input("Campaign feedback reason", max_chars=500, key="studio_campaign_reason")
    feedback_key = (report_pin, reviewer, choice, reason)
    if st.session_state.get(FEEDBACK, (None,))[0] != feedback_key:
        st.session_state.pop(FEEDBACK, None)
    if st.button("Record campaign feedback", key="studio_campaign_record", disabled=not choice):
        st.session_state.pop(FEEDBACK, None)
        try:
            receipt = record(contract, source, raw, report_pin, reviewer, choice, reason, source_format=source_format)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, RecursionError):
            st.error("No feedback recorded. Check the reviewer name, reason, and unchanged source.")
        else:
            st.session_state[FEEDBACK] = (feedback_key, doc(receipt))
    if feedback := st.session_state.get(FEEDBACK):
        st.success("Feedback recorded for this exact draft.")
        st.download_button("Download campaign feedback receipt", feedback[1], "campaign-feedback.json",
                           mime="application/json", key="studio_campaign_feedback_download")
