"""Read-only bridge from the verified Studio workbench to existing work orders."""
from pathlib import Path
import time

from studio_work_order import WorkOrderError, allowed, draft

REPO_SETTING = "AGENTS365_STUDIO_REPOSITORY"
PATHS_SETTING = "AGENTS365_STUDIO_ALLOWED_PATHS"
TTL_SECONDS = 1800


def configured_scope(env):
    repo, paths = env.get(REPO_SETTING), env.get(PATHS_SETTING)
    if not repo and not paths:
        return None
    if not repo or not paths or not Path(repo).is_absolute():
        raise WorkOrderError("Configure an absolute local checkout and a bounded file list.")
    resolved = Path(repo).resolve(strict=True)
    if not resolved.is_dir():
        raise WorkOrderError("The operator-configured checkout is unavailable.")
    return str(resolved), tuple(allowed([path.strip() for path in paths.split(",")]))


def repository_order(packet, handoff, scope, prior=None, *, now=None):
    """Build or revalidate a draft without accepting commands or granting authority."""
    if handoff["mode"] != "draft_project_plan" or packet["job_id"] != handoff["job_id"]:
        raise WorkOrderError("Use an exact verified project review, not the fictional example.")
    repo, paths = scope
    current = int(time.time()) if now is None else now
    packet_digest = handoff["evidence"]["review_packet_sha256"]
    created = current
    if prior is not None:
        old = prior["work_order"]
        created = old["created_at"]
        if not created <= current < old["expires_at"]:
            raise WorkOrderError("The draft work order has expired.")
    proposed = draft(repo, packet, packet_digest, list(paths), TTL_SECONDS, now=created)
    if prior is not None and proposed != prior:
        raise WorkOrderError("The checkout, review, or scope changed. Draft again.")
    return proposed
