"""Rollback proof for synthetic staging data only. No deployment or DB targets are accepted."""
import hashlib
import hmac
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from core import encode, fingerprint
from studio_packet_verify import is_digest

VERSION = "studio-rollback-rehearsal-v1"
OID = re.compile(r"[0-9a-f]{40}")
SCENARIOS = ("failed_before_acceptance", "failed_after_acceptance")
FIELDS = ("version", "source_commit", "source_tree", "candidate_snapshot_sha256", "review_receipt_sha256")
BASE_ACTION = "synthetic_completed_action"
NEW_ACTION = "synthetic_candidate_only_action"


class RehearsalBlocked(ValueError):
    """Redaction-safe failure. It never stands for production evidence."""

    def __init__(self, reason, *, missing=()):
        super().__init__(reason)
        self.reason = reason
        self.missing = list(missing)

    def outcome(self):
        return {"status": "isolated_rehearsal_blocked", "reason": self.reason, "missing_evidence": self.missing,
                "live_rollback_gate_satisfied": False, "release_authorized": False, "external_effect": False}


def need(value, reason, *, missing=()):
    if not value:
        raise RehearsalBlocked(reason, missing=missing)


def verify_plan(plan, pin):
    missing = [key for key, v in (("plan", plan), ("independent_plan_pin", pin)) if v is None]
    need(not missing, "missing_rehearsal_evidence", missing=missing)
    need(isinstance(plan, dict) and set(plan) == set(FIELDS), "invalid_rehearsal_plan")
    need(plan["version"] == VERSION and all(isinstance(plan[k], str) and OID.fullmatch(plan[k])
         for k in ("source_commit", "source_tree")) and all(is_digest(plan[k])
         for k in ("candidate_snapshot_sha256", "review_receipt_sha256")), "invalid_rehearsal_provenance")
    need(is_digest(pin) and hmac.compare_digest(fingerprint(plan), pin), "rehearsal_plan_pin_mismatch")


def read_only(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def copy_database(source, destination):
    need(not destination.exists(), "rehearsal_destination_not_fresh")
    with closing(read_only(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def database_evidence(path):
    with closing(read_only(path)) as db:
        need(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
             "rehearsal_database_integrity_failed")
        schema = db.execute("SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        rows = db.execute("SELECT * FROM queue ORDER BY action_id").fetchall()
        return {"schema_sha256": fingerprint(schema), "rows_sha256": fingerprint(rows),
                "action_ids": [row[0] for row in rows]}


def selector(root, release, database):
    temp = root / "selector-new.json"
    target = root / "selector.json"
    with temp.open("x", encoding="utf-8") as output:
        output.write(encode({"release": release, "database": database.name}))
    os.replace(temp, target)
    selected = json.loads(target.read_text(encoding="utf-8"))
    need(selected == {"release": release, "database": database.name}, "rehearsal_selector_verification_failed")
    return selected


def exercise(plan, plan_pin, scenario):
    """Run only within a freshly allocated local fixture; never execute candidate code."""
    verify_plan(plan, plan_pin)
    need(isinstance(scenario, str) and scenario in SCENARIOS, "unknown_rehearsal_scenario")
    try:
        with tempfile.TemporaryDirectory(prefix="studio-rollback-fixture-") as directory:
            root = Path(directory)
            return run_fixture(root, plan, plan_pin, scenario)
    except RehearsalBlocked:
        raise
    except (OSError, sqlite3.Error, ValueError):
        raise RehearsalBlocked("isolated_rehearsal_failed_no_verified_recovery") from None


def run_fixture(root, plan, plan_pin, scenario):
    prior = root / "baseline.sqlite"
    verified_backup = root / "backup.sqlite"
    candidate = root / "candidate.sqlite"
    restored = root / "restored.sqlite"
    archive = root / "candidate_archive.sqlite"
    with closing(sqlite3.connect(prior)) as db, db:
        db.execute("CREATE TABLE queue(action_id TEXT PRIMARY KEY, status TEXT NOT NULL) WITHOUT ROWID")
        db.execute("INSERT INTO queue VALUES (?,'completed')", (BASE_ACTION,))
    baseline = database_evidence(prior)
    before = selector(root, plan["source_tree"], prior)
    copy_database(prior, verified_backup)
    need(database_evidence(verified_backup) == baseline, "rehearsal_backup_does_not_match_baseline")
    backup_pin = file_digest(verified_backup)
    copy_database(verified_backup, candidate)
    with closing(sqlite3.connect(candidate)) as db, db:
        db.execute("ALTER TABLE queue ADD COLUMN candidate_epoch INTEGER NOT NULL DEFAULT 2")
        if scenario == "failed_after_acceptance":
            db.execute("INSERT INTO queue VALUES (?,'accepted',2)", (NEW_ACTION,))
    active = selector(root, plan["candidate_snapshot_sha256"], candidate)
    candidate_state = database_evidence(candidate)
    need(candidate_state["schema_sha256"] != baseline["schema_sha256"], "rehearsal_candidate_not_distinct")
    expected_only = [NEW_ACTION] if scenario == "failed_after_acceptance" else []
    candidate_only = sorted(set(candidate_state["action_ids"]) - set(baseline["action_ids"]))
    need(candidate_only == expected_only, "unexpected_candidate_only_actions")

    # Keep the candidate image distinct from restored state; never replay its accepted work.
    copy_database(candidate, archive)
    need(database_evidence(archive) == candidate_state, "rehearsal_candidate_archive_mismatch")
    need(hmac.compare_digest(file_digest(verified_backup), backup_pin), "rehearsal_backup_provenance_changed")
    copy_database(verified_backup, restored)
    recovered = database_evidence(restored)
    need(recovered == baseline, "rehearsal_restored_state_mismatch")
    after = selector(root, before["release"], restored)
    need(after["release"] == plan["source_tree"] and active["release"] == plan["candidate_snapshot_sha256"],
         "rehearsal_release_restore_mismatch")
    need(database_evidence(archive) == candidate_state, "rehearsal_archive_not_preserved")
    steps = [
        {"phase": "backup_verified", "receipt_sha256": fingerprint([plan_pin, baseline])},
        {"phase": "candidate_selected", "receipt_sha256": fingerprint([plan_pin, active, candidate_state])},
        {"phase": "candidate_archive_verified", "receipt_sha256": fingerprint([plan_pin, candidate_state, candidate_only])},
        {"phase": "baseline_restored", "receipt_sha256": fingerprint([plan_pin, after, recovered])},
    ]
    return {
        "version": VERSION, "mode": "isolated_synthetic_rehearsal", "scenario": scenario,
        "plan_sha256": plan_pin, "source_commit": plan["source_commit"], "source_tree": plan["source_tree"],
        "candidate_snapshot_sha256": plan["candidate_snapshot_sha256"],
        "status": "restored_hold_for_reconciliation" if candidate_only else "restored_no_pending_fixture_work",
        "baseline_schema_sha256": baseline["schema_sha256"], "restored_schema_sha256": recovered["schema_sha256"],
        "baseline_rows_sha256": baseline["rows_sha256"], "restored_rows_sha256": recovered["rows_sha256"],
        "archived_candidate_state_sha256": fingerprint(candidate_state), "unreconciled_fixture_actions": len(candidate_only),
        "steps": steps, "duplicate_actions_replayed": 0,
        "live_rollback_gate_satisfied": False, "release_authorized": False, "external_effect": False,
    }
