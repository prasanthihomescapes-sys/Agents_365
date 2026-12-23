import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from coding_pilot import Pilot, ROLES, RUN, SOURCE_HASH

ROOT = Path(__file__).resolve().parents[1]


def run_cli(db):
    result = subprocess.run(
        [sys.executable, str(ROOT / "coding_pilot.py"), "--db", str(db)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    return json.loads(result.stdout)


class CodingPilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "pilot.sqlite"

    def open(self):
        pilot = Pilot(self.db)
        self.addCleanup(pilot.close)
        return pilot

    def test_end_to_end_cli_leaves_owner_review_pending(self):
        result = run_cli(self.db)
        self.assertEqual(result["status"], "ready_for_owner_review")
        self.assertEqual(set(result["receipts"]), set(ROLES))
        self.assertEqual(result["patch_sha256"], hashlib.sha256(result["patch"].encode()).hexdigest())
        self.assertEqual([c["actual"] for c in result["checks"]], [375, 0, 0])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT DISTINCT status FROM tasks").fetchall(), [("review",)])

    def test_replay_and_duplicate_submission_keep_one_action_per_role(self):
        first = run_cli(self.db)
        self.assertEqual(run_cli(self.db), first)
        p = self.open()
        payload = {"source_sha256": SOURCE_HASH, "upstream": []}
        first_id = p.o.submit("coding-pilot.triage", payload, RUN + ":triage")
        self.assertEqual(p.o.submit("coding-pilot.triage", payload, "duplicate-ingress"), first_id)
        db = p.o.db
        self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 4)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM coding_receipts").fetchone()[0], 4)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM events WHERE event='coding_receipt_sealed'"
        ).fetchone()[0], 4)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM coding_receipts WHERE role='triage'")

    def test_abrupt_stop_after_receipt_commit_resumes_without_duplicate(self):
        child = subprocess.run(
            [sys.executable, "-c",
             "import os,sys; from coding_pilot import Pilot; "
             "p=Pilot(sys.argv[1]); "
             "assert p.step()['role']=='triage'; os._exit(71)",
             str(self.db)],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(child.returncode, 71, child.stderr)
        with sqlite3.connect(self.db) as db:
            sealed_before = db.execute("SELECT task_id,digest FROM coding_receipts").fetchone()
        result = run_cli(self.db)
        self.assertEqual(result["receipts"]["triage"], sealed_before[1])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT attempts FROM tasks WHERE id=?", (sealed_before[0],)
            ).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM coding_receipts").fetchone()[0], 4)

    def test_completed_task_is_sealed_without_reexecuting_after_restart(self):
        child = subprocess.run(
            [sys.executable, "-c",
             "import os,sys; from coding_pilot import Pilot, RUN, SOURCE_HASH; "
             "p=Pilot(sys.argv[1]); "
             "task=p.o.submit('coding-pilot.triage', {'source_sha256':SOURCE_HASH,'upstream':[]},RUN+':triage'); "
             "assert p.o.run_one()==task; os._exit(73)",
             str(self.db)],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(child.returncode, 73, child.stderr)
        self.assertEqual(run_cli(self.db)["status"], "ready_for_owner_review")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT attempts FROM tasks WHERE kind='coding-pilot.triage'"
            ).fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM coding_receipts WHERE role='triage'"
            ).fetchone()[0], 1)

    def test_expired_claim_retries_with_same_task_and_one_sealed_action(self):
        child = subprocess.run(
            [sys.executable, "-c",
             "import os,sys; "
             "from coding_pilot import Pilot, RUN, SOURCE_HASH; "
             "p=Pilot(sys.argv[1]); "
             "task=p.o.submit('coding-pilot.triage', {'source_sha256':SOURCE_HASH,'upstream':[]},RUN+':triage'); "
             "p.o.claim(); "
             "p.o.db.execute('UPDATE tasks SET expires=0 WHERE id=?',(task,)); os._exit(72)",
             str(self.db)],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(child.returncode, 72, child.stderr)
        self.assertEqual(run_cli(self.db)["status"], "ready_for_owner_review")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT attempts FROM tasks WHERE kind='coding-pilot.triage'"
            ).fetchone()[0], 2)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM coding_receipts WHERE role='triage'"
            ).fetchone()[0], 1)

    def test_rehashed_but_wrong_patch_cannot_reach_owner_review(self):
        p = self.open()
        self.assertEqual(p.step()["role"], "triage")
        self.assertEqual(p.step()["role"], "plan")
        contract, handler, grader = p.o.registry.entries["coding-pilot.build@1"]

        def wrong(payload):
            draft = handler(payload)
            draft["patch"] = draft["patch"].replace("units * unit_cents", "units + unit_cents")
            draft["patch_sha256"] = hashlib.sha256(draft["patch"].encode()).hexdigest()
            return draft

        p.o.registry.entries[contract.identity] = contract, wrong, grader
        self.assertEqual(p.step()["role"], "build")
        self.assertEqual(p.step(), {"status": "waiting", "role": "verify", "attempt": 1})
        self.assertEqual(p.step(), {"status": "blocked", "role": "verify", "attempt": 2})
        self.assertIsNone(p.o.db.execute("SELECT 1 FROM coding_receipts WHERE role='verify'").fetchone())

    def test_tampered_source_or_patch_is_rejected_before_next_role(self):
        for field in ("payload", "output"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                p = Pilot(Path(tmp) / "pilot.sqlite")
                try:
                    p.step()
                    task_id = p.o.db.execute("SELECT task_id FROM coding_receipts").fetchone()[0]
                    task = p.o.get(task_id)
                    value = json.loads(task[field])
                    if field == "payload":
                        value["source_sha256"] = "0" * 64
                    else:
                        value["path"] = "another_file.py"
                    p.o.db.execute(
                        "UPDATE tasks SET " + field + "=? WHERE id=?",
                        (json.dumps(value), task_id),
                    )
                    with self.assertRaises(ValueError):
                        p.step()
                    self.assertEqual(p.o.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
                finally:
                    p.close()

    def test_revoked_adapter_generation_cannot_reuse_sealed_evidence(self):
        p = self.open()
        p.step()
        p.o.set_adapter("coding-pilot.triage@1", False, "fixture-owner", "test quarantine")
        p.o.set_adapter("coding-pilot.triage@1", True, "fixture-owner", "test re-enable")
        with self.assertRaisesRegex(ValueError, "lineage"):
            p.step()
