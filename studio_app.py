"""Run locally with: streamlit run studio_app.py --server.address 127.0.0.1."""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from sqlite3 import Error as FeedbackStoreError

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "orchestrator"))
from engineering_roles import CATALOG, DATA_TYPE, REVISION_VERSION, VERSION, WORK_TYPES, normalize
from engineering_studio import run_studio, sample_brief, studio_job_id
from studio_acceptance import read_acceptance
from studio_packages.campaign_workbench import clear_campaign_review, render_campaign_resume
from studio_packages.meeting_workbench import clear_meeting_session
from studio_packages.pilot_observation_workbench import clear_pilot, render_pilot_observation
from studio_packages.review_workbench import render_release_review
from studio_packages.workbench import render_package_workflow
from core import fingerprint
from studio_build_brief import build_brief
from studio_product_intake import intake_receipt
from studio_builder_handoff import prepare_builder
from studio_maya_bridge import MAX_WIRE, make_request, stage_response
from studio_maya_inbox import (
    SETTING as MAYA_OUTBOX, QueueBlocked, check_queue_request, list_work_queue, load_outbox,
    publish_pickup, read_queued_response, read_resume, save_outbox, save_queue_review,
    save_resume, verify_resume,
)
from studio_local_dispatch import launch_dispatch
from studio_maya_local_worker import recover_literal_worker, run_literal_worker
from studio_packet_verify import object_pairs, reject_constant
from studio_candidate_preview import inspect_record, preview as candidate_preview
from studio_decision_summary import OUTCOME_LABELS, decision_summary
from studio_replay_workbench import execute_replay, verified_replay
from studio_prebuild_skills import SkillBlocked
from studio_review_feedback import (
    MAX_NOTE, prepare_revision_intake, read_feedback_records, revision_draft, save_feedback,
)
from studio_revision_evidence import build_report, witness
from studio_run_status import review_snapshot
from studio_release_skills import review_handoff
from studio_staged_acceptance import staged_acceptance_view
from studio_team_qa import load_capsule, ready_for_qa, run_candidate_qa
from studio_qa_retry import finish as finish_qa_attempt, history as qa_retry_history, reserve as reserve_qa_attempt
from studio_verification_runner import RunnerUnavailable
from studio_work_order_ui import configured_scope, repository_order
from studio_skill_workbench import render_skill_registry
from studio_workbench import GOLDEN_TRANSCRIPT, meeting_demo

BUILD_SECTION = "Build candidate"

st.set_page_config(page_title="Agents_365 Engineering Studio", page_icon="🛠️", layout="centered")
st.title("Agents_365 Studio")
st.caption("Local workbench")
workflow = st.radio("Choose a workflow", ("Engineering review", "Meeting follow-up", "Build an agent", "Release Review",
                     "Reopen Campaign Review", "Record Pilot Observations", "Skill registry"),
                    horizontal=True, key="studio_workflow", on_change=clear_campaign_review)

if workflow != "Build an agent":
    clear_meeting_session()

if workflow == "Record Pilot Observations":
    render_pilot_observation()
    st.stop()

clear_pilot()

if workflow == "Reopen Campaign Review":
    render_campaign_resume()
    st.stop()

if workflow != "Build an agent":
    clear_campaign_review()

if workflow == "Release Review":
    render_release_review()
    st.stop()

if workflow == "Build an agent":
    render_package_workflow()
    st.stop()

if workflow == "Meeting follow-up":
    st.subheader("Meeting follow-up")
    st.info("Try a fictional meeting. The workflow checks source evidence and prepares drafts. It never sends email.")
    with st.expander("View the fictional transcript"):
        st.text(GOLDEN_TRANSCRIPT)
    if st.button("Draft meeting follow-up", type="primary", key="studio_meeting_run"):
        st.session_state.pop("studio_meeting_result", None)
        try:
            with st.spinner("Checking the transcript and preparing drafts…"):
                st.session_state.studio_meeting_result = meeting_demo()
        except Exception:
            st.error("The meeting draft could not be verified. Nothing was sent.")
    meeting_result = st.session_state.get("studio_meeting_result")
    if meeting_result:
        st.success("Drafts ready for human review. Nothing was sent.")
        for column, (kind, label) in zip(st.columns(3),
                                         (("decision", "Decisions"), ("action", "Actions"), ("question", "Questions"))):
            column.metric(label, meeting_result["counts"][kind])
        minutes, email = st.tabs(("Draft minutes", "Draft email"))
        with minutes:
            st.markdown(meeting_result["minutes"])
            st.download_button("Download draft minutes", meeting_result["minutes"], file_name="meeting-minutes.md")
        with email:
            st.code(meeting_result["email"], language=None)
            st.download_button("Download draft email", meeting_result["email"], file_name="meeting-follow-up.txt")
    st.stop()

def private_session_root():
    if "studio_home" not in st.session_state:
        configured = os.environ.get("AGENTS365_STUDIO_HOME")
        if configured:
            Path(configured).mkdir(parents=True, exist_ok=True)
        st.session_state.studio_home = tempfile.mkdtemp(prefix="agents365-studio-", dir=configured or None)
    return st.session_state.studio_home


if workflow == "Skill registry":
    render_skill_registry(private_session_root())
    st.stop()

st.subheader("Engineering Studio")
st.markdown("Describe the work once. Get an engineering plan, role-by-role deliverables, and a review packet.")
st.info("Use fictional or non-sensitive information only. This pilot cannot push code, spend money, or release software.")

STATUS_TEXT = {
    "roles_verified": "All role receipts verified",
    "queued": "Queued: a role is waiting for a worker",
    "running": "Running: a worker held a current lease at this check",
    "interrupted": "Interrupted: the worker lease expired",
    "failed": "Failed: a role did not complete",
    "blocked": "Blocked: a role could not proceed",
    "waiting_for_evidence": "Waiting for evidence: the next role was not recorded",
    "unverified": "Evidence missing: the role has no verified receipt",
    "unverifiable": "Evidence could not be verified",
    "not_observed": "No run evidence was recorded",
}


def render_timeline(snapshot):
    st.subheader("Run timeline")
    st.text(STATUS_TEXT.get(snapshot["status"], "Unknown run evidence"))
    verified = snapshot["verified_roles"]
    count = snapshot["expected_role_count"]
    if count is not None:
        st.caption(f"{len(verified)} of {count} roles verified")
    st.text("Last verified: " + CATALOG[verified[-1]] if verified else "Last verified: none")
    if snapshot["active_role"]:
        st.text("Current checkpoint: " + CATALOG[snapshot["active_role"]])
    if verified:
        with st.expander("Verified steps"):
            for label in verified:
                st.text(CATALOG[label])
    st.caption("This is a snapshot of your session’s latest submission, not a background job monitor.")
    st.button("Refresh status", key="studio_refresh_status", help="Recheck evidence without running any role.")


def render_acceptance(handoff):
    st.subheader("Project test results")
    path = os.environ.get("AGENTS365_ACCEPTANCE_RECORD")
    digest = os.environ.get("AGENTS365_ACCEPTANCE_SHA256")
    if not path and not digest:
        st.caption("No project test evidence configured. No acceptance checks are verified.")
        return "not_configured", None
    try:
        if not path or not digest:
            raise ValueError("Operator pin and record must both be configured.")
        results = read_acceptance(path, digest, handoff)
    except (OSError, ValueError):
        st.warning("Project test evidence could not be verified for this review. No results were applied.")
        return "unverifiable", None
    st.caption("Operator-verified CI record. Studio did not run these tests or approve release.")
    st.text(f"{results['repository']} @ {results['candidate_commit']}")
    st.link_button(f"Open GitHub Actions job (attempt {results['run_attempt']})", results["source_url"])
    st.caption("Recorded CI log SHA-256: " + results["job_log_sha256"])
    for row in results["outcomes"]:
        check = f" ({row['check']})" if row["check"] else ""
        st.text(f"{row['id']}: {OUTCOME_LABELS[row['outcome']]}{check}")
    return "verified", results


def render_candidate_preview(packet, handoff):
    path = os.environ.get("AGENTS365_STUDIO_CANDIDATE_RECORD")
    digest = os.environ.get("AGENTS365_STUDIO_CANDIDATE_SHA256")
    if not path and not digest:
        return
    st.subheader("Staged candidate")
    try:
        view = candidate_preview(path, digest, packet, handoff) if path and digest else None
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        view = None
    if not view:
        st.warning("Candidate unavailable for this review. Check its evidence, checkout, and work-order expiry.")
        return
    show_candidate(view)


def show_candidate(view, *, reveal_patch=True):
    st.info("Read-only patch preview. Studio did not run candidate code, approve it, or release it.")
    st.text("Base commit: " + view["base_commit"])
    st.text("Changed paths: " + ", ".join(view["paths"]))
    st.caption("Verified candidate SHA-256: " + view["candidate_sha256"])
    if reveal_patch:
        st.code(view["patch"], language="diff")
    else:
        st.warning("Patch text is withheld because credential screening found a match or did not finish.")


def render_replay(packet, handoff):
    path = os.environ.get("AGENTS365_STUDIO_APPROVED_REPLAY")
    digest = os.environ.get("AGENTS365_STUDIO_APPROVED_REPLAY_SHA256")
    saved_key = "studio_offline_replay_result"
    if not path and not digest:
        if st.session_state.pop(saved_key, None) is not None:
            st.session_state.pop("studio_qa_result", None)
        return False
    st.subheader(BUILD_SECTION)
    if st.get_option("server.address") not in ("127.0.0.1", "::1", "localhost"):
        st.session_state.pop(saved_key, None)
        st.session_state.pop("studio_qa_result", None)
        st.warning("Offline replay requires Studio to bind to localhost.")
        return True
    try:
        ready = verified_replay(path, digest, packet, handoff) if path and digest else None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        ready = None
    if not ready:
        st.session_state.pop(saved_key, None)
        st.session_state.pop("studio_qa_result", None)
        st.warning("No matching approved offline replay. Nothing was staged from this view.")
        return True

    fresh = ready.get("fresh_authoring", False)
    if fresh:
        st.caption("The local coding tool authors one approved Python edit from the pinned source. No model or network is used.")
        st.text("Approved target: " + " · ".join(ready["edit_target"]))
    else:
        st.caption("Offline replay only. This stages an approved patch locally; it does not call a model or run the patch.")
    label = "Author and stage approved edit" if fresh else "Run approved offline replay"
    if st.button(label, key="studio_run_approved_replay"):
        st.session_state.pop(saved_key, None)
        try:
            st.session_state[saved_key] = execute_replay(
                ready, packet, langgraph=st.session_state.get("studio_run_engine") == "LangGraph")
        except SkillBlocked as exc:
            st.error("Engineering run blocked: " + str(exc))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            st.error("The local edit was not staged. Check the approved constant and source evidence."
                     if fresh else "The replay could not be confirmed. Check its local evidence before trying again.")
    result = st.session_state.get(saved_key)
    if result and result["approved_config_sha256"] == ready["approved_config_sha256"]:
        try:
            view = inspect_record(result["review_record"], packet)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            st.session_state.pop(saved_key, None)
            st.session_state.pop("studio_qa_result", None)
            st.warning("The staged candidate changed or expired. Preview withheld.")
        else:
            st.success("Reused the same staged candidate." if result["reused"] else
                       "New local patch staged for review." if result["fresh_authoring"] else
                       "Offline candidate staged for review.")
            st.subheader("Staged candidate")
            quality = result.get("quality")
            screened = quality and quality["candidate_sha256"] == view["candidate_sha256"]
            screened = screened and quality["builder_receipt_sha256"] == result["review_record"]["receipt_sha256"]
            screened = screened and any(row["role"] == "security" and row["status"] == "passed"
                                        for row in quality["checks"])
            show_candidate(view, reveal_patch=bool(screened))
            if team := result.get("team"):
                with st.expander("What the engineering agents ran"):
                    for step in team["steps"]:
                        st.text(step["role"].title() + ": " + step["skill"])
                    st.text(f"{len(team['criteria'])} acceptance criteria pinned to the Builder run.")
                    for row in team["components"]:
                        st.text(row["path"] + ": " + row["analysis"].replace("_", " "))
                    st.caption("Independent QA still needs its own authorization and run.")
            if render_candidate_quality(result.get("quality"), result["review_record"], view):
                render_independent_qa(result["review_record"], packet, result)
            else:
                st.session_state.pop("studio_qa_result", None)
            render_revision_evidence(ready, result["review_record"], packet)
            render_review_feedback(ready, result["review_record"], packet)
    return True


def render_candidate_quality(quality, record, view):
    st.subheader("Staged-patch checks")
    if (not quality or quality["candidate_sha256"] != view["candidate_sha256"]
            or quality["builder_receipt_sha256"] != record["receipt_sha256"]):
        st.warning("Candidate quality evidence unavailable. The QA handoff is blocked.")
        return False
    routing = quality.get("diff_review")
    if not routing:
        st.warning("Diff-based review evidence is missing. QA is blocked.")
        return False
    for file in routing["files"]:
        st.text(f"Diff review: {file['path']} → {', '.join(file['required_roles'])}")
    for missing in routing["missing"]:
        st.warning(f"Missing {missing['role']} review for {missing['path']}.")
    for report in quality["checks"]:
        st.text(f"{report['skill']}: {report['status'].replace('_', ' ')}")
        for entry in report["files"]:
            for finding in entry["findings"]:
                location = finding["path"]
                if "line" in finding:
                    location += f":{finding['line']}"
                detail = f" ({finding['definition']})" if "definition" in finding else ""
                st.text(location + ": " + finding["code"].replace("_", " ") + detail)
    if quality["blocks_qa"]:
        st.warning("Fix the flagged changes before sending this candidate to QA.")
        return False
    return True


def render_staged_acceptance(record, packet, handoff, result):
    st.subheader("Evidence by acceptance criterion")
    if st.get_option("server.address") not in ("127.0.0.1", "::1", "localhost"):
        st.caption("Candidate-bound acceptance review is available only on localhost.")
        return
    try:
        summary = staged_acceptance_view(record, packet, handoff, result,
            os.environ.get("AGENTS365_STAGED_ACCEPTANCE_RECORD"), os.environ.get("AGENTS365_STAGED_ACCEPTANCE_SHA256"))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        st.warning("Acceptance could not be evaluated from the current candidate and QA evidence.")
        return
    if summary["status"] == "unverifiable":
        st.warning("The acceptance record could not be verified for this exact candidate and QA run.")
    for row in summary["criteria"]:
        st.text(f"{row['id']}: {OUTCOME_LABELS[row['outcome']]} | {row['requirement']}")
        if row.get("check"):
            st.text(f"Operator-recorded check: {row['check']}")
    if summary["evidence"]:
        st.link_button("Open operator-recorded CI evidence", summary["evidence"]["source_url"])
    if not summary["all_criteria_evidenced_as_passed"]:
        st.warning("Acceptance is not demonstrated. A suite pass does not fill missing criteria.")
    else:
        st.caption("Each criterion has an operator-pinned pass record. A human must still decide acceptance.")
    st.download_button("Download staged acceptance template", json.dumps(summary["template"], indent=2),
                       file_name="agents365-staged-acceptance-template.json", mime="application/json", on_click="ignore")


def render_independent_qa(record, packet, replay, *, queue_context=None):
    st.subheader("Independent QA")
    key = "studio_qa_result"
    path = os.environ.get("AGENTS365_STUDIO_QA_CAPSULE")
    digest = os.environ.get("AGENTS365_STUDIO_QA_CAPSULE_SHA256")
    if not path and not digest:
        st.session_state.pop(key, None)
        st.caption("No separate QA approval configured. Tests have not run.")
        return
    try:
        capsule = load_capsule(path, digest) if path and digest else None
        if not capsule or capsule.get("profile") != "studio-unit":
            raise ValueError("An approved Studio unit-test capsule is required.")
        run_id = ready_for_qa(record, packet, capsule, digest)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        st.session_state.pop(key, None)
        st.warning("QA unavailable for this patch. Check the separate approval, scope, and expiry.")
        return
    saved = st.session_state.get(key)
    if saved and saved[0] != run_id:
        st.session_state.pop(key, None)
        saved = None
    retry_store = (queue_context[0], queue_context[1][0], run_id) if queue_context else None
    retry = {}
    if retry_store:
        try:
            retry = qa_retry_history(*retry_store)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            retry = {"blocked": "QA attempt history could not be verified. No repeat was started."}
        if "blocked" in retry and not (saved and saved[1]["test_suite_passed"] is True):
            st.warning(retry["blocked"])
            if retry.get("output_sha256"):
                st.text("Last failed output SHA-256: " + retry["output_sha256"])
    attempt = None
    can_run = saved is None or (retry_store and saved[1]["test_suite_passed"] is False)
    if can_run and "blocked" not in retry:
        label = "Retry independent QA" if retry.get("next", 1) > 1 else "Run independent QA"
        if st.button(label, key="studio_run_independent_qa"):
            try:
                if retry_store:
                    attempt = reserve_qa_attempt(*retry_store)
                with st.spinner("Running fixed Studio tests in isolation…"):
                    result = run_candidate_qa(record, packet, replay, capsule, digest,
                                              langgraph=replay["langgraph"])
            except RunnerUnavailable:
                if attempt is not None:
                    try:
                        finish_qa_attempt(*retry_store, attempt, unavailable=True)
                        decision = qa_retry_history(*retry_store)
                        if "blocked" in decision:
                            st.warning(decision["blocked"])
                    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                        st.warning("QA outcome was not recorded. Another attempt is blocked.")
                st.error("The local Docker runner was not available. No tests ran.")
                return
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                st.error("QA did not complete. Check the approved runner and attempt history. No pass recorded.")
                return
            st.session_state[key] = saved = (run_id, result)
    if saved is None:
        return
    result = saved[1]
    try:
        handoff = review_handoff(record, packet, replay, capsule, digest, result, run_id,
                                 langgraph=replay["langgraph"])
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        handoff = None
    if attempt is not None and handoff:
        try:
            finish_qa_attempt(*retry_store, attempt, result=result, handoff=handoff)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            st.session_state.pop(key, None)
            st.warning("QA outcome could not be recorded. Another attempt is blocked.")
            return
        else:
            if result["test_suite_passed"] is False:
                st.rerun()  # Show the next explicit action or stop state, never run it.
    if not handoff or handoff["steps"]["operations"]["outcome"] != "reconciled":
        st.warning("QA evidence could not be reconciled with this candidate. Release review is blocked.")
        if handoff:
            st.text(handoff["steps"]["operations"]["outcome"].replace("_", " "))
        return
    if result["status"] == "verification_passed" and result["test_suite_passed"] is True:
        st.success("Independent Studio test suite passed for this patch.")
    else:
        st.error("Independent Studio tests failed. This patch has not passed QA.")
    st.text("Test output SHA-256: " + result["output_sha256"])
    st.subheader("Release review")
    for step in handoff["steps"].values():
        st.text(f"{step['skill']}: {step['outcome'].replace('_', ' ')}")
    if handoff["status"] == "ready_for_human_review":
        st.success("Candidate ready for human release review. No release is authorized.")
        if queue_context:
            outbox, scope, request = queue_context
            try:
                saved_review = save_queue_review(outbox, scope, request, record, packet, replay,
                                                 capsule, digest, result, run_id)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
                st.warning("Verified QA could not be recorded in the queue. Dependent tickets remain blocked.")
            else:
                if saved_review:
                    st.caption("Verified QA recorded for dependent tickets. No ticket was started.")
    else:
        st.warning("Candidate not ready for human release review.")
    render_staged_acceptance(record, packet, handoff, result)
    st.caption("This result does not approve release.")
    st.download_button("Download QA result", json.dumps(result, indent=2),
                       file_name="agents365-qa-result.json", mime="application/json", on_click="ignore")


def render_revision_evidence(ready, record, packet):
    if "revision_source" not in packet["request"]:
        return
    st.subheader("Revision review evidence")
    try:
        report, digest = build_report(st.session_state.get("studio_revision_parent"), ready, record, packet)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        st.warning("Revision evidence withheld. The source or revised staging evidence is missing or inconsistent.")
        return
    st.caption("For review only. No requirements, note text, patch contents, or execution approval are included.")
    st.code(digest, language=None)
    st.download_button("Download revision review evidence", json.dumps(report, indent=2),
                       file_name="agents365-revision-evidence.json", mime="application/json", on_click="ignore")


def render_review_feedback(ready, record, packet):
    st.subheader("Request changes")
    st.caption("A local note for this exact candidate. It does not approve or restart the build.")
    receipt = record["receipt_sha256"]
    with st.form("studio_feedback_" + receipt, clear_on_submit=True):
        note = st.text_area("What should change?", max_chars=MAX_NOTE, key="studio_feedback_note_" + receipt)
        submitted = st.form_submit_button("Save change request")
    if submitted:
        if not note.strip():
            st.warning("Enter a revision note before saving.")
        else:
            try:
                saved = save_feedback(ready, record, packet, note)
            except (OSError, ValueError, RuntimeError, FeedbackStoreError):
                st.error("Change request not saved. Recheck the staged candidate before retrying.")
                return
            st.success("Change request saved." if saved else "This change request is already saved.")
    try:
        notes = read_feedback_records(ready, record, packet)
    except (OSError, ValueError, RuntimeError, FeedbackStoreError):
        st.warning("Previous change requests could not be verified.")
        return
    if not notes:
        return
    st.caption("Recent change requests for this candidate")
    options = {row["feedback_sha256"]: row["note"] for row in notes}
    for note in options.values():
        st.text(note)
    selected = st.selectbox("Choose feedback for a revision draft", list(options), index=None,
                            format_func=lambda digest: options[digest].splitlines()[0][:90] + " · " + digest[:12],
                            key="studio_revision_feedback_" + receipt)
    if selected is None:
        return
    try:
        revision = revision_draft(ready, record, packet, selected)
    except (OSError, ValueError, RuntimeError, FeedbackStoreError):
        st.warning("Revision draft withheld. The selected feedback or candidate could not be verified.")
        return
    st.subheader("Revision draft")
    st.info("Review this change alongside the original requirements. A new work order and fresh approval are required.")
    st.text(revision["draft"]["requested_change"])
    with st.expander("Original requirements"):
        original = revision["draft"]["original_requirements"]
        st.text(original["goal"])
        for criterion in original["criteria"]:
            st.text(criterion)
        if original["constraints"]:
            st.text("Constraints: " + original["constraints"])
    st.caption("Revision draft SHA-256: " + revision["draft_sha256"])
    st.download_button("Download revision draft", json.dumps(revision, indent=2),
                       file_name="agents365-revision-draft.json", mime="application/json", on_click="ignore")
    if not st.checkbox("Open fresh revision intake", key="studio_open_revision_" + revision["draft_sha256"]):
        return
    st.caption("Feedback is a suggestion. Edit the requirements below only if you want to adopt it.")
    original = revision["draft"]["original_requirements"]
    with st.form("studio_revision_intake_" + revision["draft_sha256"]):
        fields = (
            st.text_input("Revision title", value=original["name"], max_chars=100),
            st.selectbox("Revision type", WORK_TYPES, index=WORK_TYPES.index(original["work_type"])),
            st.text_area("Revision goal", value=original["goal"], max_chars=2000),
            st.text_area("Revision acceptance criteria", value="\n".join(original["criteria"]), max_chars=2000),
            st.text_input("Revision constraints", value=original["constraints"], max_chars=600),
            st.selectbox("Revision data sensitivity", DATA_TYPE, index=DATA_TYPE.index(original["data_class"])),
        )
        submit_revision = st.form_submit_button("Create revision review packet", type="primary")
    if submit_revision:
        try:
            new_request = prepare_revision_intake(ready, record, packet, selected, revision, fields)
            parent = witness(ready, record, packet)
        except (OSError, ValueError, RuntimeError, FeedbackStoreError):
            st.error("Revision not submitted. Review the fields and recheck the source candidate and feedback.")
            return
        if submit_planning(new_request, version=REVISION_VERSION, revision_parent=parent):
            st.rerun()
        st.stop()


def local_maya_outbox():
    if st.get_option("server.address") in ("127.0.0.1", "::1", "localhost"):
        return os.environ.get(MAYA_OUTBOX)
    return None


def restore_maya_state(scope, record):
    order, request = record["order"], record["request"]
    st.session_state["studio_repository_order"] = (scope, order)
    st.session_state.pop("studio_qa_result", None)
    st.session_state["studio_maya_build"] = {
        "order_pin": order["work_order_sha256"], "child_pin": request["contract_sha256"], "request": request,
    }


def render_repository_order(packet, handoff):
    st.subheader("Repository work order")
    try:
        scope = configured_scope(os.environ)
    except (ValueError, OSError, RuntimeError):
        st.session_state.pop("studio_repository_order", None)
        st.warning("The operator-configured repository or file scope is unavailable.")
        return
    if scope is None:
        st.session_state.pop("studio_repository_order", None)
        st.caption("No local repository scope configured. No work order is available.")
        return

    st.caption("A read-only draft for human approval. Studio does not stage code, run tests, or push.")
    if st.button("Draft repository work order", key="studio_order_draft"):
        st.session_state.pop("studio_repository_order", None)
        try:
            order = repository_order(packet, handoff, scope)
        except (ValueError, OSError):
            st.error("Could not draft an order. Check the configured repository, clean checkout, and review evidence.")
        else:
            st.session_state["studio_repository_order"] = (scope, order)
    if (outbox := local_maya_outbox()) and st.button("Resume saved Maya request", key="studio_resume_maya"):
        try:
            record = load_outbox(outbox, packet, handoff, scope)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
            st.warning("No verified Maya request could be resumed. Check the exact review, checkout, and expiry.")
        else:
            restore_maya_state(scope, record)
            st.success("Saved Maya request resumed. The response still needs separate approval.")
    received = st.session_state.get("studio_repository_order")
    if not received:
        return
    pinned_scope, order = received
    try:
        if pinned_scope != scope:
            raise ValueError("Operator scope changed.")
        order = repository_order(packet, handoff, scope, prior=order)
    except (ValueError, OSError):
        st.session_state.pop("studio_repository_order", None)
        st.warning("The scope, checkout or review changed, or the draft expired. Draft a new work order.")
        return
    data = order["work_order"]
    st.text(f"{data['repository']} @ {data['base_commit']}")
    st.text(f"Base tree: {data['base_tree']}")
    st.text("File scope: " + ", ".join(data["allow_paths"]))
    expiry = datetime.fromtimestamp(data["expires_at"], tz=timezone.utc)
    st.text(f"Expires: {expiry:%Y-%m-%d %H:%M:%S} UTC")
    st.caption("Approval is not recorded here. Review and retain the approved digest separately.")
    st.code(order["work_order_sha256"], language=None)
    st.download_button("Download draft work order", json.dumps(order, indent=2),
                       file_name="agents365-work-order.json", mime="application/json")
    return scope, order


def parse_maya_response(text, uploaded):
    """Read exactly one bounded local input without trusting its filename."""
    if bool(text.strip()) == (uploaded is not None):
        raise ValueError("Provide exactly one Maya response.")
    raw = uploaded.read(MAX_WIRE + 1) if uploaded is not None else text.encode("utf-8")
    if not 0 < len(raw) <= MAX_WIRE:
        raise ValueError("Maya response exceeds the maximum size.")
    response = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_constant=reject_constant)
    if not isinstance(response, dict):
        raise ValueError("Maya response must be a JSON object.")
    return response


def render_local_literal_worker(outbox, repo, packet, order, child, order_pin, child_pin, request, *, queue_required=False):
    refs = request["context"]["evidence"]["base_source_refs"]
    if not outbox or len(refs) != 1 or refs[0]["state"] != "tracked_at_base" or not refs[0]["path"].endswith(".py"):
        return
    path = refs[0]["path"]
    with st.expander("Run a bounded local coding task"):
        st.caption("This offline worker drafts one change to an existing Python constant. It does not stage the patch.")
        st.text(f"Approved worker file: {path}")
        st.caption("The separate worker requires a saved queue ticket. It runs locally without an API call.")
        if st.button("Recover saved local worker draft", key="studio_recover_worker_" + order_pin):
            try:
                restored = recover_literal_worker(outbox, Path(repo), request)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError):
                st.warning("No verified worker draft could be recovered for this current request.")
            else:
                st.success("Recovered the existing draft. The worker was not rerun and nothing was staged.")
                st.caption("Recovered evidence only. The response still needs separate approval.")
                st.json(restored)
        with st.form("studio_local_literal_" + order_pin):
            name = st.text_input("Python constant name", max_chars=64)
            previous = st.text_input("Existing value (JSON literal)", max_chars=1600)
            replacement = st.text_input("Replacement value (JSON literal)", max_chars=1600)
            run = st.form_submit_button("Approve this exact edit and run local worker")
            separate = st.form_submit_button("Approve and start separate local worker")
        if not (run or separate):
            return
        try:
            edit = {"path": path, "name": name, "previous": json.loads(previous, parse_constant=reject_constant),
                    "replacement": json.loads(replacement, parse_constant=reject_constant)}
            if separate:
                result = launch_dispatch(outbox, Path(repo), packet, order, child, order_pin, child_pin, request, edit)
            else:
                result = run_literal_worker(outbox, Path(repo), packet, order, child, order_pin, child_pin,
                                            request, edit, queue_required=queue_required)
        except QueueBlocked as exc:
            st.warning(str(exc))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError):
            st.warning("Local worker blocked. Check the unchanged source, scoped constant and both JSON values.")
        else:
            st.success("Reused the same unapproved local response." if result["reused"]
                       else "Local worker drafted a response in the private outbox. Nothing was staged.")
            st.caption("Recorded worker evidence. The response digest is an identifier, not approval.")
            st.json(result)


def render_maya_handoff(packet, repository, handoff):
    """Use the same approved local request/response protocol as the CLI."""
    state_key = "studio_maya_build"
    if not repository or st.get_option("server.address") not in ("127.0.0.1", "::1", "localhost"):
        if st.session_state.pop(state_key, None) is not None:
            st.session_state.pop("studio_qa_result", None)
        return False
    (repo, paths), order = repository
    work_order, order_pin = order["work_order"], order["work_order_sha256"]
    saved = st.session_state.get(state_key)
    if saved and saved["order_pin"] != order_pin:
        st.session_state.pop(state_key, None)
        st.session_state.pop("studio_qa_result", None)
        saved = None
    st.subheader("Maya coding handoff")
    st.caption("Local files only. Studio will not contact Maya, upload code, or call a model.")
    try:
        child = prepare_builder(Path(repo), packet, work_order, order_pin, list(paths))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        st.session_state.pop(state_key, None)
        st.session_state.pop("studio_qa_result", None)
        st.warning("The Maya handoff could not verify the current work order.")
        return True
    child_pin = child["contract_sha256"]
    st.caption("Review the repository and file scope above before creating the request.")
    with st.expander("Review exact Builder scope"):
        st.json(child["contract"]["context"]["authority"])
        st.code(child_pin, language=None)
    outbox = local_maya_outbox()
    direct = bool(outbox and not saved and not packet["request"].get("revision_source") and st.checkbox(
        "Save the non-sensitive brief to the local work queue",
        key="studio_save_resume_" + order_pin,
        help="Save this brief in the private outbox for manual resume. This does not start a worker.",
    ))
    prerequisite = st.text_input(
        "Prerequisite request SHA-256 (optional)", max_chars=64, key="studio_dep_" + order_pin,
        help="Use an already saved ticket from the same checkout and file scope.",
    ).strip() if direct else ""
    if st.button("Approve scope and create Maya request", key="studio_make_maya_" + order_pin, disabled=bool(saved)):
        try:
            if outbox:
                if direct:
                    request = save_resume(outbox, packet, handoff, (repo, paths), order,
                                          depends_on=prerequisite or None)["request"]
                else:
                    request = save_outbox(outbox, packet, handoff, (repo, paths), order)["request"]
            else:
                request = make_request(Path(repo), packet, order, child, order_pin, child_pin)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            st.warning("Maya request not created. Check the current scope and private outbox settings.")
            return True
        st.session_state[state_key] = saved = {"order_pin": order_pin, "child_pin": child_pin,
                                               "request": request, "dependency_bound": bool(prerequisite)}
    if not saved:
        return True
    if saved["child_pin"] != child_pin:
        st.session_state.pop(state_key, None)
        st.session_state.pop("studio_qa_result", None)
        st.warning("Builder scope changed. Create a fresh Maya request.")
        return True
    request = saved["request"]
    request_pin = fingerprint(request)
    st.code(request_pin, language=None)
    if outbox:
        try:
            check_queue_request(outbox, (repo, paths), request_pin,
                                required=saved.get("dependency_bound", False))
        except QueueBlocked as exc:
            st.warning(str(exc))
            return True
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
            st.warning("Queue evidence could not be verified. A worker cannot start.")
            return True
    deadline = datetime.fromtimestamp(request["context"]["authority"]["expires_at"], tz=timezone.utc)
    st.caption(f"Approved request expires {deadline:%Y-%m-%d %H:%M:%S} UTC")
    st.download_button("Download Maya request", json.dumps(request, indent=2),
                       file_name="agents365-maya-request.json", mime="application/json", on_click="ignore")
    if outbox and st.button("Publish approved Maya request to local outbox", key="studio_pickup_" + order_pin):
        try:
            reused = publish_pickup(outbox, Path(repo), packet, order, child, order_pin, child_pin, request)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError):
            st.warning("Local pickup not published. Check the current request and private outbox.")
        else:
            st.success("The exact request is already available for local pickup." if reused
                       else "The approved request is ready for local pickup. No coding tool was started.")
    render_local_literal_worker(outbox, repo, packet, order, child, order_pin, child_pin, request,
                                queue_required=saved.get("dependency_bound", False))
    st.caption("The coding tool can use local pickup or the downloaded request. "
               "Select a response source and enter its separately reviewed digest.")
    ready = {"repo": Path(repo), "jobs": Path(private_session_root()) / "maya-jobs",
             "order_envelope": order, "contract_pin": child_pin}
    with st.form("studio_maya_response_" + order_pin, clear_on_submit=True):
        from_outbox = bool(outbox and st.checkbox("Use response from private outbox"))
        uploaded = st.file_uploader("Local Maya response file (optional)", type=["json"])
        wire = st.text_area("Maya response JSON", max_chars=MAX_WIRE)
        response_pin = st.text_input("Approved Maya response SHA-256", max_chars=64)
        stage = st.form_submit_button("Stage approved Maya response")
    if stage:
        try:
            if from_outbox:
                if wire.strip() or uploaded is not None:
                    raise ValueError("Select only one Maya response source.")
                response = read_queued_response(outbox, repo, request, response_pin)
            else:
                response = parse_maya_response(wire, uploaded)
            result = stage_response(Path(repo), ready["jobs"], packet, order, child, order_pin, child_pin,
                                    request, response, response_pin,
                                    langgraph=st.session_state.get("studio_run_engine") == "LangGraph")
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError, AttributeError):
            st.warning("Maya response rejected. Check the selected source, reviewed digest, exact request, and current file scope.")
        else:
            saved = {**saved, "result": result}
            st.session_state[state_key] = saved
            st.success("Reused the same Maya candidate." if result["reused"] else "Maya patch staged for review.")
    result = saved.get("result")
    if not result:
        return True
    record = result["review_record"]
    try:
        view = inspect_record(record, packet)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        st.session_state.pop(state_key, None)
        st.session_state.pop("studio_qa_result", None)
        st.warning("The Maya candidate changed or expired. Preview withheld.")
        return True
    quality = result["quality"]
    screened = (quality and quality["candidate_sha256"] == view["candidate_sha256"]
                and quality["builder_receipt_sha256"] == record["receipt_sha256"]
                and any(row["role"] == "security" and row["status"] == "passed" for row in quality["checks"]))
    st.subheader("Staged Maya candidate")
    show_candidate(view, reveal_patch=bool(screened))
    if render_candidate_quality(quality, record, view):
        render_independent_qa(record, packet, result,
                              queue_context=(outbox, (repo, paths), request) if outbox else None)
    else:
        st.session_state.pop("studio_qa_result", None)
    render_revision_evidence(ready, record, packet)
    render_review_feedback(ready, record, packet)
    return True


graph_mode = st.checkbox("Use LangGraph role routing", help="Uses the same evidence and approval rules.")

with st.form("engineering_brief"):
    name = st.text_input("Project or ticket title", max_chars=100, placeholder="Invoice line-total fix")
    kind = st.selectbox("Type of work", WORK_TYPES)
    goal = st.text_area("What should change?", max_chars=2000, placeholder="Describe the problem and the outcome you want.")
    criteria = st.text_area("How will we know it is done?", max_chars=2000,
                            placeholder="Put each acceptance criterion on its own line.")
    limits = st.text_input("Constraints (optional)", max_chars=600, placeholder="Keep existing API compatibility.")
    data_class = st.selectbox("Data sensitivity", DATA_TYPE)
    submitted = st.form_submit_button("Create review packet", type="primary")

fixture = st.button("Run the fictional invoice example", help="Generates a real fixture patch and checks it locally.")
def clear_review():
    for key in ("studio_offline_replay_result", "studio_repository_order", "studio_result", "studio_job",
                "studio_revision_parent", "studio_qa_result", "studio_maya_build", "studio_requirements_pin"):
        st.session_state.pop(key, None)


def submit_planning(request, *, sample=False, version=VERSION, revision_parent=None):
    clear_review()
    st.session_state.studio_job = studio_job_id(request, sample=sample, version=version)
    st.session_state.studio_requirements_pin = fingerprint(request)
    try:
        with st.spinner("Running the engineering handoffs…"):
            st.session_state.studio_result = run_studio(
                private_session_root(), request, sample=sample, version=version, langgraph=graph_mode)
            st.session_state.studio_run_engine = "LangGraph" if graph_mode else "Deterministic"
            if revision_parent is not None:
                st.session_state.studio_revision_parent = revision_parent
    except Exception:
        st.error("The workflow stopped before completing its evidence checks. No release was authorized.")
        return False
    return True


if submitted or fixture:
    try:
        request = sample_brief() if fixture else normalize(name, kind, goal, criteria, limits, data_class)
    except ValueError as exc:
        clear_review()
        st.error(str(exc))
    else:
        submit_planning(request, sample=fixture)


if outbox := local_maya_outbox():
    with st.expander("Resume approved Maya work without retyping"):
        available = {}
        try:
            queue_scope = configured_scope(os.environ)
            if queue_scope is not None:
                entries, invalid = list_work_queue(outbox, queue_scope)
                for entry in entries:
                    pin = entry["request_sha256"]
                    if entry["status"] == "saved":
                        available[pin] = entry
                        if entry.get("review_status") == "ready_for_human_review":
                            st.caption(f"{pin[:12]}: QA verified. Ready for human review, not release.")
                        elif entry.get("review_status") == "unverified":
                            st.warning(f"{pin[:12]}: Saved QA evidence could not be verified.")
                    else:
                        st.caption(f"{pin[:12]}: {entry['status'].replace('_', ' ')}")
                        if entry.get("reason"):
                            st.caption(entry["reason"])
                if invalid:
                    st.warning(f"{invalid} saved queue record(s) could not be verified.")
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
            st.warning("Local work queue unavailable. You can still try an exact saved digest.")
        with st.form("studio_direct_resume", clear_on_submit=True):
            queued_pin = st.selectbox(
                "Saved local work queue", options=list(available), index=None,
                format_func=lambda pin: f"{available[pin]['title']} · {pin[:12]} · expires "
                f"{datetime.fromtimestamp(available[pin]['expires_at'], tz=timezone.utc):%Y-%m-%d %H:%M:%S} UTC",
                disabled=not available,
            )
            resume_pin = st.text_input("Saved Maya request SHA-256", max_chars=64)
            resume = st.form_submit_button("Resume by request SHA-256")
    if resume:
        try:
            scope = configured_scope(os.environ)
            if scope is None or (queued_pin and resume_pin):
                raise ValueError("Choose a queued request or enter its exact digest, not both.")
            resume_pin = queued_pin or resume_pin
            ticket = read_resume(outbox, scope, resume_pin)
            if not submit_planning(ticket["brief"]):
                raise ValueError("Could not reproduce the planning evidence.")
            resumed_packet = st.session_state["studio_result"]
            resumed_snapshot = review_snapshot(private_session_root(), resumed_packet["job_id"])
            resumed_handoff = build_brief(resumed_packet, resumed_snapshot)
            record = verify_resume(ticket, resumed_packet, resumed_handoff, scope, resume_pin)
        except QueueBlocked as exc:
            clear_review()
            st.warning(str(exc))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
            clear_review()
            st.warning("No verified Maya request could be resumed. Check the saved digest, checkout, and expiry.")
        else:
            restore_maya_state(scope, record)
            st.session_state["studio_maya_build"]["dependency_bound"] = bool(ticket.get("depends_on"))
            st.success("Saved Maya request resumed. The response still needs separate approval.")


packet = st.session_state.get("studio_result")
job = st.session_state.get("studio_job")
snapshot = None
handoff = None
if job:
    home = st.session_state.get("studio_home")
    snapshot = review_snapshot(home, job) if home else {
        "status": "not_observed", "verified_roles": [], "expected_role_count": None, "active_role": None,
    }
    render_timeline(snapshot)
if packet and packet["status"] == "workflow_blocked":
    st.error("A role did not pass its evidence gate.")
if packet and snapshot and snapshot["status"] == "roles_verified" and packet["job_id"] == job:
    try:
        handoff = build_brief(packet, snapshot)
    except ValueError:
        st.error("Review packet does not match the verified local evidence. Downloads unavailable.")
if handoff:
    st.divider()
    st.subheader("Review packet")
    st.caption(f"Job {packet['job_id'][:12]}  ·  {st.session_state.get('studio_run_engine', 'Deterministic')} routing  ·  Local only")
    if lineage := packet["request"].get("revision_source"):
        st.info("Fresh revision plan. The prior work order and approval do not apply.")
        with st.expander("Revision source provenance"):
            for label, field in (("Source review", "packet_sha256"), ("Candidate", "candidate_sha256"),
                                 ("Feedback", "feedback_sha256"), ("Revision brief", "draft_sha256")):
                st.text(f"{label}: {lineage[field]}")
    labels = {"draft": "Draft", "blocked": "Blocked", "not_applicable": "Not applicable",
              "fixture_complete": "Fixture verified"}
    if packet["fixture"]:
        st.success("Fixture patch and behavior checks are ready for owner review.")
    else:
        st.warning("Planning packet ready. No code was changed and no repository tests were run.")
    for role in packet["roles"]:
        result = role["evidence"]["result"]
        with st.expander(f"{role['name']}  ·  {labels[result['status']]}"):
            st.text(result["summary"])
            for entry in result["items"]:
                prefix = f"{entry['criterion']}: " if entry["criterion"] != "-" else ""
                st.text(prefix + entry["work"])
            for blocker in result["blockers"]:
                st.text("Gate: " + blocker)
            st.caption("Evidence " + role["receipt_sha256"][:16])
    if packet["fixture"]:
        st.subheader("Verified fixture patch")
        st.code(packet["fixture"]["patch"], language="diff")
        st.dataframe(packet["fixture"]["checks"], hide_index=True)
    st.caption("Canonical packet SHA-256. Keep it separately for review.")
    st.code(handoff["evidence"]["review_packet_sha256"], language=None)
    st.download_button("Download review packet", json.dumps(packet, indent=2),
                       file_name="agents365-review-packet.json", mime="application/json")
    st.subheader("Build handoff")
    if handoff["mode"] == "fictional_fixture_only":
        st.info(f"Fictional example only: {handoff['evidence']['fixture_behavior_checks']} fixture checks passed. "
                "No real project was built or tested.")
    else:
        st.info("Draft for developer review. No project code was changed or tested.")
    st.text(handoff["brief"]["goal"])
    if handoff["scope"]["requested_constraints"]:
        st.text("Requested constraints: " + handoff["scope"]["requested_constraints"])
    st.text("Acceptance checklist (draft)")
    for item in handoff["acceptance_checklist"]:
        st.text(f"{item['id']}: {item['requirement']} (not run on a real project)")
    st.text(handoff["next_human_decision"])
    st.download_button("Download build handoff", json.dumps(handoff, indent=2),
                       file_name="agents365-build-handoff.json", mime="application/json")
    if handoff["mode"] == "draft_project_plan":
        if "revision_source" not in packet["request"]:
            receipt = intake_receipt(st.session_state["studio_home"], packet,
                                     requirements_sha256=st.session_state.get("studio_requirements_pin"))
            if receipt["status"] == "ready_for_build_review":
                st.caption("Intake checkpoint verified. This does not authorize execution.")
                st.download_button("Download intake checkpoint", json.dumps(receipt, indent=2),
                                   file_name="agents365-intake-checkpoint.json", mime="application/json")
            else:
                st.warning("Intake checkpoint blocked. Re-submit the brief before preparing a build.")
                st.stop()
        evidence_status, evidence = render_acceptance(handoff)
        st.caption("Share this snapshot with a reviewer. It does not record or grant approval.")
        st.download_button("Download decision summary", decision_summary(handoff, evidence_status, evidence),
                           file_name="agents365-decision-summary.txt", mime="text/plain")
        repository = render_repository_order(packet, handoff)
        if not render_replay(packet, handoff) and not render_maya_handoff(packet, repository, handoff):
            render_candidate_preview(packet, handoff)
else:
    st.session_state.pop("studio_offline_replay_result", None)
    st.session_state.pop("studio_repository_order", None)
    st.session_state.pop("studio_maya_build", None)
    st.session_state.pop("studio_qa_result", None)
    with st.expander("Engineering team"):
        for label in CATALOG.values():
            st.text(label)
