"""Run an offline interoperability smoke using the existing LangGraph planning gate."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from engineering_roles import ROLES, normalize
from engineering_studio import run_studio
from studio_build_brief import build_brief
from studio_run_status import review_snapshot

from .a2a import VERSION, request
from .okf import concept
from .policy import Blocked, LocalGrant
from .runtime import MetadataInspector
from .transaction import SKILL_VERSION, Journal, TaskBinding


def _reviewed_plan():
    req = normalize("Offline interoperability smoke", "New feature",
                    "Inspect one pinned local OKF concept through a restricted A2A handoff.",
                    "A2A payload cannot grant authority. An exact task-scoped local grant is required.",
                    "Synthetic fixtures only. No network, connector, credentials or provider spend.")
    with TemporaryDirectory(prefix="agents365-harness-") as root:
        packet = run_studio(root, req, langgraph=True)
        if packet.get("request") != req or packet.get("status") != "planning_ready_for_owner_review":
            raise Blocked("studio_plan_unverified")
        snapshot = review_snapshot(root, packet["job_id"])
        handoff = build_brief(packet, snapshot)
        if (snapshot["verified_roles"] != list(ROLES) or handoff["mode"] != "draft_project_plan"
                or handoff["execution_authorized"] is not False or handoff["release_authorized"] is not False):
            raise Blocked("studio_plan_unverified")
    return packet, snapshot, handoff


def smoke():
    packet, snapshot, handoff = _reviewed_plan()
    knowledge = concept("Reference", "Offline example", "# Synthetic knowledge\nNo connector is used.\n")
    pin = sha256(knowledge).hexdigest()
    task, skill = packet["job_id"], "inspect-knowledge"
    now = datetime.now(timezone.utc)
    grant = LocalGrant("demo-agent", "test-tenant", task, skill, pin, now + timedelta(seconds=30))
    class FixtureSource:
        def read(self, *, tenant, task, sha256):
            if (tenant, task, sha256) != (grant.tenant, grant.task, pin):
                raise Blocked("fixture_scope_mismatch")
            return knowledge

    binding = TaskBinding(grant, SKILL_VERSION, handoff["evidence"]["review_packet_sha256"])
    wire = request("demo-message", task, skill, pin)
    with TemporaryDirectory(prefix="agents365-harness-journal-") as directory:
        path = Path(directory) / "receipts.db"
        source = FixtureSource()
        arguments = dict(version=VERSION, principal="demo-agent", tenant="test-tenant",
                         binding=binding, source=source, adapter=MetadataInspector(),
                         clock=lambda: datetime.now(timezone.utc))
        reply = Journal(path).dispatch(wire, **arguments)
        replay = Journal(path).dispatch(wire, **arguments)
    return {"verified_planning_roles": len(snapshot["verified_roles"]), "live_provider": False,
            "identical_replay_after_reopen": reply == replay, "a2a": json.loads(reply)}


if __name__ == "__main__":
    print(json.dumps(smoke(), indent=2, sort_keys=True))
