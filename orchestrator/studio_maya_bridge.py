"""Local request/response bridge for Maya as an interim, no-API-cost coding tool."""
import argparse
from hashlib import sha256
import hmac
import json
from pathlib import Path

from core import fingerprint
from studio_builder_handoff import MAX_PATCH
from studio_model_replay_cli import verified_contract
from studio_packet_verify import is_digest, load_packet
from studio_replay_workbench import execute_replay

REQUEST_VERSION = "studio-maya-coding-request-v1"
RESPONSE_VERSION = "studio-maya-coding-response-v1"
SKILL = "build.maya-local-bridge@1"
MAX_WIRE = 512 * 1024


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def make_request(repo, packet, order, child, approved_order, approved_child):
    """No credentials, checkout paths, raw code, or arbitrary instructions from outside scope."""
    work, contract = order["work_order"], child["contract"]
    need(order["work_order_sha256"] == approved_order and child["contract_sha256"] == approved_child,
         "Approved order or contract pin does not match.")
    verified_contract(repo, packet, work, contract, approved_order, approved_child)
    return {"version": REQUEST_VERSION, "recipient": "maya", "context": contract["context"],
            "contract_sha256": approved_child, "release_authorized": False}


def make_response(request, patch):
    """Package a coding tool's bytes; does not approve them or prove author identity."""
    need(request["version"] == REQUEST_VERSION and request["recipient"] == "maya",
         "Not a Maya coding request.")
    need(type(patch) is str and patch.startswith("diff --git ") and "\0" not in patch
         and 0 < len(patch.encode()) <= MAX_PATCH, "Patch format or size is invalid.")
    return {"version": RESPONSE_VERSION, "request_sha256": fingerprint(request),
            "patch_sha256": sha256(patch.encode()).hexdigest(), "patch": patch}


class MayaBuilder:
    """One independently pinned response to one controller-generated coding request."""

    def __init__(self, request, response, response_pin):
        need(is_digest(response_pin) and hmac.compare_digest(fingerprint(response), response_pin),
             "Maya response does not match the independently approved pin.")
        need(response == make_response(request, response["patch"]), "Maya response does not bind the current request.")
        self._patch = response["patch"].encode()
        self._context_pin = fingerprint(request["context"])
        self.adapter_id = "maya_" + response_pin[:59]

    def propose(self, projected):
        need(fingerprint(projected["context"]) == self._context_pin, "Maya request scope changed.")
        return self._patch


def stage_response(repo, jobs, packet, order, child, approved_order, approved_child,
                   request, response, response_pin, *, langgraph=True):
    expected = make_request(repo, packet, order, child, approved_order, approved_child)
    need(request == expected, "Request does not match the approved live work order.")
    adapter = MayaBuilder(request, response, response_pin)
    ready = {"repo": Path(repo).resolve(), "jobs": Path(jobs).resolve(), "order_envelope": order,
             "contract": child["contract"], "contract_pin": approved_child, "adapter": adapter,
             "approved_config_sha256": fingerprint((fingerprint(request), response_pin)),
             "builder_skill": SKILL, "builder_tool": "consume_pinned_maya_patch", "fresh_authoring": True}
    return execute_replay(ready, packet, langgraph=langgraph)


def write_new(path, document):
    raw = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()
    need(0 < len(raw) <= MAX_WIRE, "Maya envelope exceeds its size bound.")
    with path.open("xb") as out:
        out.write(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("request", "stage"):
        cmd = sub.add_parser(action)
        cmd.add_argument("packet", type=Path)
        cmd.add_argument("order", type=Path)
        cmd.add_argument("child", type=Path)
        cmd.add_argument("--repo", type=Path, required=True)
        cmd.add_argument("--approved-order", required=True)
        cmd.add_argument("--approved-child", required=True)
        cmd.add_argument("--output", type=Path, required=True)
        if action == "stage":
            cmd.add_argument("request", type=Path)
            cmd.add_argument("response", type=Path)
            cmd.add_argument("--jobs-root", type=Path, required=True)
            cmd.add_argument("--approved-response", required=True)
    args = parser.parse_args(argv)
    try:
        need(not args.output.resolve().is_relative_to(args.repo.resolve()), "Outputs must stay outside source checkout.")
        packet, order, child = (load_packet(p) for p in (args.packet, args.order, args.child))
        if args.action == "request":
            result = make_request(args.repo, packet, order, child, args.approved_order, args.approved_child)
        else:
            result = stage_response(args.repo, args.jobs_root, packet, order, child,
                                    args.approved_order, args.approved_child, load_packet(args.request),
                                    load_packet(args.response), args.approved_response)
        write_new(args.output, result)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        parser.exit(1, "Maya bridge blocked: missing, changed, expired, or unapproved evidence. No release authorized.\n")
    print(json.dumps({"status": "awaiting_maya" if args.action == "request" else "staged_for_review",
                      "output_sha256": fingerprint(result), "release_authorized": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
