"""Versioned engineering skills on the real Builder dispatch path."""
import ast
import hmac

from core import fingerprint
from studio_builder_context import sources
from studio_builder_handoff import bounded_git, prepare_builder
from studio_packet_verify import is_digest
from studio_skill_registry import active_skill
from studio_work_order import packet_proof

SKILLS = {
    "requirements": ("requirements.prd-binding@1", "verify_review_packet"),
    "delivery": ("delivery.scoped-dispatch@1", "project_approved_builder_scope"),
    "architecture": ("architecture.base-components@1", "read_pinned_git_blobs_and_parse_python"),
    "build": ("build.offline-replay@1", "stage_scoped_patch"),
}
MAX_SOURCE_BYTES = 512 * 1024
MAX_SYMBOLS = 128


class SkillBlocked(ValueError):
    """An operator-safe error; no raw source or command text."""


def need(condition, message):
    if not condition:
        raise SkillBlocked(message)


def bind_requirements(packet, order):
    proof = packet_proof(packet, order["packet_sha256"])
    need(packet["job_id"] == order["job_id"], "The requirements belong to another work order.")
    prd = packet["request"]
    return {
        "packet_sha256": proof["packet_sha256"],
        "request_sha256": fingerprint(prd),
        "criteria": [{"id": f"AC-{i:02}", "requirement_sha256": fingerprint(rule)}
                     for i, rule in enumerate(prd["criteria"], 1)],
    }


def dispatch_scope(ready, packet, requirements):
    order = ready["order_envelope"]
    contract = ready["contract"]
    authority = contract["context"]["authority"]
    paths = authority["allow_paths"]
    proposed = prepare_builder(ready["repo"], packet, order["work_order"], order["work_order_sha256"], paths)
    need(proposed["contract"] == contract and is_digest(ready["contract_pin"])
         and hmac.compare_digest(proposed["contract_sha256"], ready["contract_pin"]),
         "The Builder contract is missing or changed.")
    need(requirements["packet_sha256"] == order["work_order"]["packet_sha256"],
         "The Builder task does not match the verified requirements.")
    return {"work_order_sha256": order["work_order_sha256"], "contract_sha256": ready["contract_pin"],
            "base_tree": authority["base_tree"], "paths": paths,
            "next_gate": "separately_approved_independent_qa"}


def inspect_components(repo, scope):
    evidence, total = [], 0
    for ref in sources(repo, scope["base_tree"], scope["paths"]):
        item = {**ref, "symbols": [], "imports": []}
        if ref["state"] == "absent_at_base":
            item["analysis"] = "planned_new_file"
        elif not ref["path"].endswith(".py"):
            item["analysis"] = "tracked_non_python_blob"
        else:
            oid = ref["blob_oid"]
            size = int(bounded_git(repo, "cat-file", "-s", oid))
            total += size
            need(total <= MAX_SOURCE_BYTES, "Approved Python source exceeds the inspection bound.")
            raw = bounded_git(repo, "cat-file", "blob", oid)
            need(len(raw) == size, "Pinned source object changed or is missing.")
            try:
                tree = ast.parse(raw)
            except (SyntaxError, ValueError, UnicodeError):
                item["analysis"] = "existing_python_syntax_unavailable"
            else:
                item["analysis"] = "parsed_python"
                item["symbols"] = [
                    {"name": n.name, "line": n.lineno, "kind": type(n).__name__}
                    for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                ][:MAX_SYMBOLS]
                item["imports"] = sorted({
                    name for n in tree.body
                    for name in ([a.name for a in n.names] if isinstance(n, ast.Import) else
                                 ["." * n.level + (n.module or "")] if isinstance(n, ast.ImportFrom) else [])
                })[:MAX_SYMBOLS]
        evidence.append(item)
    return evidence


def coordinate(ready, packet, dispatch, *, langgraph):
    """Run the same deterministic sequence in the selected routing engine."""
    need(type(langgraph) is bool, "The routing engine must be selected explicitly.")
    artifacts, trace = {}, []
    order = ready["order_envelope"]["work_order"]

    def record(role, artifact, output_pin=None):
        skill, tool = SKILLS[role]
        if role == "build" and ready.get("fresh_authoring"):
            skill, tool = ready["builder_skill"], ready["builder_tool"]
        else:
            skill = active_skill(skill)
        trace.append({"role": role, "skill": skill, "tool": tool, "output_sha256": output_pin or fingerprint(artifact)})
        artifacts[role] = artifact

    def step(role):
        if role == "requirements":
            record(role, bind_requirements(packet, order))
        elif role == "delivery":
            record(role, dispatch_scope(ready, packet, artifacts["requirements"]))
        elif role == "architecture":
            scope = artifacts["delivery"]
            components = inspect_components(ready["repo"], scope)
            # The analysis must use the same frozen blobs scoped by the approved Builder contract.
            refs = [{k: item[k] for k in ("path", "state", "blob_oid")} for item in components]
            need(refs == ready["contract"]["context"]["evidence"]["base_source_refs"],
                 "Architecture source selection does not match the approved Builder scope.")
            record(role, {"base_tree": scope["base_tree"], "components": components})
        elif role == "build":
            scope = artifacts["delivery"]
            need(scope == dispatch_scope(ready, packet, artifacts["requirements"]),
                 "Builder scope changed after pre-build.")
            made = dispatch(scope)
            need(made["receipt"]["contract_sha256"] == scope["contract_sha256"]
                 and set(made["receipt"]["paths"]) <= set(scope["paths"])
                 and made["receipt"]["release_authorized"] is False,
                 "Builder returned an artifact outside the approved handoff.")
            need(is_digest(made["receipt_sha256"]), "Builder receipt digest is missing.")
            # Do not bind machine-local storage paths in the operational trace.
            record(role, made, made["receipt_sha256"])
        return True

    if langgraph:
        from studio_langgraph import run_roles
        complete = run_roles(tuple(SKILLS), step) is None
    else:
        complete = all(step(role) is True for role in SKILLS)
    need(complete and len(trace) == len(SKILLS), "The deterministic team stopped before completing the Builder step.")
    outcome = {"workflow": "studio-prebuild-v1", "routing": "deterministic_langgraph" if langgraph else "deterministic",
               "steps": trace,
               "criteria": artifacts["requirements"]["criteria"],
               "components": artifacts["architecture"]["components"],
               "next_gate": artifacts["delivery"]["next_gate"], "release_authorized": False}
    return artifacts["build"], outcome
