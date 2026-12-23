"""Build a runnable campaign team through Studio, then test the extracted ZIP."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))
from core import fingerprint
from studio_packages.recipes.campaign_csv import example as csv_example
from studio_packages.recipes.campaign_team import RECIPE, STEPS
from studio_packages.service import export_package


def need(condition, label):
    if not condition:
        raise RuntimeError(label)


def prove():
    sections = ("audience", "objective", "blockers", "measure")
    scope = {"tenant": "fictional-demo", "campaign": "spring-event"}
    repo = "example/campaign-team"
    bundle = export_package("Campaign brief team", "Fictional marketing operators", repo, RECIPE,
                            application=(scope["tenant"], scope["campaign"], sections))
    with TemporaryDirectory(prefix="studio-campaign-proof-") as directory, ZipFile(BytesIO(bundle)) as archive:
        entries = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        need(len(entries) == len(set(entries)) and manifest["files"] == {
            x: sha256(archive.read(x)).hexdigest() for x in entries if x != "manifest.json"
        }, "Package bytes do not match their manifest.")
        archive.extractall(directory)
        root = Path(directory)
        build = json.loads((root / "build_receipt.json").read_bytes())
        need(build["application_contract_sha256"] ==
             fingerprint({"application_scope": scope, "required_sections": list(sections)})
             and build["publication_authorized"] is False and len(build["roles"]) == 15,
             "The exported scope does not match the Studio planning receipt.")
        cmd = [sys.executable, "-E", "-s"]
        tests = subprocess.run([*cmd, "-m", "unittest", "-v"], cwd=root, capture_output=True,
                               text=True, check=True, timeout=30)
        need("Ran 10 tests" in tests.stderr, "Expected packaged QC tests were not observed.")

        def invoke(filename, code, *options, report_path=None):
            run = subprocess.run([*cmd, "agent.py", filename, *options], cwd=root, capture_output=True,
                                 text=True, timeout=30)
            need(run.returncode == code, f"Unexpected packaged CLI outcome for {filename}.")
            if report_path is not None:
                report_path.write_bytes(run.stdout.encode("utf-8"))
            return json.loads(run.stdout)

        success = invoke("example.json", 0)
        need(success["status"] == "ready_for_human_review" and success["scope"] == scope
             and [x["role"] for x in success["role_receipts"]] == [*STEPS, *STEPS[1:]]
             and [r["status"] for r in success["review_history"]] == ["request_repair", "ready_for_human_review"]
             and [r["section"] for r in success["draft"]] == list(sections)
             and success["source_reads"] == 1 and success["release_authorized"] is False,
             "Application role sequence, bounded repair, evidence, or release boundary did not verify.")
        report_path = root / "reviewed.json"
        csv_source = invoke("example.csv", 0, "--source-format", "csv", report_path=report_path)
        review_pin = sha256(report_path.read_bytes()).hexdigest()
        feedback_cmd = [*cmd, "decision.py", "--input", "example.csv", "--source-format", "csv",
                        "--report", report_path.name, "--report-sha256", review_pin, "--reviewer",
                        "Fictional reviewer", "--decision", "request_changes", "--reason", "Clarify the offer."]
        def feedback(expected_code):
            observed = subprocess.run(feedback_cmd, cwd=root, capture_output=True, timeout=30)
            need(observed.returncode == expected_code, "Unexpected human feedback result.")
            return json.loads(observed.stdout)

        receipt = feedback(0)
        need(feedback(0) == receipt and receipt["status"] == "feedback_recorded"
             and receipt["report_sha256"] == review_pin and receipt["input_sha256"] == csv_source["input_sha256"]
             and receipt["workflow_receipt_sha256"] == csv_source["role_receipts"][-1]["receipt_sha256"]
             and receipt["reviewer_identity"] == "self_declared_not_verified"
             and not receipt["execution_authorized"] and not receipt["release_authorized"],
             "Human feedback did not bind the exact draft or replay.")
        report_path.write_bytes(report_path.read_bytes() + b" ")
        feedback_cmd[feedback_cmd.index("--report-sha256") + 1] = sha256(report_path.read_bytes()).hexdigest()
        rejected_feedback = feedback(2)
        need(rejected_feedback == {"status": "feedback_not_recorded", "execution_authorized": False,
                                   "release_authorized": False}, "Edited report produced feedback.")
        csv_sha = sha256((root / "example.csv").read_bytes()).hexdigest()
        need(csv_source["draft"] == success["draft"] and csv_source["scope"] == scope
             and csv_source["source_adapter"] == "campaign.csv@1" and csv_source["input_sha256"] == csv_sha
             and csv_source["review_history"] == success["review_history"]
             and csv_source["source_reads"] == 1 and not csv_source["release_authorized"]
             and not csv_source["execution_authorized"],
             "CSV adapter did not preserve the scoped, cited review contract.")
        missing = json.loads((root / "example.json").read_bytes())
        missing["records"].pop()
        (root / "missing.json").write_text(json.dumps(missing))
        blocked = invoke("missing.json", 1)
        need(blocked["status"] == "blocked_missing_evidence" and blocked["missing_sections"] == [sections[-1]]
             and blocked["draft"] is None, "Missing evidence was treated as a draft.")
        (root / "missing.csv").write_bytes(csv_example(missing))
        csv_missing = invoke("missing.csv", 1, "--source-format", "csv")
        need(csv_missing["missing_sections"] == blocked["missing_sections"] and csv_missing["draft"] is None,
             "CSV did not retain the explicit missing-evidence outcome.")
        missing["records"][0]["scope"]["tenant"] = "outside-scope"
        (root / "wrong-scope.json").write_text(json.dumps(missing))
        refused = invoke("wrong-scope.json", 2)
        need(refused["status"] == "blocked_invalid_scope_or_input" and refused["draft"] is None,
             "Cross-tenant snapshot did not stop.")
        (root / "wrong-scope.csv").write_bytes(csv_example(missing))
        csv_refused = invoke("wrong-scope.csv", 2, "--source-format", "csv")
        need(csv_refused["status"] == refused["status"] and csv_refused["draft"] is None,
             "CSV adapter accepted cross-tenant evidence.")
    report = {"version": "studio-campaign-dogfood@3", "source_commit": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip(),
        "package_sha256": sha256(bundle).hexdigest(), "planning_receipt": build["review_packet_sha256"],
        "verified_planning_roles": len(build["roles"]), "application_roles": list(STEPS),
        "packaged_unit_tests": 10,
        "human_feedback": {"status": receipt["status"], "receipt_sha256": receipt["feedback_sha256"],
                           "reviewed_report_sha256": review_pin, "same_feedback_replayed": True,
                           "edited_report": rejected_feedback["status"], "release_authorized": False},
         "csv": {"adapter": csv_source["source_adapter"],
        "input_sha256": csv_sha, "same_cited_draft": True, "missing": csv_missing["status"],
        "wrong_scope": csv_refused["status"]}, "workflow": success, "missing_evidence": blocked["status"],
        "wrong_scope": refused["status"], "release_authorized": False}
    return report, bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle", type=Path, help="Optional tested Studio ZIP output")
    args = parser.parse_args()
    report, bundle = prove()
    if args.bundle:
        with args.bundle.open("xb") as file:
            file.write(bundle)
    with args.output.open("x") as file:
        json.dump(report, file, indent=2, sort_keys=True)
    print("Campaign team proof:", json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
