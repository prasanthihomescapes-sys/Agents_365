"""Run the fixed Studio test profile against a real Agents_365 snapshot in Docker."""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_builder_handoff import prepare_builder, stage_builder_patch
from studio_review_handoff import review_handoff
from studio_shared_gates import AuditLedger, BOUND_POLICY_VERSION, policy_document
from studio_verification_runner import MIN_STUDIO_TESTS, STUDIO_TESTS, prepare
from studio_work_order import REPOSITORY, draft

PATH = "orchestrator/studio_ci_review_marker.py"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, timeout=20).strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(image_id, base_image, base_id):
    head = git(ROOT, "rev-parse", "HEAD")
    with tempfile.TemporaryDirectory(prefix="agents365-studio-unit-") as temporary:
        root = Path(temporary)
        repo = root / "candidate"
        git(ROOT, "clone", "--quiet", "--local", "--no-hardlinks", str(ROOT), str(repo))
        git(repo, "checkout", "--quiet", "--detach", head)
        git(repo, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
        brief = normalize("Verify the Studio source and test suite", "Maintenance",
                          "Run the approved dependency-bearing suite without networking.",
                          "Run all five Studio test modules\nNo empty, skipped, or failed tests\nStage only the synthetic marker")
        packet = run_studio(root / "planning", brief)
        work = draft(repo, packet, fingerprint(packet), [PATH], 900)
        approved = work["work_order_sha256"]
        child = prepare_builder(repo, packet, work["work_order"], approved, [PATH])
        patch = (f"diff --git a/{PATH} b/{PATH}\nnew file mode 100644\n--- /dev/null\n+++ b/{PATH}\n"
                 '@@ -0,0 +1 @@\n+"""Synthetic CI marker; never published or imported."""\n').encode()
        builder_args = (repo, root / "builder-jobs", packet, work["work_order"], approved,
                        child["contract"], child["contract_sha256"], patch)
        staged = stage_builder_patch(*builder_args)
        replay_staged = stage_builder_patch(*builder_args)
        context = child["contract"]["context"]
        if (set(context["authority"]["allow_paths"]) != {PATH}
                or context["task"]["classification"] != "untrusted_task_data"
                or context["evidence"]["base_source_refs"] != [
                    {"path": PATH, "state": "absent_at_base", "blob_oid": None}]
                or staged["receipt"]["context_sha256"] != child["contract"]["context_sha256"]
                or replay_staged["receipt_sha256"] != staged["receipt_sha256"]
                or replay_staged["reused_staged_candidate"] is not True
                or git(repo, "status", "--porcelain")):
            raise RuntimeError("Builder replay or clean-source boundary did not hold.")
        repo = Path(staged["candidate_path"])
        capsule = prepare(repo, packet, work["work_order"], approved, image_id, "studio-unit")
        if capsule["capsule"]["candidate_sha256"] != staged["receipt"]["candidate_sha256"]:
            raise RuntimeError("The verification capsule does not bind the staged builder artifact.")
        ledger = AuditLedger(root / "review-audit.sqlite")
        try:
            args = (repo, packet, work["work_order"], capsule["capsule"], capsule["capsule_sha256"],
                    fingerprint(policy_document(BOUND_POLICY_VERSION)), ledger)
            handoff = review_handoff(*args)
            replay = review_handoff(*args)
            audit_proof = ledger.verify(handoff["audit"]["audit_chain_sha256"])
        finally:
            ledger.close()
        if (replay["reused_recorded_verification"] is not True or replay["audit"] != handoff["audit"]
                or audit_proof["records"] != 1 or handoff["authorized"] is not False
                or handoff["release_authorized"] is not False):
            raise RuntimeError("Review replay or human authorization boundary did not hold.")
        if handoff["status"] == "ready_for_owner_review":
            checks = handoff["audit"]["receipt"]["checks"]
            if [entry["passed"] for entry in checks] != [True, True, True, False]:
                raise RuntimeError("Bound technical checks or independent human gate did not match.")
        return {
            "source_commit": head, "synthetic_staged_path": PATH,
            "base_image": base_image, "base_image_id": base_id,
            "dependency_lock_sha256": sha(ROOT / "scripts/studio-ci/requirements.lock"),
            "image_recipe_sha256": sha(ROOT / "scripts/studio-ci/Dockerfile"),
            "required_modules": list(STUDIO_TESTS), "minimum_tests": MIN_STUDIO_TESTS,
            "builder_receipt": staged["receipt"], "builder_receipt_sha256": staged["receipt_sha256"],
            "builder_context_version": context["version"],
            "builder_replayed_without_restaging": True,
            "verification": handoff["verification"], "review_handoff": handoff["audit"],
            "review_state": handoff["status"], "replayed_without_rerun": True,
            "audit_proof": audit_proof, "release_authorized": False,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--base-image", required=True)
    parser.add_argument("--base-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    evidence = verify(args.image_id, args.base_image, args.base_id)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    if (evidence["review_state"] != "ready_for_owner_review"
            or not (evidence["verification"] or {}).get("test_suite_passed")):
        print("Isolated Studio suite did not pass; output digest is in the receipt.", file=sys.stderr)
        return 1
    print(f"Offline Studio suite passed: {len(STUDIO_TESTS)} required modules, at least {MIN_STUDIO_TESTS} tests.")
    print("Narrow builder draft staged in a disposable checkout; exact replay did not restage.")
    print("Bound review verified technical evidence and replay; human policy approval remained required.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
