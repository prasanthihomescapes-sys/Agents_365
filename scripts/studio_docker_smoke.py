"""Exercise the actual Studio runner on a disposable synthetic Git repository."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))

from core import fingerprint
from engineering_roles import normalize
from engineering_studio import run_studio
from studio_verification_runner import RunnerError, prepare, run
from studio_work_order import REPOSITORY, draft

PATH = "orchestrator/synthetic_math.py"
SENTINEL = "AGENTS365_SMOKE_SENTINEL"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10)


def smoke(image):
    with tempfile.TemporaryDirectory(prefix="agents365-docker-smoke-") as temporary:
        root = Path(temporary)
        repo = root / "candidate"
        (repo / "orchestrator").mkdir(parents=True)
        git(repo, "init", "-q")
        git(repo, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")
        (repo / PATH).write_text("result = 1\n")
        git(repo, "add", "--", PATH)
        git(repo, "-c", "user.name=Studio CI", "-c", "user.email=studio-ci@example.invalid",
            "-c", "core.hooksPath=/dev/null", "commit", "-qm", "synthetic sandbox fixture")
        request = normalize("Verify a synthetic patch", "Maintenance",
                            "Exercise a pinned verification capsule in a real disposable container.",
                            "Container is isolated from host resources\nInvalid syntax fails")
        packet = run_studio(root / "studio", request)
        work = draft(repo, packet, fingerprint(packet), [PATH], 600)

        def stage(value):
            (repo / PATH).write_text(value)
            git(repo, "add", "--", PATH)

        def freeze(profile):
            return prepare(repo, packet, work["work_order"], work["work_order_sha256"], image, profile)

        def observe(capsule):
            return run(repo, packet, work["work_order"], capsule["capsule"], capsule["capsule_sha256"])

        stage("result = 2\n")
        old = os.environ.get(SENTINEL)
        os.environ[SENTINEL] = "synthetic value; not a credential"
        try:
            boundary = observe(freeze("boundary-smoke"))
            require(boundary["status"] == "verification_passed", "Container boundary probe did not pass.")
        finally:
            if old is None:
                os.environ.pop(SENTINEL, None)
            else:
                os.environ[SENTINEL] = old
        approved = freeze("syntax")
        valid = observe(approved)
        require(valid["status"] == "verification_passed", "Valid candidate did not compile.")
        stage("result = (\n")
        try:
            observe(approved)
        except RunnerError as exc:
            require("changed after approval" in str(exc), "Unexpected stale-capsule rejection.")
        else:
            raise RuntimeError("A changed candidate reused stale approval.")
        invalid = observe(freeze("syntax"))
        require(invalid["status"] == "verification_failed", "Invalid candidate did not fail.")
        return {"status": "real_container_smoke_passed", "boundary": boundary, "valid_syntax": valid,
                "changed_candidate_rejected": True, "invalid_syntax": invalid, "release_authorized": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = smoke(args.image_id)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Real Docker smoke passed: boundary, valid syntax, stale approval, invalid syntax.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
