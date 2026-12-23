"""Durable versioned Studio skill registry with human-approved promotion and rollback.

Deterministic @1 defaults remain active until two distinct human approvals bind
the exact candidate spec digest. Evaluation uses frozen training cohorts and
prospective holdouts through studio_eval_gate. No paid model calls.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from core import fingerprint
from engineering_roles import CATALOG, FIXTURE, ROLES, VERSION as STUDIO_VERSION, grade, outputs
from studio_eval_gate import (
    COHORT_MODE, GATES, MAX_CASES, METRICS, MIN_HOLDOUT, MIN_TRAIN, VERSION as EVAL_VERSION,
    cohort_grade, learning_gate,
)
from studio_packet_verify import is_digest

REGISTRY_VERSION = "studio-skill-registry-v1"
STATUSES = ("candidate", "active", "superseded", "rolled_back", "withdrawn", "rejected", "expired")
CLOSED_CANDIDATE = ("withdrawn", "rejected", "expired")
DEFAULT_SKILLS = {
    "requirements": "requirements.prd-binding",
    "delivery": "delivery.scoped-dispatch",
    "architecture": "architecture.base-components",
    "ux": "ux.streamlit-control-labels",
    "data": "data.structured-artifact-validation",
    "infrastructure": "infrastructure.container-base-pins",
    "network": "network.container-exposure-delta",
    "security": "security.redacted-credential-scan",
    "build_systems": "ci.syntax-and-dependency-lock",
    "build": "build.offline-replay",
    "code_review": "review.python-public-definitions",
    "qa": "qa.isolated-studio-unit",
    "docs": "docs.staged-local-links",
    "operations": "reliability.reconcile-builder-and-qa",
    "release": "release.exact-candidate-review-gate",
}
SKILL_IDS = tuple(DEFAULT_SKILLS[role] for role in ROLES)
ROLE_FOR_SKILL = {skill_id: role for role, skill_id in DEFAULT_SKILLS.items()}
TRAIN_COUNT = MIN_TRAIN
HOLDOUT_COUNT = MIN_HOLDOUT
WINDOW = 7 * 86400


class SkillBlocked(ValueError):
    """Operator-safe registry error."""


def need(ok, message):
    if not ok:
        raise SkillBlocked(message)


def default_spec(skill_id, version=1):
    need(skill_id in ROLE_FOR_SKILL, "Unknown Studio skill.")
    need(type(version) is int and version >= 1, "Skill version must be a positive integer.")
    role = ROLE_FOR_SKILL[skill_id]
    return {
        "registry_version": REGISTRY_VERSION,
        "studio_version": STUDIO_VERSION,
        "skill_id": skill_id,
        "version": version,
        "role": role,
        "title": CATALOG[role],
        "implementation": "studio-v2-deterministic",
        "contract": f"studio.{role}@1",
        "identity": f"{skill_id}@{version}",
    }


def spec_digest(spec):
    return fingerprint(spec)


def configured_path():
    """Return the durable registry path shared by the workbench and consumers."""
    explicit = os.environ.get("AGENTS365_STUDIO_SKILL_REGISTRY")
    if explicit:
        return Path(explicit)
    home = os.environ.get("AGENTS365_STUDIO_HOME")
    if home:
        return Path(home) / "skill-registry.sqlite"
    return None


def active_skill(default_identity):
    """Return a re-verified active identity, or the deterministic @1 default.

    This is a read path: invalid active rows are not reused and the database is
    not rewritten here. Callers receive the last verified prior identity.
    """
    if not isinstance(default_identity, str) or "@" not in default_identity:
        return default_identity
    skill_id, _, _version = default_identity.rpartition("@")
    path = configured_path()
    if path is None or not path.is_file() or skill_id not in ROLE_FOR_SKILL:
        return default_identity
    registry = SkillRegistry(path, readonly=True)
    try:
        return registry.verified_identity(skill_id, default_identity)
    except (SkillBlocked, sqlite3.Error, ValueError, TypeError, KeyError):
        return default_identity
    finally:
        registry.close()


def _connect(path, readonly=False):
    path = Path(path)
    if readonly:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    os.chmod(path, 0o600)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


class SkillRegistry:
    def __init__(self, path, *, readonly=False):
        self.path = Path(path)
        self.readonly = readonly
        self.db = _connect(self.path, readonly=readonly)
        if readonly:
            return
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS skills (
          skill_id TEXT PRIMARY KEY, active_version INTEGER NOT NULL, updated REAL NOT NULL,
          train_after INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS skill_versions (
          skill_id TEXT NOT NULL, version INTEGER NOT NULL, spec TEXT NOT NULL, digest TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('candidate','active','superseded','rolled_back','withdrawn','rejected','expired')),
          supersedes INTEGER, rollback_to INTEGER, created REAL NOT NULL,
          PRIMARY KEY(skill_id, version), UNIQUE(digest)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_skill
          ON skill_versions(skill_id) WHERE status='active';
        CREATE UNIQUE INDEX IF NOT EXISTS one_candidate_skill
          ON skill_versions(skill_id) WHERE status='candidate';
        CREATE TABLE IF NOT EXISTS skill_cases (
          id INTEGER PRIMARY KEY, skill_id TEXT NOT NULL, content_hash TEXT NOT NULL,
          payload TEXT NOT NULL, submitted REAL NOT NULL, accepted INTEGER NOT NULL DEFAULT 0,
          reviewer TEXT, reviewed REAL, UNIQUE(skill_id, content_hash)
        );
        CREATE TABLE IF NOT EXISTS skill_cohorts (
          digest TEXT PRIMARY KEY, skill_id TEXT NOT NULL, version INTEGER NOT NULL,
          proposal_watermark INTEGER NOT NULL, frozen_at INTEGER NOT NULL, plan TEXT NOT NULL,
          plan_sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS skill_evidence (
          digest TEXT NOT NULL, stage TEXT NOT NULL CHECK(stage IN ('train','holdout')),
          case_id INTEGER NOT NULL, content_hash TEXT NOT NULL,
          PRIMARY KEY(digest, case_id), UNIQUE(digest, content_hash)
        );
        CREATE TABLE IF NOT EXISTS skill_evaluations (
          digest TEXT PRIMARY KEY, evaluation TEXT NOT NULL, evaluation_sha256 TEXT NOT NULL,
          baseline TEXT NOT NULL, candidate TEXT NOT NULL, created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS skill_approvals (
          digest TEXT NOT NULL, stage TEXT NOT NULL CHECK(stage IN ('investigate','promote','rollback')),
          reviewer TEXT NOT NULL, approval TEXT NOT NULL, approval_sha256 TEXT NOT NULL,
          created REAL NOT NULL, PRIMARY KEY(digest, stage)
        );
        CREATE TABLE IF NOT EXISTS skill_receipts (
          id INTEGER PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, details TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS skill_cohort_no_update BEFORE UPDATE ON skill_cohorts
          BEGIN SELECT RAISE(ABORT,'immutable skill cohort'); END;
        CREATE TRIGGER IF NOT EXISTS skill_cohort_no_delete BEFORE DELETE ON skill_cohorts
          BEGIN SELECT RAISE(ABORT,'immutable skill cohort'); END;
        CREATE TRIGGER IF NOT EXISTS skill_evidence_no_update BEFORE UPDATE ON skill_evidence
          BEGIN SELECT RAISE(ABORT,'immutable skill evidence'); END;
        CREATE TRIGGER IF NOT EXISTS skill_evidence_no_delete BEFORE DELETE ON skill_evidence
          BEGIN SELECT RAISE(ABORT,'immutable skill evidence'); END;
        CREATE TRIGGER IF NOT EXISTS skill_approval_no_update BEFORE UPDATE ON skill_approvals
          BEGIN SELECT RAISE(ABORT,'immutable skill approval'); END;
        CREATE TRIGGER IF NOT EXISTS skill_approval_no_delete BEFORE DELETE ON skill_approvals
          BEGIN SELECT RAISE(ABORT,'immutable skill approval'); END;
        CREATE TRIGGER IF NOT EXISTS skill_eval_no_update BEFORE UPDATE ON skill_evaluations
          BEGIN SELECT RAISE(ABORT,'immutable skill evaluation'); END;
        CREATE TRIGGER IF NOT EXISTS skill_eval_no_delete BEFORE DELETE ON skill_evaluations
          BEGIN SELECT RAISE(ABORT,'immutable skill evaluation'); END;
        CREATE TRIGGER IF NOT EXISTS skill_case_review_immutable BEFORE UPDATE ON skill_cases
          WHEN OLD.reviewed IS NOT NULL
          BEGIN SELECT RAISE(ABORT,'immutable skill case review'); END;
        CREATE TRIGGER IF NOT EXISTS skill_receipt_no_update BEFORE UPDATE ON skill_receipts
          BEGIN SELECT RAISE(ABORT,'immutable skill receipt'); END;
        CREATE TRIGGER IF NOT EXISTS skill_receipt_no_delete BEFORE DELETE ON skill_receipts
          BEGIN SELECT RAISE(ABORT,'immutable skill receipt'); END;
        """)
        self._ensure_training_window_column()
        with self.tx():
            self._seed()

    def _ensure_training_window_column(self):
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(skills)")}
        if "train_after" not in columns:
            self.db.execute("ALTER TABLE skills ADD COLUMN train_after INTEGER NOT NULL DEFAULT 0")

    def close(self):
        self.db.close()

    @contextmanager
    def tx(self):
        need(not self.readonly, "Registry is read-only.")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def receipt(self, event, **details):
        self.db.execute("INSERT INTO skill_receipts(at,event,details) VALUES (?,?,?)",
                        (time.time(), event, json.dumps(details, sort_keys=True)))

    def _seed(self):
        now = time.time()
        for skill_id in SKILL_IDS:
            spec = default_spec(skill_id, 1)
            digest = spec_digest(spec)
            self.db.execute(
                "INSERT OR IGNORE INTO skills(skill_id, active_version, updated, train_after) VALUES (?,?,?,?)",
                (skill_id, 1, now, 0))
            self.db.execute(
                "INSERT OR IGNORE INTO skill_versions VALUES (?,?,?,?,?,?,?,?)",
                (skill_id, 1, json.dumps(spec, sort_keys=True), digest, "active", None, None, now),
            )

    def list_skills(self):
        rows = []
        for skill_id in SKILL_IDS:
            active = self.active(skill_id)
            candidate = self.candidate(skill_id)
            versions = [dict(row) for row in self.db.execute(
                "SELECT skill_id,version,digest,status,supersedes,rollback_to,created FROM skill_versions WHERE skill_id=? ORDER BY version",
                (skill_id,))]
            rows.append({"skill_id": skill_id, "role": ROLE_FOR_SKILL[skill_id],
                         "active": active, "candidate": candidate, "versions": versions,
                         "next_version": self.next_version(skill_id),
                         "train_after": self.training_floor(skill_id)})
        return rows

    def next_version(self, skill_id):
        row = self.db.execute(
            "SELECT coalesce(max(version),0) FROM skill_versions WHERE skill_id=?", (skill_id,)).fetchone()
        return int(row[0]) + 1

    def active(self, skill_id):
        row = self.db.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? AND status='active'", (skill_id,)).fetchone()
        return self._version_view(row) if row else None

    def candidate(self, skill_id):
        row = self.db.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? AND status='candidate'", (skill_id,)).fetchone()
        return self._version_view(row) if row else None

    def version(self, skill_id, version):
        row = self.db.execute(
            "SELECT * FROM skill_versions WHERE skill_id=? AND version=?", (skill_id, version)).fetchone()
        return self._version_view(row) if row else None

    def by_digest(self, digest):
        row = self.db.execute("SELECT * FROM skill_versions WHERE digest=?", (digest,)).fetchone()
        return self._version_view(row) if row else None

    def _version_view(self, row):
        spec = json.loads(row["spec"])
        return {
            "skill_id": row["skill_id"], "version": row["version"], "digest": row["digest"],
            "status": row["status"], "supersedes": row["supersedes"], "rollback_to": row["rollback_to"],
            "identity": spec["identity"], "spec": spec, "created": row["created"],
        }

    def content_hash(self, skill_id, payload):
        return fingerprint([skill_id, payload])

    def submit_case(self, skill_id, payload):
        need(skill_id in ROLE_FOR_SKILL, "Unknown Studio skill.")
        need(isinstance(payload, dict), "Case payload must be an object.")
        digest = self.content_hash(skill_id, payload)
        with self.tx():
            existing = self.db.execute(
                "SELECT id FROM skill_cases WHERE skill_id=? AND content_hash=?", (skill_id, digest)).fetchone()
            if existing:
                return existing["id"]
            cur = self.db.execute(
                "INSERT INTO skill_cases(skill_id,content_hash,payload,submitted) VALUES (?,?,?,?)",
                (skill_id, digest, json.dumps(payload, sort_keys=True), time.time()))
            self.receipt("case_submitted", skill_id=skill_id, case_id=cur.lastrowid, content_hash=digest)
            return cur.lastrowid

    def review_case(self, case_id, accepted, reviewer):
        need(reviewer and type(accepted) is bool, "Owner review required.")
        with self.tx():
            row = self.db.execute("SELECT * FROM skill_cases WHERE id=?", (case_id,)).fetchone()
            need(row is not None, "Unknown case.")
            need(row["reviewed"] is None, "Case review is immutable.")
            self.db.execute("UPDATE skill_cases SET accepted=?, reviewer=?, reviewed=? WHERE id=?",
                            (int(accepted), reviewer, time.time(), case_id))
            self.receipt("case_reviewed", case_id=case_id, accepted=accepted, reviewer=reviewer)

    def training_floor(self, skill_id):
        need(skill_id in ROLE_FOR_SKILL, "Unknown Studio skill.")
        row = self.db.execute("SELECT train_after FROM skills WHERE skill_id=?", (skill_id,)).fetchone()
        need(row is not None, "Unknown Studio skill.")
        return int(row["train_after"])

    def _skill_case_watermark(self, skill_id):
        return int(self.db.execute(
            "SELECT coalesce(max(id),0) FROM skill_cases WHERE skill_id=?", (skill_id,)).fetchone()[0])

    def _advance_training_window(self, skill_id, reviewer, reason):
        floor = max(self.training_floor(skill_id), self._skill_case_watermark(skill_id))
        self.db.execute("UPDATE skills SET train_after=?, updated=? WHERE skill_id=?",
                        (floor, time.time(), skill_id))
        self.receipt("training_window_advanced", skill_id=skill_id, reviewer=reviewer,
                     train_after=floor, reason=reason)
        return floor

    def reset_training_window(self, skill_id, reviewer):
        """Owner-attributed start of a new training cohort after the current case watermark."""
        need(skill_id in ROLE_FOR_SKILL and reviewer, "Owner training-window reset required.")
        self._commit_stale_candidate_expiry(skill_id)
        with self.tx():
            need(self.candidate(skill_id) is None, "Close the open candidate before starting a new training cohort.")
            return self._advance_training_window(skill_id, reviewer, "owner_reset")

    def _window_cases(self, skill_id, *, after=0, through=None):
        sql = "SELECT * FROM skill_cases WHERE skill_id=? AND id>?"
        args = [skill_id, after]
        if through is not None:
            sql += " AND id<=?"
            args.append(through)
        return self.db.execute(sql + " ORDER BY id", args).fetchall()

    def _clean_cohort(self, rows, minimum, label):
        need(rows, f"{label} is empty.")
        need(all(row["reviewed"] is not None for row in rows), f"{label} has unreviewed cases.")
        need(all(row["accepted"] == 1 for row in rows), f"{label} has rejected cases.")
        need(len(rows) >= minimum, f"Insufficient {label}.")
        need(len(rows) <= MAX_CASES, f"{label} exceeds the cohort size limit.")
        hashes = []
        for row in rows:
            payload = json.loads(row["payload"])
            digest = self.content_hash(row["skill_id"], payload)
            need(digest == row["content_hash"], f"{label} content hash mismatch.")
            hashes.append(digest)
        need(len(set(hashes)) == len(hashes), f"{label} content is not distinct.")
        return rows

    def propose(self, skill_id, spec):
        need(skill_id in ROLE_FOR_SKILL, "Unknown Studio skill.")
        need(isinstance(spec, dict), "Candidate spec must be an object.")
        expired = self._commit_stale_candidate_expiry(skill_id)
        with self.tx():
            active = self.active(skill_id)
            need(active is not None, "Active skill version is missing.")
            need(self.candidate(skill_id) is None, "Skill already has a candidate.")
            version = self.next_version(skill_id)
            expected = {**default_spec(skill_id, version), **{k: spec[k] for k in spec if k in ("notes", "implementation")}}
            expected["skill_id"] = skill_id
            expected["version"] = version
            expected["identity"] = f"{skill_id}@{version}"
            expected["role"] = ROLE_FOR_SKILL[skill_id]
            digest = spec_digest(expected)
            train_after = self.training_floor(skill_id)
            try:
                training = self._clean_cohort(
                    self._window_cases(skill_id, after=train_after), TRAIN_COUNT, "training cases")
            except SkillBlocked:
                if expired:
                    raise SkillBlocked("Candidate expired; submit a new training cohort.")
                raise
            watermark = self.db.execute("SELECT coalesce(max(id),0) FROM skill_cases").fetchone()[0]
            now = int(time.time())
            plan = self._plan(skill_id, active, digest, training, watermark, now)
            self.db.execute(
                "INSERT INTO skill_versions VALUES (?,?,?,?,?,?,?,?)",
                (skill_id, version, json.dumps(expected, sort_keys=True), digest, "candidate",
                 active["version"], active["version"], now))
            self.db.execute(
                "INSERT INTO skill_cohorts VALUES (?,?,?,?,?,?,?)",
                (digest, skill_id, version, watermark, int(now), json.dumps(plan, sort_keys=True), fingerprint(plan)))
            for row in training:
                self.db.execute("INSERT INTO skill_evidence VALUES (?,?,?,?)",
                                (digest, "train", row["id"], row["content_hash"]))
            self.receipt("candidate_proposed", skill_id=skill_id, version=version, digest=digest,
                         watermark=watermark, train_after=train_after, training=len(training))
        return self.by_digest(digest)

    def _plan(self, skill_id, active, digest, training, watermark, now):
        feedback = sorted(row["content_hash"] for row in training)
        return {
            "version": EVAL_VERSION, "mode": COHORT_MODE, "subject_sha256": digest,
            "grader_sha256": fingerprint(["studio-skill-grader", skill_id, STUDIO_VERSION]),
            "baseline_sha256": active["digest"],
            "weights": dict(zip(METRICS, (50, 30, 20))),
            "targets": dict.fromkeys(METRICS, 100),
            "max_plan_drift": 0, "max_case_regression": 0, "min_weighted_gain": 0,
            "feedback_ids": feedback, "holdout_ids": [],
            "proposal_watermark": watermark, "frozen_at": now, "expires_at": now + WINDOW,
        }

    def _score_case(self, skill_id, payload, spec):
        role = ROLE_FOR_SKILL[skill_id]
        request = payload.get("request", FIXTURE)
        role_payload = {
            "job": payload.get("job") or fingerprint([STUDIO_VERSION, request, False]),
            "request": request, "sample": False, "fixture_digest": None,
            "previous": payload.get("previous") or ["0" * 64] * ROLES.index(role),
        }
        if role == "requirements":
            role_payload["previous"] = []
        try:
            result = outputs(role, role_payload, STUDIO_VERSION)
            passed = bool(grade(role, role_payload, result)["passed"])
        except (ValueError, TypeError, KeyError):
            result, passed = None, False
        identity_ok = spec.get("identity") == f"{skill_id}@{spec.get('version')}"
        metrics = {
            "correctness_quality": 100 if passed else 0,
            "efficiency": 100 if passed else 0,
            "reliability": 100 if passed and identity_ok else 0,
        }
        gates = {
            "correctness": passed,
            "policy": spec.get("implementation") == "studio-v2-deterministic",
            "provenance": identity_ok and spec.get("skill_id") == skill_id,
            "spend_limit": True,
        }
        return metrics, gates, result

    def evaluate(self, digest, *, now=None):
        cohort_preview = self.db.execute("SELECT frozen_at, skill_id FROM skill_cohorts WHERE digest=?", (digest,)).fetchone()
        floor = (int(cohort_preview["frozen_at"]) + 2) if cohort_preview else int(time.time())
        now = int(max(int(time.time() if now is None else now), floor))
        candidate = self.by_digest(digest)
        need(candidate and candidate["status"] == "candidate", "Candidate digest is not current.")
        cohort = self.db.execute("SELECT * FROM skill_cohorts WHERE digest=?", (digest,)).fetchone()
        need(cohort is not None, "Frozen cohort is missing.")
        need(now < int(cohort["frozen_at"]) + WINDOW, "Candidate evaluation window has expired.")
        training_refs = self.db.execute(
            "SELECT * FROM skill_evidence WHERE digest=? AND stage='train' ORDER BY case_id", (digest,)).fetchall()
        need(len(training_refs) >= TRAIN_COUNT, "Frozen training evidence is incomplete.")
        holdout = self._clean_cohort(
            self._window_cases(candidate["skill_id"], after=cohort["proposal_watermark"]),
            HOLDOUT_COUNT, "prospective holdout")
        train_hashes = {row["content_hash"] for row in training_refs}
        hold_hashes = [row["content_hash"] for row in holdout]
        need(not train_hashes & set(hold_hashes), "Holdout overlaps frozen training content.")
        for row in holdout:
            need(row["id"] > cohort["proposal_watermark"], "Holdout was not submitted after the proposal.")
        plan = json.loads(cohort["plan"])
        plan["holdout_ids"] = sorted(hold_hashes)
        plan_pin = fingerprint(plan)
        active = self.active(candidate["skill_id"])
        need(active is not None and active["digest"] == plan["baseline_sha256"], "Candidate baseline is stale.")
        baseline_cases, candidate_cases = [], []
        observed_at = now
        for row in holdout:
            payload = json.loads(row["payload"])
            base_metrics, base_gates, _ = self._score_case(candidate["skill_id"], payload, active["spec"])
            new_metrics, new_gates, _ = self._score_case(candidate["skill_id"], payload, candidate["spec"])
            submitted_marker = int(row["id"])
            baseline_cases.append({"id": row["content_hash"], "metrics": base_metrics, "gates": base_gates,
                                   "submitted_at": submitted_marker})
            candidate_cases.append({"id": row["content_hash"], "metrics": new_metrics, "gates": new_gates,
                                    "submitted_at": submitted_marker})
        baseline = {
            "version": EVAL_VERSION, "mode": COHORT_MODE, "side": "baseline", "protocol_sha256": plan_pin,
            "subject_sha256": digest, "artifact_sha256": active["digest"],
            "grader_sha256": plan["grader_sha256"], "observed_at": plan["frozen_at"] + 1, "cases": baseline_cases,
        }
        observed = {
            "version": EVAL_VERSION, "mode": COHORT_MODE, "side": "candidate", "protocol_sha256": plan_pin,
            "subject_sha256": digest, "artifact_sha256": digest,
            "grader_sha256": plan["grader_sha256"], "observed_at": max(plan["frozen_at"] + 2, observed_at),
            "cases": candidate_cases,
        }
        evaluation = cohort_grade(plan, plan_pin, baseline, fingerprint(baseline), observed, fingerprint(observed),
                                  digest, now=now)
        with self.tx():
            frozen = self.db.execute(
                "SELECT count(*) FROM skill_evidence WHERE digest=? AND stage='holdout'", (digest,)).fetchone()[0]
            if not frozen:
                for row in holdout:
                    self.db.execute("INSERT INTO skill_evidence VALUES (?,?,?,?)",
                                    (digest, "holdout", row["id"], row["content_hash"]))
            existing = self.db.execute("SELECT evaluation FROM skill_evaluations WHERE digest=?", (digest,)).fetchone()
            if existing:
                return json.loads(existing["evaluation"])
            self.db.execute("INSERT INTO skill_evaluations VALUES (?,?,?,?,?,?)",
                            (digest, json.dumps(evaluation, sort_keys=True), fingerprint(evaluation),
                             json.dumps(baseline, sort_keys=True), json.dumps(observed, sort_keys=True), time.time()))
            self.receipt("candidate_evaluated", digest=digest, status=evaluation["status"],
                         evaluation_sha256=fingerprint(evaluation), holdout=len(holdout))
        return evaluation

    def stored_evaluation(self, digest):
        row = self.db.execute("SELECT evaluation FROM skill_evaluations WHERE digest=?", (digest,)).fetchone()
        return json.loads(row["evaluation"]) if row else None

    def _approval(self, stage, evaluation_pin, proposal, prior, reviewer, now):
        return {
            "version": EVAL_VERSION, "mode": COHORT_MODE, "stage": stage,
            "evaluation_sha256": evaluation_pin, "proposal_sha256": proposal,
            "investigation_pin": prior, "approved_at": now, "expires_at": now + WINDOW,
            "reviewer": reviewer,
        }

    def investigate(self, digest, reviewer, *, now=None):
        need(reviewer, "Investigator identity required.")
        candidate = self.by_digest(digest)
        need(candidate and candidate["status"] == "candidate", "Candidate digest is not current.")
        row = self.db.execute("SELECT * FROM skill_evaluations WHERE digest=?", (digest,)).fetchone()
        need(row is not None, "Evaluate the candidate before investigation.")
        evaluation = json.loads(row["evaluation"])
        now = max(int(time.time() if now is None else now), evaluation["observed_at"])
        approval = self._approval("investigate", row["evaluation_sha256"], None, None, reviewer, now)
        gate_approval = {k: approval[k] for k in approval if k != "reviewer"}
        learning_gate(evaluation, row["evaluation_sha256"], gate_approval, fingerprint(gate_approval),
                      stage="investigate", now=now)
        with self.tx():
            self.db.execute("INSERT INTO skill_approvals VALUES (?,?,?,?,?,?)",
                            (digest, "investigate", reviewer, json.dumps(approval, sort_keys=True),
                             fingerprint(gate_approval), time.time()))
            self.receipt("candidate_investigated", digest=digest, reviewer=reviewer,
                         approval_sha256=fingerprint(gate_approval))
        return approval

    def promote(self, digest, reviewer, *, now=None):
        need(reviewer, "Promoter identity required.")
        candidate = self.by_digest(digest)
        need(candidate and candidate["status"] == "candidate", "Candidate digest is not current.")
        evaluation_row = self.db.execute("SELECT * FROM skill_evaluations WHERE digest=?", (digest,)).fetchone()
        investigation = self.db.execute(
            "SELECT * FROM skill_approvals WHERE digest=? AND stage='investigate'", (digest,)).fetchone()
        need(evaluation_row is not None and investigation is not None, "Investigation approval is required.")
        need(investigation["reviewer"] != reviewer, "Promotion requires a distinct human approval.")
        evaluation = json.loads(evaluation_row["evaluation"])
        inquiry = json.loads(investigation["approval"])
        gate_inquiry = {k: inquiry[k] for k in inquiry if k != "reviewer"}
        now = max(int(time.time() if now is None else now), inquiry["approved_at"] + 1)
        approval = self._approval("promote", evaluation_row["evaluation_sha256"], digest,
                                  investigation["approval_sha256"], reviewer, now)
        gate_approval = {k: approval[k] for k in approval if k != "reviewer"}
        learning_gate(evaluation, evaluation_row["evaluation_sha256"], gate_inquiry, investigation["approval_sha256"],
                      stage="promote", now=approval["approved_at"], promotion=gate_approval,
                      promotion_pin=fingerprint(gate_approval), proposal_sha256=digest)
        with self.tx():
            current = self.db.execute(
                "SELECT * FROM skill_versions WHERE digest=? AND status='candidate'", (digest,)).fetchone()
            need(current is not None, "Candidate changed before promotion.")
            active = self.db.execute(
                "SELECT * FROM skill_versions WHERE skill_id=? AND status='active'", (current["skill_id"],)).fetchone()
            need(active is not None and active["version"] == current["supersedes"], "Active version changed.")
            self.db.execute("UPDATE skill_versions SET status='superseded' WHERE skill_id=? AND version=?",
                            (current["skill_id"], active["version"]))
            self.db.execute("UPDATE skill_versions SET status='active' WHERE digest=?", (digest,))
            self.db.execute("UPDATE skills SET active_version=?, updated=? WHERE skill_id=?",
                            (current["version"], time.time(), current["skill_id"]))
            self.db.execute("INSERT INTO skill_approvals VALUES (?,?,?,?,?,?)",
                            (digest, "promote", reviewer, json.dumps(approval, sort_keys=True),
                             fingerprint(gate_approval), time.time()))
            self.receipt("candidate_promoted", digest=digest, reviewer=reviewer,
                         skill_id=current["skill_id"], version=current["version"],
                         previous=active["version"])
            self._advance_training_window(current["skill_id"], reviewer, "promoted")
        return self.active(candidate["skill_id"])

    def close_candidate(self, digest, reviewer, status):
        need(reviewer, "Owner identity required.")
        need(status in CLOSED_CANDIDATE, "Candidate close status is invalid.")
        with self.tx():
            current = self.db.execute(
                "SELECT * FROM skill_versions WHERE digest=? AND status='candidate'", (digest,)).fetchone()
            need(current is not None, "Candidate digest is not current.")
            self.db.execute("UPDATE skill_versions SET status=? WHERE digest=?", (status, digest))
            self.receipt("candidate_closed", digest=digest, reviewer=reviewer, status=status,
                         skill_id=current["skill_id"], version=current["version"])
            self._advance_training_window(current["skill_id"], reviewer, status)
        return self.by_digest(digest)

    def _commit_stale_candidate_expiry(self, skill_id):
        """Expire a stale candidate in its own transaction so later failures cannot undo it."""
        with self.tx():
            return self._expire_stale_candidate(skill_id)

    def _expire_stale_candidate(self, skill_id):
        candidate = self.candidate(skill_id)
        if not candidate:
            return False
        cohort = self.db.execute("SELECT * FROM skill_cohorts WHERE digest=?", (candidate["digest"],)).fetchone()
        if cohort and int(time.time()) >= int(cohort["frozen_at"]) + WINDOW:
            self.db.execute("UPDATE skill_versions SET status='expired' WHERE digest=?", (candidate["digest"],))
            self.receipt("candidate_closed", digest=candidate["digest"], reviewer="registry",
                         status="expired", skill_id=skill_id, version=candidate["version"])
            self._advance_training_window(skill_id, "registry", "expired")
            return True
        return False

    def rollback(self, skill_id, reviewer):
        need(skill_id in ROLE_FOR_SKILL and reviewer, "Owner rollback required.")
        with self.tx():
            open_candidate = self.candidate(skill_id)
            if open_candidate:
                self.db.execute("UPDATE skill_versions SET status='withdrawn' WHERE digest=?",
                                (open_candidate["digest"],))
                self.receipt("candidate_closed", digest=open_candidate["digest"], reviewer=reviewer,
                             status="withdrawn", skill_id=skill_id, version=open_candidate["version"])
            active = self.db.execute(
                "SELECT * FROM skill_versions WHERE skill_id=? AND status='active'", (skill_id,)).fetchone()
            need(active is not None and active["rollback_to"], "No prior version is available to restore.")
            prior = self.db.execute(
                "SELECT * FROM skill_versions WHERE skill_id=? AND version=?",
                (skill_id, active["rollback_to"])).fetchone()
            need(prior is not None and prior["status"] == "superseded", "Prior version cannot be restored.")
            self.db.execute("UPDATE skill_versions SET status='rolled_back' WHERE skill_id=? AND version=?",
                            (skill_id, active["version"]))
            self.db.execute("UPDATE skill_versions SET status='active' WHERE skill_id=? AND version=?",
                            (skill_id, prior["version"]))
            self.db.execute("UPDATE skills SET active_version=?, updated=? WHERE skill_id=?",
                            (prior["version"], time.time(), skill_id))
            approval = {"skill_id": skill_id, "from": active["version"], "to": prior["version"],
                        "reviewer": reviewer, "from_digest": active["digest"], "to_digest": prior["digest"]}
            self.db.execute("INSERT INTO skill_approvals VALUES (?,?,?,?,?,?)",
                            (active["digest"], "rollback", reviewer, json.dumps(approval, sort_keys=True),
                             fingerprint(approval), time.time()))
            self.receipt("skill_rolled_back", skill_id=skill_id, reviewer=reviewer,
                         restored=prior["version"], rolled_back=active["version"])
            self._advance_training_window(skill_id, reviewer, "rolled_back")
        return self.active(skill_id)

    def reverify_active(self, skill_id):
        active = self.active(skill_id)
        if not active:
            return False
        if fingerprint(active["spec"]) != active["digest"]:
            return False
        if active["spec"].get("identity") != f"{skill_id}@{active['version']}":
            return False
        if active["version"] == 1:
            return active["digest"] == spec_digest(default_spec(skill_id, 1))
        cohort = self.db.execute("SELECT * FROM skill_cohorts WHERE digest=?", (active["digest"],)).fetchone()
        evaluation = self.db.execute("SELECT * FROM skill_evaluations WHERE digest=?", (active["digest"],)).fetchone()
        investigate = self.db.execute(
            "SELECT * FROM skill_approvals WHERE digest=? AND stage='investigate'", (active["digest"],)).fetchone()
        promote = self.db.execute(
            "SELECT * FROM skill_approvals WHERE digest=? AND stage='promote'", (active["digest"],)).fetchone()
        if not cohort or not evaluation or not investigate or not promote:
            return False
        if fingerprint(json.loads(cohort["plan"])) != cohort["plan_sha256"]:
            return False
        stored_eval = json.loads(evaluation["evaluation"])
        if fingerprint(stored_eval) != evaluation["evaluation_sha256"]:
            return False
        if stored_eval.get("status") != "qualified_evidence_only" or stored_eval.get("candidate_sha256") != active["digest"]:
            return False
        for approval_row in (investigate, promote):
            approval = json.loads(approval_row["approval"])
            gate_approval = {k: approval[k] for k in approval if k != "reviewer"}
            if fingerprint(gate_approval) != approval_row["approval_sha256"]:
                return False
            if approval.get("reviewer") != approval_row["reviewer"]:
                return False
        train = self.db.execute(
            "SELECT * FROM skill_evidence WHERE digest=? AND stage='train'", (active["digest"],)).fetchall()
        hold = self.db.execute(
            "SELECT * FROM skill_evidence WHERE digest=? AND stage='holdout'", (active["digest"],)).fetchall()
        if len(train) < TRAIN_COUNT or len(hold) < HOLDOUT_COUNT:
            return False
        for row in list(train) + list(hold):
            case = self.db.execute("SELECT * FROM skill_cases WHERE id=?", (row["case_id"],)).fetchone()
            if not case or case["accepted"] != 1 or case["reviewed"] is None or case["skill_id"] != skill_id:
                return False
            payload = json.loads(case["payload"])
            if (case["content_hash"] != row["content_hash"]
                    or self.content_hash(skill_id, payload) != row["content_hash"]):
                return False
            if row["stage"] == "holdout" and case["id"] <= cohort["proposal_watermark"]:
                return False
        return True

    def verified_identity(self, skill_id, default_identity):
        active = self.active(skill_id)
        if active and self.reverify_active(skill_id):
            return active["identity"]
        if active and active.get("rollback_to"):
            prior = self.version(skill_id, active["rollback_to"])
            if prior and prior["version"] == 1 and fingerprint(prior["spec"]) == prior["digest"]:
                return prior["identity"]
            if prior and prior["digest"] == spec_digest(default_spec(skill_id, 1)):
                return prior["identity"]
        return default_identity

    def receipts(self, limit=50):
        return [dict(row) for row in self.db.execute(
            "SELECT * FROM skill_receipts ORDER BY id DESC LIMIT ?", (limit,))]
