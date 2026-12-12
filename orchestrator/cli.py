"""Legacy local CLI retained for compatibility; requires domain public keys, DB key, and signed tokens."""
import argparse
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from adapters import SAMPLE, registry
from auth import (
    DomainVerifier,
    SCOPE_ADAPTER_CONTROL,
    SCOPE_PROMOTE,
    SCOPE_REVIEW,
    SCOPE_REVOKE,
    load_db_key_from_file,
    load_token_from_file,
)
from core import Orchestrator
from workflow import advance


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--client", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--domain", choices=["personal", "business"], default="business")
    p.add_argument("--public-keys", type=Path, required=True)
    p.add_argument("--db-key-file", type=Path, required=True)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--file", type=Path)
    s.add_argument("--demo", action="store_true")
    s.add_argument("--model", default="qwen2.5:3b")
    s.add_argument("--idempotency-key")
    sub.add_parser("run")
    sub.add_parser("worker")
    sub.add_parser("metrics")
    sub.add_parser("contracts")
    sub.add_parser("adapters")
    s = sub.add_parser("adapter-control")
    s.add_argument("agent")
    s.add_argument("--enabled", action=argparse.BooleanOptionalAction, required=True)
    s.add_argument("--token-file", type=Path, required=True)
    s.add_argument("--reason", required=True)
    s = sub.add_parser("advance")
    s.add_argument("meeting_id", type=int)
    s.add_argument("--as-of", required=True)
    sub.add_parser("grades")
    s = sub.add_parser("show")
    s.add_argument("id", type=int)
    s = sub.add_parser("review")
    s.add_argument("id", type=int)
    s.add_argument("--token-file", type=Path, required=True)
    s.add_argument("--accept", action=argparse.BooleanOptionalAction, required=True)
    s = sub.add_parser("propose")
    s.add_argument("id", type=int)
    s = sub.add_parser("promote")
    s.add_argument("id", type=int)
    s.add_argument("--token-file", type=Path, required=True)
    s = sub.add_parser("revoke")
    s.add_argument("id", type=int)
    s.add_argument("--token-file", type=Path, required=True)
    a = p.parse_args()
    os.umask(0o077)
    reg = registry()
    verifier = DomainVerifier.from_path(a.client, a.domain, a.public_keys)
    db_key = load_db_key_from_file(a.db_key_file)
    o = Orchestrator(a.db, a.client, reg, domain=a.domain, verifier=verifier, db_key=db_key)
    if a.command == "submit":
        if not a.demo and not a.file:
            p.error("--file or --demo is required")
        out = o.submit(
            "meeting.minutes",
            {"transcript": SAMPLE if a.demo else a.file.read_text(encoding="utf-8"), "demo": a.demo, "model": a.model},
            a.idempotency_key or uuid4().hex,
        )
    elif a.command == "run":
        out = o.run_one()
    elif a.command == "worker":
        while True:
            if o.run_one() is None:
                time.sleep(2)
    elif a.command == "metrics":
        out = o.metrics()
    elif a.command == "adapters":
        out = o.adapter_status()
    elif a.command == "adapter-control":
        principal = verifier.verify(load_token_from_file(a.token_file), required_scope=SCOPE_ADAPTER_CONTROL)
        out = o.set_adapter(a.agent, a.enabled, principal, a.reason)
    elif a.command == "advance":
        out = advance(o, a.meeting_id, a.as_of)
    elif a.command == "grades":
        out = o.attempt_metrics()
    elif a.command == "contracts":
        out = [v[0].manifest() for v in reg.entries.values()]
    elif a.command == "show":
        out = o.get(a.id)
    elif a.command == "review":
        principal = verifier.verify(load_token_from_file(a.token_file), required_scope=SCOPE_REVIEW)
        out = o.review(a.id, a.accept, principal)
    elif a.command == "propose":
        out = o.propose(a.id)
    elif a.command == "promote":
        principal = verifier.verify(load_token_from_file(a.token_file), required_scope=SCOPE_PROMOTE)
        out = o.promote(a.id, principal)
    else:
        principal = verifier.verify(load_token_from_file(a.token_file), required_scope=SCOPE_REVOKE)
        out = o.revoke(a.id, principal)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
