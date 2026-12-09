"""Exercise the real Studio role skills against one scoped Agents_365 revision."""
import argparse
from base64 import b64decode
import difflib
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))

from core import fingerprint
from engineering_roles import DATA_TYPE, REVISION_VERSION, ROLES, VERSION, normalize
from engineering_studio import run_studio
from studio_build_brief import build_brief
from studio_builder_handoff import prepare_builder
from studio_model_replay import Route
from studio_maya_bridge import SKILL as MAYA_SKILL, make_request, make_response, stage_response
from studio_local_builder_cli import configuration
from studio_literal_builder import SKILL as LOCAL_SKILL
from studio_builder_handoff import bounded_git
from studio_model_replay_cli import make_plan
from studio_release_skills import review_handoff
from studio_replay_workbench import execute_replay, verified_replay
from studio_review_feedback import prepare_revision_intake, read_feedback_records, revision_draft, save_feedback
from studio_run_status import review_snapshot
from studio_team_qa import ready_for_qa, run_candidate_qa
from studio_verification_runner import prepare
from studio_work_order import REPOSITORY, draft, git

APP = "studio_app.py"
GUIDE = "docs/engineering/studio-team-review-guide.md"
EVENT = "docs/engineering/studio-team-review-example.json"
CONTAINER = "orchestrator/studio-team-review/Containerfile"
PATHS = sorted((APP, GUIDE, EVENT, CONTAINER))
GOAL = "Improve the Studio release-review handoff with a labeled export and a guide for reading its results."
CRITERIA = ("Export evidence for the human reviewer without granting release permission.\n"
            "Point the operator to the exact staged source in the guide.\n"
            "Keep the verification environment pinned and the example event structured.")
CONSTRAINTS = "Only the approved files, one disposable checkout, no live providers, no publication."
FEEDBACK = "Correct the guide link so operators can inspect the staged Studio implementation."


def need(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def diff(path, before, after):
    need(before != after, "Candidate file did not change.")
    change = f"diff --git a/{path} b/{path}\n"
    if not before:
        change += "new file mode 100644\n"
    return change + "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{path}" if before else "/dev/null", tofile=f"b/{path}"))


def patch_for(repo, base_image, *, revised):
    prior = (repo / APP).read_text()
    anchor = '    st.caption("This result does not approve release.")\n'
    need(prior.count(anchor) == 1, "Studio handoff changed; update the frozen product patch.")
    export = ('    st.download_button("Download human review handoff", json.dumps(handoff, indent=2),\n'
              '                       file_name="agents365-review-handoff.json", mime="application/json", on_click="ignore")\n')
    need(export not in prior, "Product patch is already applied.")
    link = "../../studio_app.py" if revised else "missing-studio-source.md"
    guide = ("# Review the staged Studio candidate\n\n"
             f"Open the [Studio implementation]({link}) and compare its findings to the handoff export.\n"
             "The export only records readiness for review. It cannot approve or deploy a release.\n")
    return (diff(APP, prior, prior.replace(anchor, export + anchor))
            + diff(GUIDE, "", guide)
            + diff(EVENT, "", '{"state":"ready_for_human_review","release_authorized":false}\n')
            + diff(CONTAINER, "", f"FROM {base_image}\n"))


def replay(root, source, packet, changed, plan_root):
    handoff = build_brief(packet, review_snapshot(plan_root, packet["job_id"]))
    order = draft(source, packet, fingerprint(packet), PATHS, 1200)
    child = prepare_builder(source, packet, order["work_order"], order["work_order_sha256"], PATHS)
    route = Route("openai_direct", "offline-team-proof", 256)
    plan = make_plan(route, child["contract"], child["contract_sha256"])
    response = root / (packet["job_id"] + ".json")
    config = root / (packet["job_id"] + "-config.json")
    raw = json.dumps({"model": route.model, "choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": json.dumps({"unified_diff": changed})}}]}).encode()
    response.write_bytes(raw)
    body = json.dumps({
        "version": "studio-approved-replay-v1", "source_checkout": str(source),
        "jobs_root": str(root / "jobs"), "order": order, "child": child,
        "plan": {"plan": plan, "plan_sha256": fingerprint(plan)},
        "response_file": str(response), "response_sha256": sha256(raw).hexdigest(),
    }).encode()
    config.write_bytes(body)
    return verified_replay(str(config), sha256(body).hexdigest(), packet, handoff)


def prove_local_authoring(root, source, plan_root, image_id, *, candidate_only):
    """A product change authored at runtime, not supplied by the rehearsal as a patch."""
    fields = ("Clarify the Studio build heading", "Maintenance",
              "Make the heading describe the candidate reviewers will see.",
              "Rename the existing Build candidate heading without changing permissions or behavior.", CONSTRAINTS)
    packet = run_studio(plan_root, normalize(*fields), langgraph=True)
    order = draft(source, packet, fingerprint(packet), [APP], 1200)
    child = prepare_builder(source, packet, order["work_order"], order["work_order_sha256"], [APP])
    edit = {"path": APP, "name": "BUILD_SECTION", "previous": "Build candidate",
            "replacement": "Build review candidate"}
    cfg = configuration(source, root / "jobs", packet, order, child, edit)
    raw = json.dumps(cfg).encode()
    config = root / "local-authoring.json"
    config.write_bytes(raw)
    handoff = build_brief(packet, review_snapshot(plan_root, packet["job_id"]))
    ready = verified_replay(str(config), sha256(raw).hexdigest(), packet, handoff)
    one = execute_replay(ready, packet, langgraph=True)
    second = execute_replay(ready, packet, langgraph=True)
    rec = one["review_record"]
    staged_repo = Path(rec["candidate_path"])
    src = bounded_git(staged_repo, "show", f":{APP}")
    base = bounded_git(source, "show", f"HEAD:{APP}")
    before = b'BUILD_SECTION = "Build candidate"'
    after = b"BUILD_SECTION = 'Build review candidate'"
    need(base.count(before) == 1 and src == base.replace(before, after, 1)
         and rec["receipt"]["paths"] == [APP] and not git(source, "status", "--porcelain"),
         "Fresh tool did not produce the one approved source edit.")
    role = one["team"]["steps"][-1]
    need(one["fresh_authoring"] is True and role["skill"] == LOCAL_SKILL
         and role["output_sha256"] == rec["receipt_sha256"]
         and one["reused"] is False and second["reused"] is True
         and one["dispatch_sha256"] == second["dispatch_sha256"]
         and one["quality"]["blocks_qa"] is False, "Fresh Builder handoff or idempotency failed.")
    result = {"skill": LOCAL_SKILL, "status": "qa_not_run", "candidate_sha256": rec["receipt"]["candidate_sha256"],
              "builder_receipt_sha256": rec["receipt_sha256"], "fresh_authoring": True,
              "reused_exact_receipt": True, "provider_called": False, "release_authorized": False}
    if candidate_only:
        return result
    approval = prepare(staged_repo, packet, rec["work_order"], rec["work_order_sha256"], image_id, "studio-unit")
    capsule, pin = approval["capsule"], approval["capsule_sha256"]
    qa = run_candidate_qa(rec, packet, one, capsule, pin, langgraph=True)
    review = review_handoff(rec, packet, one, capsule, pin, qa,
                           ready_for_qa(rec, packet, capsule, pin), langgraph=True)
    need(qa["test_suite_passed"] is True and review["status"] == "ready_for_human_review"
         and review["release_authorized"] is False, "Fresh patch did not pass isolated QA and handoff.")
    return {**result, "status": review["status"], "isolated_qa": qa}


def prove_maya_handoff(root, source, plan_root, image_id, *, candidate_only):
    """Re-run the actual Maya-authored diff against the scoped Studio workbench."""
    patch = (ROOT / "scripts/fixtures/studio-maya-qa-guidance.patch").read_text()
    patch_pin = sha256(patch.encode()).hexdigest()
    need(patch_pin == "f1c853b7dec956e05f061a55aab0f45c9037d3df9728916e00eca2c7061379f7",
         "Recorded Maya patch bytes changed.")
    packet = run_studio(plan_root, normalize("Tell Studio operators how to enable Independent QA", "Maintenance",
        "Explain why Independent QA cannot run until separately approved evidence is configured.",
        "Show the exact configuration labels when no QA capsule is configured.\n"
        "Do not add an execution fallback or grant QA/release approval.",
        "Only change the Studio workbench copy. No provider calls or release."), langgraph=True)
    order = draft(source, packet, fingerprint(packet), [APP], 1200)
    order_pin = order["work_order_sha256"]
    child = prepare_builder(source, packet, order["work_order"], order_pin, [APP])
    approved = (order_pin, child["contract_sha256"])
    request = make_request(source, packet, order, child, *approved)
    response = make_response(request, patch)
    args = (source, root / "jobs", packet, order, child, *approved, request, response)
    try:
        stage_response(*args, "1" * 64)
    except ValueError:
        pass
    else:
        raise RuntimeError("Unapproved Maya response was accepted.")
    staged = stage_response(*args, fingerprint(response))
    repeat = stage_response(*args, fingerprint(response))
    rec = staged["review_record"]
    need(staged["team"]["steps"][-1]["skill"] == MAYA_SKILL
         and rec["receipt"]["patch_sha256"] == patch_pin and not staged["quality"]["blocks_qa"]
         and staged["reused"] is False and repeat["reused"] is True
         and not git(source, "status", "--porcelain"), "Maya response, scope, or replay did not reconcile.")
    report = {"status": "qa_not_run", "skill": MAYA_SKILL, "patch_sha256": patch_pin,
              "request_sha256": fingerprint(request), "response_sha256": fingerprint(response),
              "candidate_sha256": rec["receipt"]["candidate_sha256"], "provider_called": False,
              "release_authorized": False}
    if candidate_only:
        return report
    cap = prepare(Path(rec["candidate_path"]), packet, rec["work_order"], order_pin, image_id, "studio-unit")
    capsule, pin = cap["capsule"], cap["capsule_sha256"]
    qa = run_candidate_qa(rec, packet, staged, capsule, pin, langgraph=True)
    release = review_handoff(rec, packet, staged, capsule, pin, qa,
                            ready_for_qa(rec, packet, capsule, pin), langgraph=True)
    need(qa["test_suite_passed"] is True and release["status"] == "ready_for_human_review"
         and release["release_authorized"] is False, "Maya-authored patch failed isolated QA or release review.")
    return {**report, "status": release["status"], "isolated_qa": qa}


MAYA_FILE_BASE = "1a2a557f666509af14fd3abafd303b3d8597c3f6"
MAYA_FILE_TREE = "f2dfa0d5363d39600dfa02dd6e86f0d6b5ad2edc"
MAYA_FILE_PATCH = "afe70a38d65221dfccdb4ee97b58a41ed1951739c8274110ed39a3e554c1b441"
MAYA_FILE_CANDIDATE = "d5be7c1c84a94d59e15d118cfbf2504b4902476e2c4824d24fdb5d0e543057af"
MAYA_FILE_BRIEF = (
    "Import a local Maya response from the workbench", "Maintenance",
    "Accept a local JSON response file so the operator does not copy and paste patch JSON.",
    "Keep the existing paste option and accept only one input.\n"
    "Reject missing, oversized and malformed files without staging.\n"
    "Retain separate digest and exact request checks.",
    "Only studio_app.py. Localhost only, no network tasks, approval changes or release.",
)


def check_file_workbench(app_file, source, outbox, response, candidate_digest):
    """Exercise the candidate UI; inject only browser-selected file bytes."""
    import io
    import os
    from unittest.mock import patch as override
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    settings = {"AGENTS365_STUDIO_REPOSITORY": str(source), "AGENTS365_STUDIO_ALLOWED_PATHS": APP,
                "AGENTS365_STUDIO_MAYA_OUTBOX": str(outbox), "AGENTS365_STUDIO_HOME": "",
                "AGENTS365_STUDIO_QA_CAPSULE": "", "AGENTS365_STUDIO_QA_CAPSULE_SHA256": ""}
    option = st.get_option
    wire = json.dumps(response).encode()
    selected = [None]

    def file_input(label, **options):
        need(label == "Local Maya response file (optional)" and options.get("type") == ["json"],
             "Wrong response file control.")
        return io.BytesIO(selected[0]) if selected[0] is not None else None

    with override.dict(os.environ, settings), override("streamlit.get_option",
            side_effect=lambda key: "127.0.0.1" if key == "server.address" else option(key)), \
            override("streamlit.file_uploader", side_effect=file_input):
        app = AppTest.from_file(str(app_file), default_timeout=45).run()
        app.checkbox[0].check()
        title, kind, goal, criteria, limits = MAYA_FILE_BRIEF
        app.text_input[0].set_value(title)
        app.selectbox[0].select(kind)
        app.text_area[0].set_value(goal)
        app.text_area[1].set_value(criteria)
        app.text_input[1].set_value(limits)
        app.button[0].click().run()
        app.button(key="studio_resume_maya").click().run()
        need(not app.exception and any("Saved Maya request resumed" in x.value for x in app.success),
             "New session did not resume its exact approval.")

        def submit(payload, pin, text=""):
            selected[0] = payload
            next(w for w in app.text_input if w.label == "Approved Maya response SHA-256").set_value(pin)
            next(w for w in app.text_area if w.label == "Maya response JSON").set_value(text)
            next(b for b in app.button if b.label == "Stage approved Maya response").click().run()
            need(not app.exception, "Response file UI raised an exception.")

        pin = fingerprint(response)
        for payload, digest, text in (
            (None, pin, ""), (b"{", pin, ""), (b" " * (512 * 1024 + 1), pin, ""),
            (wire, pin, wire.decode()), (wire, "0" * 64, ""),
        ):
            submit(payload, digest, text)
            need("result" not in app.session_state["studio_maya_build"]
                 and any("Maya response rejected" in w.value for w in app.warning),
                 "Invalid file or missing approval was not blocked.")
        submit(wire, pin)
        result = app.session_state["studio_maya_build"]["result"]
        need(result["review_record"]["receipt"]["candidate_sha256"] == candidate_digest
             and not result["review_record"]["receipt"]["release_authorized"], "UI staged the wrong candidate.")
        submit(None, pin, wire.decode())
        need(app.session_state["studio_maya_build"]["result"]["reused"], "Paste fallback did not replay.")


MAYA_EXPIRY_BASE = "e2a06179a3fd36b000417041a6a673552c01167e"
MAYA_EXPIRY_TREE = "73fe676a45a2bc4a963abc101922b7a004e456b2"
MAYA_EXPIRY_PATCH = "dc82ca8964cc5198e446b65a98c4c9e014a2aa06e2e342312c9387e3455c21ed"
MAYA_EXPIRY_CANDIDATE = "677168cc8acd159fc17723e6abe127db310f95f2f534c5abf46a25246b7530fb"
MAYA_EXPIRY_BRIEF = (
    "Show the exact Maya request expiry", "Maintenance",
    "Show the expiry time next to the approved coding request to reduce wasted work on stale requests.",
    "Show the original scoped deadline in UTC.\nDo not change expiry, authorized files, or release controls.",
    "Only studio_app.py. No network or release.",
)


def check_expiry_workbench(app_file, source, outbox):
    import os
    from datetime import datetime, timezone
    from unittest.mock import patch as override
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    settings = {"AGENTS365_STUDIO_REPOSITORY": str(source), "AGENTS365_STUDIO_ALLOWED_PATHS": APP,
                "AGENTS365_STUDIO_MAYA_OUTBOX": str(outbox), "AGENTS365_STUDIO_HOME": "",
                "AGENTS365_STUDIO_QA_CAPSULE": "", "AGENTS365_STUDIO_QA_CAPSULE_SHA256": ""}
    option = st.get_option
    with override.dict(os.environ, settings), override("streamlit.get_option",
            side_effect=lambda key: "127.0.0.1" if key == "server.address" else option(key)):
        app = AppTest.from_file(str(app_file), default_timeout=45).run()
        app.checkbox[0].check()
        title, kind, goal, criteria, limits = MAYA_EXPIRY_BRIEF
        app.text_input[0].set_value(title)
        app.selectbox[0].select(kind)
        app.text_area[0].set_value(goal)
        app.text_area[1].set_value(criteria)
        app.text_input[1].set_value(limits)
        app.button[0].click().run()
        app.button(key="studio_order_draft").click().run()
        next(b for b in app.button if b.label == "Approve scope and create Maya request").click().run()
        need(not app.exception, "Expiry candidate UI did not create a request.")
        request = app.session_state["studio_maya_build"]["request"]
        deadline = datetime.fromtimestamp(request["context"]["authority"]["expires_at"], tz=timezone.utc)
        need(any(w.value == f"Approved request expires {deadline:%Y-%m-%d %H:%M:%S} UTC"
                 for w in app.caption), "UI did not display the exact approved deadline.")
        need("result" not in app.session_state["studio_maya_build"], "Showing expiry affected staging.")


def prove_maya_file(root, source, plan_root, image_id, *, candidate_only, expiry=False):
    """Reissue a scoped test order and prove the exact prior Maya-authored bytes."""
    from studio_maya_inbox import (
        load_outbox, publish_pickup, queue_response, read_pickup, read_queued_response, save_outbox,
    )
    from studio_work_order_ui import repository_order

    base, tree, patch_pin, expected_candidate, brief, name = (
        (MAYA_EXPIRY_BASE, MAYA_EXPIRY_TREE, MAYA_EXPIRY_PATCH, MAYA_EXPIRY_CANDIDATE,
         MAYA_EXPIRY_BRIEF, "studio-maya-request-expiry") if expiry else
        (MAYA_FILE_BASE, MAYA_FILE_TREE, MAYA_FILE_PATCH, MAYA_FILE_CANDIDATE,
         MAYA_FILE_BRIEF, "studio-maya-response-file"))
    pinned = root / (name + "-source")
    git(source, "clone", "--quiet", "--local", "--no-hardlinks", str(source), str(pinned))
    git(pinned, "checkout", "--quiet", "--detach", base)
    git(pinned, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    need(git(pinned, "rev-parse", "HEAD^{tree}").decode().strip() == tree,
         "Maya file proof source tree changed.")
    encoded = (ROOT / "scripts" / "fixtures" / (name + ".patch.b64")).read_bytes()
    patch = b64decode(b"".join(encoded.splitlines()), validate=True)
    need(sha256(patch).hexdigest() == patch_pin, "Original Maya file patch bytes changed.")
    packet = run_studio(plan_root, normalize(*brief), langgraph=True)
    handoff = build_brief(packet, review_snapshot(plan_root, packet["job_id"]))
    scope = (str(pinned), (APP,))
    order = repository_order(packet, handoff, scope)
    outbox = root / (name + "-outbox")
    outbox.mkdir(mode=0o700)
    saved = save_outbox(outbox, packet, handoff, scope, order)
    need(load_outbox(outbox, packet, handoff, scope) == saved, "Durable order did not reconcile.")
    order_pin = order["work_order_sha256"]
    child = prepare_builder(pinned, packet, order["work_order"], order_pin, [APP])
    request = saved["request"]
    response = make_response(request, patch.decode("utf-8"))
    if expiry:
        request_pin = fingerprint(request)
        need(not publish_pickup(outbox, pinned, packet, order, child, order_pin,
                                child["contract_sha256"], request), "Fresh pickup was not published.")
        need(read_pickup(outbox, pinned, request_pin) == request, "Exact pickup did not reconcile.")
        deposited = queue_response(outbox, pinned, request, request_pin, response)
        need(not deposited["staging_authorized"] and not deposited["release_authorized"],
             "Local deposit conferred authority.")
        response = read_queued_response(outbox, pinned, request, fingerprint(response))
    args = (pinned, root / "jobs", packet, order, child, order_pin, child["contract_sha256"], request, response)
    staged = stage_response(*args, fingerprint(response))
    repeat = stage_response(*args, fingerprint(response), langgraph=False)
    record = staged["review_record"]
    candidate_digest = record["receipt"]["candidate_sha256"]
    need(staged["team"]["steps"][-1]["skill"] == MAYA_SKILL
         and candidate_digest == expected_candidate and record["receipt"]["patch_sha256"] == patch_pin
         and repeat["reused"] and repeat["review_record"] == record
         and not staged["quality"]["blocks_qa"] and not git(pinned, "status", "--porcelain"),
         "File-import candidate did not match Maya's original or replay.")
    if expiry:
        check_expiry_workbench(Path(record["candidate_path"]) / APP, pinned, outbox)
    else:
        check_file_workbench(Path(record["candidate_path"]) / APP, pinned, outbox, response, candidate_digest)
    observed = {r["role"]: {"skill": r["skill"], "output_sha256": r["output_sha256"]}
                for r in staged["team"]["steps"]}
    observed.update({r["role"]: {"skill": r["skill"], "output_sha256": fingerprint(r)}
                     for r in staged["quality"]["checks"]})
    report = {"status": "qa_not_run", "observed_roles": observed, "base_commit": base,
              "request_sha256": fingerprint(request), "response_sha256": fingerprint(response),
              "candidate_sha256": candidate_digest, "patch_sha256": patch_pin, "provider_called": False,
              "release_authorized": False, "file_workbench_checked": True}
    if candidate_only:
        return report
    cap = prepare(Path(record["candidate_path"]), packet, record["work_order"], order_pin, image_id, "studio-unit")
    capsule, pin = cap["capsule"], cap["capsule_sha256"]
    run_id = ready_for_qa(record, packet, capsule, pin)
    qa = run_candidate_qa(record, packet, staged, capsule, pin, langgraph=True)
    release = review_handoff(record, packet, staged, capsule, pin, qa, run_id, langgraph=True)
    observed["qa"] = {"skill": qa["qa_skill"], "output_sha256": fingerprint(qa)}
    observed.update({role: {"skill": step["skill"], "output_sha256": fingerprint(step)}
                     for role, step in release["steps"].items()})
    need(qa["test_suite_passed"] is True and set(ROLES) == observed.keys()
         and release["status"] == "ready_for_human_review" and release["release_authorized"] is False,
         "File-import scoped QA, role evidence or human release boundary failed.")
    return {**report, "status": release["status"], "isolated_qa": qa, "release_review": release}


WORKER_BASE = "2f555c5a4b5d330fc1947154381fa5aed47f6513"
WORKER_TREE = "b642d52f49f3e66eb2d1040de975dcb2cf48fb1e"
WORKER_PATCH = "610cfe50b8ebae09ceff091cb59d536300689c7ec91fd6c2124376102a0c220b"
WORKER_CANDIDATE = "9a1e58ba67e687b250d55af78581eb60545b238c9dec7bdcf892a1dfefc2568c"


def prove_worker_ticket(root, source, plan_root, image_id, *, candidate_only):
    """Re-author, screen and independently test the worker's original real repo edit."""
    from studio_maya_inbox import (
        QUEUE_DIRECTORY, QueueBlocked, list_work_queue, publish_pickup, queue_review, queue_review_name, read_queued_response,
        read_resume, save_queue_review, save_resume,
    )
    from studio_maya_local_worker import run_literal_worker
    from studio_product_adapters import LITERAL, deliver_assignment, prepare_assignment
    from studio_product_intake import intake_receipt
    from studio_product_lineage import verify_lineage
    from studio_work_order_ui import repository_order

    pinned = root / "worker-ticket-source"
    git(source, "clone", "--quiet", "--local", "--no-hardlinks", str(source), str(pinned))
    git(pinned, "checkout", "--quiet", "--detach", WORKER_BASE)
    git(pinned, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    need(git(pinned, "rev-parse", "HEAD^{tree}").decode().strip() == WORKER_TREE,
         "Worker proof source tree changed.")
    ticket = normalize("Clarify the Studio build section label", "Maintenance",
        "Change the build section label to 'Build review candidate' so reviewers know it is not a release.",
        "Change only the existing BUILD_SECTION string.\nKeep staged patch review and release approval separate.",
        "Approved file studio_app.py only; no provider call or release.")
    requirements_pin = fingerprint(ticket)
    packet = run_studio(plan_root, ticket, langgraph=True)
    intake = intake_receipt(plan_root, packet, requirements_sha256=requirements_pin)
    need(intake["status"] == "ready_for_build_review", "The adapter brief did not pass intake.")
    handoff = build_brief(packet, review_snapshot(plan_root, packet["job_id"]))
    order = repository_order(packet, handoff, (str(pinned), (APP,)))
    order_pin = order["work_order_sha256"]
    child = prepare_builder(pinned, packet, order["work_order"], order_pin, [APP])
    child_pin = child["contract_sha256"]
    request = make_request(pinned, packet, order, child, order_pin, child_pin)
    outbox = root / "worker-ticket-outbox"
    outbox.mkdir(mode=0o700)
    scope = (str(pinned), (APP,))
    first_pin = fingerprint(request)
    need(save_resume(outbox, packet, handoff, scope, order)["request"] == request,
         "Queue changed the first worker request.")
    followup = normalize("Name the human review step explicitly", "Maintenance",
        "After the build label is verified, clarify who reviews a candidate by naming the human review step.",
        "Change only BUILD_SECTION to 'Build candidate for human review'.\nDo not introduce release approval.",
        "Approved file studio_app.py only; independent candidate on the same pinned base; no provider or release.")
    next_packet = run_studio(plan_root, followup, langgraph=True)
    next_brief = build_brief(next_packet, review_snapshot(plan_root, next_packet["job_id"]))
    next_order = repository_order(next_packet, next_brief, scope)
    next_request = save_resume(outbox, next_packet, next_brief, scope, next_order,
                               depends_on=first_pin)["request"]
    next_pin = fingerprint(next_request)
    next_order_pin = next_order["work_order_sha256"]
    next_child = prepare_builder(pinned, next_packet, next_order["work_order"], next_order_pin, [APP])
    next_child_pin = next_child["contract_sha256"]
    label = "Build candidate for human review"
    next_edit = {"path": APP, "name": "BUILD_SECTION", "previous": "Build candidate", "replacement": label}
    next_args = (outbox, pinned, next_packet, next_order, next_child, next_order_pin, next_child_pin,
                 next_request, next_edit)

    def assert_worker_blocked():
        try:
            run_literal_worker(*next_args, queue_required=True)
        except QueueBlocked:
            need(not (outbox / ("worker-" + next_pin + ".json")).exists(), "Blocked worker wrote a draft.")
            return
        raise RuntimeError("Dependent worker started without verified QA.")

    def assert_blocked():
        # Read from disk without any active session; manual digest must not bypass the gate.
        entries, invalid = list_work_queue(outbox, scope)
        need(not invalid and {e["request_sha256"]: e["status"] for e in entries}[next_pin] == "blocked",
             "Dependent ticket did not remain blocked in a fresh queue read.")
        try:
            read_resume(outbox, scope, next_pin)
        except QueueBlocked:
            return
        raise RuntimeError("Dependent ticket was resumed without verified QA.")

    assert_blocked()
    assert_worker_blocked()
    edit = {"path": APP, "name": "BUILD_SECTION", "previous": "Build candidate",
            "replacement": "Build review candidate"}
    publish_pickup(outbox, pinned, packet, order, child, order_pin, child_pin, request)
    adapter_args = (outbox, pinned, scope, first_pin)
    assignment = prepare_assignment(*adapter_args, LITERAL, edit=edit)
    assignment_pin = fingerprint(assignment)
    authored = deliver_assignment(*adapter_args, assignment, assignment_pin, edit=edit)
    replayed = deliver_assignment(*adapter_args, assignment, assignment_pin, edit=edit)
    need(authored["status"] == "queued_unapproved" and authored["patch_sha256"] == WORKER_PATCH
         and authored["route"] == LITERAL and not authored["reused"]
         and not authored["staging_authorized"] and not authored["release_authorized"]
         and not authored["provider_called"] and replayed == {**authored, "reused": True},
         "Offline worker output or idempotence does not match the original proof.")
    try:
        read_queued_response(outbox, pinned, request, "0" * 64)
    except (OSError, ValueError):
        pass
    else:
        raise RuntimeError("Unapproved worker response was read.")
    # The CI proof supplies the exact operator pin in a disposable fixture only.
    response_pin = authored["response_sha256"]
    response = read_queued_response(outbox, pinned, request, response_pin)
    stage_args = (pinned, root / "worker-ticket-jobs", packet, order, child, order_pin,
                  child_pin, request, response, response_pin)
    staged = stage_response(*stage_args, langgraph=True)
    repeated = stage_response(*stage_args, langgraph=False)
    record = staged["review_record"]
    need(record["receipt"]["candidate_sha256"] == WORKER_CANDIDATE
         and record["receipt"]["patch_sha256"] == WORKER_PATCH
         and repeated["reused"] and repeated["review_record"] == record
         and not staged["quality"]["blocks_qa"] and not git(pinned, "status", "--porcelain"),
         "Worker candidate did not match its original bytes, evidence or scoped source.")
    observed = {r["role"]: {"skill": r["skill"], "output_sha256": r["output_sha256"]}
                for r in staged["team"]["steps"]}
    observed.update({r["role"]: {"skill": r["skill"], "output_sha256": fingerprint(r)}
                     for r in staged["quality"]["checks"]})
    report = {"status": "qa_not_run", "base_commit": WORKER_BASE, "candidate_sha256": WORKER_CANDIDATE,
              "patch_sha256": WORKER_PATCH, "authoring": authored, "observed_roles": observed,
              "staging_pin_simulated_in_disposable_fixture": True, "release_authorized": False}
    assert_blocked()  # A real, screened staged patch is still not verified QA.
    report["dependent_queue"] = {"status": "blocked_without_qa", "prerequisite": first_pin,
                                 "dependent": next_pin, "release_authorized": False}
    lineage_args = dict(requirements_pin=requirements_pin, intake=intake, order=order, request=request,
                        assignment=assignment, proposal=authored, response=response, record=record, observed=observed)
    absent = verify_lineage(**lineage_args)
    need(absent["status"] == "blocked" and absent["errors"] == []
         and "docker_qa" in absent["missing"], "Lineage accepted missing Docker evidence or lost its earlier chain.")
    report["single_brief_lineage"] = absent
    if candidate_only:
        return report
    cap = prepare(Path(record["candidate_path"]), packet, record["work_order"], order_pin, image_id, "studio-unit")
    capsule, pin = cap["capsule"], cap["capsule_sha256"]
    run_id = ready_for_qa(record, packet, capsule, pin)
    qa = run_candidate_qa(record, packet, staged, capsule, pin, langgraph=True)
    release = review_handoff(record, packet, staged, capsule, pin, qa, run_id, langgraph=True)
    observed["qa"] = {"skill": qa["qa_skill"], "output_sha256": fingerprint(qa)}
    observed.update({role: {"skill": step["skill"], "output_sha256": fingerprint(step)}
                     for role, step in release["steps"].items()})
    need(qa["test_suite_passed"] is True and qa["candidate_sha256"] == WORKER_CANDIDATE
         and set(ROLES) == observed.keys() and release["status"] == "ready_for_human_review"
         and release["release_authorized"] is False, "Worker case failed the independent QA or release boundary.")
    qa_args = (outbox, scope, request, record, packet, staged, capsule, pin)
    wrong = {**qa, "snapshot_sha256": "0" * 64}
    try:
        save_queue_review(*qa_args, wrong, run_id)
    except ValueError:
        pass
    else:
        raise RuntimeError("Queue trusted a QA result for the wrong snapshot.")
    assert_blocked()
    need(save_queue_review(*qa_args, qa, run_id), "Verified prerequisite evidence was not saved.")
    receipt = outbox / QUEUE_DIRECTORY / queue_review_name(first_pin)
    exact_proof = receipt.read_bytes()
    ticket_row = read_resume(outbox, scope, first_pin)
    queue_proof = queue_review(outbox, scope, first_pin, ticket_row)
    complete = verify_lineage(**lineage_args, qa=qa, review=release, queue_proof=queue_proof)
    wrong_candidate = verify_lineage(**lineage_args, qa={**qa, "candidate_sha256": "0" * 64},
                                     review=release, queue_proof=queue_proof)
    need(complete["status"] == "ready_for_human_review" and complete["release_authorized"] is False
         and wrong_candidate["status"] == "blocked"
         and "qa_does_not_match_candidate" in wrong_candidate["errors"],
         "One-brief lineage did not pass, or passed against another candidate.")
    report["single_brief_lineage"] = complete
    receipt.write_text("{}")
    assert_blocked()
    receipt.write_bytes(exact_proof)
    need(read_resume(outbox, scope, next_pin)["record"]["request"] == next_request,
         "Verified prerequisite did not unlock the exact next request.")
    need(not git(pinned, "status", "--porcelain") and not (outbox / ("worker-" + next_pin + ".json")).exists(),
         "Unlock changed the source or started the next worker.")
    report["dependent_queue"].update(status="unblocked_after_verified_qa", proof_sha256=sha256(exact_proof).hexdigest())

    # Dependencies order work; they do not transfer write authority or apply either patch to source.
    next_authored = run_literal_worker(*next_args, queue_required=True)
    need(run_literal_worker(*next_args, queue_required=True) == {**next_authored, "reused": True}
         and not next_authored["reused"] and not next_authored["staging_authorized"]
         and not next_authored["release_authorized"] and not next_authored["provider_called"],
         "Dependent authoring was not bounded or idempotent.")
    next_response_pin = next_authored["response_sha256"]
    next_response = read_queued_response(outbox, pinned, next_request, next_response_pin)
    original = git(pinned, "show", f"HEAD:{APP}").decode()
    before = 'BUILD_SECTION = "Build candidate"\n'
    need(original.count(before) == 1, "Follow-up baseline changed.")
    expected_patch = diff(APP, original, original.replace(before, f"BUILD_SECTION = {label!r}\n", 1))
    need(next_response["patch"] == expected_patch and next_authored["patch_sha256"] != WORKER_PATCH,
         "Dependent ticket did not author exactly its own scoped patch.")
    next_staged = stage_response(pinned, root / "worker-ticket-jobs", next_packet, next_order, next_child,
                                 next_order_pin, next_child_pin, next_request, next_response, next_response_pin,
                                 langgraph=True)
    next_record = next_staged["review_record"]
    next_candidate = next_record["receipt"]["candidate_sha256"]
    need(next_candidate != WORKER_CANDIDATE
         and next_record["receipt"]["patch_sha256"] == next_authored["patch_sha256"]
         and not next_staged["quality"]["blocks_qa"], "Dependent candidate evidence did not reconcile.")
    next_cap = prepare(Path(next_record["candidate_path"]), next_packet, next_record["work_order"],
                       next_order_pin, image_id, "studio-unit")
    next_capsule, next_cap_pin = next_cap["capsule"], next_cap["capsule_sha256"]
    next_run = ready_for_qa(next_record, next_packet, next_capsule, next_cap_pin)
    next_qa = run_candidate_qa(next_record, next_packet, next_staged, next_capsule, next_cap_pin, langgraph=True)
    next_release = review_handoff(next_record, next_packet, next_staged, next_capsule, next_cap_pin,
                                   next_qa, next_run, langgraph=True)
    next_roles = {r["role"] for r in next_staged["team"]["steps"]}
    next_roles.update(r["role"] for r in next_staged["quality"]["checks"])
    next_roles.update(next_release["steps"])
    next_roles.add("qa")
    need(next_qa["test_suite_passed"] is True and next_qa["candidate_sha256"] == next_candidate
         and next_qa["snapshot_sha256"] != qa["snapshot_sha256"]
         and next_roles == set(ROLES) and next_release["status"] == "ready_for_human_review"
         and next_release["release_authorized"] is False,
         "Dependent candidate did not independently reach human review.")
    need(save_queue_review(outbox, scope, next_request, next_record, next_packet, next_staged,
                           next_capsule, next_cap_pin, next_qa, next_run), "Second queue receipt was not saved.")
    next_receipt = outbox / QUEUE_DIRECTORY / queue_review_name(next_pin)
    need(not git(pinned, "status", "--porcelain"), "The dependent workflow changed the pinned checkout.")
    report["dependent_queue"]["followup"] = {
        "status": next_release["status"], "observed_roles": sorted(next_roles),
        "candidate_sha256": next_candidate, "patch_sha256": next_authored["patch_sha256"],
        "snapshot_sha256": next_qa["snapshot_sha256"], "receipt_sha256": sha256(next_receipt.read_bytes()).hexdigest(),
        "release_authorized": False,
    }
    return {**report, "status": release["status"], "isolated_qa": qa, "release_review": release}


def prove(root, *, image_id, base_image, candidate_only=False):
    head = git(ROOT, "rev-parse", "HEAD").decode().strip()
    source = root / "source"
    git(ROOT, "clone", "--quiet", "--local", "--no-hardlinks", str(ROOT), str(source))
    git(source, "checkout", "--quiet", "--detach", head)
    git(source, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    plan_root = root / "plans"
    local_authoring = prove_local_authoring(root, source, plan_root, image_id, candidate_only=candidate_only)
    maya_handoff = prove_maya_handoff(root, source, plan_root, image_id, candidate_only=candidate_only)
    maya_file = prove_maya_file(root, source, plan_root, image_id, candidate_only=candidate_only)
    maya_expiry = prove_maya_file(root, source, plan_root, image_id, candidate_only=candidate_only, expiry=True)
    worker_ticket = prove_worker_ticket(root, source, plan_root, image_id, candidate_only=candidate_only)
    fields = ("Studio review handoff", "New feature", GOAL, CRITERIA, CONSTRAINTS, DATA_TYPE[0])
    initial = run_studio(plan_root, normalize(*fields), version=VERSION, langgraph=True)
    ready_bad = replay(root, source, initial, patch_for(source, base_image, revised=False), plan_root)
    bad = execute_replay(ready_bad, initial, langgraph=True)
    bad_record = bad["review_record"]
    bad_quality = bad["quality"]
    need(bad_quality["blocks_qa"] and [row["role"] for row in bad_quality["checks"]
        if row["status"] == "failed"] == ["docs"], "Broken source link did not block the candidate alone.")

    need(save_feedback(ready_bad, bad_record, initial, FEEDBACK)
         and not save_feedback(ready_bad, bad_record, initial, FEEDBACK), "Feedback replay was not idempotent.")
    feedback, = read_feedback_records(ready_bad, bad_record, initial)
    feedback_pin = feedback["feedback_sha256"]
    proposed = revision_draft(ready_bad, bad_record, initial, feedback_pin)
    request = prepare_revision_intake(ready_bad, bad_record, initial, feedback_pin, proposed, fields)
    revised = run_studio(plan_root, request, version=REVISION_VERSION, langgraph=True)
    need(revised["job_id"] != initial["job_id"] and proposed["draft"]["execution_authorized"] is False,
         "The revision did not require a fresh scoped job.")
    ready_good = replay(root, source, revised, patch_for(source, base_image, revised=True), plan_root)
    good = execute_replay(ready_good, revised, langgraph=True)
    record, quality = good["review_record"], good["quality"]
    need(not quality["blocks_qa"] and all(row["status"] == "passed" for row in quality["checks"]),
         "Every pre-QA specialist must actually check and pass the revised candidate.")
    need(record["work_order_sha256"] != bad_record["work_order_sha256"]
         and quality["candidate_sha256"] != bad_quality["candidate_sha256"],
         "The revision reused old candidate evidence or authority.")
    same = execute_replay(ready_good, revised, langgraph=True)
    need(same["reused"] and same["review_record"] == record
         and same["dispatch_sha256"] == good["dispatch_sha256"] and not git(source, "status", "--porcelain"),
         "Builder replay staged twice or changed the source checkout.")
    observed = {r["role"]: {"skill": r["skill"], "output_sha256": r["output_sha256"]}
                for r in good["team"]["steps"]}
    observed.update({r["role"]: {"skill": r["skill"], "output_sha256": fingerprint(r)}
                     for r in quality["checks"]})
    report = {"version": "studio-team-dogfood-v1", "base_commit": head, "routing": "langgraph",
              "blocked_candidate_sha256": bad_quality["candidate_sha256"], "blocked_at": "docs",
              "feedback_sha256": feedback_pin, "revision_packet_sha256": fingerprint(revised),
              "builder_receipt_sha256": record["receipt_sha256"], "candidate_sha256": quality["candidate_sha256"],
              "observed_roles": observed, "builder_reused_exact_receipt": True, "release_authorized": False,
              "local_authoring": local_authoring, "maya_handoff": maya_handoff,
              "maya_file_import": maya_file, "maya_request_expiry": maya_expiry,
              "offline_worker_ticket": worker_ticket}
    if candidate_only:
        return {**report, "status": "qa_not_run", "unobserved_roles": sorted(set(ROLES) - observed.keys())}

    # The corrected candidate alone is eligible. A capsule on the broken branch
    # must still be unable to invoke QA even if incorrectly presented to the operator.
    bad_cap = prepare(Path(bad_record["candidate_path"]), initial, bad_record["work_order"],
                      bad_record["work_order_sha256"], image_id, "studio-unit")
    from studio_verification_runner import RunnerError
    try:
        run_candidate_qa(bad_record, initial, bad, bad_cap["capsule"], bad_cap["capsule_sha256"], langgraph=True)
    except RunnerError as exc:
        need(str(exc) == "Candidate checks are missing, changed, or failed.", "QA did not stop at the candidate gate.")
    else:
        raise RuntimeError("The blocked candidate reached QA.")
    approved = prepare(Path(record["candidate_path"]), revised, record["work_order"],
                       record["work_order_sha256"], image_id, "studio-unit")
    capsule, pin = approved["capsule"], approved["capsule_sha256"]
    run_id = ready_for_qa(record, revised, capsule, pin)
    qa = run_candidate_qa(record, revised, good, capsule, pin, langgraph=True)
    release = review_handoff(record, revised, good, capsule, pin, qa, run_id, langgraph=True)
    need(qa["test_suite_passed"] is True and release["status"] == "ready_for_human_review"
         and release["release_authorized"] is False, "The isolated QA result or human release boundary failed.")
    observed["qa"] = {"skill": qa["qa_skill"], "output_sha256": fingerprint(qa)}
    observed.update({role: {"skill": step["skill"], "output_sha256": fingerprint(step)}
                     for role, step in release["steps"].items()})
    need(set(ROLES) == observed.keys() and len(observed) == 15, "The proof is missing a role.")
    return {**report, "status": "ready_for_human_review", "isolated_qa": qa,
            "release_review": release, "unobserved_roles": [], "release_authorized": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id")
    parser.add_argument("--base-image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-only", action="store_true")
    args = parser.parse_args()
    if not args.candidate_only and not args.image_id:
        parser.error("The exact local image identity is required for full independent QA.")
    with TemporaryDirectory(prefix="agents365-team-proof-") as temp:
        result = prove(Path(temp), image_id=args.image_id, base_image=args.base_image,
                       candidate_only=args.candidate_only)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Studio team proof: {len(result['observed_roles'])}/15 observed ({result['status']}); "
          "no release authorized.")
    print("Candidate SHA-256:", result["candidate_sha256"])
    print("Fresh Builder result:", result["local_authoring"]["status"], result["local_authoring"]["candidate_sha256"])
    if result["local_authoring"].get("isolated_qa"):
        print("Fresh Builder QA snapshot:", result["local_authoring"]["isolated_qa"]["snapshot_sha256"])
    maya_file = result["maya_file_import"]
    print(f"Maya file proof: {len(maya_file['observed_roles'])}/15 observed ({maya_file['status']})",
          maya_file["candidate_sha256"], maya_file["patch_sha256"])
    if maya_file.get("isolated_qa"):
        print("Maya file QA snapshot:", maya_file["isolated_qa"]["snapshot_sha256"])
    expiry = result["maya_request_expiry"]
    print(f"Maya expiry proof: {len(expiry['observed_roles'])}/15 observed ({expiry['status']})",
          expiry["candidate_sha256"], expiry["patch_sha256"])
    if expiry.get("isolated_qa"):
        print("Maya expiry QA snapshot:", expiry["isolated_qa"]["snapshot_sha256"])
    worker = result["offline_worker_ticket"]
    print("Studio single-brief lineage:", json.dumps(worker["single_brief_lineage"], sort_keys=True))
    print("Studio dependency queue proof:", worker["dependent_queue"]["status"])
    if followup := worker["dependent_queue"].get("followup"):
        print(f"Studio dependent ticket: {len(followup['observed_roles'])}/15 observed ({followup['status']})",
              followup["candidate_sha256"], followup["patch_sha256"])
        print("Studio dependent QA snapshot:", followup["snapshot_sha256"])
        print("Studio dependent queue receipt:", followup["receipt_sha256"])
    print(f"Offline worker ticket proof: {len(worker['observed_roles'])}/15 observed ({worker['status']})",
          worker["candidate_sha256"], worker["patch_sha256"])
    if worker.get("isolated_qa"):
        print("Offline worker QA snapshot:", worker["isolated_qa"]["snapshot_sha256"])
    print("Maya bridge result:", result["maya_handoff"]["status"], result["maya_handoff"]["patch_sha256"])
    if result["maya_handoff"].get("isolated_qa"):
        print("Maya bridge QA snapshot:", result["maya_handoff"]["isolated_qa"]["snapshot_sha256"])
    print("Evidence file SHA-256:", sha256(args.output.read_bytes()).hexdigest())
    if result.get("isolated_qa"):
        print("Isolated QA snapshot SHA-256:", result["isolated_qa"]["snapshot_sha256"])
        print("Documentation blocked the first candidate. Revision and exact Builder replay verified.")


if __name__ == "__main__":
    main()
