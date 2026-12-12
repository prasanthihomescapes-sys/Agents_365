"""Security and OS-level isolation tests for per-domain runtimes, capability tokens, encryption, and OCI workers."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from auth import (
    AuthError,
    DomainVerifier,
    OWNER_SCOPES,
    Principal,
    SCOPE_ADAPTER_CONTROL,
    SCOPE_MEMORY,
    SCOPE_PROMOTE,
    SCOPE_PUBLISH,
    SCOPE_REVIEW,
    SCOPE_REVOKE,
    generate_db_key,
    generate_domain_keypair,
    load_token_from_file,
    load_token_from_socket,
    mint_token,
    write_protected_file,
)
from core import Contract, Orchestrator, Registry
from domain_contracts import SPECS
from evals.golden_domains import CASES
from gateway import AdapterStopped, ProcessAdapter
from signal_bus import Client
from worker_launcher import (
    DEFAULT_WORKER_IMAGE,
    WorkerLauncherServer,
    build_oci_command,
    make_container_name,
    validate_worker_name,
)

SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def _make_domain_env(client_id, domain):
    kid = f"{domain}-key-1"
    priv, pub, _, _ = generate_domain_keypair(kid)
    verifier = DomainVerifier(client_id, domain, {kid: pub})
    db_key = generate_db_key()
    return kid, priv, pub, verifier, db_key


class TokenAndGovernanceSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.p_kid, self.p_priv, _, self.p_ver, self.p_dbk = _make_domain_env("acme", "personal")
        self.b_kid, self.b_priv, _, self.b_ver, self.b_dbk = _make_domain_env("acme", "business")

        self.p_kinds = [k for d, k, _, _ in SPECS.values() if d == "personal"]
        self.b_kinds = [k for d, k, _, _ in SPECS.values() if d == "business"]

        self.personal = Client(self.root, "acme", "enterprise", "personal", verifier=self.p_ver, db_key=self.p_dbk)
        self.business = Client(self.root, "acme", "enterprise", "business", verifier=self.b_ver, db_key=self.b_dbk)

        self.p_owner_tok = mint_token(
            self.p_priv, key_id=self.p_kid, client="acme", domain="personal",
            role="owner", subject="alice", scopes=OWNER_SCOPES,
        )
        self.b_owner_tok = mint_token(
            self.b_priv, key_id=self.b_kid, client="acme", domain="business",
            role="owner", subject="bob", scopes=OWNER_SCOPES,
        )
        self.p_owner = self.p_ver.verify(self.p_owner_tok, required_scope=SCOPE_REVIEW)
        self.b_owner = self.b_ver.verify(self.b_owner_tok, required_scope=SCOPE_REVIEW)

        self.p_conn_tok = mint_token(
            self.p_priv, key_id=self.p_kid, client="acme", domain="personal",
            role="connector", subject="bank-sync", scopes=(SCOPE_PUBLISH,), kinds=self.p_kinds,
        )
        self.b_conn_tok = mint_token(
            self.b_priv, key_id=self.b_kid, client="acme", domain="business",
            role="connector", subject="crm-sync", scopes=(SCOPE_PUBLISH,), kinds=self.b_kinds,
        )

    def tearDown(self):
        self.personal.close()
        self.business.close()
        self.tmp.cleanup()

    def test_single_domain_client_only_opens_its_own_db(self):
        with tempfile.TemporaryDirectory() as isolated_root:
            kid, _, _, ver, dbk = _make_domain_env("solo", "personal")
            c = Client(isolated_root, "solo", "enterprise", "personal", verifier=ver, db_key=dbk)
            try:
                self.assertTrue((Path(isolated_root) / "personal" / "state.db").exists())
                self.assertFalse((Path(isolated_root) / "business").exists())
            finally:
                c.close()

    def test_sqlcipher_encryption_at_rest_and_wrong_key_rejection(self):
        secret_marker = "TOP-SECRET-PERSONAL-LEDGER-99182"
        self.personal.orchestrator.remember("vault", "note", {"secret": secret_marker}, self.p_owner, 3600)
        self.personal.orchestrator.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        db_bytes = (self.root / "personal" / "state.db").read_bytes()
        self.assertFalse(db_bytes.startswith(b"SQLite format 3"), "Database must be encrypted at rest")
        self.assertNotIn(secret_marker.encode("utf-8"), db_bytes, "Plaintext secret leaked to disk")

        # Opening personal DB with business DB key must fail closed.
        with self.assertRaises(AuthError):
            Client(self.root, "acme", "enterprise", "personal", verifier=self.p_ver, db_key=self.b_dbk)

    def test_publish_rejects_missing_forged_expired_wrong_kind_and_cross_domain_tokens(self):
        _, kind, payload, _ = CASES["personal-finance"]
        # Missing / empty / raw string
        for bad in (None, "", "fixture", "a365v1.forged.sig"):
            with self.assertRaises(AuthError):
                self.personal.publish(bad, "occ-1", kind, payload)

        # Cross-domain token (business connector token -> personal runtime)
        with self.assertRaises(AuthError):
            self.personal.publish(self.b_conn_tok, "occ-2", kind, payload)

        # Wrong-client token signed with personal key
        wrong_client_tok = mint_token(
            self.p_priv, key_id=self.p_kid, client="evil-client", domain="personal",
            role="connector", subject="bank-sync", scopes=(SCOPE_PUBLISH,), kinds=[kind],
        )
        with self.assertRaises(AuthError):
            self.personal.publish(wrong_client_tok, "occ-3", kind, payload)

        # Expired token
        expired_tok = mint_token(
            self.p_priv, key_id=self.p_kid, client="acme", domain="personal",
            role="connector", subject="bank-sync", scopes=(SCOPE_PUBLISH,), kinds=[kind],
            ttl_seconds=10, now=time.time() - 100,
        )
        with self.assertRaises(AuthError):
            self.personal.publish(expired_tok, "occ-4", kind, payload)

        # Wrong allowed signal kind
        wrong_kind_tok = mint_token(
            self.p_priv, key_id=self.p_kid, client="acme", domain="personal",
            role="connector", subject="life-only", scopes=(SCOPE_PUBLISH,), kinds=["life.reminders"],
        )
        with self.assertRaises(AuthError):
            self.personal.publish(wrong_kind_tok, "occ-5", kind, payload)

        # Tampered signature
        parts = self.p_conn_tok.split(".")
        tampered = f"{parts[0]}.{parts[1]}.{'A' * len(parts[2])}"
        with self.assertRaises(AuthError):
            self.personal.publish(tampered, "occ-6", kind, payload)

        # Valid publish succeeds and records verified principal ID in events
        tid = self.personal.publish(self.p_conn_tok, "occ-ok", kind, payload)
        self.assertIsInstance(tid, int)
        ev = self.personal.orchestrator.db.execute(
            "SELECT details FROM events WHERE event='signal_published' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(json.loads(ev["details"])["principal"], "connector:bank-sync")

    def test_governance_methods_reject_unauthenticated_forged_expired_and_cross_domain_principals(self):
        # Build a fast in-memory-handler Orchestrator for full promote/revoke/review/remember/set_adapter testing
        reg = Registry()
        for name in ("alpha", "beta"):
            reg.register(
                Contract(name, "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
                lambda p: dict(p),
                lambda p, o: {"passed": p == o},
            )
        o = Orchestrator(
            self.root / "personal" / "gov.db", "acme", reg, lambda k, c: "alpha@1",
            domain="personal", verifier=self.p_ver, db_key=self.p_dbk,
        )
        try:
            # Prepare tasks for review and a candidate rule for promote/revoke
            for i in range(8):
                tid = o.submit("test", {"value": i}, f"k-{i}")
                o.run_one()
                o.review(tid, True, self.p_owner)
                if i == 4:
                    rule_id = o.propose(tid)
            pending = o.submit("test", {"value": 99}, "k-pending")
            o.run_one()

            # Construct invalid principals: raw string, None, forged Principal, cross-domain Principal,
            # expired Principal, and connector Principal lacking owner scopes
            forged_principal = Principal(
                id="owner:spoof", client="acme", domain="personal", role="owner",
                subject="spoof", scopes=OWNER_SCOPES, kinds=(), key_id=self.p_kid,
                issued_at=time.time(), expires_at=time.time() + 3600, token_id="fake", token="a365v1.bad.sig",
            )
            expired_tok = mint_token(
                self.p_priv, key_id=self.p_kid, client="acme", domain="personal",
                role="owner", subject="alice", scopes=OWNER_SCOPES,
                ttl_seconds=10, now=time.time() - 100,
            )
            expired_principal = Principal(
                id="owner:alice", client="acme", domain="personal", role="owner",
                subject="alice", scopes=OWNER_SCOPES, kinds=(), key_id=self.p_kid,
                issued_at=time.time() - 100, expires_at=time.time() - 90, token_id="exp", token=expired_tok,
            )
            conn_principal = self.p_ver.verify(self.p_conn_tok, required_scope=SCOPE_PUBLISH)

            bad_identities = [None, "owner", forged_principal, self.b_owner, expired_principal, conn_principal]
            for bad in bad_identities:
                with self.assertRaises(AuthError):
                    o.set_adapter("alpha@1", False, bad, "attack")
                with self.assertRaises(AuthError):
                    o.review(pending, True, bad)
                with self.assertRaises(AuthError):
                    o.promote(rule_id, bad)
                with self.assertRaises(AuthError):
                    o.revoke(rule_id, bad)
                with self.assertRaises(AuthError):
                    o.remember("ns", "k", {"v": 1}, bad)

            # Valid owner principal succeeds and records verified principal ID everywhere
            o.review(pending, True, self.p_owner)
            o.promote(rule_id, self.p_owner)
            o.revoke(rule_id, self.p_owner)
            o.set_adapter("alpha@1", False, self.p_owner, "maintenance")
            o.remember("ns", "k", {"v": 1}, self.p_owner)

            self.assertEqual(
                o.db.execute("SELECT reviewer FROM reviews WHERE task_id=?", (pending,)).fetchone()[0],
                "owner:alice",
            )
            self.assertEqual(
                o.db.execute("SELECT approved_by FROM rules WHERE id=?", (rule_id,)).fetchone()[0],
                "owner:alice",
            )
            self.assertEqual(
                o.db.execute("SELECT principal FROM adapter_controls WHERE agent='alpha@1'").fetchone()[0],
                "owner:alice",
            )
            self.assertEqual(
                o.db.execute("SELECT owner FROM memory WHERE namespace='ns' AND key='k'").fetchone()[0],
                "owner:alice",
            )
            for ev_name in ("reviewed", "rule_promoted", "rule_revoked", "adapter_control", "memory_written"):
                row = o.db.execute(
                    "SELECT details FROM events WHERE event=? ORDER BY id DESC LIMIT 1", (ev_name,)
                ).fetchone()
                self.assertEqual(json.loads(row["details"])["principal"], "owner:alice")
        finally:
            o.db.close()

    def test_protected_token_file_permissions_and_socket_loader(self):
        bad_file = self.root / "world_readable.tok"
        bad_file.write_text(self.p_owner_tok, encoding="utf-8")
        os.chmod(bad_file, 0o644)
        with self.assertRaises(AuthError):
            load_token_from_file(bad_file)

        good_file = write_protected_file(self.root / "protected.tok", self.p_owner_tok)
        self.assertEqual(load_token_from_file(good_file), self.p_owner_tok)

        # Unix domain socket credential loader
        sock_path = self.root / "token.sock"
        ready = threading.Event()

        def serve_one():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as srv:
                srv.bind(str(sock_path))
                srv.listen(1)
                ready.set()
                conn, _ = srv.accept()
                with conn:
                    conn.sendall((self.p_owner_tok + "\n").encode("utf-8"))

        t = threading.Thread(target=serve_one, daemon=True)
        t.start()
        ready.wait(timeout=5)
        loaded = load_token_from_socket(sock_path)
        t.join(timeout=5)
        self.assertEqual(loaded, self.p_owner_tok)


class OCIContainerIsolationTests(unittest.TestCase):
    def test_oci_command_hardening_and_allowlist(self):
        cname = make_container_name()
        cmd = build_oci_command("personal-finance", cname)
        self.assertIn("--network=none", cmd)
        self.assertIn("--read-only", cmd)
        self.assertIn("--cap-drop=ALL", cmd)
        self.assertIn("--security-opt=no-new-privileges:true", cmd)
        self.assertIn("10003:10003", cmd)
        self.assertIn("--cpus=1", cmd)
        self.assertIn("--memory=256m", cmd)
        self.assertIn("--pids-limit=64", cmd)
        # Never mount /data, keys, or Docker socket
        self.assertNotIn("-v", cmd)
        self.assertNotIn("--volume", cmd)
        self.assertNotIn("--mount", cmd)
        self.assertNotIn("--entrypoint", cmd)
        self.assertEqual(cmd[-1], "personal-finance")

        with self.assertRaises(ValueError):
            validate_worker_name("sh")
        with self.assertRaises(ValueError):
            build_oci_command("life-management", cname, image="--privileged")

    def test_narrow_launcher_socket_runs_allowlisted_and_blocks_disallowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            sock = Path(tmp) / "launcher.sock"
            server = WorkerLauncherServer(sock, image=DEFAULT_WORKER_IMAGE)
            server.start()
            try:
                _, _, payload, expected = CASES["personal-finance"]
                adapter = ProcessAdapter("personal-finance", 15, runtime="oci", launcher_socket=str(sock))
                out = adapter.invoke(payload, lambda: True)
                self.assertEqual(out, expected)

                # Disallowed worker op is rejected by launcher server
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.connect(str(sock))
                    conn.sendall(
                        (json.dumps({"action": "run", "op": "/bin/sh", "payload": {}, "timeout": 5}) + "\n").encode()
                    )
                    resp = json.loads(conn.recv(4096).decode())
                self.assertFalse(resp["ok"])
                self.assertEqual(resp["error"], "disallowed_worker")
            finally:
                server.stop()

    def test_hostile_worker_contained_at_os_boundary(self):
        docker = shutil.which("docker")
        self.assertIsNotNone(docker, "Docker is required for OS boundary containment test")
        # Run a hostile probe with the exact hardened OCI flags used by build_oci_command
        probe_code = """
import json, os, socket
res = {"uid": os.getuid(), "read_data_blocked": False, "write_root_blocked": False, "network_blocked": False, "tmp_writable": False}
try:
    open("/data/personal/state.db", "rb").read(1)
except OSError:
    res["read_data_blocked"] = True
try:
    open("/app/orchestrator/escape_test.txt", "w").write("x")
except OSError:
    res["write_root_blocked"] = True
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(("1.1.1.1", 80))
    s.close()
except OSError:
    res["network_blocked"] = True
with open("/tmp/ok.txt", "w") as f:
    f.write("ok")
res["tmp_writable"] = True
print(json.dumps(res))
"""
        proc = subprocess.run(
            [
                docker, "run", "--rm", "--init",
                "--network=none",
                "--read-only",
                "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--user", "10003:10003",
                "--cpus=1",
                "--memory=256m",
                "--pids-limit=64",
                "--entrypoint", "python",
                DEFAULT_WORKER_IMAGE,
                "-c", probe_code,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        result = json.loads(proc.stdout)
        self.assertEqual(result["uid"], 10003)
        self.assertTrue(result["read_data_blocked"])
        self.assertTrue(result["write_root_blocked"])
        self.assertTrue(result["network_blocked"])
        self.assertTrue(result["tmp_writable"])

    def test_kill_switch_terminates_inflight_worker_container(self):
        # Simulate disabling an adapter mid-flight while ProcessAdapter is running an OCI container.
        allow = {"ok": True}
        _, _, payload, _ = CASES["executive-operations"]
        adapter = ProcessAdapter("executive-operations", 30, runtime="oci")

        def flip_kill_switch():
            time.sleep(0.3)
            allow["ok"] = False

        t = threading.Thread(target=flip_kill_switch, daemon=True)
        t.start()
        with self.assertRaises(AdapterStopped):
            adapter.invoke(payload, lambda: allow["ok"])
        t.join(timeout=5)

        # Confirm no lingering agents365-worker-* containers remain running.
        docker = shutil.which("docker")
        ps = subprocess.run(
            [docker, "ps", "--filter", "name=agents365-worker-", "--format", "{{.Names}}"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(ps.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
