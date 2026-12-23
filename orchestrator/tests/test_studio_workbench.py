import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import gmtime, strftime
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from studio_acceptance import read_acceptance
from core import fingerprint
from studio_build_brief import build_brief
from studio_builder_handoff import bounded_git, prepare_builder, stage_builder_patch
from studio_model_replay import Route
from studio_model_replay_cli import make_plan
from studio_run_status import review_snapshot
from studio_replay_workbench import verified_replay
from studio_review_feedback import prepare_revision_intake, revision_draft
from studio_workbench import meeting_demo
from studio_work_order import draft
from studio_verification_runner import RunnerError, prepare

ROOT = Path(__file__).resolve().parents[2]


class StudioWorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = patch.dict(os.environ, {"AGENTS365_STUDIO_HOME": tmp.name,
                                          "AGENTS365_ACCEPTANCE_RECORD": "", "AGENTS365_ACCEPTANCE_SHA256": "",
                                          "AGENTS365_STUDIO_REPOSITORY": "", "AGENTS365_STUDIO_ALLOWED_PATHS": "",
                                          "AGENTS365_STUDIO_CANDIDATE_RECORD": "",
                                          "AGENTS365_STUDIO_CANDIDATE_SHA256": "",
                                          "AGENTS365_STUDIO_APPROVED_REPLAY": "",
                                          "AGENTS365_STUDIO_APPROVED_REPLAY_SHA256": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_real_workbench_paths_keep_results_separate(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.checkbox[0].check()
        app.button[1].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("LangGraph routing" in x.value for x in app.caption))
        self.assertTrue(any("15 of 15 roles verified" in x.value for x in app.caption))
        app.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        self.assertFalse(app.exception)
        self.assertFalse(any("Review packet" in x.value for x in app.subheader))
        app.button(key="studio_meeting_run").click().run()
        self.assertFalse(app.exception)
        values = {x.label: str(x.value) for x in app.metric}
        self.assertEqual(values, {"Decisions": "1", "Actions": "3", "Questions": "1"})
        self.assertTrue(any("Nothing was sent" in x.value for x in app.success))
        self.assertTrue(any("Subject: Draft meeting follow-up" in x.value for x in app.code))
        app.radio(key="studio_workflow").set_value("Engineering review").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("LangGraph routing" in x.value for x in app.caption))
        self.assertFalse(app.metric)
        second = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        second.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        self.assertFalse(second.metric)

    def test_supported_long_goals_keep_the_full_goal_in_the_build_handoff(self):
        for length, langgraph in ((900, False), (901, False), (2000, True)):
            with self.subTest(length=length, langgraph=langgraph):
                app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                goal = ("Check the workbench review and exact developer handoff. " * 40)[:length - 4] + "END."
                app.checkbox[0].set_value(langgraph)
                app.text_input[0].set_value("Preserve the original requirements")
                app.text_area[0].set_value(goal)
                app.text_area[1].set_value("Preserve the goal exactly as submitted.")
                app.button[0].click().run()
                self.assertFalse(app.exception)
                self.assertFalse(app.error)
                text = [line.value for line in app.text]
                self.assertIn("All role receipts verified", text)
                self.assertTrue(any("15 of 15 roles verified" in value.value for value in app.caption))
                engine = "LangGraph" if langgraph else "Deterministic"
                self.assertTrue(any(f"{engine} routing" in value.value for value in app.caption))
                self.assertIn("Build handoff", [title.value for title in app.subheader])
                self.assertIn(goal, text)
                packet = app.session_state["studio_result"]
                handoff = build_brief(packet, review_snapshot(app.session_state["studio_home"], packet["job_id"]))
                self.assertEqual(handoff["brief"]["goal"], goal)
                self.assertEqual(handoff["evidence"]["verified_role_receipts"], 15)
                self.assertIs(handoff["execution_authorized"], False)
                self.assertIs(handoff["release_authorized"], False)
                self.assertIs(handoff["evidence"]["real_project_checks_run"], False)
                summary = packet["roles"][0]["evidence"]["result"]["summary"]
                self.assertEqual(summary, goal if length <= 900 else goal[:899] + "…")

    def submit_long_brief_review(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.checkbox[0].check()
        app.text_input[0].set_value("Engineering Studio rejects valid long goals")
        app.text_area[0].set_value(
            "Fix the Engineering Studio intake-to-handoff mismatch. The form accepts up to 2000 "
            "characters for a goal, but the requirements analyst copies the entire goal into a "
            "summary with a smaller output limit. A valid brief can therefore stop midway with no "
            "build handoff. Preserve the full goal as the authoritative input, make the requirements "
            "summary a labeled-length preview, and test through the real form."
        )
        app.text_area[1].set_value(
            "The actual Studio form completes for valid 901 and 2000 character goals, using "
            "deterministic and LangGraph routing respectively.\n"
            "The original goal is preserved verbatim in the handoff and bound to the same 15 role receipts.\n"
            "Previously valid goals are unchanged, and handoff explicitly grants no execution or release authority."
        )
        app.text_input[1].set_value(
            "Keep the existing payload and output schemas, checks, permissions, and browser session boundary."
        )
        app.selectbox[0].set_value("Bug fix")
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        return app

    def test_real_acceptance_record_shows_exact_candidate_checks_and_missing(self):
        path = ROOT / "docs/examples/studio-long-brief-acceptance.json"
        with patch.dict(os.environ, {"AGENTS365_ACCEPTANCE_RECORD": str(path),
                                     "AGENTS365_ACCEPTANCE_SHA256": sha256(path.read_bytes()).hexdigest()}):
            app = self.submit_long_brief_review()
            text = [x.value for x in app.text]
            self.assertTrue(any(x.startswith("AC-01: Passed") for x in text))
            self.assertTrue(any(x.startswith("AC-02: Passed") for x in text))
            self.assertIn("AC-03: No evidence supplied", text)
            self.assertTrue(any("13bf341cfb1bc07f5281a02f23bb074e65417f5e" in x for x in text))
            self.assertTrue(any("Open GitHub Actions job (attempt 1)" == x.label for x in app.get("link_button")))
            packet = app.session_state["studio_result"]
            handoff = build_brief(packet, review_snapshot(app.session_state["studio_home"], packet["job_id"]))
            self.assertTrue(all(row["real_project_status"] == "not_run" for row in handoff["acceptance_checklist"]))
            self.assertIs(handoff["execution_authorized"], False)
            self.assertIs(handoff["release_authorized"], False)

            app.text_input[0].set_value("Unrelated review")
            app.button[0].click().run()
            self.assertTrue(any("could not be verified" in x.value for x in app.warning))
            self.assertFalse(any(": Passed (" in x.value for x in app.text))

            app.button[1].click().run()
            self.assertNotIn("Project test results", [x.value for x in app.subheader])
            self.assertFalse(app.get("link_button"))

    def test_recorded_failure_and_bad_or_missing_evidence_never_become_passes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "acceptance.json"
            report = json.loads((ROOT / "docs/examples/studio-long-brief-acceptance.json").read_bytes())
            report["results"][0]["outcome"] = "failed"
            raw = json.dumps(report).encode()
            path.write_bytes(raw)
            pin = sha256(raw).hexdigest()
            with patch.dict(os.environ, {"AGENTS365_ACCEPTANCE_RECORD": str(path),
                                        "AGENTS365_ACCEPTANCE_SHA256": pin}):
                app = self.submit_long_brief_review()
                self.assertTrue(any(x.value.startswith("AC-01: Failed") for x in app.text))
                for bad in (raw + b" ", None):
                    if bad is None:
                        path.unlink()
                    else:
                        path.write_bytes(bad)
                    app.button(key="studio_refresh_status").click().run()
                    self.assertTrue(any("could not be verified" in x.value for x in app.warning))
                    self.assertFalse(any(": Failed (" in x.value or ": Passed (" in x.value for x in app.text))

    def test_even_pinned_records_reject_unknown_duplicate_or_authority_fields(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "acceptance.json"
            original = json.loads((ROOT / "docs/examples/studio-long-brief-acceptance.json").read_bytes())
            stub = {"mode": "draft_project_plan",
                    "evidence": {"review_packet_sha256": original["review_packet_sha256"]},
                    "acceptance_checklist": [{"id": f"AC-{i:02}"} for i in (1, 2, 3)]}
            for changes in ({"results": [original["results"][0]] * 2},
                            {"results": [{**original["results"][0], "id": "AC-99"}]},
                            {"release_authorized": True},
                            {"source": {**original["source"], "job_id": None}}):
                raw = json.dumps({**original, **changes}).encode()
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    read_acceptance(path, sha256(raw).hexdigest(), stub)

    def test_decision_summary_is_the_same_review_and_observed_candidate(self):
        path = ROOT / "docs/examples/studio-long-brief-acceptance.json"
        pin = sha256(path.read_bytes()).hexdigest()
        with patch.dict(os.environ, {"AGENTS365_ACCEPTANCE_RECORD": str(path),
                                     "AGENTS365_ACCEPTANCE_SHA256": pin}), \
                patch("streamlit.download_button", wraps=st.download_button) as downloads:
            app = self.submit_long_brief_review()
            summary = self.downloaded_summary(downloads)
            self.assertIn("Engineering Studio rejects valid long goals", summary)
            self.assertIn("13bf341cfb1bc07f5281a02f23bb074e65417f5e", summary)
            self.assertIn("ad84dcf6a46c60831eb23de5d27981492cfe60a599b4ab70a9ea8d6704bedc0a", summary)
            self.assertIn("Acceptance record SHA-256: " + pin, summary)
            self.assertIn("/actions/runs/47245680212/job/144748232824", summary)
            self.assertIn("2 passed, 0 failed, 1 without evidence", summary)
            self.assertIn("AC-03 | No evidence supplied", summary)
            self.assertIn("Execution authorized by this summary: No", summary)
            self.assertIn("Release authorized by this summary: No", summary)

            downloads.reset_mock()
            app.text_input[0].set_value("A different review")
            app.button[0].click().run()
            summary = self.downloaded_summary(downloads)
            self.assertIn("could not be verified for this review", summary)
            self.assertIn("0 passed, 0 failed, 3 without evidence", summary)
            self.assertNotIn("Tested candidate:", summary)

            downloads.reset_mock()
            app.button[1].click().run()
            self.assertFalse(any(c.args[0] == "Download decision summary" for c in downloads.call_args_list))

    def test_decision_summary_withholds_unverified_intake(self):
        with patch("streamlit.download_button", wraps=st.download_button) as downloads:
            app = self.submit_long_brief_review()
            summary = self.downloaded_summary(downloads)
            self.assertIn("No project test evidence configured.", summary)
            self.assertNotIn("GitHub Actions job", summary)
            downloads.reset_mock()
            with patch("studio_run_status.review_snapshot", return_value={
                "status": "unverifiable", "verified_roles": [], "expected_role_count": None, "active_role": None,
            }):
                app.button(key="studio_refresh_status").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(any(c.args[0] == "Download decision summary" for c in downloads.call_args_list))

    def test_decision_summary_keeps_failures_and_does_not_turn_passes_into_approval(self):
        path = ROOT / "docs/examples/studio-long-brief-acceptance.json"
        report = json.loads(path.read_bytes())
        checked = report["results"][0]
        report["results"].append({**checked, "id": "AC-03"})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "acceptance.json"
            env = {"AGENTS365_ACCEPTANCE_RECORD": str(path)}
            with patch("streamlit.download_button", wraps=st.download_button) as downloads:
                for passed in (True, False):
                    with self.subTest(all_tests_passed=passed):
                        checked["outcome"] = "passed" if passed else "failed"
                        raw = json.dumps(report).encode()
                        path.write_bytes(raw)
                        env["AGENTS365_ACCEPTANCE_SHA256"] = sha256(raw).hexdigest()
                        downloads.reset_mock()
                        with patch.dict(os.environ, env):
                            self.submit_long_brief_review()
                        summary = self.downloaded_summary(downloads)
                        self.assertIn("Release authorized by this summary: No", summary)
                        self.assertIn("Execution authorized by this summary: No", summary)
                        self.assertIn("Have a human review" if passed else "Review failed checks", summary)
                        self.assertIn("AC-01 | Passed" if passed else "AC-01 | Failed", summary)

    def downloaded_summary(self, downloads):
        calls = [call for call in downloads.call_args_list if call.args[0] == "Download decision summary"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["mime"], "text/plain")
        return calls[0].args[1]

    def submit_repo_review(self, name="Reconcile Studio scope"):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.checkbox[0].check()
        app.text_input[0].set_value(name)
        app.text_area[0].set_value("Resolve the checkout and hand off a bounded Studio work order.")
        app.text_area[1].set_value("Stay inside the configured repository and file scope.")
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertTrue(any("15 of 15 roles verified" in x.value for x in app.caption))
        return app

    def test_maya_workbench_issues_bound_request_and_stages_only_approved_response(self):
        from io import BytesIO

        from studio_maya_bridge import make_response
        from studio_work_order_ui import repository_order

        with TemporaryDirectory() as directory:
            repo = Path(directory) / "source"
            repo.mkdir()
            outbox = Path(directory) / "outbox"
            outbox.mkdir(mode=0o700)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "pinned base")
            p = "orchestrator/maya_ui.py"
            settings = {"AGENTS365_STUDIO_REPOSITORY": str(repo), "AGENTS365_STUDIO_ALLOWED_PATHS": p,
                        "AGENTS365_STUDIO_MAYA_OUTBOX": str(outbox),
                        "AGENTS365_STUDIO_QA_CAPSULE": "", "AGENTS365_STUDIO_QA_CAPSULE_SHA256": ""}
            option = st.get_option
            address = ["0.0.0.0"]
            selected = [None]
            with patch.dict(os.environ, settings), patch("streamlit.get_option",
                    side_effect=lambda key: address[0] if key == "server.address" else option(key)), \
                    patch("streamlit.file_uploader", side_effect=lambda *a, **kw:
                          BytesIO(selected[0]) if selected[0] is not None else None):
                app = self.submit_repo_review()
                app.button(key="studio_order_draft").click().run()
                self.assertFalse(any(x.value == "Maya coding handoff" for x in app.subheader))
                self.assertFalse(any(b.label == "Resume saved Maya request" for b in app.button))
                address[0] = "127.0.0.1"
                app.button(key="studio_refresh_status").click().run()
                next(b for b in app.button if b.label == "Approve scope and create Maya request").click().run()
                request = app.session_state["studio_maya_build"]["request"]
                self.assertEqual(request["recipient"], "maya")
                deadline = strftime("%Y-%m-%d %H:%M:%S", gmtime(request["context"]["authority"]["expires_at"]))
                self.assertTrue(any(x.value == f"Approved request expires {deadline} UTC" for x in app.caption))
                self.assertEqual(request["context"]["authority"]["allow_paths"], [p])
                self.assertNotIn(str(repo), json.dumps(request))
                diff = f"diff --git a/{p} b/{p}\nnew file mode 100644\n--- /dev/null\n+++ b/{p}\n@@ -0,0 +1 @@\n+LOCAL_MAYA_TEST = True\n"
                response = make_response(request, diff)
                [stored] = list(outbox.iterdir())
                self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(stored.read_text())["request"], request)

                app = self.submit_repo_review()
                self.assertFalse(any(w.label == "Maya response JSON" for w in app.text_area))
                original = stored.read_bytes()
                altered = json.loads(original)
                altered["request"]["recipient"] = "different"
                stored.write_text(json.dumps(altered))
                app.button(key="studio_resume_maya").click().run()
                self.assertTrue(any("No verified Maya request" in x.value for x in app.warning))
                self.assertFalse(any(w.label == "Maya response JSON" for w in app.text_area))

                stored.write_bytes(original)
                outbox.chmod(0o755)
                app.button(key="studio_resume_maya").click().run()
                self.assertTrue(any("No verified Maya request" in x.value for x in app.warning))
                outbox.chmod(0o700)
                expires = request["context"]["authority"]["expires_at"]
                with patch("studio_maya_inbox.repository_order",
                           side_effect=lambda *a, **kw: repository_order(*a, **kw, now=expires)):
                    app.button(key="studio_resume_maya").click().run()
                    self.assertTrue(any("No verified Maya request" in x.value for x in app.warning))
                moved = stored.with_suffix(".backup")
                stored.rename(moved)
                stored.symlink_to(moved)
                app.button(key="studio_resume_maya").click().run()
                self.assertTrue(any("No verified Maya request" in x.value for x in app.warning))
                stored.unlink()
                moved.rename(stored)
                app.button(key="studio_resume_maya").click().run()
                self.assertEqual(app.session_state["studio_maya_build"]["request"], request)
                self.assertTrue(any("Saved Maya request resumed" in x.value for x in app.success))

                def submit(pin, *, as_file=False, malformed=False):
                    wire = json.dumps(response)
                    selected[0] = b"{" if malformed else wire.encode() if as_file else None
                    next(w for w in app.text_area if w.label == "Maya response JSON").set_value(
                        "" if selected[0] is not None else wire)
                    next(w for w in app.text_input if w.label == "Approved Maya response SHA-256").set_value(pin)
                    next(b for b in app.button if b.label == "Stage approved Maya response").click().run()
                    self.assertFalse(app.exception)

                submit(fingerprint(response), malformed=True)
                self.assertNotIn("result", app.session_state["studio_maya_build"])
                submit("0" * 64, as_file=True)
                self.assertNotIn("result", app.session_state["studio_maya_build"])
                self.assertTrue(any("Maya response rejected" in x.value for x in app.warning))
                submit(fingerprint(response), as_file=True)
                result = app.session_state["studio_maya_build"]["result"]
                self.assertEqual(result["team"]["steps"][-1]["skill"], "build.maya-local-bridge@1")
                self.assertFalse(result["review_record"]["receipt"]["release_authorized"])
                self.assertTrue(any("LOCAL_MAYA_TEST" in x.value for x in app.code))
                self.assertTrue(any("Tests have not run" in x.value for x in app.caption))
                submit(fingerprint(response))
                self.assertTrue(app.session_state["studio_maya_build"]["result"]["reused"])
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")

    def test_direct_maya_resume_rebuilds_exact_approval_without_retyping(self):
        from studio_maya_bridge import make_response
        from studio_maya_inbox import (QUEUE_DIRECTORY, REVIEW_VERSION, list_work_queue,
                                       queue_review_name)
        from studio_work_order_ui import configured_scope

        with TemporaryDirectory() as directory:
            repo, outbox = Path(directory) / "source", Path(directory) / "outbox"
            repo.mkdir()
            outbox.mkdir(mode=0o700)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "pinned base")
            p = "orchestrator/maya_direct.py"
            settings = {"AGENTS365_STUDIO_REPOSITORY": str(repo), "AGENTS365_STUDIO_ALLOWED_PATHS": p,
                        "AGENTS365_STUDIO_MAYA_OUTBOX": str(outbox),
                        "AGENTS365_STUDIO_QA_CAPSULE": "", "AGENTS365_STUDIO_QA_CAPSULE_SHA256": ""}
            option = st.get_option
            with patch.dict(os.environ, settings), patch("streamlit.get_option",
                    side_effect=lambda key: "127.0.0.1" if key == "server.address" else option(key)):
                initial = self.submit_repo_review()
                initial.button(key="studio_order_draft").click().run()
                toggle = next(w for w in initial.checkbox if w.label == "Save the non-sensitive brief to the local work queue")
                self.assertFalse(toggle.value)
                toggle.check()
                next(b for b in initial.button if b.label == "Approve scope and create Maya request").click().run()
                original = initial.session_state["studio_maya_build"]["request"]
                pin = fingerprint(original)
                queue = outbox / QUEUE_DIRECTORY
                [stored] = list(queue.iterdir())
                self.assertEqual(queue.stat().st_mode & 0o777, 0o700)
                self.assertEqual(stored.name, f"resume-{pin}.json")
                self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
                raw = stored.read_bytes()
                second = self.submit_repo_review("Review a second Studio ticket")
                second.button(key="studio_order_draft").click().run()
                next(w for w in second.checkbox if w.label == toggle.label).check()
                second.run()
                next(w for w in second.text_input if w.label == "Prerequisite request SHA-256 (optional)").set_value(pin)
                next(b for b in second.button if b.label == "Approve scope and create Maya request").click().run()
                second_pin = fingerprint(second.session_state["studio_maya_build"]["request"])
                self.assertFalse(any(b.label == "Stage approved Maya response" for b in second.button))
                self.assertTrue(any("missing a verified QA receipt" in w.value for w in second.warning))
                self.assertNotEqual(pin, second_pin)
                scope = configured_scope(os.environ)
                entries, invalid = list_work_queue(outbox, scope)
                self.assertEqual({e["request_sha256"] for e in entries}, {pin, second_pin})
                self.assertEqual(invalid, 0)
                self.assertEqual(list_work_queue(outbox, (scope[0], ("README.md",))), ([], 0))
                self.assertEqual({e["request_sha256"]: e["status"] for e in entries},
                                 {pin: "saved", second_pin: "blocked"})
                app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                self.assertNotIn("studio_maya_build", app.session_state)
                self.assertFalse(any(x.label == "Stage approved Maya response" for x in app.button))

                def resume(digest):
                    next(x for x in app.text_input if x.label == "Saved Maya request SHA-256").set_value(digest)
                    next(b for b in app.button if b.label == "Resume by request SHA-256").click().run()
                    self.assertFalse(app.exception)
                def assert_blocked():
                    self.assertTrue(any("No verified Maya request" in w.value for w in app.warning))
                    self.assertFalse(any(x.label == "Stage approved Maya response" for x in app.button))

                resume(second_pin)
                self.assertTrue(any("missing a verified QA receipt" in w.value for w in app.warning))
                self.assertNotIn("studio_maya_build", app.session_state)
                self.assertFalse(any(b.label == "Stage approved Maya response" for b in app.button))
                resume("0" * 64)
                assert_blocked()
                altered = json.loads(raw)
                altered["ticket"]["brief"]["name"] = "A different title"
                stored.write_text(json.dumps(altered))
                resume(pin)
                assert_blocked()
                self.assertTrue(any("queue record(s) could not be verified" in w.value for w in app.warning))
                stored.write_bytes(raw)
                with patch("studio_maya_inbox.time.time", return_value=original["context"]["authority"]["expires_at"]):
                    resume(pin)
                    assert_blocked()
                    self.assertTrue(any(f"{pin[:12]}: expired" == w.value for w in app.caption))

                # A previously saved, unindexed direct-resume file still works by exact digest.
                legacy = outbox / stored.name
                legacy.write_text(json.dumps(json.loads(raw)["ticket"]))
                legacy.chmod(0o600)
                stored.unlink()
                resume(pin)
                self.assertEqual(app.session_state["studio_maya_build"]["request"], original)
                legacy.unlink()
                stored.write_bytes(raw)
                stored.chmod(0o600)
                app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                next(w for w in app.selectbox if w.label == "Saved local work queue").set_value(pin)
                next(b for b in app.button if b.label == "Resume by request SHA-256").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(any("Saved Maya request resumed" in x.value for x in app.success))
                self.assertEqual(app.session_state["studio_maya_build"]["request"], original)
                self.assertTrue(any(x.label == "Approved Maya response SHA-256" for x in app.text_input))
                self.assertNotIn("result", app.session_state["studio_maya_build"])

                # Seed controller receipt shape only; isolated execution is separately checked by CI.
                def displayed_status():
                    rows, invalid = list_work_queue(outbox, scope)
                    self.assertEqual(invalid, 0)
                    return {e["request_sha256"]: e for e in rows}[pin]
                self.assertEqual(displayed_status()["review_status"], "not_recorded")
                proof = {f"{name}_sha256": "a" * 64 for name in
                         ("candidate", "builder_receipt", "capsule", "snapshot", "output")}
                proof.update(version=REVIEW_VERSION, ticket_sha256=fingerprint(json.loads(raw)["ticket"]),
                             status="ready_for_human_review", release_authorized=False)
                receipt = queue / queue_review_name(pin)
                sealed = {"proof": proof, "proof_sha256": fingerprint(proof)}
                receipt.write_text(json.dumps(sealed))
                receipt.chmod(0o600)
                fresh = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                self.assertFalse(fresh.exception)
                self.assertTrue(any("QA verified. Ready for human review, not release." in x.value
                                    for x in fresh.caption))
                self.assertEqual(displayed_status()["status"], "saved")
                self.assertNotIn("studio_maya_build", fresh.session_state)
                self.assertFalse(any(w.label == "Stage approved Maya response" for w in fresh.button))
                receipt.write_text("{}")
                fresh.run()
                self.assertTrue(any("Saved QA evidence could not be verified." in x.value for x in fresh.warning))
                self.assertFalse(any("QA verified." in x.value for x in fresh.caption))
                receipt.write_text(json.dumps(sealed))
                marker = repo / "checkout-has-changed.txt"
                marker.write_text("not reviewed")
                self.assertEqual(displayed_status()["review_status"], "unverified")
                marker.unlink()
                receipt.unlink()

                response = make_response(original, f"diff --git a/{p} b/{p}\nnew file mode 100644\n"
                    f"--- /dev/null\n+++ b/{p}\n@@ -0,0 +1 @@\n+DIRECT_MAYA_TEST = True\n")
                request_file = Path(directory) / "request.json"
                response_file = Path(directory) / "response.json"
                request_file.write_text(json.dumps(original))
                response_file.write_text(json.dumps(response))
                cli = [sys.executable, str(ROOT / "orchestrator/studio_maya_inbox.py"),
                       "--repo", str(repo), "--outbox", str(outbox)]
                def invoke(request_pin, *args):
                    return subprocess.run([*cli, "--request-sha256", request_pin, *args],
                                          text=True, capture_output=True, timeout=15)
                def deposit(request_pin, *, legacy=False):
                    request_opts = ["--request", str(request_file)] if legacy else []
                    return invoke(request_pin, *request_opts, "--response", str(response_file))

                self.assertNotEqual(invoke(pin, "--fetch-request").returncode, 0)
                self.assertNotEqual(deposit(pin).returncode, 0)
                self.assertEqual(len(list(outbox.iterdir())), 1)
                publish = lambda: next(b for b in app.button
                    if b.label == "Publish approved Maya request to local outbox").click().run()
                publish()
                self.assertTrue(any("ready for local pickup" in w.value for w in app.success))
                pickup = outbox / f"pickup-{pin}.json"
                self.assertEqual(pickup.stat().st_mode & 0o777, 0o600)
                inode = pickup.stat().st_ino
                publish()
                self.assertEqual(inode, pickup.stat().st_ino)
                self.assertNotEqual(invoke("0" * 64, "--fetch-request").returncode, 0)
                fetched = invoke(pin, "--fetch-request")
                self.assertEqual(fetched.returncode, 0, fetched.stderr)
                self.assertEqual(json.loads(fetched.stdout), original)
                self.assertNotIn(str(repo), fetched.stdout)
                self.assertNotIn("Reconcile Studio scope", fetched.stdout)
                self.assertNotIn("work_order", fetched.stdout)
                self.assertNotEqual(deposit("0" * 64).returncode, 0)
                first = deposit(pin)
                self.assertEqual(first.returncode, 0, first.stderr)
                evidence = json.loads(first.stdout)
                approved = fingerprint(response)
                self.assertEqual(evidence["response_sha256"], approved)
                self.assertFalse(evidence["staging_authorized"])
                self.assertFalse(evidence["reused"])
                queued = outbox / f"response-{pin}-{approved}.json"
                self.assertEqual(queued.stat().st_mode & 0o777, 0o600)
                inode = queued.stat().st_ino
                self.assertTrue(json.loads(deposit(pin, legacy=True).stdout)["reused"])
                self.assertEqual(queued.stat().st_ino, inode)
                self.assertNotIn("result", app.session_state["studio_maya_build"])

                def stage_from_outbox(digest, text=""):
                    next(x for x in app.checkbox if x.label == "Use response from private outbox").check()
                    next(x for x in app.text_area if x.label == "Maya response JSON").set_value(text)
                    next(x for x in app.text_input if x.label == "Approved Maya response SHA-256").set_value(digest)
                    next(b for b in app.button if b.label == "Stage approved Maya response").click().run()
                    self.assertFalse(app.exception)

                def no_candidate():
                    self.assertTrue(any("Maya response rejected" in w.value for w in app.warning))
                    self.assertNotIn("result", app.session_state["studio_maya_build"])

                stage_from_outbox("")
                no_candidate()
                stage_from_outbox("0" * 64)
                no_candidate()
                stage_from_outbox(approved, text=json.dumps(response))
                no_candidate()
                prior_bytes = queued.read_bytes()
                queued.write_text("{}")
                self.assertNotEqual(deposit(pin).returncode, 0)
                stage_from_outbox(approved)
                no_candidate()
                queued.write_bytes(prior_bytes)
                stage_from_outbox(approved)
                result = app.session_state["studio_maya_build"]["result"]
                self.assertFalse(result["review_record"]["receipt"]["release_authorized"])
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")
                bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                            "commit", "--allow-empty", "-qm", "changed checkout")
                self.assertNotEqual(invoke(pin, "--fetch-request").returncode, 0)
                resume(pin)
                assert_blocked()

    def test_workbench_runs_local_literal_worker_and_keeps_staging_separate(self):
        with TemporaryDirectory() as directory:
            repo, outbox = Path(directory) / "source", Path(directory) / "outbox"
            repo.mkdir()
            outbox.mkdir(mode=0o700)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            app_file = repo / "studio_app.py"
            original = (ROOT / "studio_app.py").read_bytes()
            app_file.write_bytes(original)
            bounded_git(repo, "add", "studio_app.py")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "pin actual product source")
            settings = {"AGENTS365_STUDIO_REPOSITORY": str(repo), "AGENTS365_STUDIO_ALLOWED_PATHS": "studio_app.py",
                        "AGENTS365_STUDIO_MAYA_OUTBOX": str(outbox),
                        "AGENTS365_STUDIO_QA_CAPSULE": "", "AGENTS365_STUDIO_QA_CAPSULE_SHA256": ""}
            option = st.get_option
            with patch.dict(os.environ, settings), patch("streamlit.get_option",
                    side_effect=lambda key: "127.0.0.1" if key == "server.address" else option(key)):
                app = self.submit_repo_review()
                app.button(key="studio_order_draft").click().run()
                next(w for w in app.checkbox if w.label == "Save the non-sensitive brief to the local work queue").check()
                next(b for b in app.button if b.label == "Approve scope and create Maya request").click().run()
                request = app.session_state["studio_maya_build"]["request"]
                request_pin = fingerprint(request)

                def run_edit(old, new, name="BUILD_SECTION", *, dispatch=False):
                    for label, value in (("Python constant name", name), ("Existing value (JSON literal)", old),
                                         ("Replacement value (JSON literal)", new)):
                        next(w for w in app.text_input if w.label == label).set_value(value)
                    label = ("Approve and start separate local worker" if dispatch
                             else "Approve this exact edit and run local worker")
                    next(b for b in app.button if b.label == label).click().run()
                    self.assertFalse(app.exception)
                run_edit('"Wrong value"', '"Build pilot candidate"')
                self.assertTrue(any("Local worker blocked" in w.value for w in app.warning))
                self.assertFalse(list(outbox.glob("worker-*.json")))
                run_edit('"Build candidate"', '"Build pilot candidate"', dispatch=True)
                self.assertTrue(any("Nothing was staged" in w.value for w in app.success))
                self.assertTrue(any("local_subprocess" in w.value for w in app.json))
                [saved] = list(outbox.glob("worker-*.json"))
                dispatch_file = outbox / f"dispatch-{request_pin}.json"
                record = dispatch_file.read_bytes()
                digest = json.loads(record)["dispatch_sha256"]
                from studio_maya_inbox import QUEUE_DIRECTORY
                remove_queue = outbox / QUEUE_DIRECTORY / f"resume-{request_pin}.json"
                shell = [sys.executable, str(ROOT / "orchestrator/studio_local_dispatch.py"),
                         "--repo", str(repo), "--outbox", str(outbox), "--request-sha256", request_pin]
                def replay(expected):
                    return subprocess.run([*shell, "--dispatch-sha256", expected],
                                          capture_output=True, text=True, timeout=15)
                self.assertNotEqual(replay("0" * 64).returncode, 0)
                dispatch_file.write_text("{}")
                self.assertNotEqual(replay(digest).returncode, 0)
                dispatch_file.write_bytes(record)
                parked = remove_queue.with_name("." + remove_queue.name)
                remove_queue.rename(parked)
                try:
                    self.assertNotEqual(replay(digest).returncode, 0)
                finally:
                    parked.rename(remove_queue)
                reused = replay(digest)
                self.assertEqual(reused.returncode, 0, reused.stderr)
                self.assertTrue(json.loads(reused.stdout)["reused"])
                response = json.loads(saved.read_text())["draft"]["response"]
                pin = fingerprint(response)
                self.assertEqual(saved.name, f"worker-{request_pin}.json")
                self.assertIn("BUILD_SECTION = 'Build pilot candidate'", response["patch"])
                self.assertNotIn("result", app.session_state["studio_maya_build"])
                inode = saved.stat().st_ino
                with patch("studio_maya_local_worker.LiteralBuilder.propose",
                           side_effect=AssertionError("recovery reran the worker")) as author:
                    run_edit('"Build candidate"', '"Build pilot candidate"')
                    self.assertTrue(any("Reused the same unapproved local response" in w.value for w in app.success))
                    run_edit('"Build candidate"', '"A different edit"')
                    self.assertTrue(any("Local worker blocked" in w.value for w in app.warning))
                    self.assertEqual(saved.stat().st_ino, inode)

                    app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                    next(w for w in app.text_input if w.label == "Saved Maya request SHA-256").set_value(request_pin)
                    next(b for b in app.button if b.label == "Resume by request SHA-256").click().run()
                    data = saved.read_bytes()
                    saved.write_text("{}")
                    next(b for b in app.button if b.label == "Recover saved local worker draft").click().run()
                    self.assertTrue(any("No verified worker draft" in w.value for w in app.warning))
                    saved.write_bytes(data)
                    next(b for b in app.button if b.label == "Recover saved local worker draft").click().run()
                    self.assertTrue(any("worker was not rerun" in w.value for w in app.success))
                    self.assertTrue(any(pin in w.value for w in app.json))
                    self.assertNotIn("result", app.session_state["studio_maya_build"])
                    self.assertEqual(next(w for w in app.text_input if w.label == "Approved Maya response SHA-256").value, "")
                    author.assert_not_called()

                def stage(digest):
                    next(w for w in app.checkbox if w.label == "Use response from private outbox").check()
                    next(w for w in app.text_input if w.label == "Approved Maya response SHA-256").set_value(digest)
                    next(b for b in app.button if b.label == "Stage approved Maya response").click().run()
                    self.assertFalse(app.exception)

                stage("")
                self.assertNotIn("result", app.session_state["studio_maya_build"])
                stage(pin)
                recorded = app.session_state["studio_maya_build"]["result"]["review_record"]
                self.assertEqual(recorded["receipt"]["patch_sha256"], response["patch_sha256"])
                self.assertFalse(recorded["receipt"]["release_authorized"])
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")
                self.assertEqual(app_file.read_bytes(), original)

                from studio_verification_runner import prepare, snapshot_digest, snapshot_entries
                from studio_work_order import check
                packet = app.session_state["studio_result"]
                candidate = Path(recorded["candidate_path"])
                approved = prepare(candidate, packet, recorded["work_order"], recorded["work_order_sha256"],
                                   "sha256:" + "1" * 64, "studio-unit")
                capsule = approved["capsule"]
                capsule_file = Path(directory) / "qa.json"
                capsule_file.write_text(json.dumps(approved))
                snapshot = snapshot_digest(snapshot_entries(
                    candidate, check(candidate, packet, recorded["work_order"], recorded["work_order_sha256"])))
                evidence = {"capsule_sha256": approved["capsule_sha256"], "snapshot_sha256": snapshot,
                            "candidate_sha256": capsule["candidate_sha256"], "image_id": capsule["image_id"],
                            "profile": "studio-unit", "runtime": "local_docker_only", "output_bytes": 1,
                            "exit_code": 1, "output_sha256": "a" * 64, "failure_sha256": "f" * 64,
                            "release_authorized": False, "test_suite_passed": False, "status": "verification_failed"}
                qa_key = "studio_run_independent_qa"
                with patch.dict(os.environ, {"AGENTS365_STUDIO_QA_CAPSULE": str(capsule_file),
                                            "AGENTS365_STUDIO_QA_CAPSULE_SHA256": approved["capsule_sha256"]}), patch(
                    "studio_team_qa.run", side_effect=(evidence, {**evidence, "output_sha256": "b" * 64}),
                ) as engine:
                    app.run()
                    app.button(key=qa_key).click().run()
                    self.assertEqual(app.button(key=qa_key).label, "Retry independent QA")
                    app.button(key=qa_key).click().run()
                    self.assertFalse(any(b.key == qa_key for b in app.button))
                    self.assertTrue(any("failed twice" in w.value for w in app.warning))

                    app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
                    next(w for w in app.text_input if w.label == "Saved Maya request SHA-256").set_value(request_pin)
                    next(b for b in app.button if b.label == "Resume by request SHA-256").click().run()
                    stage(pin)
                    self.assertTrue(any("failed twice" in w.value for w in app.warning))
                    self.assertFalse(any(b.key == qa_key for b in app.button))
                    self.assertEqual(engine.call_count, 2)

    def test_repo_order_from_real_workbench_integrates_with_existing_builder_contract(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "pinned base")
            with patch.dict(os.environ, {"AGENTS365_STUDIO_REPOSITORY": str(repo),
                                         "AGENTS365_STUDIO_ALLOWED_PATHS": "orchestrator/example.py"}), \
                    patch("streamlit.download_button", wraps=st.download_button) as downloads:
                app = self.submit_repo_review()
                self.assertIsNotNone(app.button(key="studio_order_draft"))
                self.assert_no_draft_order(app, downloads)
                downloads.reset_mock()
                app.button(key="studio_order_draft").click().run()
                self.assertFalse(app.error)
                order = self.downloaded_order(downloads)
                self.assertEqual(order["status"], "draft_requires_operator_digest")
                self.assertIs(order["release_authorized"], False)
                work = order["work_order"]
                self.assertEqual(work["base_commit"], bounded_git(repo, "rev-parse", "HEAD").decode().strip())
                self.assertEqual(work["allow_paths"], ["orchestrator/example.py"])
                self.assertEqual(work["base_tree"], bounded_git(repo, "rev-parse", "HEAD^{tree}").decode().strip())
                lines = [line.value for line in app.text]
                self.assertIn(f"{work['repository']} @ {work['base_commit']}", lines)
                self.assertIn("File scope: orchestrator/example.py", lines)
                self.assertIn(f"Base tree: {work['base_tree']}", lines)
                expiry = strftime("%Y-%m-%d %H:%M:%S UTC", gmtime(work["expires_at"]))
                self.assertIn(f"Expires: {expiry}", lines)
                self.assertNotIn(str(repo), json.dumps(order))
                packet = app.session_state["studio_result"]
                # Test-only pin: in actual operation a human verifies and retains it independently.
                child = prepare_builder(repo, packet, work, order["work_order_sha256"], work["allow_paths"])
                self.assertFalse(child["contract"]["context"]["authority"]["tool_execution_authorized"])
                self.assertFalse(child["release_authorized"])
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")

                downloads.reset_mock()
                (repo / "untracked").write_text("test only")
                app.button(key="studio_refresh_status").click().run()
                self.assertTrue(any("checkout or review changed" in x.value for x in app.warning))
                self.assert_no_draft_order(app, downloads)

                (repo / "untracked").unlink()
                downloads.reset_mock()
                app.button(key="studio_order_draft").click().run()
                renewed = self.downloaded_order(downloads)
                deadline = renewed["work_order"]["expires_at"]
                downloads.reset_mock()
                with patch("studio_work_order_ui.time.time", return_value=deadline - 1):
                    app.button(key="studio_refresh_status").click().run()
                self.assertEqual(self.downloaded_order(downloads), renewed)
                expiry = strftime("%Y-%m-%d %H:%M:%S UTC", gmtime(deadline))
                self.assertIn(f"Expires: {expiry}", [line.value for line in app.text])

                downloads.reset_mock()
                with patch("studio_work_order_ui.time.time", return_value=deadline):
                    app.button(key="studio_refresh_status").click().run()
                self.assert_no_draft_order(app, downloads)

                downloads.reset_mock()
                app.button(key="studio_order_draft").click().run()
                self.downloaded_order(downloads)
                downloads.reset_mock()
                with patch.dict(os.environ, {"AGENTS365_STUDIO_ALLOWED_PATHS": "orchestrator/other.py"}):
                    app.button(key="studio_refresh_status").click().run()
                self.assert_no_draft_order(app, downloads)

                downloads.reset_mock()
                app.button(key="studio_order_draft").click().run()
                self.downloaded_order(downloads)
                downloads.reset_mock()
                app.text_input[0].set_value("Different brief")
                app.button[0].click().run()
                self.assert_no_draft_order(app, downloads)
                app.button[1].click().run()
                self.assertNotIn("Repository work order", [x.value for x in app.subheader])

    def test_wrong_or_absent_repository_configuration_cannot_draft_work(self):
        app = self.submit_repo_review()
        self.assertTrue(any("No local repository scope configured" in x.value for x in app.caption))
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/example/unapproved.git")
            with patch.dict(os.environ, {"AGENTS365_STUDIO_REPOSITORY": str(repo),
                                         "AGENTS365_STUDIO_ALLOWED_PATHS": "studio_app.py"}):
                app.button(key="studio_refresh_status").click().run()
                app.button(key="studio_order_draft").click().run()
            self.assertTrue(any("Could not draft an order" in x.value for x in app.error))
            self.assertFalse(any(x.label == "Download draft work order" for x in app.get("download_button")))

    def assert_no_draft_order(self, app, downloads):
        self.assertFalse(app.exception)
        self.assertFalse(any(line.value.startswith(("Base tree: ", "Expires: ")) for line in app.text))
        self.assertFalse(any(c.args[0] == "Download draft work order" for c in downloads.call_args_list))

    def downloaded_order(self, downloads):
        calls = [call for call in downloads.call_args_list if call.args[0] == "Download draft work order"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["mime"], "application/json")
        return json.loads(calls[0].args[1])

    def test_candidate_preview_uses_real_staged_diff_and_withholds_mismatch(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "source"
            repo.mkdir()
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "base")
            app = self.submit_repo_review()
            packet = app.session_state["studio_result"]
            paths = ["orchestrator/candidate_preview_probe.py"]
            scope = draft(repo, packet, fingerprint(packet), paths, 1800)
            order, pin = scope["work_order"], scope["work_order_sha256"]
            child = prepare_builder(repo, packet, order, pin, paths)
            name = paths[0]
            patch_bytes = (f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n"
                           f"+++ b/{name}\n@@ -0,0 +1 @@\n+PREVIEW_PROBE = True\n").encode()
            stage = stage_builder_patch(repo, root / "jobs", packet, order, pin, child["contract"],
                                        child["contract_sha256"], patch_bytes)
            record = root / "candidate.json"
            for key, value in (("packet", packet), ("order", scope), ("staged", stage)):
                (root / key).write_text(json.dumps(value), encoding="utf-8")
            args = [sys.executable, str(ROOT / "orchestrator/studio_candidate_preview.py"),
                    *(str(root / key) for key in ("packet", "order", "staged")),
                    "--approved-order-digest", pin, "--approved-receipt-digest", stage["receipt_sha256"]]
            prepared = subprocess.run(args, capture_output=True, timeout=20, check=True)
            raw = prepared.stdout
            self.assertIn(sha256(raw).hexdigest().encode(), prepared.stderr)
            rejected = subprocess.run([*args[:-1], "0" * 64], capture_output=True, timeout=20)
            self.assertEqual(rejected.returncode, 1)
            self.assertEqual(rejected.stdout, b"")
            self.assertIn(b"record withheld", rejected.stderr)
            record.write_bytes(raw)
            settings = {"AGENTS365_STUDIO_CANDIDATE_RECORD": str(record),
                        "AGENTS365_STUDIO_CANDIDATE_SHA256": sha256(raw).hexdigest()}
            def shows_patch():
                return any("+PREVIEW_PROBE = True" in item.value for item in app.code)
            with patch.dict(os.environ, settings):
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(shows_patch())
                self.assertTrue(any("Read-only patch preview" in msg.value for msg in app.info))
                self.assertNotIn(str(root), "\n".join(item.value for item in app.text))
                self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")

                record.write_bytes(raw + b" ")
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse(shows_patch())
                record.write_bytes(raw)
                with patch("studio_work_order.time.time", return_value=order["expires_at"]):
                    app.button(key="studio_refresh_status").click().run()
                self.assertFalse(shows_patch())
                app.button(key="studio_refresh_status").click().run()
                self.assertTrue(shows_patch())
                app.text_input[0].set_value("Another verified review")
                app.button[0].click().run()
                self.assertFalse(shows_patch())
                app.text_input[0].set_value(packet["request"]["name"])
                app.button[0].click().run()
                self.assertTrue(shows_patch())
                (Path(stage["candidate_path"]) / name).write_text("PREVIEW_PROBE = False\n")
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse(shows_patch())
                self.assertTrue(any("Candidate unavailable" in msg.value for msg in app.warning))

    def test_approved_replay_click_stages_once_and_shows_patch_inside_studio(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "source"
            repo.mkdir()
            bounded_git(repo, "init", "--quiet")
            bounded_git(repo, "remote", "add", "origin", "https://github.com/prasanthihomescapes-sys/Agents_365.git")
            existing = "orchestrator/existing_support.py"
            (repo / "orchestrator").mkdir()
            (repo / existing).write_text("import math\ndef existing_computation():\n    return math.sqrt(4)\n")
            bounded_git(repo, "add", "--", existing)
            bounded_git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "base")
            app = self.submit_repo_review()
            packet = app.session_state["studio_result"]
            name = "orchestrator/replay_workbench_probe.py"
            order = draft(repo, packet, fingerprint(packet), [name, existing], 1800)
            child = prepare_builder(repo, packet, order["work_order"], order["work_order_sha256"], [name, existing])
            route = Route("openai_direct", "synthetic-test", 256)
            plan = make_plan(route, child["contract"], child["contract_sha256"])
            diff = (f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n"
                    f"+++ b/{name}\n@@ -0,0 +1 @@\n+OFFLINE_WORKBENCH = True\n")
            raw_response = json.dumps({"model": route.model, "choices": [{"finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps({"unified_diff": diff})}}]}).encode()
            response = root / "response.json"
            response.write_bytes(raw_response)
            config = root / "approved.json"
            raw = json.dumps({"version": "studio-approved-replay-v1", "source_checkout": str(repo),
                              "jobs_root": str(root / "jobs"), "order": order, "child": child,
                              "plan": {"plan": plan, "plan_sha256": fingerprint(plan)},
                              "response_file": str(response), "response_sha256": sha256(raw_response).hexdigest()
                             }).encode()
            config.write_bytes(raw)
            settings = {"AGENTS365_STUDIO_APPROVED_REPLAY": str(config),
                        "AGENTS365_STUDIO_APPROVED_REPLAY_SHA256": sha256(raw).hexdigest()}
            def patch_visible():
                return any("+OFFLINE_WORKBENCH = True" in x.value for x in app.code)
            original_get_option = st.get_option

            def public_option(name):
                return "0.0.0.0" if name == "server.address" else original_get_option(name)

            with patch.dict(os.environ, settings), patch("streamlit.get_option", side_effect=public_option):
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse((root / "jobs").exists())
                self.assertTrue(any("bind to localhost" in msg.value for msg in app.warning))
                self.assertFalse(any("Run approved offline replay" == b.label for b in app.button))

            def local_option(name):
                return "127.0.0.1" if name == "server.address" else original_get_option(name)

            with patch.dict(os.environ, settings), patch("streamlit.get_option", side_effect=local_option):
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse((root / "jobs").exists())
                self.assertFalse(patch_visible())
                from studio_prebuild_skills import SkillBlocked
                with patch("studio_prebuild_skills.inspect_components",
                           side_effect=SkillBlocked("Approved source evidence missing.")), patch(
                           "studio_replay_workbench.dispatch", side_effect=AssertionError("must not stage")) as builder:
                    app.button(key="studio_run_approved_replay").click().run()
                    builder.assert_not_called()
                self.assertTrue(any("source evidence missing" in x.value for x in app.error))
                self.assertFalse((root / "jobs").exists())
                app.button(key="studio_run_approved_replay").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(patch_visible())
                self.assertTrue(any("staged for review" in msg.value for msg in app.success))
                first = app.session_state["studio_offline_replay_result"]
                self.assertFalse(first["review_record"]["receipt"]["release_authorized"])
                team = first["team"]
                self.assertEqual(team["routing"], "deterministic_langgraph")
                self.assertEqual([step["skill"] for step in team["steps"]], ["requirements.prd-binding@1",
                    "delivery.scoped-dispatch@1", "architecture.base-components@1", "build.offline-replay@1"])
                self.assertEqual(team["steps"][-1]["output_sha256"], first["review_record"]["receipt_sha256"])
                self.assertEqual(team["criteria"], [
                    {"id": f"AC-{i:02}", "requirement_sha256": fingerprint(rule)}
                    for i, rule in enumerate(packet["request"]["criteria"], 1)])
                sources = {row["path"]: row for row in team["components"]}
                self.assertEqual(sources[name]["analysis"], "planned_new_file")
                self.assertEqual(sources[existing]["symbols"],
                                 [{"name": "existing_computation", "line": 2, "kind": "FunctionDef"}])
                self.assertEqual(sources[existing]["imports"], ["math"])
                self.assertIs(team["release_authorized"], False)
                self.assertTrue(any(x.value == "Architecture: architecture.base-components@1" for x in app.text))

                record = first["review_record"]
                capsule = prepare(Path(record["candidate_path"]), packet, order["work_order"],
                                  order["work_order_sha256"], "sha256:" + "1" * 64, "studio-unit")
                qa_config = root / "qa-capsule.json"
                qa_config.write_text(json.dumps(capsule))
                qa_settings = {"AGENTS365_STUDIO_QA_CAPSULE": str(qa_config),
                               "AGENTS365_STUDIO_QA_CAPSULE_SHA256": capsule["capsule_sha256"]}
                qa_key = "studio_run_independent_qa"
                with patch.dict(os.environ, qa_settings):
                    with patch("studio_team_qa.run", side_effect=RunnerError("no runner")) as engine:
                        app.button(key="studio_refresh_status").click().run()
                        engine.assert_not_called()
                        app.button(key=qa_key).click().run()
                        engine.assert_called_once()
                    self.assertTrue(any("QA did not complete" in x.value for x in app.error))

                    from studio_verification_runner import snapshot_digest, snapshot_entries
                    from studio_work_order import check
                    staged_repo = Path(record["candidate_path"])
                    scope = check(staged_repo, packet, record["work_order"], record["work_order_sha256"])
                    snapshot = snapshot_digest(snapshot_entries(staged_repo, scope))
                    template = {"capsule_sha256": capsule["capsule_sha256"],
                                "snapshot_sha256": snapshot, "image_id": capsule["capsule"]["image_id"],
                                "profile": "studio-unit", "runtime": "local_docker_only",
                                "output_bytes": 1, "exit_code": 1,
                                "candidate_sha256": record["receipt"]["candidate_sha256"],
                                "output_sha256": "a" * 64, "release_authorized": False,
                                "test_suite_passed": False, "status": "verification_failed"}
                    with patch("studio_team_qa.run", return_value=template) as engine:
                        app.button(key=qa_key).click().run()
                        engine.assert_called_once()
                        self.assertTrue(any("Independent Studio tests failed" in x.value for x in app.error))
                        self.assertTrue(any("not ready for human release review" in x.value for x in app.warning))
                        app.button(key="studio_refresh_status").click().run()
                        engine.assert_called_once()
                        self.assertFalse(any(x.key == qa_key for x in app.button))
                    with patch.dict(os.environ, {"AGENTS365_STUDIO_QA_CAPSULE_SHA256": "a" * 64}):
                        app.button(key="studio_refresh_status").click().run()
                        self.assertTrue(any("QA unavailable for this patch" in x.value for x in app.warning))
                        self.assertFalse(any(x.key == qa_key for x in app.button))
                    app.button(key="studio_refresh_status").click().run()
                    with patch("studio_team_qa.run",
                               return_value={**template, "status": "verification_passed", "test_suite_passed": True, "exit_code": 0}):
                        app.button(key=qa_key).click().run()
                    self.assertTrue(any("Independent Studio test suite passed" in x.value for x in app.success))
                    self.assertTrue(any("Acceptance is not demonstrated" in x.value for x in app.warning))
                    self.assertTrue(any("AC-01: No evidence supplied" in x.value for x in app.text))
                    result = app.session_state["studio_qa_result"][1]
                    self.assertEqual(record["receipt_sha256"], result["builder_receipt_sha256"])
                    self.assertIs(result["release_authorized"], False)
                    self.assertTrue(any("ready for human release review" in x.value for x in app.success))
                    from studio_release_skills import review_handoff
                    run_id = app.session_state["studio_qa_result"][0]
                    expected_state = (record, packet, first, capsule["capsule"], capsule["capsule_sha256"])
                    wrong = review_handoff(*expected_state, {**result, "snapshot_sha256": "7" * 64},
                                           run_id, langgraph=False)
                    self.assertEqual(wrong["steps"]["operations"]["outcome"], "qa_evidence_unverified")
                    self.assertIs(wrong["release_authorized"], False)
                    bad_dispatch = review_handoff(record, packet, {**first, "dispatch_sha256": "1" * 64},
                                                  *expected_state[3:], result, run_id, langgraph=False)
                    self.assertEqual(bad_dispatch["steps"]["operations"]["outcome"], "builder_dispatch_unverified")
                    missing = review_handoff(*expected_state, None, run_id, langgraph=False)
                    self.assertEqual(missing["steps"]["operations"]["outcome"], "independent_qa_missing")
                    no_checks = review_handoff(record, packet, {**first, "quality": None},
                                               *expected_state[3:], result, run_id, langgraph=False)
                    self.assertEqual(no_checks["status"], "candidate_checks_missing_or_failed")
                app.button(key="studio_refresh_status").click().run()
                self.assertNotIn("studio_qa_result", app.session_state)

                note = "Add an example for a missing owner."
                receipt = first["review_record"]["receipt_sha256"]
                feedback_key = "studio_feedback_note_" + receipt
                for replayed_note in (False, True):
                    app.text_area(key=feedback_key).set_value(note)
                    with patch("studio_replay_workbench.execute_replay",
                               side_effect=AssertionError("feedback is not a build")) as call:
                        next(x for x in app.button if x.label == "Save change request").click().run()
                    call.assert_not_called()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)
                    self.assertEqual(sum(x.value == note for x in app.text), 1)
                    expected = "already saved" if replayed_note else "Change request saved."
                    self.assertTrue(any(expected in x.value for x in app.success))

                def revision_visible():
                    return any(x.proto.label == "Download revision draft" for x in app.get("download_button"))

                chooser_key = "studio_revision_feedback_" + receipt
                self.assertFalse(revision_visible())
                record = first["review_record"]
                app.text_area(key=feedback_key).set_value("Document the expected output.")
                next(x for x in app.button if x.label == "Save change request").click().run()
                handoff = build_brief(packet, review_snapshot(app.session_state["studio_home"], packet["job_id"]))
                ready = verified_replay(str(config), settings["AGENTS365_STUDIO_APPROVED_REPLAY_SHA256"], packet, handoff)
                with self.assertRaisesRegex(ValueError, "missing"):
                    revision_draft(ready, record, packet, "0" * 64)

                chooser = app.selectbox(key=chooser_key)
                self.assertEqual(len(chooser.options), 2)
                binding = {"candidate_sha256": record["receipt"]["candidate_sha256"],
                           "receipt_sha256": receipt, "work_order_sha256": order["work_order_sha256"],
                           "packet_sha256": fingerprint(packet)}
                feedback_pin = fingerprint({"kind": "changes_requested", "binding": binding, "note": note,
                                            "execution_authorized": False, "release_authorized": False})
                with patch("studio_replay_workbench.execute_replay",
                           side_effect=AssertionError("revision is not a build")) as replay, patch(
                    "engineering_studio.run_studio", side_effect=AssertionError("revision is not an intake")
                ) as planning, patch("streamlit.download_button", wraps=st.download_button) as downloads:
                    chooser.select(feedback_pin).run()
                replay.assert_not_called()
                planning.assert_not_called()
                self.assertFalse(app.exception)
                self.assertTrue(revision_visible())
                exported = json.loads(next(c.args[1] for c in downloads.call_args_list
                                           if c.args[0] == "Download revision draft"))
                brief = exported["draft"]
                self.assertEqual(exported["draft_sha256"], fingerprint(brief))
                self.assertEqual(brief["requested_change"], note)
                self.assertEqual(brief["original_requirements"], packet["request"])
                self.assertEqual(brief["source_review"], {"job_id": packet["job_id"], **binding,
                                                         "feedback_sha256": feedback_pin})
                self.assertIs(brief["execution_authorized"], False)
                self.assertIs(brief["release_authorized"], False)
                self.assertNotIn(str(root), json.dumps(exported))
                exported_again = revision_draft(ready, record, packet, feedback_pin)
                self.assertEqual(exported, exported_again)
                open_key = "studio_open_revision_" + exported["draft_sha256"]
                with patch("engineering_studio.run_studio",
                           side_effect=AssertionError("opening a form is not a submission")) as planning:
                    app.checkbox(key=open_key).check().run()
                planning.assert_not_called()
                self.assertEqual(app.session_state["studio_result"], packet)
                original_goal = packet["request"]["goal"]
                self.assertEqual(next(x.value for x in app.text_area if x.label == "Revision goal"), original_goal)
                self.assertNotIn(note, original_goal)
                candidate_file = Path(record["candidate_path"]) / name
                candidate_file.write_text("CHANGED = True\n")
                with self.assertRaises(ValueError):
                    revision_draft(ready, record, packet, feedback_pin)
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse(revision_visible())
                self.assertFalse(any(x.label == "Create revision review packet" for x in app.button))
                candidate_file.write_text("OFFLINE_WORKBENCH = True\n")
                app.button(key="studio_run_approved_replay").click().run()

                with patch("studio_replay_workbench.execute_replay", side_effect=AssertionError("not a click")) as call:
                    app.button(key="studio_refresh_status").click().run()
                call.assert_not_called()
                self.assertTrue(patch_visible())
                app.button(key="studio_run_approved_replay").click().run()
                self.assertTrue(any("Reused the same staged candidate" in msg.value for msg in app.success))
                self.assertEqual(first["review_record"], app.session_state["studio_offline_replay_result"]["review_record"])

                response.write_bytes(raw_response + b" ")
                app.button(key="studio_refresh_status").click().run()
                self.assertFalse(patch_visible())
                self.assertFalse(any(x.value == note for x in app.text))
                self.assertFalse(revision_visible())
                self.assertFalse(any(x.label == "Save change request" for x in app.button))
                self.assertFalse(any("Run approved offline replay" == b.label for b in app.button))
                response.write_bytes(raw_response)
                with patch("studio_builder_handoff.time.time", return_value=order["work_order"]["expires_at"]):
                    app.button(key="studio_refresh_status").click().run()
                self.assertFalse(any("Run approved offline replay" == b.label for b in app.button))
                app.text_input[0].set_value("Another brief")
                app.button[0].click().run()
                self.assertFalse(patch_visible())
                self.assertFalse(any("Run approved offline replay" == b.label for b in app.button))
                app.text_input[0].set_value(packet["request"]["name"])
                app.button[0].click().run()
                app.button(key="studio_run_approved_replay").click().run()
                app.selectbox(key=chooser_key).select(feedback_pin).run()
                app.checkbox(key=open_key).check().run()
                revised_goal = original_goal + " Measure the new outcome."
                next(x for x in app.text_area if x.label == "Revision goal").set_value(revised_goal)
                submit = next(x for x in app.button if x.label == "Create revision review packet")
                with patch("studio_replay_workbench.execute_replay",
                           side_effect=AssertionError("planning cannot dispatch")) as replay:
                    submit.click().run()
                replay.assert_not_called()
                self.assertFalse(app.error)
                self.assertFalse(app.exception)
                new = app.session_state["studio_result"]
                self.assertNotEqual(new["job_id"], packet["job_id"])
                self.assertEqual(new["request"]["goal"], revised_goal)
                self.assertEqual(new["request"]["criteria"], packet["request"]["criteria"])
                self.assertEqual(new["request"]["revision_source"], {**brief["source_review"],
                                                                     "draft_sha256": exported["draft_sha256"]})
                self.assertFalse(new["release_authorized"])
                self.assertTrue(any("prior work order and approval do not apply" in x.value for x in app.info))
                self.assertFalse(any("Run approved offline replay" == b.label for b in app.button))
                self.assertFalse(patch_visible())
                home = app.session_state["studio_home"]
                build_brief(new, review_snapshot(home, new["job_id"]))
                build_brief(packet, review_snapshot(home, packet["job_id"]))
                with self.assertRaisesRegex(ValueError, "source revision changed"):
                    prepare_revision_intake(ready, record, packet, feedback_pin, {"draft_sha256": "0" * 64}, ())
            self.assertEqual(bounded_git(repo, "status", "--porcelain"), b"")

    def test_unverified_meeting_cannot_export_previous_draft(self):
        app = AppTest.from_file(str(ROOT / "studio_app.py"), default_timeout=45).run()
        app.radio(key="studio_workflow").set_value("Meeting follow-up").run()
        app.button(key="studio_meeting_run").click().run()
        self.assertTrue(app.metric)
        with patch("studio_workbench.evaluate", return_value={"passed": False}):
            app.button(key="studio_meeting_run").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("could not be verified" in x.value for x in app.error))
        self.assertFalse(app.metric)
        self.assertFalse(app.code)

    def test_meeting_product_route_is_offline_even_with_ambient_tracing(self):
        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
                                     "LANGSMITH_API_KEY": "synthetic-not-a-key"}):
            with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")) as connect:
                with patch("socket.getaddrinfo", side_effect=AssertionError("DNS forbidden")) as dns:
                    result = meeting_demo()
        connect.assert_not_called()
        dns.assert_not_called()
        self.assertEqual(result["authorization"], "none")
