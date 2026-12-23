"""Launch a fixed, offline Studio drafting worker from a saved exact dispatch."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from core import fingerprint
from studio_literal_builder import edit_plan
from studio_maya_inbox import (
    check_queue_request, is_digest, publish_pickup, read_pickup, read_record, store_immutable,
)
from studio_maya_local_worker import author_literal, recover_literal_worker

VERSION = "studio-local-worker-dispatch-v1"
ENTRY = Path(__file__).resolve()


def dispatch_name(pin):
    if not is_digest(pin):
        raise ValueError("An exact request digest is required.")
    return f"dispatch-{pin}.json"


def scope_for(repo, request):
    return str(Path(repo).resolve()), tuple(request["context"]["authority"]["allow_paths"])


def envelope(request, edit):
    return {"version": VERSION, "request_sha256": fingerprint(request),
            "plan": edit_plan(edit, {"context": request["context"]}), "release_authorized": False}


def queue_dispatch(outbox, repo, packet, order, child, order_pin, child_pin, request, edit):
    body = envelope(request, edit)
    pin = body["request_sha256"]
    check_queue_request(outbox, scope_for(repo, request), pin, required=True)
    publish_pickup(outbox, repo, packet, order, child, order_pin, child_pin, request)
    approved = fingerprint(body)
    store_immutable(outbox, repo, dispatch_name(pin), {"dispatch": body, "dispatch_sha256": approved})
    return pin, approved


def execute_dispatch(outbox, repo, request_pin, approved):
    if not is_digest(approved):
        raise ValueError("An exact dispatch digest is required.")
    request = read_pickup(outbox, repo, request_pin)
    check_queue_request(outbox, scope_for(repo, request), request_pin, required=True)
    record = read_record(outbox, repo, dispatch_name(request_pin))
    body = envelope(request, record["dispatch"]["plan"]["edit"])
    if fingerprint(body) != approved or record != {"dispatch": body, "dispatch_sha256": approved}:
        raise ValueError("Saved edit does not match the approved dispatch.")
    return author_literal(outbox, repo, request, body["plan"]["edit"])


def launch_dispatch(outbox, repo, packet, order, child, order_pin, child_pin, request, edit):
    pin, digest = queue_dispatch(outbox, repo, packet, order, child, order_pin, child_pin, request, edit)
    args = [sys.executable, str(ENTRY), "--repo", str(Path(repo).resolve()),
            "--outbox", str(Path(outbox).resolve()), "--request-sha256", pin, "--dispatch-sha256", digest]
    env = {"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1", "LANGSMITH_TRACING": "false"}
    try:
        process = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                                 timeout=25, text=True, env=env, cwd=ENTRY.parent)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("Local dispatch did not return a verified outcome.") from None
    result = json.loads(process.stdout)
    recovery = recover_literal_worker(outbox, repo, request)
    if type(result.get("reused")) is not bool or recovery != {**result, "reused": True}:
        raise ValueError("Worker output does not match the saved draft.")
    return {**result, "dispatch_sha256": digest, "execution": "local_subprocess"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--outbox", type=Path, required=True)
    parser.add_argument("--request-sha256", required=True)
    parser.add_argument("--dispatch-sha256", required=True)
    args = parser.parse_args()
    try:
        outcome = execute_dispatch(args.outbox, args.repo, args.request_sha256, args.dispatch_sha256)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError):
        parser.exit(1, "Local dispatch blocked: check the exact approvals, checkout, and prerequisites.\n")
    print(json.dumps(outcome))


if __name__ == "__main__":
    main()
