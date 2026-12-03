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
from studio_verification_runner import MIN_STUDIO_TESTS, STUDIO_TESTS, prepare, run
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
        with (repo / PATH).open("x", encoding="utf-8") as marker:
            marker.write('"""Synthetic CI marker; never published or imported."""\n')
        git(repo, "add", "--", PATH)
        capsule = prepare(repo, packet, work["work_order"], work["work_order_sha256"], image_id, "studio-unit")
        result = run(repo, packet, work["work_order"], capsule["capsule"], capsule["capsule_sha256"])
        return {
            "source_commit": head, "synthetic_staged_path": PATH,
            "base_image": base_image, "base_image_id": base_id,
            "dependency_lock_sha256": sha(ROOT / "scripts/studio-ci/requirements.lock"),
            "image_recipe_sha256": sha(ROOT / "scripts/studio-ci/Dockerfile"),
            "required_modules": list(STUDIO_TESTS), "minimum_tests": MIN_STUDIO_TESTS,
            "verification": result, "release_authorized": False,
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
    if not evidence["verification"]["test_suite_passed"]:
        print("Isolated Studio suite did not pass; output digest is in the receipt.", file=sys.stderr)
        return 1
    print(f"Offline Studio suite passed: {len(STUDIO_TESTS)} required modules, at least {MIN_STUDIO_TESTS} tests.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
