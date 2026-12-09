"""Read-only product handoff for a reviewed short form; never permits execution.

The caller pins the normalized requirements before planning and supplies a trusted
Studio ledger root. Planning evidence proves drafting only: the versioned build
skills are assignments for the next stage, not observations of execution.
"""
import argparse
import json
from pathlib import Path

from core import fingerprint
from engineering_roles import ROLES, VERSION as ROSTER_VERSION, normalize, studio_registry
from studio_build_brief import build_brief
from studio_candidate_skills import SKILLS as CANDIDATE
from studio_packet_verify import is_digest, load_packet
from studio_prebuild_skills import SKILLS as PREBUILD
from studio_release_skills import SKILLS as RELEASE
from studio_run_status import review_snapshot
from studio_team_qa import QA_SKILL

VERSION = "studio-product-intake@1"
GATES = ("approved_repository", "approved_base_commit", "approved_paths", "approved_executor",
         "independent_reviewer", "execution_grant")


def intake_receipt(root, packet, *, requirements_sha256):
    """Return a fresh review receipt, or a non-authorizing explicitly blocked result."""
    def finish(status, missing, **data):
        record = {"version": VERSION, "status": status, "requirements_sha256":
                  requirements_sha256 if is_digest(requirements_sha256) else None,
                  "missing": list(missing), "execution_authorized": False,
                  "release_authorized": False, **data}
        return {**record, "receipt_sha256": fingerprint(record)}

    if not is_digest(requirements_sha256):
        return finish("blocked", ["trusted_requirements_digest"])
    if type(packet) is not dict or type(packet.get("request")) is not dict:
        return finish("blocked", ["verified_request"])
    if fingerprint(packet["request"]) != requirements_sha256:
        return finish("blocked", ["matching_requirements"])
    req = packet["request"]
    missing = [field for field in ("name", "work_type", "goal", "data_class")
               if type(req.get(field)) is not str or not req[field].strip()]
    if (type(req.get("criteria")) is not list or not req["criteria"]
            or any(type(c) is not str or not c.strip() for c in req["criteria"])):
        missing.append("criteria")
    if missing:
        return finish("blocked", missing)
    try:
        normalized = normalize(req["name"], req["work_type"], req["goal"], "\n".join(req["criteria"]),
                               req.get("constraints"), req["data_class"])
    except ValueError:
        return finish("blocked", ["valid_short_form_requirements"])
    if normalized != req:
        return finish("blocked", ["canonical_short_form_requirements"])
    if not is_digest(packet.get("job_id")):
        return finish("blocked", ["valid_job_id"])
    snapshot = review_snapshot(root, packet["job_id"])
    if snapshot["status"] != "roles_verified":
        return finish("blocked", ["verified_planning_ledger"], ledger_status=snapshot["status"])
    try:
        brief = build_brief(packet, snapshot)
    except (ValueError, TypeError, KeyError, IndexError):
        return finish("blocked", ["matching_verified_packet"])
    if brief["mode"] != "draft_project_plan":
        return finish("blocked", ["non_fixture_project_intake"])
    if (snapshot["verified_roles"] != list(ROLES) or
            packet["roles"][0]["evidence"]["rule_version"] != ROSTER_VERSION):
        return finish("blocked", ["current_short_form_roster"])

    scope = brief["scope"]
    # This is explicitly a planning-only bridge. Unknown changes to the upstream
    # authorization contract cannot silently flow into a ready receipt.
    if not (brief["execution_authorized"] is False and brief["release_authorized"] is False
            and scope["approved_repository"] is None and scope["approved_base_commit"] is None
            and scope["approved_paths"] == []):
        return finish("blocked", ["planning_only_scope"])
    skills = {r: s for r, (s, _tool) in PREBUILD.items()}
    for group in (CANDIDATE, {"qa": QA_SKILL}, RELEASE):
        if skills.keys() & group.keys():
            return finish("blocked", ["unique_role_skills"])
        skills.update(group)
    if set(skills) != set(ROLES):
        return finish("blocked", ["complete_role_skill_catalog"])
    registry = studio_registry(ROSTER_VERSION)
    roles = []
    for row in packet["roles"]:
        ev = row["evidence"]
        role, contract = ev["role"], ev["contract"]
        roles.append({"role": role, "planning_contract": contract, "assigned_skill": skills[role],
                      "contract_sha256": fingerprint(registry.entries[contract][0].manifest()),
                      "planning_receipt_sha256": row["receipt_sha256"],
                      "planning_outcome": ev["result"]["status"],
                      "blockers": ev["result"]["blockers"][:], "assigned_skill_executed": False})
    criteria = [{"id": c["id"], "requirement_sha256": fingerprint(c["requirement"]),
                 "status": c["real_project_status"]} for c in brief["acceptance_checklist"]]
    return finish("ready_for_build_review", GATES, job_id=packet["job_id"],
                  review_packet_sha256=brief["evidence"]["review_packet_sha256"],
                  criteria=criteria, roles=roles)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--root", required=True, type=Path, help="Trusted local Studio ledger root")
    parser.add_argument("--requirements-sha256", required=True, help="Pin retained before planning")
    args = parser.parse_args(argv)
    try:
        packet = load_packet(args.packet)
    except (ValueError, OSError):
        print(json.dumps({"status": "blocked", "missing": ["readable_valid_packet"],
                          "execution_authorized": False, "release_authorized": False}))
        return 2
    receipt = intake_receipt(args.root, packet, requirements_sha256=args.requirements_sha256)
    print(json.dumps(receipt, sort_keys=True))
    return 0 if receipt["status"] == "ready_for_build_review" else 2


if __name__ == "__main__":
    raise SystemExit(main())
