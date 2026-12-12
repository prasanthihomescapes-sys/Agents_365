"""Single-domain six-agent CLI with signed capability tokens loaded from protected files or sockets."""
import argparse
import json
import os
from pathlib import Path

from auth import (
    AuthError,
    DomainVerifier,
    SCOPE_ADAPTER_CONTROL,
    SCOPE_MEMORY,
    SCOPE_PROMOTE,
    SCOPE_REVIEW,
    SCOPE_REVOKE,
    load_db_key_from_file,
    load_token_from_file,
    load_token_from_socket,
)
from evals.golden_domains import CASES
from signal_bus import Client


def _load_token(args) -> str:
    token_file = getattr(args, "token_file", None) or os.environ.get("AGENTS365_TOKEN_FILE")
    token_socket = getattr(args, "token_socket", None) or os.environ.get("AGENTS365_TOKEN_SOCKET")
    if token_file and token_socket:
        raise AuthError("Specify either --token-file or --token-socket, not both")
    if token_file:
        return load_token_from_file(token_file)
    if token_socket:
        return load_token_from_socket(token_socket)
    raise AuthError("Signed capability token required via --token-file or --token-socket")


def _add_token_args(parser):
    parser.add_argument("--token-file", type=Path, help="Path to 0o600 file containing a signed capability token")
    parser.add_argument("--token-socket", type=Path, help="Path to Unix socket serving a signed capability token")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True)
    p.add_argument("--client", required=True)
    p.add_argument("--edition", choices=["personal", "executive", "business", "enterprise"], required=True)
    p.add_argument("--domain", choices=["personal", "business"], default=os.environ.get("AGENTS365_DOMAIN"))
    p.add_argument("--public-keys", type=Path, default=os.environ.get("AGENTS365_PUBLIC_KEYS"))
    p.add_argument("--db-key-file", type=Path, default=os.environ.get("AGENTS365_DB_KEY_FILE"))
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")
    sub.add_parser("recover")
    sub.add_parser("run")

    s = sub.add_parser("show")
    s.add_argument("id", type=int)

    s = sub.add_parser("sample")
    s.add_argument("agent", choices=CASES)
    s.add_argument("--occurrence", required=True)
    _add_token_args(s)

    s = sub.add_parser("publish")
    s.add_argument("kind")
    s.add_argument("--occurrence", required=True)
    s.add_argument("--file", type=Path, required=True)
    _add_token_args(s)

    s = sub.add_parser("review")
    s.add_argument("id", type=int)
    s.add_argument("--accept", action=argparse.BooleanOptionalAction, required=True)
    _add_token_args(s)

    s = sub.add_parser("adapter-control")
    s.add_argument("agent")
    s.add_argument("--enabled", action=argparse.BooleanOptionalAction, required=True)
    s.add_argument("--reason", required=True)
    _add_token_args(s)

    s = sub.add_parser("promote")
    s.add_argument("id", type=int)
    _add_token_args(s)

    s = sub.add_parser("revoke")
    s.add_argument("id", type=int)
    _add_token_args(s)

    s = sub.add_parser("remember")
    s.add_argument("namespace")
    s.add_argument("key")
    s.add_argument("--value-json", required=True)
    s.add_argument("--ttl", type=int, default=86400)
    _add_token_args(s)

    a = p.parse_args()
    os.umask(0o077)
    if not a.domain:
        p.error("--domain (or AGENTS365_DOMAIN) is required")
    if not a.public_keys:
        p.error("--public-keys (or AGENTS365_PUBLIC_KEYS) is required")
    if not a.db_key_file:
        p.error("--db-key-file (or AGENTS365_DB_KEY_FILE) is required")

    verifier = DomainVerifier.from_path(a.client, a.domain, a.public_keys)
    db_key = load_db_key_from_file(a.db_key_file)
    c = Client(a.root, a.client, a.edition, a.domain, verifier=verifier, db_key=db_key)
    try:
        o = c.orchestrator
        if a.cmd == "sample":
            d, k, payload, _ = CASES[a.agent]
            if d != a.domain:
                raise ValueError(f"Sample agent {a.agent} belongs to domain '{d}', not '{a.domain}'")
            token = _load_token(a)
            out = {"domain": c.domain, "task": c.publish(token, a.occurrence, k, payload)}
        elif a.cmd == "publish":
            token = _load_token(a)
            out = c.publish(token, a.occurrence, a.kind, json.loads(a.file.read_text(encoding="utf-8")))
        elif a.cmd == "recover":
            out = c.recover()
        elif a.cmd == "status":
            out = {c.domain: {"adapters": o.adapter_status(), "metrics": o.attempt_metrics()}}
        elif a.cmd == "run":
            out = o.run_one()
        elif a.cmd == "show":
            out = o.get(a.id)
        elif a.cmd == "review":
            principal = verifier.verify(_load_token(a), required_scope=SCOPE_REVIEW)
            out = o.review(a.id, a.accept, principal)
        elif a.cmd == "adapter-control":
            principal = verifier.verify(_load_token(a), required_scope=SCOPE_ADAPTER_CONTROL)
            out = o.set_adapter(a.agent, a.enabled, principal, a.reason)
        elif a.cmd == "promote":
            principal = verifier.verify(_load_token(a), required_scope=SCOPE_PROMOTE)
            out = o.promote(a.id, principal)
        elif a.cmd == "revoke":
            principal = verifier.verify(_load_token(a), required_scope=SCOPE_REVOKE)
            out = o.revoke(a.id, principal)
        elif a.cmd == "remember":
            principal = verifier.verify(_load_token(a), required_scope=SCOPE_MEMORY)
            out = o.remember(a.namespace, a.key, json.loads(a.value_json), principal, a.ttl)
        else:
            raise ValueError(f"Unknown command: {a.cmd}")
        print(json.dumps(out, indent=2))
    finally:
        c.close()


if __name__ == "__main__":
    main()
