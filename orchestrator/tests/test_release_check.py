import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from domain_contracts import SPECS, registry

REPO_ROOT=Path(__file__).resolve().parents[2]

def load_release_check():
    path=REPO_ROOT/"scripts"/"release_check.py"
    spec=importlib.util.spec_from_file_location("agents365_release_check",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

class ReleaseCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rc=load_release_check()

    def test_repo_snapshots_cover_all_six_contracts(self):
        snapshots=self.rc.build_repo_snapshots()
        self.assertEqual([a for a,_,_,_ in snapshots],list(SPECS))
        for agent,domain,kind,payload in snapshots:
            with self.subTest(agent=agent):
                expected_domain,expected_kind,_,_=SPECS[agent]
                self.assertEqual(domain,expected_domain)
                self.assertEqual(kind,expected_kind)
                reg=registry("enterprise",domain)
                self.assertTrue(reg.eligible(kind,payload),f"{agent} payload failed contract eligibility")

    def test_latest_checkpoint_and_drift_detection(self):
        cp_id,sha=self.rc.latest_checkpoint()
        self.assertEqual(cp_id,"CP-006")
        self.assertEqual(sha,"fdb920c6983a5165c430436b3f43ffe9f7c7f21a")
        drift=self.rc.checkpoint_drift()
        self.assertEqual(drift["checkpoint_id"],"CP-006")
        self.assertEqual(drift["recorded_commit"],"fdb920c6983a5165c430436b3f43ffe9f7c7f21a")
        self.assertTrue(drift["has_drift"])
        short_shas=[c["short_sha"] for c in drift["unrecorded_commits"]]
        for expected in ("37126e0","d85653e","f15994f"):
            self.assertIn(expected,short_shas)

    def test_latest_checkpoint_fails_closed_without_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad=Path(tmp)/"CHECKPOINTS.md"
            bad.write_text("# Checkpoints\n\n## CP-001 — no commit recorded\n",encoding="utf-8")
            with self.assertRaises(RuntimeError):
                self.rc.latest_checkpoint(bad)

    def test_cli_cross_domain_publish_fails_closed(self):
        snapshots={a:(d,k,p) for a,d,k,p in self.rc.build_repo_snapshots()}
        _,kind,payload=snapshots["life-management"]
        with tempfile.TemporaryDirectory() as tmp:
            pfile=Path(tmp)/"life.json"
            pfile.write_text(json.dumps(payload),encoding="utf-8")
            proc=subprocess.run(
                [sys.executable,"client_cli.py","--root",str(Path(tmp)/"client"),
                 "--client","test","--edition","enterprise",
                 "publish","business",kind,"--source","repo-snapshot",
                 "--occurrence","cross-domain","--file",str(pfile)],
                cwd=REPO_ROOT/"orchestrator",text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE
            )
            self.assertNotEqual(proc.returncode,0)
            self.assertIn("Signal not allowed in this domain or edition",proc.stderr)
