import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from domain_contracts import SPECS
from evals.domains import evaluate as domain_evaluate
from evals.meeting import GOLDEN_TRANSCRIPT
from repo_signals import extract_repo_signals, run_dogfood
from signal_bus import Client

REPO_ROOT = Path(__file__).resolve().parents[2]
ORCH_DIR = Path(__file__).resolve().parents[1]


def _init_temp_git_repo(base_dir, checkpoints_md=None, decisions_md=None, learning_md=None, second_commit=False):
    repo = Path(base_dir) / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    env_args = [
        "-c", "user.name=Test Owner",
        "-c", "user.email=owner@example.com",
    ]
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    eng = repo / "docs" / "engineering"
    eng.mkdir(parents=True, exist_ok=True)
    if checkpoints_md is not None:
        (eng / "CHECKPOINTS.md").write_text(checkpoints_md, encoding="utf-8")
    if decisions_md is not None:
        (eng / "DECISIONS.md").write_text(decisions_md, encoding="utf-8")
    if learning_md is not None:
        (eng / "LEARNING_KB.md").write_text(learning_md, encoding="utf-8")
    (repo / "README.md").write_text("# Temp repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", *env_args, "commit", "-m", "Initial baseline"], cwd=repo, check=True, capture_output=True)
    first_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    if checkpoints_md is not None and "__FIRST_SHA__" in checkpoints_md:
        (eng / "CHECKPOINTS.md").write_text(checkpoints_md.replace("__FIRST_SHA__", first_sha), encoding="utf-8")
    if second_commit:
        (repo / "notes.txt").write_text("Unrecorded follow-up change\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", *env_args, "commit", "-m", "Follow-up commit after checkpoint"], cwd=repo, check=True, capture_output=True)
    return repo, first_sha


class DogfoodTests(unittest.TestCase):
    def test_extract_and_dogfood_real_repo_review_only_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "dogfood-test", "enterprise")
            try:
                first = run_dogfood(client, REPO_ROOT)
                self.assertEqual(first["mode"], "deterministic-ci")
                self.assertEqual(set(first["agents"]), set(SPECS))
                self.assertTrue((Path(tmp) / "personal" / "state.db").is_file())
                self.assertTrue((Path(tmp) / "business" / "state.db").is_file())
                self.assertTrue(first["summary"]["all_in_review"])
                self.assertTrue(first["summary"]["all_passed"])
                self.assertEqual(first["summary"]["review_count"], 6)
                self.assertEqual(first["summary"]["passed_count"], 6)
                for agent_name, row in first["agents"].items():
                    expected_domain = SPECS[agent_name][0]
                    self.assertEqual(row["domain"], expected_domain)
                    self.assertEqual(row["status"], "review", row["error"])
                    self.assertTrue(row["evaluation"]["passed"], agent_name)
                    self.assertFalse(row["evaluation"]["rubric_result"]["semantic_review_required"])

                # Idempotent rerun on same commit returns identical task IDs without duplicates.
                second = run_dogfood(client, REPO_ROOT)
                for agent_name in SPECS:
                    self.assertEqual(
                        second["agents"][agent_name]["task_id"],
                        first["agents"][agent_name]["task_id"],
                    )
                    self.assertEqual(second["agents"][agent_name]["status"], "review")

                # Signal Bus rejects altered payload for the same commit occurrence key.
                extracted = extract_repo_signals(REPO_ROOT)
                fin = extracted["signals"]["personal-finance"]
                occ = f"{extracted['commit']}:personal-finance"
                altered = {**fin["payload"], "budget_minor": fin["payload"]["budget_minor"] + 1}
                with self.assertRaises(ValueError):
                    client.publish("personal", "repo-dogfood", occ, fin["kind"], altered)
            finally:
                client.close()

    def test_cross_domain_rejection(self):
        extracted = extract_repo_signals(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "cross-domain", "enterprise")
            try:
                personal_sig = extracted["signals"]["life-management"]
                business_sig = extracted["signals"]["business-growth"]
                with self.assertRaises(ValueError):
                    client.publish("business", "repo-dogfood", "cross-1", personal_sig["kind"], personal_sig["payload"])
                with self.assertRaises(ValueError):
                    client.publish("personal", "repo-dogfood", "cross-2", business_sig["kind"], business_sig["payload"])
            finally:
                client.close()

    def test_adapter_kill_switch_isolation_during_dogfood(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "kill-isolation", "enterprise")
            try:
                client.domains["personal"].set_adapter(
                    "personal-finance@1", False, "owner", "dogfood kill-switch test"
                )
                result = run_dogfood(client, REPO_ROOT)
                self.assertEqual(result["agents"]["personal-finance"]["status"], "blocked")
                self.assertFalse(result["summary"]["all_in_review"])
                for survivor in ("life-management", "learning-growth", "executive-operations", "business-growth", "business-operations"):
                    self.assertEqual(result["agents"][survivor]["status"], "review", survivor)
                    self.assertTrue(result["agents"][survivor]["evaluation"]["passed"], survivor)
            finally:
                client.close()

    def test_checkpoint_drift_detection_and_clean_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Drift detected: HEAD has a commit after CP-001.
            cp_doc = (
                "# Checkpoints\n\n"
                "## CP-001 — 2026-11-28T04:00:00Z\n"
                "Candidate __FIRST_SHA__ verified green.\n"
            )
            repo_drift, _ = _init_temp_git_repo(tmp + "/drift", checkpoints_md=cp_doc, second_commit=True)
            ext_drift = extract_repo_signals(repo_drift)
            drift = ext_drift["checkpoint_drift"]
            self.assertTrue(drift["drift_detected"])
            self.assertEqual(drift["latest_checkpoint"], "CP-001")
            self.assertEqual(len(drift["unrecorded_commits"]), 1)
            self.assertIn("CP-002", drift["draft_checkpoint"])
            self.assertIn("DRAFT", drift["draft_checkpoint"])

            # 2. No drift: HEAD matches latest checkpoint commit.
            repo_clean, head_sha = _init_temp_git_repo(tmp + "/clean", checkpoints_md="# Checkpoints\n")
            cp_exact = f"# Checkpoints\n\n## CP-003 — 2026-11-28T05:00:00Z\nExact SHA {head_sha} verified.\n"
            (repo_clean / "docs" / "engineering" / "CHECKPOINTS.md").write_text(cp_exact, encoding="utf-8")
            ext_clean = extract_repo_signals(repo_clean)
            clean_drift = ext_clean["checkpoint_drift"]
            self.assertFalse(clean_drift["drift_detected"])
            self.assertEqual(clean_drift["latest_checkpoint"], "CP-003")
            self.assertEqual(clean_drift["latest_checkpoint_commit"], head_sha)
            self.assertEqual(clean_drift["unrecorded_commits"], [])
            self.assertIsNone(clean_drift["draft_checkpoint"])

    def test_malformed_repository_artifacts_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_cp = "# Broken Checkpoints\n| CP-001 | not-a-date | run 46104593113 | bad |\n| CP-001 | 2026-02-31 | deadbeef | dup |\n"
            bad_adr = "# Broken Decisions\n| ADR-001 | 2026-99-99 | One | Why | Pending |\n| ADR-001 | bad | Two | Why | Approved |\n"
            bad_kb = "# Broken KB\nNo valid headings here at all.\n"
            repo, _ = _init_temp_git_repo(tmp, checkpoints_md=bad_cp, decisions_md=bad_adr, learning_md=bad_kb)

            extracted = extract_repo_signals(repo)
            self.assertTrue(extracted["warnings"])
            self.assertTrue(extracted["checkpoint_drift"]["drift_detected"])

            client = Client(tmp + "/state", "malformed", "enterprise")
            try:
                result = run_dogfood(client, repo)
                self.assertTrue(result["summary"]["all_in_review"])
                self.assertTrue(result["summary"]["all_passed"])
            finally:
                client.close()

    def test_live_ollama_payload_and_demo_guardrail(self):
        extracted = extract_repo_signals(REPO_ROOT, live_ollama=True)
        self.assertEqual(extracted["mode"], "live-ollama")
        exec_payload = extracted["signals"]["executive-operations"]["payload"]
        self.assertFalse(exec_payload["demo"])
        self.assertEqual(exec_payload["transcript"], extracted["repo_transcript"])
        self.assertNotEqual(exec_payload["transcript"], GOLDEN_TRANSCRIPT)
        self.assertGreater(len(exec_payload["transcript"]), 0)
        self.assertLessEqual(len(exec_payload["transcript"]), 24000)

        # Verify independent rubric flags semantic_review_required for non-demo repo transcript.
        first_line = exec_payload["transcript"].splitlines()[0]
        mock_item = {
            "kind": "decision",
            "text": "Reviewed repository commit",
            "owner": "",
            "deadline": "",
            "evidence": first_line,
        }
        from workers import ledger, risk, followup, briefing
        records = ledger({"items": [mock_item]})["records"]
        flags = risk({"records": records, "as_of": exec_payload["as_of"]})["flags"]
        drafts = followup({"records": records})["drafts"]
        brief = briefing({"records": records, "flags": flags, "drafts": drafts, "unavailable": []})
        fake_output = {
            "meeting": {
                "accepted": [mock_item],
                "issues": [],
                "minutes": "# Draft meeting minutes\n",
                "email": "Subject: Draft meeting follow-up\n",
            },
            "records": records,
            "flags": flags,
            "drafts": drafts,
            "brief": brief,
        }
        grade = domain_evaluate("executive-operations", exec_payload, fake_output)
        self.assertTrue(grade["passed"])
        self.assertTrue(grade["semantic_review_required"])

        # Confirm demo=True guardrail in meeting-to-action/agent.py is preserved.
        sys.path.insert(0, str(REPO_ROOT / "meeting-to-action"))
        from agent import extract as meeting_extract
        with self.assertRaises(ValueError):
            meeting_extract({"transcript": exec_payload["transcript"], "demo": True, "attempts": 0, "issues": []})

    def test_client_cli_dogfood_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "dogfood-summary.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    "client_cli.py",
                    "--root", tmp,
                    "--client", "cli-dogfood",
                    "--edition", "enterprise",
                    "dogfood",
                    "--repo", str(REPO_ROOT),
                    "--out", str(out_file),
                    "--strict",
                ],
                cwd=str(ORCH_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertTrue(out_file.is_file())
            self.assertEqual(json.loads(out_file.read_text(encoding="utf-8")), payload)
            self.assertTrue(payload["summary"]["all_in_review"])
            self.assertTrue(payload["summary"]["all_passed"])
            self.assertTrue(payload["checkpoint_drift"]["drift_detected"])
