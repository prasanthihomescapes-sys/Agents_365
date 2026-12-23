"""Project narrowly scoped builder context from controller-verified inputs."""
from studio_packet_verify import is_digest
from studio_work_order import REPOSITORY, allowed, git, is_oid

CONTEXT_VERSION = "studio-builder-context-v1"
ROLE_EVIDENCE = ("requirements", "architecture")


class ContextError(ValueError):
    """Redaction-safe error for a context projection that cannot be verified."""


def sources(repo, tree, paths):
    """Reference the selected regular blobs at the frozen tree, not live file contents."""
    if not is_oid(tree):
        raise ContextError("Invalid approved source tree.")
    references = []
    for path in allowed(paths):
        entry = git(repo, "ls-tree", "--full-tree", "-z", tree, "--", path)
        if not entry:
            references.append({"path": path, "state": "absent_at_base", "blob_oid": None})
            continue
        records = entry.split(b"\0")
        if len(records) != 2 or records[-1]:
            raise ContextError("Approved path is not one exact source file.")
        try:
            metadata, name = records[0].split(b"\t", 1)
            mode, kind, oid = metadata.decode("ascii").split()
            current_path = name.decode("ascii")
        except (UnicodeError, ValueError):
            raise ContextError("Invalid approved tree metadata.") from None
        if current_path != path or mode != "100644" or kind != "blob" or not is_oid(oid):
            raise ContextError("Approved base path must be a regular non-executable file.")
        references.append({"path": path, "state": "tracked_at_base", "blob_oid": oid})
    return references


def project(repo, verified_packet, verified_order, paths, max_patch_bytes):
    """Called by the controller only after packet and work-order verification."""
    paths = allowed(paths)
    if not set(paths) <= set(verified_order["allow_paths"]):
        raise ContextError("The projected files must stay within the approved parent scope.")
    brief = verified_packet["request"]
    role_receipts = {
        role["evidence"]["role"]: role["receipt_sha256"] for role in verified_packet["roles"]
        if role["evidence"]["role"] in ROLE_EVIDENCE
    }
    if set(role_receipts) != set(ROLE_EVIDENCE) or not all(map(is_digest, role_receipts.values())):
        raise ContextError("Missing bound requirements or architecture receipt.")
    return {
        "version": CONTEXT_VERSION,
        "authority": {
            "repository": REPOSITORY, "base_commit": verified_order["base_commit"],
            "base_tree": verified_order["base_tree"], "allow_paths": paths,
            "expires_at": verified_order["expires_at"], "effect": "produce_patch_draft_only",
            "allowed_artifact": "unified_diff", "max_patch_bytes": max_patch_bytes,
            "tool_execution_authorized": False, "network_authorized": False,
            "release_authorized": False,
        },
        "task": {
            "job_id": verified_order["job_id"], "classification": "untrusted_task_data",
            "goal": brief["goal"], "acceptance_criteria": list(brief["criteria"]),
            "constraints": brief["constraints"],
        },
        "evidence": {
            "base_source_refs": sources(repo, verified_order["base_tree"], paths),
            "planning_receipts": [{"role": role, "receipt_sha256": role_receipts[role]}
                                  for role in ROLE_EVIDENCE],
        },
    }
