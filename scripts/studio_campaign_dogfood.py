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
        need("Ran 4 tests" in tests.stderr, "Expected packaged QC tests were not observed.")

        def invoke(filename, code):
            run = subprocess.run([*cmd, "agent.py", filename], cwd=root, capture_output=True,
                                 text=True, timeout=30)
            need(run.returncode == code, f"Unexpected packaged CLI outcome for {filename}.")
            return json.loads(run.stdout)

        success = invoke("example.json", 0)
        need(success["status"] == "ready_for_human_review" and success["scope"] == scope
             and [x["role"] for x in success["role_receipts"]] == [*STEPS, *STEPS[1:]]
             and [r["status"] for r in success["review_history"]] == ["request_repair", "ready_for_human_review"]
             and [r["section"] for r in success["draft"]] == list(sections)
             and success["source_reads"] == 1 and success["release_authorized"] is False,
             "Application role sequence, bounded repair, evidence, or release boundary did not verify.")
        missing = json.loads((root / "example.json").read_bytes())
        missing["records"].pop()
        (root / "missing.json").write_text(json.dumps(missing))
        blocked = invoke("missing.json", 1)
        need(blocked["status"] == "blocked_missing_evidence" and blocked["missing_sections"] == [sections[-1]]
             and blocked["draft"] is None, "Missing evidence was treated as a draft.")
        missing["records"][0]["scope"]["tenant"] = "outside-scope"
        (root / "wrong-scope.json").write_text(json.dumps(missing))
        refused = invoke("wrong-scope.json", 2)
        need(refused["status"] == "blocked_invalid_scope_or_input" and refused["draft"] is None,
             "Cross-tenant snapshot did not stop.")
    report = {"version": "studio-campaign-dogfood@1", "source_commit": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip(),
        "package_sha256": sha256(bundle).hexdigest(), "planning_receipt": build["review_packet_sha256"],
        "verified_planning_roles": len(build["roles"]), "application_roles": list(STEPS),
        "packaged_unit_tests": 4, "workflow": success, "missing_evidence": blocked["status"],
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
