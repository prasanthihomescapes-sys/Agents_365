"""Draft and verify a local-only Studio patch scope against an operator-pinned digest."""
import argparse
import hmac
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from core import fingerprint
from studio_packet_verify import InvalidPacket, is_digest, load_packet, verify_packet

REPOSITORY = "prasanthihomescapes-sys/Agents_365"
REPOSITORY_URLS = {
    f"https://github.com/{REPOSITORY}", f"https://github.com/{REPOSITORY}.git",
    f"git@github.com:{REPOSITORY}.git", f"ssh://git@github.com/{REPOSITORY}.git",
}
VERSION = "studio-work-order-v1"
MAX_TTL = 3600
MAX_PATHS = 24
HEX40 = re.compile(r"[0-9a-f]{40}")
FILE_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,100}")
ORDER_FIELDS = {
    "version", "repository", "base_commit", "base_tree", "packet_sha256", "job_id",
    "allow_paths", "created_at", "expires_at", "purpose",
}


class WorkOrderError(ValueError):
    """Operator-safe rejection; no raw git or artifact contents."""


def require(condition, message):
    if not condition:
        raise WorkOrderError(message)


def is_oid(value):
    return isinstance(value, str) and HEX40.fullmatch(value) is not None


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    try:
        result = subprocess.run(
            ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(repo), *args], env=env, capture_output=True,
            timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise WorkOrderError("Local Git metadata could not be read.") from None
    return result.stdout


def snapshot(repo):
    root = git(repo, "rev-parse", "--show-toplevel").decode().rstrip("\n")
    require(Path(root).resolve() == Path(repo).resolve(), "Select the root of the approved checkout.")
    remote = git(repo, "config", "--local", "--get", "remote.origin.url").decode().strip()
    require(remote in REPOSITORY_URLS, "Checkout origin does not match the allowed repository.")
    head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    tree = git(repo, "rev-parse", "--verify", f"{head}^{{tree}}").decode().strip()
    require(is_oid(head) and is_oid(tree), "Invalid Git object IDs.")
    return {"base_commit": head, "base_tree": tree}


def allowed(paths):
    require(isinstance(paths, list) and 1 <= len(paths) <= MAX_PATHS, "Set a bounded exact file list.")
    for path in paths:
        require(isinstance(path, str) and len(path) <= 240, "Invalid file path.")
        parts = path.split("/")
        require(all(FILE_PART.fullmatch(part) for part in parts)
                and (path == "studio_app.py" or (len(parts) >= 2 and parts[0] in ("orchestrator", "docs"))),
                "Only exact non-hidden Studio code or docs paths are allowed.")
        require(not path.lower().endswith((".pem", ".key", ".p12", ".pfx", ".sqlite", ".db")),
                "Credential and database files are not allowed.")
    require(len(set(paths)) == len(paths), "Duplicate approved file path.")
    return sorted(paths)


def packet_proof(packet, expected):
    require(is_digest(expected), "A trusted packet digest is required.")
    proof = verify_packet(packet, expected)
    require(not proof["fixture_verified"], "Use a custom planning packet, not the synthetic fixture.")
    return proof


def draft(repo, packet, expected_packet, paths, ttl, now=None):
    packet_proof(packet, expected_packet)
    paths = allowed(paths)
    require(type(ttl) is int and 1 <= ttl <= MAX_TTL, "Work orders must expire within 60 minutes.")
    base = snapshot(repo)
    require(not status(repo), "Draft from a clean checkout.")
    require(snapshot(repo) == base, "Checkout changed while drafting the order.")
    created = int(time.time()) if now is None else now
    order = {
        "version": VERSION, "repository": REPOSITORY, **base, "packet_sha256": expected_packet,
        "job_id": packet["job_id"], "allow_paths": paths, "created_at": created,
        "expires_at": created + ttl, "purpose": "local_staged_patch_scope_only",
    }
    return {"status": "draft_requires_operator_digest", "work_order": order,
            "work_order_sha256": fingerprint(order), "release_authorized": False}


def status(repo):
    return git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all",
               "--no-renames", "--ignore-submodules=none")


def read_candidate(repo, base_commit):
    raw = git(repo, "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff", "--no-textconv", "-z",
              base_commit, "--")
    rows = raw.split(b"\0")
    require(rows[-1] == b"" and 2 <= len(rows) - 1 <= 2 * MAX_PATHS
            and (len(rows) - 1) % 2 == 0, "No staged patch or staged file limit exceeded.")
    observed = []
    for i in range(0, len(rows) - 1, 2):
        metadata, path = rows[i].decode("ascii").split(), rows[i + 1].decode("ascii")
        require(len(metadata) == 5 and metadata[0].startswith(":"), "Invalid staged Git metadata.")
        old_mode, mode, before, after, change = metadata
        require(mode == "100644" and is_oid(before) and is_oid(after) and after != "0" * 40,
                "The patch must contain non-executable regular files.")
        require((change == "A" and old_mode == ":000000" and before == "0" * 40)
                or (change == "M" and old_mode == ":100644" and before != "0" * 40),
                "Only regular file additions and modifications are allowed.")
        observed.append({"path": path, "change": change, "before_blob": before, "after_blob": after})
    return sorted(observed, key=lambda row: row["path"])


def check(repo, packet, order, approved_order, now=None):
    require(is_digest(approved_order), "A separately retained operator-approved work-order digest is required.")
    require(isinstance(order, dict) and set(order) == ORDER_FIELDS, "Invalid work-order fields.")
    digest = fingerprint(order)
    require(hmac.compare_digest(digest, approved_order), "Operator-approved work-order digest does not match.")
    require(order["version"] == VERSION and order["repository"] == REPOSITORY
            and order["purpose"] == "local_staged_patch_scope_only", "Unsupported work order.")
    start, end = order["created_at"], order["expires_at"]
    current = int(time.time()) if now is None else now
    require(type(start) is int and type(end) is int and 0 < end - start <= MAX_TTL
            and start <= current < end, "Work order is not active or has expired.")
    packet_proof(packet, order["packet_sha256"])
    require(packet["job_id"] == order["job_id"], "Work order does not match the planning job.")
    paths = allowed(order["allow_paths"])
    require(order["allow_paths"] == paths, "Approved file list is not canonical.")
    expected_base = {key: order[key] for key in ("base_commit", "base_tree")}
    require(snapshot(repo) == expected_base, "Checkout commit or tree does not match the work order.")
    observed = read_candidate(repo, order["base_commit"])
    observed_paths = allowed([row["path"] for row in observed])
    require(set(observed_paths) <= set(paths), "Staged patch touches a file outside the approved scope.")
    clean_index_status = sorted(
        (row["change"] + "  " + row["path"]).encode("ascii") for row in observed
    )
    current_status = status(repo).split(b"\0")
    require(sorted(current_status[:-1]) == clean_index_status and current_status[-1] == b"",
            "Checkout contains unstaged, untracked, or unexpected work.")
    require(read_candidate(repo, order["base_commit"]) == observed and snapshot(repo) == expected_base
            and status(repo).split(b"\0") == current_status, "Checkout changed during verification.")
    return {"status": "staged_scope_matches_for_review", "work_order_sha256": digest,
            "repository": REPOSITORY, **expected_base, "observed": observed,
            "candidate_sha256": fingerprint([expected_base, observed]),
            "tests_ran": False, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("draft")
    prepare.add_argument("packet", type=Path)
    prepare.add_argument("--repo", type=Path, required=True)
    prepare.add_argument("--packet-digest", required=True)
    prepare.add_argument("--allow-path", action="append", required=True)
    prepare.add_argument("--ttl", type=int, default=1800)
    review = commands.add_parser("check")
    review.add_argument("packet", type=Path)
    review.add_argument("order", type=Path, help="JSON saved from draft")
    review.add_argument("--repo", type=Path, required=True)
    review.add_argument("--approved-order-digest", required=True)
    options = parser.parse_args(argv)
    try:
        packet = load_packet(options.packet)
        if options.command == "draft":
            result = draft(options.repo, packet, options.packet_digest, options.allow_path, options.ttl)
        else:
            envelope = load_packet(options.order)
            require(isinstance(envelope, dict), "Invalid order envelope.")
            order = envelope.get("work_order")
            result = check(options.repo, packet, order, options.approved_order_digest)
    except (InvalidPacket, WorkOrderError) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        print("Rejected: unreadable work-order input or Git metadata.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
