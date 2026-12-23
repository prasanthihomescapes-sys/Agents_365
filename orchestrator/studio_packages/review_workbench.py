"""Local Streamlit adapter for evidence, a review report, and unsigned feedback."""
from hashlib import sha256
import json

import streamlit as st

from .archive import doc
from .catalog import recipe_for
from .recipes.release_notes import LIMIT, repository
from .recipes.release_review import RECIPE
from .review_resume import MAX_BUNDLE, resume_review
from .review_session import run_review

RUN = "studio_release_review_run"
INPUT = "studio_release_review_input"
FEEDBACK = "studio_release_review_feedback"
FEEDBACK_INPUT = "studio_release_review_feedback_input"


def clear_review():
    for key in (RUN, INPUT, FEEDBACK, FEEDBACK_INPUT, "review_feedback_reviewer",
                "review_feedback_decision", "review_feedback_reason"):
        st.session_state.pop(key, None)


def render_release_review():
    st.subheader("Release Review")
    st.caption("Local evidence only. Studio does not contact GitHub, publish, or approve a release.")
    repo = st.text_input("Repository scope (owner/name)", max_chars=140, key="review_repo")
    if repo:
        try:
            scope = repository(repo)
        except ValueError:
            st.caption("Use owner/name to set the repository scope.")
        else:
            st.download_button("Download evidence template", doc(recipe_for(RECIPE).example(scope)),
                               "review-evidence-template.json", mime="application/json")
    mode = st.radio("Evidence source", ("Paste JSON", "Open a bundle"), horizontal=True, key="review_mode")
    if mode == "Paste JSON":
        raw = st.text_area("Paste evidence JSON", max_chars=LIMIT, key="review_raw",
                           help="Include repository, exact commit, milestone, changes and CI checks.")
        current = (repo, mode, raw)
        submit = st.button("Run release review", type="primary", key="release_review_run")
    else:
        supplied = st.file_uploader("Review evidence bundle", type="zip", key="review_bundle")
        bundle = supplied.getvalue() if supplied is not None and supplied.size <= MAX_BUNDLE else b""
        pin = st.text_input("Expected report SHA-256", max_chars=64, key="review_bundle_pin",
                            help="Use the digest retained separately by the person who provided the bundle.")
        current = (repo, mode, sha256(bundle).hexdigest(), pin)
        submit = st.button("Reopen review", type="primary", key="release_review_reopen")
    if st.session_state.get(INPUT) != current:
        clear_review()
    if submit:
        clear_review()
        try:
            run = run_review(repo, raw.encode()) if mode == "Paste JSON" else resume_review(repo, bundle, pin)
        except (OSError, ValueError, RuntimeError, RecursionError):
            if mode == "Paste JSON":
                st.error("Review could not be verified. Check the evidence JSON and repository scope.")
            else:
                st.error("Bundle could not be verified. Check the original report digest, scope and evidence ZIP.")
        else:
            st.session_state[RUN] = run
            st.session_state[INPUT] = current
    run = st.session_state.get(RUN)
    if run is None:
        return
    report = json.loads(run.report)
    blocked = report["status"] == "blocked"
    if blocked:
        reason = {"required_ci_evidence_incomplete": "Required CI evidence is incomplete.",
                  "candidate_commit_not_selected_for_notes": "The exact candidate was not selected for notes."}
        st.warning(reason[report["blocking_reason"]])
    else:
        st.success("Draft ready for human review. Release is not authorized.")
    st.text(f"Candidate: {report['commit']}")
    for check in report["readiness"]["checks"]:
        st.text(f"{check['name']}: {check['state'].replace('_', ' ')}")
    if report["release_notes_markdown"]:
        st.code(report["release_notes_markdown"], language="markdown")
    st.code(f"Report SHA-256: {run.report_digest}", language=None)
    st.caption("Reported CI records still need independent source verification.")
    st.download_button("Download review evidence and report", run.download(), "release-review-evidence.zip",
                       mime="application/zip")
    st.subheader("Record reviewer feedback")
    st.caption("This is unsigned feedback for this report, not identity verification or approval.")
    reviewer = st.text_input("Reviewer name", max_chars=100, key="review_feedback_reviewer")
    options = ("request_changes",) if blocked else ("request_changes", "acknowledge")
    choice = st.selectbox("Feedback decision", options, format_func=lambda value: value.replace("_", " ").title(),
                          key="review_feedback_decision")
    note = st.text_input("Reason", max_chars=500, key="review_feedback_reason")
    feedback_input = (run.report_digest, reviewer, choice, note)
    if st.session_state.get(FEEDBACK_INPUT) != feedback_input:
        st.session_state.pop(FEEDBACK, None)
    if st.button("Record feedback", key="review_feedback_record"):
        st.session_state.pop(FEEDBACK, None)
        try:
            st.session_state[FEEDBACK] = run.feedback(reviewer, choice, note)
        except ValueError:
            st.error("No feedback recorded. Enter a reviewer name and reason.")
        else:
            st.session_state[FEEDBACK_INPUT] = feedback_input
    if receipt := st.session_state.get(FEEDBACK):
        st.success("Feedback recorded for this report.")
        st.download_button("Download feedback receipt", receipt, "review-feedback.json", mime="application/json")
