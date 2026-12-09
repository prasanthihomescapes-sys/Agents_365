"""Read a trusted Studio team CI artifact; never run a task or authorize a release.

Pins must come through the trusted host/CI channel, not from the proof provider.
This checks the producer's evidence relationships; it does not attest Docker
independently or equate the dependent fixture's candidate with the product's.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from core import fingerprint
from engineering_roles import ROLES
from studio_candidate_skills import SKILLS as CHECK_SKILLS
from studio_packet_verify import is_digest, keys, object_pairs, reject_constant
from studio_prebuild_skills import SKILLS as BUILD_SKILLS
from studio_release_skills import SKILLS as RELEASE_SKILLS
from studio_team_qa import QA_SKILL

LIMIT = 1024 * 1024
SKILLS = {**{k: v[0] for k, v in BUILD_SKILLS.items()}, **CHECK_SKILLS,
          "qa": QA_SKILL, **RELEASE_SKILLS}


def _finite_number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Non-finite number.")
    return value


def checkpoint(report_bytes, *, report_sha256, source_commit, candidate_sha256):
    """Return a read-only disposition. Only canonical public evidence leaves this gate."""
    missing, reasons = [], []
    verified = {}

    def result():
        return {"version": "studio-product-delivery@1",
                "status": "blocked" if missing or reasons else "ready_for_human_review",
                "missing": sorted(set(missing)), "reasons": sorted(set(reasons)),
                "verified": verified if not (missing or reasons) else {},
                "execution_authorized": False, "release_authorized": False}

    def check(ok, code):
        if not ok:
            reasons.append(code)

    for name, value, valid in (
        ("report", report_bytes, lambda x: type(x) is bytes and 0 < len(x) <= LIMIT),
        ("report_sha256", report_sha256, is_digest),
        ("candidate_sha256", candidate_sha256, is_digest),
        ("source_commit", source_commit, lambda x: type(x) is str and re.fullmatch("[0-9a-f]{40}", x)),
    ):
        if value is None:
            missing.append(name)
        else:
            check(valid(value), "invalid_" + name)
    if missing or reasons:
        return result()
    if sha256(report_bytes).hexdigest() != report_sha256:
        reasons.append("report_digest_mismatch")
        return result()
    try:
        r = json.loads(report_bytes.decode("utf-8"), object_pairs_hook=object_pairs, parse_constant=reject_constant,
                       parse_float=_finite_number)
    except (ValueError, RecursionError):
        reasons.append("invalid_report_json")
        return result()

    def obj(parent, field, path):
        value = parent.get(field)
        if value is None:
            missing.append(path)
            return {}
        if type(value) is not dict or not value:
            reasons.append("invalid_" + path)
            return {}
        return value

    if type(r) is not dict:
        reasons.append("invalid_report")
        return result()
    check(r.get("version") == "studio-team-dogfood-v1" and r.get("routing") == "langgraph", "wrong_report_profile")
    check(r.get("base_commit") == source_commit, "source_commit_mismatch")
    check(r.get("candidate_sha256") == candidate_sha256, "candidate_mismatch")
    check(r.get("release_authorized") is False and r.get("status") == "ready_for_human_review",
          "team_not_ready_for_review")
    check(r.get("builder_reused_exact_receipt") is True, "builder_replay_unverified")
    check(r.get("unobserved_roles") == [], "unobserved_roles_present")
    builder = r.get("builder_receipt_sha256")
    check(is_digest(builder), "builder_receipt_unverified")

    roles = obj(r, "observed_roles", "observed_roles")
    check(set(ROLES) == set(SKILLS) == set(roles), "role_inventory_mismatch")
    for role, skill in SKILLS.items():
        row = obj(roles, role, "role." + role)
        if row:
            check(keys(row, {"skill", "output_sha256"}) and row["skill"] == skill and
                  is_digest(row["output_sha256"]), "invalid_role." + role)

    qa = obj(r, "isolated_qa", "docker_qa")
    review = obj(r, "release_review", "release_review")
    if qa:
        check(qa.get("qa_skill") == QA_SKILL and qa.get("runtime") == "local_docker_only"
              and qa.get("profile") == "studio-unit" and qa.get("status") == "verification_passed"
              and qa.get("test_suite_passed") is True and qa.get("release_authorized") is False
              and type(qa.get("exit_code")) is int and qa["exit_code"] == 0
              and type(qa.get("output_bytes")) is int and qa["output_bytes"] > 0
              and all(is_digest(qa.get(k)) for k in ("snapshot_sha256", "capsule_sha256", "output_sha256"))
              and type(qa.get("image_id")) is str and re.fullmatch(r"sha256:[0-9a-f]{64}", qa["image_id"]),
              "docker_qa_unverified")
        check(qa.get("candidate_sha256") == candidate_sha256 and qa.get("builder_receipt_sha256") == builder,
              "qa_candidate_or_builder_mismatch")
        check(obj(roles, "qa", "role.qa").get("output_sha256") == fingerprint(qa), "qa_receipt_mismatch")
    check(obj(roles, "build", "role.build").get("output_sha256") == builder, "builder_receipt_mismatch")
    if review:
        check(review.get("release_authorized") is False and review.get("status") == "ready_for_human_review"
              and review.get("builder_receipt_sha256") == builder, "review_unverified")
        steps = obj(review, "steps", "release_review.steps")
        check(set(steps) == set(RELEASE_SKILLS), "review_steps_mismatch")
        for role, outcome in (("operations", "reconciled"), ("release", "ready_for_human_review")):
            step = obj(steps, role, "release_review." + role)
            check(step == {"skill": RELEASE_SKILLS[role], "outcome": outcome} and
                  obj(roles, role, "role." + role).get("output_sha256") == fingerprint(step),
                  "review_receipt_mismatch." + role)

    worker = obj(r, "offline_worker_ticket", "offline_worker_ticket")
    queue = obj(worker, "dependent_queue", "dependency_queue")
    followup = obj(queue, "followup", "dependent_delivery")
    check(worker.get("release_authorized") is False and worker.get("status") == "ready_for_human_review"
          and queue.get("release_authorized") is False and queue.get("status") == "unblocked_after_verified_qa"
          and all(is_digest(queue.get(k)) for k in ("prerequisite", "dependent", "proof_sha256"))
          and queue.get("prerequisite") != queue.get("dependent"), "dependency_not_verified")
    if followup:
        check(followup.get("status") == "ready_for_human_review" and followup.get("release_authorized") is False
              and followup.get("observed_roles") == sorted(ROLES)
              and all(is_digest(followup.get(k)) for k in
                      ("candidate_sha256", "patch_sha256", "snapshot_sha256", "receipt_sha256"))
              and all(is_digest(worker.get(k)) and worker[k] != followup[k]
                      for k in ("candidate_sha256", "patch_sha256"))
              and followup.get("receipt_sha256") != queue.get("proof_sha256"), "dependent_delivery_unverified")
    if not (missing or reasons):
        verified.update(report_sha256=report_sha256, source_commit=source_commit, candidate_sha256=candidate_sha256,
                        docker_snapshot_sha256=qa["snapshot_sha256"], role_count=len(ROLES),
                        dependent_candidate_sha256=followup["candidate_sha256"],
                        dependent_queue_receipt_sha256=followup["receipt_sha256"])
    return result()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    for arg in ("report-sha256", "source-commit", "candidate-sha256"):
        parser.add_argument("--" + arg, required=True)
    args = parser.parse_args(argv)
    try:
        with args.report.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
    except OSError:
        raw = None
    report = checkpoint(raw, report_sha256=args.report_sha256, source_commit=args.source_commit,
                        candidate_sha256=args.candidate_sha256)
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] != "ready_for_human_review")


if __name__ == "__main__":
    raise SystemExit(main())
