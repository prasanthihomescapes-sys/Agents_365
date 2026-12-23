"""Synthetic Studio rollback on a disposable PostgreSQL cluster; no external database targets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ("before_acceptance", "after_acceptance")
OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TOOLS = ("initdb", "pg_ctl", "psql", "pg_dump", "pg_restore", "createdb")
PORT = "5432"
SCHEMA = """SELECT json_build_object(
  'columns',(SELECT json_agg(row_to_json(c) ORDER BY ordinal_position) FROM
    (SELECT column_name,ordinal_position,data_type,is_nullable,column_default
     FROM information_schema.columns WHERE table_schema='public' AND table_name='queue') c),
  'constraints',(SELECT json_agg(pg_get_constraintdef(oid) ORDER BY conname)
    FROM pg_constraint WHERE conrelid='public.queue'::regclass),
  'indexes',(SELECT json_agg(indexdef ORDER BY indexname) FROM pg_indexes
    WHERE schemaname='public' AND tablename='queue'))"""
ROWS = """SELECT COALESCE(json_agg(to_jsonb(q) ORDER BY action_id), '[]'::json)
          FROM public.queue q"""
BASE_ID = "synthetic_completed_action"
NEW_ID = "synthetic_candidate_only_action"


class Blocked(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise Blocked(code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, timeout=15).strip()


def source():
    head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    require(OID.fullmatch(head) and OID.fullmatch(tree), "git_identity_invalid")
    require(not git("status", "--porcelain", "--untracked-files=no"), "tracked_checkout_not_clean")
    return {"commit": head, "tree": tree}


class Cluster:
    def __init__(self, root):
        self.root = root
        self.data = root / "data"
        self.env = {"PATH": os.defpath, "HOME": str(root), "LANG": "C",
                    "PGHOST": str(root), "PGPORT": PORT, "PGUSER": "fixture",
                    "PGCONNECT_TIMEOUT": "5"}
        # Used solely for dynamic libraries of a locally extracted distro toolchain.
        if "LD_LIBRARY_PATH" in os.environ:
            self.env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        self.tools = {name: shutil.which(name) for name in TOOLS}
        require(all(self.tools.values()), "postgres_toolchain_missing")

    def run(self, tool, *args):
        try:
            return subprocess.run([self.tools[tool], *map(str, args)], env=self.env, check=True,
                                  capture_output=True, text=True, timeout=45).stdout.strip()
        except (subprocess.SubprocessError, OSError):
            raise Blocked(f"postgres_{tool}_failed") from None

    def start(self):
        self.run("initdb", "-D", self.data, "-U", "fixture", "--auth-local=trust",
                 "--auth-host=reject", "--no-locale", "--encoding=UTF8", "--data-checksums")
        # The socket directory is private to this process's uid. Never listen on TCP.
        self.run("pg_ctl", "-D", self.data, "-l", self.root / "server.log",
                 "-o", f"-c listen_addresses='' -c unix_socket_directories='{self.root}' -p {PORT}",
                 "-w", "start")
        require(json.loads(self.sql("postgres", """SELECT json_build_object(
            'tcp', current_setting('listen_addresses'), 'socket', current_setting('unix_socket_directories'),
            'checksums', current_setting('data_checksums'))"""))
            == {"tcp": "", "socket": str(self.root), "checksums": "on"}, "postgres_isolation_not_verified")

    def stop(self):
        if (self.data / "postmaster.pid").is_file():
            self.run("pg_ctl", "-D", self.data, "-m", "immediate", "-w", "stop")

    def sql(self, db, statement):
        return self.run("psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-d", db, "-c", statement)

    def snapshot(self, db):
        return {"schema": json.loads(self.sql(db, SCHEMA)), "rows": json.loads(self.sql(db, ROWS))}

    def dump(self, db, path):
        require(not path.exists(), "backup_path_already_used")
        self.run("pg_dump", "-Fc", "--no-owner", "--no-privileges", "-f", path, db)
        return digest(path.read_bytes())

    def restore(self, path, expected, db):
        require(path.is_file() and isinstance(expected, str), "required_backup_evidence_missing")
        require(digest(path.read_bytes()) == expected, "postgres_backup_digest_mismatch")
        self.run("createdb", db)
        self.run("pg_restore", "--exit-on-error", "--single-transaction", "--no-owner",
                 "--no-privileges", "-d", db, path)


def expect_block(operation, reason):
    try:
        operation()
    except Blocked as exc:
        require(str(exc) == reason, "unexpected_negative_case_outcome")
        return reason
    raise Blocked("negative_case_did_not_fail_closed")


def scenario(pg, name):
    prefix = "b" if name == "before_acceptance" else "a"
    base, candidate, archive, restored = (f"{prefix}_{suffix}" for suffix in ("base", "cand", "arc", "rest"))
    pg.run("createdb", base)
    pg.sql(base, f"""CREATE TABLE public.queue(action_id TEXT PRIMARY KEY, status TEXT NOT NULL
           CHECK (status IN ('completed','accepted'))); INSERT INTO public.queue VALUES ('{BASE_ID}','completed')""")
    baseline = pg.snapshot(base)
    backup = pg.root / f"{prefix}-baseline.dump"
    backup_pin = pg.dump(base, backup)
    pg.restore(backup, backup_pin, candidate)
    require(pg.snapshot(candidate) == baseline, "backup_does_not_match_baseline")
    pg.sql(candidate, "ALTER TABLE public.queue ADD COLUMN candidate_epoch INTEGER NOT NULL DEFAULT 2")
    expected_only = []
    if name == "after_acceptance":
        pg.sql(candidate, f"INSERT INTO public.queue VALUES ('{NEW_ID}','accepted',2)")
        expected_only = [{"action_id": NEW_ID, "status": "accepted", "candidate_epoch": 2}]
    candidate_state = pg.snapshot(candidate)
    require(candidate_state["schema"] != baseline["schema"], "candidate_schema_not_distinct")
    only = [row for row in candidate_state["rows"] if row["action_id"] != BASE_ID]
    require(only == expected_only, "candidate_only_work_mismatch")
    archive_path = pg.root / f"{prefix}-candidate.dump"
    archive_pin = pg.dump(candidate, archive_path)
    pg.restore(archive_path, archive_pin, archive)
    pg.restore(backup, backup_pin, restored)
    recovered = pg.snapshot(restored)
    require(recovered == baseline, "postgres_restore_state_mismatch")
    require(pg.snapshot(archive) == candidate_state, "postgres_candidate_archive_mismatch")
    return {"scenario": name, "baseline_state_sha256": fingerprint(baseline),
            "restored_state_sha256": fingerprint(recovered), "backup_sha256": backup_pin,
            "archive_sha256": archive_pin, "verified_archive_state_sha256": fingerprint(candidate_state),
            "held_for_reconciliation": len(only), "duplicate_actions_replayed": 0}


def rehearse(identity):
    with tempfile.TemporaryDirectory(prefix="a365-pg-", dir="/tmp") as directory:
        pg = Cluster(Path(directory))
        try:
            pg.start()
            scenarios = [scenario(pg, name) for name in SCENARIOS]
            missing = expect_block(lambda: pg.restore(pg.root / "missing.dump", None, "missing"),
                                   "required_backup_evidence_missing")
            good = pg.root / "a-baseline.dump"
            changed = expect_block(lambda: pg.restore(good, "0"*64, "changed"),
                                   "postgres_backup_digest_mismatch")
            bad = pg.root / "incompatible.dump"
            bad.write_bytes(b"not a PostgreSQL archive")
            incompatible = expect_block(lambda: pg.restore(bad, digest(bad.read_bytes()), "badformat"),
                                        "postgres_pg_restore_failed")
            require(pg.sql("badformat", "SELECT to_regclass('public.queue') IS NULL") == "t",
                    "failed_restore_left_partial_state")
            return {**identity, "postgres_version_num": int(pg.sql("postgres", "SHOW server_version_num")),
                    "scenarios": scenarios, "blocked_cases": [missing, changed, incompatible]}
        finally:
            pg.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    boundary = {"schema": "agents365-isolated-postgres-rollback-v1",
                "mode": "isolated_synthetic", "production_gate_satisfied": False,
                "release_authorized": False}
    identity = {}
    try:
        identity = source()
        report = rehearse(identity)
        require(source() == identity, "source_changed_during_rehearsal")
        print(json.dumps({**boundary, **report, "status": "verified"}, sort_keys=True))
        return 0
    except (Blocked, subprocess.SubprocessError, OSError, ValueError) as exc:
        code = str(exc) if isinstance(exc, Blocked) else "postgres_rehearsal_evidence_unavailable"
        print(json.dumps({**boundary, **identity, "status": "blocked", "reason": code}, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
