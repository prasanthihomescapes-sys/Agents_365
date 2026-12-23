"""Prepare and run an explicitly pinned, local Studio coding replay."""
import argparse
from dataclasses import asdict
import hmac
import json
from pathlib import Path
from stat import S_ISREG

from core import fingerprint
from studio_builder_dispatch import DispatchBlocked, dispatch
from studio_builder_handoff import prepare_builder
from studio_model_replay import MAX_RESPONSE, ReplayBlocked, ReplayBuilder, Route, decode_patch, request_bytes, wire_hash
from studio_packet_verify import is_digest, keys, load_packet

VERSION = "studio-model-replay-plan-v1"
PLAN = {"version", "contract_sha256", "route", "request_json", "request_sha256", "network_authorized"}


def require(ok, reason):
    if not ok:
        raise ReplayBlocked(reason)


def verified_contract(repo, packet, order, child, order_digest, child_digest):
    require(isinstance(child, dict) and is_digest(child_digest)
            and hmac.compare_digest(fingerprint(child), child_digest), "child_pin_mismatch")
    paths = child["context"]["authority"]["allow_paths"]
    expected = prepare_builder(repo, packet, order, order_digest, paths)
    require(expected["contract"] == child, "changed_child_context")


def make_plan(route, child, child_digest):
    body = request_bytes(route, child["context"])
    return {"version": VERSION, "contract_sha256": child_digest, "route": asdict(route),
            "request_json": body.decode("utf-8"), "request_sha256": wire_hash(body),
            "network_authorized": False}


def read_response(path, expected_sha):
    require(is_digest(expected_sha) and path.is_file(), "response_file_or_pin_missing")
    with path.open("rb") as source:
        raw = source.read(MAX_RESPONSE + 1)
    require(0 < len(raw) <= MAX_RESPONSE
            and hmac.compare_digest(wire_hash(raw), expected_sha), "response_bytes_unverified")
    return raw


def evidence_problem(args):
    paths = [("packet", args.packet), ("work_order", args.order), ("child_contract", args.child)]
    if args.mode == "run":
        paths.extend((("replay_plan", args.plan), ("response", args.response)))
    missing, unreadable = [], []
    for label, path in paths:
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            missing.append(label)
        except OSError:
            unreadable.append(label)
        else:
            if not S_ISREG(mode):
                unreadable.append(label)
    if not missing and not unreadable:
        return None
    only_missing_response = missing == ["response"] and not unreadable
    return {"status": "offline_replay_blocked",
            "reason": "response_file_or_pin_missing" if only_missing_response else "missing_or_unverified_inputs",
            "missing_evidence": missing, "unreadable_evidence": unreadable, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("packet", type=Path)
    shared.add_argument("order", type=Path)
    shared.add_argument("child", type=Path)
    shared.add_argument("--repo", type=Path, required=True)
    shared.add_argument("--approved-order-digest", required=True)
    shared.add_argument("--approved-contract-digest", required=True)
    commands = parser.add_subparsers(dest="mode", required=True)
    prepare = commands.add_parser("prepare", parents=[shared])
    prepare.add_argument("--format", choices=("openai_direct", "openrouter"), required=True)
    prepare.add_argument("--model", required=True)
    prepare.add_argument("--max-completion-tokens", type=int, required=True)
    prepare.add_argument("--provider-slug")
    prepare.add_argument("--provider-label")
    run = commands.add_parser("run", parents=[shared])
    run.add_argument("--plan", type=Path, required=True)
    run.add_argument("--approved-plan-digest", required=True)
    run.add_argument("--response", type=Path, required=True)
    run.add_argument("--response-sha256", required=True)
    run.add_argument("--jobs-root", type=Path, required=True)
    args = parser.parse_args(argv)
    problem = evidence_problem(args)
    if problem is not None:
        print(json.dumps(problem))
        return 1
    try:
        packet = load_packet(args.packet)
        order = load_packet(args.order)["work_order"]
        child = load_packet(args.child)["contract"]
        od, cd = args.approved_order_digest, args.approved_contract_digest
        verified_contract(args.repo, packet, order, child, od, cd)
        if args.mode == "prepare":
            route = Route(args.format, args.model, args.max_completion_tokens, args.provider_slug, args.provider_label)
            plan = make_plan(route, child, cd)
            outcome = {"status": "draft_requires_operator_pin", "plan": plan,
                       "plan_sha256": fingerprint(plan), "release_authorized": False}
        else:
            plan = load_packet(args.plan)["plan"]
            require(keys(plan, PLAN) and is_digest(args.approved_plan_digest)
                    and hmac.compare_digest(fingerprint(plan), args.approved_plan_digest), "replay_plan_unverified")
            route = Route(**plan["route"])
            require(plan == make_plan(route, child, cd) and plan["network_authorized"] is False,
                    "replay_plan_does_not_match_current_contract")
            raw = read_response(args.response, args.response_sha256)
            decode_patch(route, raw)
            adapter = ReplayBuilder(route, plan["request_sha256"], raw)
            staged = dispatch(args.repo, args.jobs_root, packet, order, od, child, cd, adapter)
            outcome = {**staged, "status": "offline_candidate_ready_for_review",
                       "replay_plan_sha256": args.approved_plan_digest, "response_sha256": args.response_sha256,
                       "provider_called": False, "release_authorized": False}
    except (ReplayBlocked, DispatchBlocked) as exc:
        print(json.dumps({"status": "offline_replay_blocked", "reason": str(exc), "release_authorized": False}))
        return 1
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "offline_replay_blocked", "reason": "missing_or_unverified_inputs",
                          "release_authorized": False}))
        return 1
    print(json.dumps(outcome, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
