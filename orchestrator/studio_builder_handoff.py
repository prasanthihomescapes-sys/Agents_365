"""Draft-only Studio delegation and controller-owned staging in a disposable checkout."""
import argparse
import hashlib
import hmac
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from core import fingerprint
from studio_builder_context import ContextError, project
from studio_packet_verify import InvalidPacket, is_digest, load_packet
from studio_work_order import REPOSITORY, WorkOrderError, allowed, check, draft

VERSION = "studio-builder-handoff-v2"
MAX_PATCH = 256 * 1024


class BuilderError(ValueError):
    """A safe operator error with no untrusted Git text."""


def require(condition, message):
    if not condition:
        raise BuilderError(message)


def prepare_builder(repo, packet, order, approved_order_digest, paths):
    require(isinstance(order, dict) and is_digest(approved_order_digest)
            and hmac.compare_digest(fingerprint(order), approved_order_digest),
            "The separately approved work-order digest does not match.")
    start, end = order.get("created_at"), order.get("expires_at")
    require(type(start) is int and type(end) is int and start <= int(time.time()) < end,
            "Builder work order is not active or has expired.")
    expected = draft(repo, packet, order.get("packet_sha256"), order.get("allow_paths"),
                     end - start, now=start)
    require(expected["work_order"] == order, "Work order does not match the trusted source checkout.")
    paths = allowed(paths)
    require(set(paths) <= set(order["allow_paths"]), "Child file scope must be a subset of its parent.")
    context = project(repo, packet, order, paths, MAX_PATCH)
    contract = {
        "version": VERSION, "role": "software_engineer", "context": context,
        "context_sha256": fingerprint(context),
    }
    return {"status": "builder_contract_draft", "contract": contract, "contract_sha256": fingerprint(contract),
            "release_authorized": False}


def bounded_git(repo, *args, patch=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    try:
        r = subprocess.run(["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
                            "-C", str(repo), *args],
                           input=patch, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, check=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise BuilderError("Local Git rejected the patch or checkout operation.") from None
    return r.stdout


def touched_paths(repo, patch):
    require(type(patch) is bytes and 0 < len(patch) <= MAX_PATCH and b"\0" not in patch,
            "Provide one bounded text patch.")
    try:
        patch.decode("utf-8")
    except UnicodeError:
        raise BuilderError("Patch is not valid UTF-8 text.") from None
    raw = bounded_git(repo, "apply", "--numstat", "-z", "-", patch=patch)
    require(raw.endswith(b"\0"), "Patch contains no file changes.")
    paths = []
    for record in raw[:-1].split(b"\0"):
        bits = record.split(b"\t", 2)
        require(len(bits) == 3 and bits[0].isdigit() and bits[1].isdigit() and bits[2],
                "Reject binary patches and ambiguous path records.")
        try:
            paths.append(bits[2].decode("ascii"))
        except UnicodeError:
            raise BuilderError("Patch path is outside the supported portable file scope.") from None
    return allowed(paths)


def private_jobs(path, source):
    requested = Path(path)
    require(not requested.is_symlink(), "Candidate storage cannot be a symlink.")
    root = requested.resolve()
    require(root != source and source not in root.parents, "Candidate storage must be outside the source checkout.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = root.lstat().st_mode
    require(stat.S_ISDIR(mode) and not mode & 0o077, "Use a private candidate directory.")
    return root


def safe_readback(repo, packet, order, approved_order_digest, expected_paths, child_digest, context_digest, patch_digest):
    scope = check(repo, packet, order, approved_order_digest)
    require(sorted(row["path"] for row in scope["observed"]) == expected_paths,
            "Staged paths do not match the approved child patch.")
    return {
        "status": "local_candidate_ready_for_independent_verification",
        "contract_sha256": child_digest, "context_sha256": context_digest, "patch_sha256": patch_digest,
        "candidate_sha256": scope["candidate_sha256"], "base_commit": scope["base_commit"],
        "paths": expected_paths, "tests_ran": False, "release_authorized": False,
    }


def stage_builder_patch(repo, jobs_root, packet, order, approved_order_digest, contract,
                        approved_contract_digest, patch):
    require(isinstance(contract, dict) and is_digest(approved_contract_digest)
            and hmac.compare_digest(fingerprint(contract), approved_contract_digest),
            "The separately pinned child contract digest does not match.")
    require(contract.get("version") == VERSION, "Refresh any legacy contract before staging a patch.")
    context = contract.get("context")
    require(isinstance(context, dict) and isinstance(context.get("authority"), dict),
            "Child contract requires separate authority, task, and evidence layers.")
    authority = context["authority"]
    expected = prepare_builder(repo, packet, order, approved_order_digest, authority.get("allow_paths"))
    require(expected["contract"] == contract, "Child context is stale or does not match its approved parent.")
    paths = touched_paths(repo, patch)
    require(set(paths) <= set(authority["allow_paths"]), "Patch touches files outside the child contract.")
    source = Path(repo).resolve()
    patch_digest = hashlib.sha256(patch).hexdigest()
    root = private_jobs(jobs_root, source)
    job = root / approved_contract_digest
    candidate = job / "candidate"
    receipt_file = job / "receipt.json"

    try:
        job.mkdir(mode=0o700)
    except FileExistsError:
        require(job.is_dir() and not job.is_symlink() and not job.lstat().st_mode & 0o077
                and candidate.is_dir() and not candidate.is_symlink()
                and receipt_file.is_file() and not receipt_file.is_symlink(),
                "Candidate staging is incomplete; reconcile before retrying this contract.")
        existing = load_packet(receipt_file)
        require(isinstance(existing, dict) and existing.get("patch_sha256") == patch_digest,
                "This child contract already has a different patch; issue a new work order.")
        current = safe_readback(candidate, packet, order, approved_order_digest, paths,
                                approved_contract_digest, contract["context_sha256"], patch_digest)
        require(existing == current, "Recorded candidate no longer matches staged bytes.")
        return {"candidate_path": str(candidate), "receipt": current, "receipt_sha256": fingerprint(current),
                "reused_staged_candidate": True}

    bounded_git(source, "clone", "--quiet", "--local", "--no-hardlinks", "--no-checkout", "--template=",
                "--", str(source), str(candidate))
    bounded_git(candidate, "checkout", "--quiet", "--detach", authority["base_commit"])
    bounded_git(candidate, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    bounded_git(candidate, "apply", "--check", "--index", "-", patch=patch)
    bounded_git(candidate, "apply", "--index", "-", patch=patch)
    receipt = safe_readback(candidate, packet, order, approved_order_digest, paths,
                            approved_contract_digest, contract["context_sha256"], patch_digest)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=job, delete=False) as output:
        json.dump(receipt, output, indent=2)
        output.flush()
        os.fsync(output.fileno())
        temp_path = output.name
    os.replace(temp_path, receipt_file)
    return {"candidate_path": str(candidate), "receipt": receipt, "receipt_sha256": fingerprint(receipt),
            "reused_staged_candidate": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("packet", type=Path)
    shared.add_argument("order", type=Path)
    shared.add_argument("--repo", type=Path, required=True)
    shared.add_argument("--approved-order-digest", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("prepare", parents=[shared])
    freeze.add_argument("--allow-path", action="append", required=True)
    stage = commands.add_parser("stage", parents=[shared])
    stage.add_argument("contract", type=Path)
    stage.add_argument("patch", type=Path)
    stage.add_argument("--approved-contract-digest", required=True)
    stage.add_argument("--jobs-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        packet, order_file = load_packet(args.packet), load_packet(args.order)
        require(isinstance(order_file, dict) and "work_order" in order_file, "Invalid work-order envelope.")
        if args.command == "prepare":
            result = prepare_builder(args.repo, packet, order_file["work_order"],
                                     args.approved_order_digest, args.allow_path)
        else:
            child = load_packet(args.contract)
            require(isinstance(child, dict) and "contract" in child, "Invalid builder-contract envelope.")
            with args.patch.open("rb") as source:
                patch = source.read(MAX_PATCH + 1)
            result = stage_builder_patch(args.repo, args.jobs_root, packet, order_file["work_order"],
                                         args.approved_order_digest, child["contract"],
                                         args.approved_contract_digest, patch)
    except (BuilderError, ContextError, InvalidPacket, WorkOrderError) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        print("Rejected: unreadable local delegation inputs.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
