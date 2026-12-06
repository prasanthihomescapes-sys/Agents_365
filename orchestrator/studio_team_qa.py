"""Run separately approved QA on the exact patch staged by the Studio Builder."""
import hmac
from pathlib import Path

from core import fingerprint
from studio_candidate_skills import candidate_quality
from studio_candidate_preview import inspect_record
from studio_packet_verify import is_digest, keys, load_packet
from studio_verification_runner import RunnerError, prepare, run


QA_SKILL = "qa.isolated-studio-unit@1"


def need(condition, message):
    if not condition:
        raise RunnerError(message)


def load_capsule(path, approved_digest):
    p = Path(path)
    need(p.is_absolute() and p.is_file() and is_digest(approved_digest), "QA capsule or pin is missing.")
    envelope = load_packet(p)
    need(keys(envelope, {"status", "capsule", "capsule_sha256", "tests_ran", "release_authorized"})
         and envelope["status"] == "capsule_draft" and envelope["tests_ran"] is False
         and envelope["release_authorized"] is False
         and envelope["capsule_sha256"] == approved_digest, "QA capsule envelope does not match.")
    return envelope["capsule"]


def ready_for_qa(record, packet, capsule, digest):
    """Bind one active, independently pinned QA run to one current builder receipt."""
    need(isinstance(capsule, dict) and is_digest(digest)
         and hmac.compare_digest(fingerprint(capsule), digest), "QA capsule pin does not match.")
    view = inspect_record(record, packet)
    need(capsule.get("candidate_sha256") == view["candidate_sha256"]
         and capsule.get("work_order_sha256") == record["work_order_sha256"],
         "QA capsule is for a different candidate or work order.")
    current = prepare(Path(record["candidate_path"]), packet, record["work_order"],
                      record["work_order_sha256"], capsule.get("image_id"), capsule.get("profile"))
    need(current["capsule"] == capsule, "QA policy or candidate expired or changed.")
    return fingerprint([record["receipt_sha256"], digest])


def execute_qa(record, packet, capsule, digest):
    """Use the existing locked-down runner, never a host fallback or model-supplied command."""
    ready_for_qa(record, packet, capsule, digest)
    result = run(Path(record["candidate_path"]), packet, record["work_order"], capsule, digest,
                 failure_evidence=True)
    need(result["capsule_sha256"] == digest and result["candidate_sha256"] == capsule["candidate_sha256"]
         and result["release_authorized"] is False, "QA result does not match the staged candidate.")
    return {"builder_receipt_sha256": record["receipt_sha256"], **result}


def run_candidate_qa(record, packet, replay, capsule, digest, *, langgraph):
    """QA is an explicitly invoked role; only the exact clean specialist handoff can enter."""
    need(type(langgraph) is bool and replay["langgraph"] is langgraph, "QA routing mode does not match.")
    need(capsule.get("profile") == "studio-unit", "An approved Studio unit-test capsule is required.")
    ready_for_qa(record, packet, capsule, digest)
    current = candidate_quality(record, packet, langgraph=False)
    need(current == replay["quality"] and current["blocks_qa"] is False,
         "Candidate checks are missing, changed, or failed.")
    result = {}

    def step(role):
        need(role == "qa" and not result, "Invalid independent QA transition.")
        result.update(execute_qa(record, packet, capsule, digest))
        return True

    if langgraph:
        from studio_langgraph import run_roles
        need(run_roles(("qa",), step) is None, "Independent QA did not finish.")
    else:
        step("qa")
    return {**result, "qa_skill": QA_SKILL}
