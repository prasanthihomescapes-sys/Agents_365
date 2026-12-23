"""Run the local Studio pilot, then package the exact artifacts offered by its UI."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))
from core import fingerprint
from engineering_roles import ROLES
from studio_packages.archive import doc, zip_bytes
from studio_packages.campaign_workbench import FEEDBACK, RESUMED, RUN
from studio_packages.recipes.campaign_evidence import digest
from studio_packages.recipes.campaign_team import RECIPE, STEPS

VERSION = "studio-local-operator-pilot@1"
SCOPE = {"tenant": "fictional-pilot", "campaign": "community-event"}
REPOSITORY = "example/campaign-team"
SECTIONS = ["audience", "objective", "offer", "measure"]


def pin(raw):
    return sha256(raw).hexdigest()


def need(condition, label):
    if not condition:
        raise RuntimeError(f"Operator pilot failed: {label}")


def upload(raw):
    return SimpleNamespace(size=len(raw), getvalue=lambda: raw)


def source_commit():
    # A committed SHA alone does not identify code running from a dirty checkout.
    state = subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=all"], cwd=ROOT)
    need(not state, "use a clean checkout and put output files outside it")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def rehearse():
    commit = source_commit()
    durations, verified, refused, downloads = {}, [], [], {}
    started = perf_counter()
    last = started

    def checkpoint(label):
        nonlocal last
        now = perf_counter()
        durations[label] = round((now - last) * 1000)
        last = now
        verified.append(label)

    original_download = st.download_button

    def capture(label, data, *args, **kwargs):
        if label in ("Download campaign brief", "Save review for another session",
                     "Download campaign feedback receipt"):
            downloads[label] = data
        return original_download(label, data, *args, **kwargs)

    with patch.object(st, "download_button", side_effect=capture), \
         patch("studio_packages.campaign_workbench._local_upload_enabled", return_value=True), \
         patch("studio_packages.campaign_workbench.st.file_uploader") as uploader:
        first = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=40).run()
        first.radio(key="studio_workflow").set_value("Build an agent").run()
        first.selectbox[0].set_value(RECIPE).run()
        for field, value in zip(first.text_input, ("Fictional community event brief", "Local pilot reviewer",
                                                   REPOSITORY, SCOPE["tenant"], SCOPE["campaign"])):
            field.set_value(value)
        first.multiselect[0].select("measure")
        first.button[0].click().run()
        need(not first.exception, "short form intake and package build")
        package = first.session_state["studio_agent_package_file"]
        with ZipFile(BytesIO(package)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            planning = json.loads(archive.read("build_receipt.json"))
            need(len(archive.namelist()) == len(set(archive.namelist())) and manifest["files"] == {
                name: pin(archive.read(name)) for name in archive.namelist() if name != "manifest.json"
            }, "agent package manifest")
            need(planning["roles"] == list(ROLES) and planning["publication_authorized"] is False
                 and planning["application_contract_sha256"] == fingerprint({
                     "application_scope": SCOPE, "required_sections": SECTIONS
                 }), "all 15 roles and exact intake scope")
            source = archive.read("example.csv")
        checkpoint("intake_and_15_role_build")

        uploader.return_value = upload(source)
        first.radio(key="studio_campaign_format").set_value("csv").run()
        first.radio(key="studio_campaign_mode").set_value("Upload a file").run()
        first.button(key="studio_campaign_prepare").click().run()
        need(not first.exception and RUN in first.session_state, "prepare cited brief")
        report = first.session_state[RUN][1]
        brief = downloads["Download campaign brief"]
        envelope = downloads["Save review for another session"]
        need(report["scope"] == SCOPE and report["source_adapter"] == "campaign.csv@1"
             and report["input_sha256"] == pin(source) and json.loads(brief) == report
             and [row["section"] for row in report["draft"]] == SECTIONS
             and [row["role"] for row in report["role_receipts"]] == [*STEPS, *STEPS[1:]]
             and [decision["status"] for decision in report["review_history"]] ==
             ["request_repair", "ready_for_human_review"]
             and report["source_reads"] == 1 and report["release_authorized"] is False
             and report["execution_authorized"] is False, "three-agent repair and portable draft")
        checkpoint("scoped_csv_to_review_file")

        # A newly instantiated session must not use agent build state or prior feedback.
        uploader.return_value = upload(envelope)
        with patch("studio_packages.service.plan_package", side_effect=AssertionError("rebuild forbidden")):
            second = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=40).run()
            second.radio(key="studio_workflow").set_value("Reopen Campaign Review").run()
            second.text_input(key="studio_campaign_resume_pin").set_value(pin(envelope)).run()
            second.button(key="studio_campaign_reopen").click().run()
        need(not second.exception and "studio_agent_package_file" not in second.session_state
             and FEEDBACK not in second.session_state and second.session_state[RESUMED][1].report == report
             and downloads["Download campaign brief"] == brief, "fresh session exact review without a rebuild")
        checkpoint("fresh_session_reopened_exact_draft")

        second.text_input(key="studio_campaign_reviewer").set_value("Fictional pilot reviewer")
        second.selectbox(key="studio_campaign_decision").set_value("request_changes")
        second.text_input(key="studio_campaign_reason").set_value("Confirm the fictional offer before further review.")
        second.run().button(key="studio_campaign_record").click().run()
        feedback = downloads["Download campaign feedback receipt"]
        receipt = json.loads(feedback)
        need(not second.exception and receipt["status"] == "feedback_recorded"
             and receipt["reviewer_identity"] == "self_declared_not_verified"
             and receipt["report_sha256"] == pin(brief) and receipt["input_sha256"] == pin(source)
             and receipt["release_authorized"] is False and receipt["execution_authorized"] is False
             and digest({k: v for k, v in receipt.items() if k != "feedback_sha256"}) == receipt["feedback_sha256"],
             "exact unsigned receipt without approval")
        checkpoint("second_session_feedback")

        second.text_input(key="studio_campaign_resume_pin").set_value("0" * 64).run()
        second.button(key="studio_campaign_reopen").click().run()
        need(not second.exception and RESUMED not in second.session_state and FEEDBACK not in second.session_state
             and bool(second.error), "wrong digest refused and stale feedback cleared")
        refused.append("wrong_retained_digest")
        modified = json.loads(envelope)
        marker = "fictional-audience"
        need(marker in modified["source_utf8"], "known evidence row for mutation")
        modified["source_utf8"] = modified["source_utf8"].replace(marker, "revised-audience", 1)
        changed = doc(modified)
        uploader.return_value = upload(changed)
        second.text_input(key="studio_campaign_resume_pin").set_value(pin(changed)).run()
        second.button(key="studio_campaign_reopen").click().run()
        need(not second.exception and RESUMED not in second.session_state and FEEDBACK not in second.session_state
             and bool(second.error), "changed source refused even with a fresh digest")
        refused.append("mutated_source_rehashed")
        uploader.return_value = upload(source.replace(b"fictional-pilot", b"outside-pilot"))
        first.run().button(key="studio_campaign_prepare").click().run()
        need(not first.exception and RUN not in first.session_state and bool(first.error), "foreign scope refused")
        refused.append("cross_tenant_input")
        checkpoint("three_failed_inputs_rejected")

    payloads = {"README.md": (ROOT / "docs/STUDIO_OPERATOR_PILOT.md").read_bytes(), "campaign-agent.zip": package,
                "campaign-source.csv": source, "campaign-brief.json": brief, "campaign-review-session.json": envelope,
                "review-sha256.txt": (pin(envelope) + "\n").encode(), "campaign-feedback.json": feedback}
    need(source_commit() == commit, "checkout changed during pilot")
    report = {"version": VERSION, "status": "scripted_pilot_passed", "source_commit": commit,
              "scope": SCOPE, "verified_checkpoints": verified, "rejected_cases": refused, "sessions": 2,
              "planning_roles_verified": len(ROLES), "application_roles": list(STEPS), "review_repairs": 1,
              "phase_ms": durations, "elapsed_ms": round((perf_counter() - started) * 1000),
              "manual_file_edits": 0, "mode": "streamlit_apptest_with_simulated_file_upload",
              "manual_operator_verified": False, "execution_authorized": False, "release_authorized": False,
              "review_sha256": pin(envelope), "report_sha256": pin(brief), "feedback_receipt_sha256": receipt["feedback_sha256"],
              "files": {name: pin(data) for name, data in payloads.items()}}
    payloads["acceptance.json"] = doc(report)
    return report, zip_bytes(payloads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    if args.output.resolve() == args.bundle.resolve() or args.output.exists() or args.bundle.exists():
        parser.error("Choose two distinct new output paths.")
    report, bundle = rehearse()
    with args.bundle.open("xb") as target:
        target.write(bundle)
    with args.output.open("xb") as target:
        target.write(doc(report))
    print("Studio operator pilot proof:", json.dumps({"bundle_sha256": pin(bundle), **report}, sort_keys=True))


if __name__ == "__main__":
    main()
