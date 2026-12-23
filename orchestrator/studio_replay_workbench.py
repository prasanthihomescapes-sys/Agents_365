"""Single-operator offline replay entry point; all authority is held on the server."""
import hashlib
import hmac
import json
from pathlib import Path

from core import fingerprint
from studio_builder_dispatch import dispatch
from studio_candidate_preview import prepare_record
from studio_candidate_skills import candidate_quality
from studio_literal_builder import LiteralBuilder, SKILL as LITERAL_SKILL
from studio_model_replay import ReplayBuilder, Route, decode_patch
from studio_model_replay_cli import make_plan, read_response, verified_contract
from studio_packet_verify import is_digest, keys, object_pairs, reject_constant
from studio_prebuild_skills import coordinate

VERSION = "studio-approved-replay-v1"
CONFIG_FIELDS = {"version", "source_checkout", "jobs_root", "order", "child", "plan",
                 "response_file", "response_sha256"}
LOCAL_VERSION = "studio-approved-local-builder-v1"
LOCAL_FIELDS = {"version", "source_checkout", "jobs_root", "order", "child", "edit"}
MAX_CONFIG = 128 * 1024


def need(ok):
    if not ok:
        raise ValueError("No matching approved offline replay.")


def local_path(value):
    need(isinstance(value, str) and Path(value).is_absolute())
    return Path(value)


def verified_replay(path, digest, packet, handoff):
    """Read and validate, with no journal reservation and no staging."""
    need(is_digest(digest) and handoff["mode"] == "draft_project_plan")
    config_path = local_path(path)
    need(config_path.is_file())
    with config_path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG + 1)
    need(0 < len(raw) <= MAX_CONFIG and hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest))
    config = json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs, parse_constant=reject_constant)
    is_local = keys(config, LOCAL_FIELDS) and config["version"] == LOCAL_VERSION
    need(is_local or (keys(config, CONFIG_FIELDS) and config["version"] == VERSION))
    order, child = (config[name] for name in ("order", "child"))
    work_order, contract = order["work_order"], child["contract"]
    order_pin, contract_pin = order["work_order_sha256"], child["contract_sha256"]
    need(work_order["job_id"] == handoff["job_id"]
         and work_order["packet_sha256"] == handoff["evidence"]["review_packet_sha256"])
    repo, jobs = (local_path(config[k]) for k in ("source_checkout", "jobs_root"))
    verified_contract(repo, packet, work_order, contract, order_pin, contract_pin)
    if is_local:
        return {"repo": repo, "jobs": jobs, "order_envelope": order, "contract": contract, "contract_pin": contract_pin,
                "adapter": LiteralBuilder(repo, contract, config["edit"]), "approved_config_sha256": digest,
                "builder_skill": LITERAL_SKILL, "builder_tool": "author_patch_from_frozen_python_blob",
                "fresh_authoring": True,
                "edit_target": (config["edit"]["path"], config["edit"]["name"])}
    wire, plan_pin = config["plan"]["plan"], config["plan"]["plan_sha256"]
    response = local_path(config["response_file"])
    need(is_digest(plan_pin) and hmac.compare_digest(fingerprint(wire), plan_pin))
    route = Route(**wire["route"])
    need(wire == make_plan(route, contract, contract_pin) and wire["network_authorized"] is False)
    body = read_response(response, config["response_sha256"])
    decode_patch(route, body)
    return {"repo": repo, "jobs": jobs, "order_envelope": order, "contract": contract, "contract_pin": contract_pin,
            "adapter": ReplayBuilder(route, wire["request_sha256"], body), "approved_config_sha256": digest}


def execute_replay(ready, packet, *, langgraph=False):
    """Called only on an explicit click after the matching replay was verified."""
    order = ready["order_envelope"]
    def stage(scope):
        return dispatch(ready["repo"], ready["jobs"], packet, order["work_order"], scope["work_order_sha256"],
                        ready["contract"], scope["contract_sha256"], ready["adapter"])

    staged, team = coordinate(ready, packet, stage, langgraph=langgraph)
    raw = prepare_record(packet, order, staged, order["work_order_sha256"], staged["receipt_sha256"])
    record = json.loads(raw)
    try:
        quality = candidate_quality(record, packet, langgraph=langgraph)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        quality = None
    return {"review_record": record, "approved_config_sha256": ready["approved_config_sha256"],
            "reused": staged["reused_staged_candidate"], "team": team, "quality": quality,
            "dispatch": staged["dispatch"], "dispatch_sha256": staged["dispatch_sha256"], "langgraph": langgraph,
            "fresh_authoring": ready.get("fresh_authoring", False)}
