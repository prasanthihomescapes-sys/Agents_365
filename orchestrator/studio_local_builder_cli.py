"""Prepare an offline Studio edit configuration. Review and pin it before use."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from core import fingerprint
from studio_literal_builder import edit_plan
from studio_model_replay_cli import verified_contract
from studio_packet_verify import load_packet
from studio_replay_workbench import LOCAL_VERSION


def configuration(repo, jobs, packet, order, child, edit):
    verified_contract(repo, packet, order["work_order"], child["contract"],
                      order["work_order_sha256"], child["contract_sha256"])
    edit_plan(edit, child["contract"])
    return {
        "version": LOCAL_VERSION, "source_checkout": str(Path(repo).resolve()),
        "jobs_root": str(Path(jobs).resolve()), "order": order, "child": child, "edit": edit,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("order", type=Path)
    parser.add_argument("child", type=Path)
    parser.add_argument("edit", type=Path)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--jobs-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New file outside the source checkout.")
    args = parser.parse_args(argv)
    try:
        cfg = configuration(args.repo, args.jobs_root, *(load_packet(path)
                            for path in (args.packet, args.order, args.child, args.edit)))
        target = args.output.resolve()
        if target.is_relative_to(args.repo.resolve()):
            raise ValueError("Config must stay outside the source checkout.")
        raw = (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode()
        with target.open("xb") as out:
            out.write(raw)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        parser.exit(1, "Local edit configuration could not be drafted from the approved inputs.\n")
    print(json.dumps({"status": "draft_requires_operator_pin",
                      "config_sha256": sha256(raw).hexdigest(),
                      "edit_sha256": fingerprint(cfg["edit"]), "release_authorized": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
