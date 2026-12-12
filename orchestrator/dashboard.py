"""Unified Agents_365 dashboard: public fictional sandbox by default, opt-in local owner mode via server env."""
from datetime import datetime, timezone
import json
import os
import tempfile
from uuid import uuid4
import streamlit as st
from signal_bus import Client
from evals.golden_domains import CASES
from domain_contracts import EDITIONS, SPECS


def _is_local_owner_mode():
    return os.environ.get("AGENTS365_LOCAL_OWNER_MODE") == "1"


def _agent_label(name):
    return name.replace("-", " ").title()


def _format_ts(ts):
    if ts is None:
        return "—"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _drain_task(orchestrator, task_id, max_steps=10):
    for _ in range(max_steps):
        row = orchestrator.get(task_id)
        if not row or row["status"] != "queued":
            return row
        ran = orchestrator.run_one()
        if ran is None:
            return orchestrator.get(task_id)
    return orchestrator.get(task_id)


def _render_public_sandbox():
    st.title("Agents_365")
    st.caption("Personal and business productivity · Independent evaluation · Draft-only")
    st.info("Public sandbox: fictional fixtures only. LangGraph and LangChain LCEL execute with deterministic transport, not live LLM inference. No account access or external actions.")
    st.caption("Executive workflow: LangChain prompt → transport → JSON parser | LangGraph extract → verify → retry or draft | independent rubric and owner review.")
    edition = st.selectbox("Edition", list(EDITIONS), index=3)
    if st.session_state.get("edition") != edition:
        st.session_state["edition"] = edition
        st.session_state["disabled"] = []
        st.session_state["results"] = {}
        st.session_state["grades"] = {}
    disabled = st.session_state["disabled"]
    st.subheader("Agent availability")
    cols = st.columns(3)
    for i, name in enumerate(EDITIONS[edition]):
        with cols[i % 3]:
            enabled = st.checkbox(_agent_label(name), value=name not in disabled, key=edition + ":" + name)
            if not enabled and name not in disabled:
                disabled.append(name)
            if enabled and name in disabled:
                disabled.remove(name)
    if st.button("Run fictional golden transactions", type="primary"):
        results = {}
        grades = {}
        with st.spinner("Running registered adapters and independent grading…"):
            with tempfile.TemporaryDirectory() as root:
                c = Client(root, "public-demo", edition)
                try:
                    for name in EDITIONS[edition]:
                        d, k, p, _ = CASES[name]
                        o = c.domains[d]
                        if name in disabled:
                            o.set_adapter(name + "@1", False, "demo-owner", "sandbox simulation")
                        t = c.publish(d, "fixture", str(uuid4()), k, p)
                        o.run_one()
                        row = o.get(t)
                        results[name] = {
                            "state": row["status"],
                            "result": json.loads(row["output"]) if row["output"] else None,
                            "error": row["error"],
                        }
                        grades[name] = json.loads(row["evaluation"]) if row["evaluation"] else None
                finally:
                    c.close()
        st.session_state["results"] = results
        st.session_state["grades"] = grades
    results = st.session_state["results"]
    if results:
        st.caption("Last run results. Toggle controls and rerun to demonstrate isolation.")
        a, b, c = st.columns(3)
        a.metric("Evaluated drafts", sum(x["state"] == "review" for x in results.values()))
        b.metric("Blocked adapters", sum(x["state"] == "blocked" for x in results.values()))
        c.metric("Other outcomes", sum(x["state"] not in ("review", "blocked") for x in results.values()))
        personal, business = st.tabs(["Personal", "Business"])
        for domain, tab in [("personal", personal), ("business", business)]:
            with tab:
                for name, row in results.items():
                    if CASES[name][0] != domain:
                        continue
                    with st.expander(_agent_label(name), expanded=True):
                        st.write("State:", row["state"])
                        if row["result"] is not None:
                            if name == "executive-operations":
                                meeting = row["result"]["meeting"]
                                st.markdown("**Draft meeting minutes**")
                                st.markdown(meeting["minutes"], unsafe_allow_html=False)
                                st.markdown("**Draft follow-up email**")
                                st.code(meeting["email"], language=None)
                            st.json(row["result"])
                        if row["error"]:
                            st.write("Reason:", row["error"])
                        if st.session_state["grades"][name]:
                            st.json(st.session_state["grades"][name])
        st.caption("Results remain drafts. This sandbox does not auto-approve outputs.")
    st.markdown("[Source and architecture](https://github.com/prasanthihomescapes-sys/Agents_365)")


def _render_draft_preview(agent_name, output):
    if output is None:
        st.info("No draft output recorded.")
        return
    if agent_name == "executive-operations" and isinstance(output, dict) and "meeting" in output:
        meeting = output["meeting"]
        st.markdown("**DRAFT MEETING MINUTES**")
        with st.container(border=True):
            st.markdown(meeting["minutes"], unsafe_allow_html=False)
        st.markdown("**DRAFT FOLLOW-UP EMAIL**")
        st.code(meeting["email"], language=None)
        with st.expander("Full structured output JSON", expanded=False):
            st.json(output)
    else:
        st.markdown("**DRAFT OUTPUT**")
        st.json(output)


def _render_plan_and_grades_card(plans, grades):
    with st.container(border=True):
        st.markdown("**Pre-hoc plan & Attempt grades**")
        latest_plan = plans[-1] if plans else None
        latest_grade = grades[-1] if grades else None
        if latest_plan:
            ph = latest_plan["plan_hash"]
            short_hash = f"{ph[:8]}...{ph[-4:]}" if len(ph) > 12 else ph
            st.markdown(f"**Plan Hash:** `{short_hash}`")
        else:
            st.markdown("**Plan Hash:** —")
        if latest_grade:
            result_obj = json.loads(latest_grade["result"]) if latest_grade["result"] else {}
            passed = result_obj.get("passed", False)
            st.markdown(f"**Score:** `{latest_grade['score']}/100`")
            status_label = f"Attempt {latest_grade['attempt']} passed" if passed else f"Attempt {latest_grade['attempt']} failed"
            st.markdown(f"**Verification:** {status_label}")
        else:
            st.markdown("**Score:** —")
            st.markdown("**Verification:** Pending")
        if latest_plan:
            with st.expander("Frozen plan JSON", expanded=False):
                st.code(latest_plan["plan_hash"], language=None)
                st.json(json.loads(latest_plan["plan"]))
        if grades:
            with st.expander("Attempt grade details", expanded=False):
                for g in grades:
                    st.caption(f"Attempt {g['attempt']} · Score {g['score']}/100")
                    st.json(json.loads(g["result"]))


def _render_local_owner_mode():
    with st.sidebar:
        st.subheader("Local Owner Workspace")
        workspace_root = st.text_input("Workspace Root", value="./private/local-dogfood", key="local_workspace_root").strip()
        client_id = st.text_input("Client ID", value="local-owner", key="local_client_id").strip()
        edition = st.selectbox("Edition", list(EDITIONS), index=3, key="local_edition")
        reviewer = st.text_input("Reviewer Label", value="owner", key="local_reviewer_label").strip()
        st.divider()
        live_ollama = st.toggle("Local Ollama (Live)", value=False, key="local_ollama_live")
        demo_mode = not live_ollama
        ollama_model = st.text_input("Local Ollama model", value="qwen2.5:3b", key="local_ollama_model").strip()
        st.divider()
        st.markdown("**Agent availability**")

    st.title("Agents_365")
    st.caption("Personal and business productivity · Independent evaluation · Draft-only")
    st.info(
        "Local owner mode: persistent SQLite databases active. Draft-only execution; "
        "owner labels are local audit strings, not authenticated identities."
    )

    if not workspace_root:
        st.error("Workspace Root is required.")
        return

    try:
        client = Client(workspace_root, client_id, edition)
    except ValueError as exc:
        st.error(f"Workspace configuration error: {exc}")
        return

    try:
        owner_actor = reviewer or "local-owner"
        with st.sidebar:
            for name in EDITIONS[edition]:
                domain = SPECS[name][0]
                o = client.domains[domain]
                agent_id = name + "@1"
                current_enabled, _ = o.adapter_generation(agent_id)
                toggle_key = f"local_adapter:{workspace_root}:{client_id}:{edition}:{name}"
                desired_enabled = st.checkbox(_agent_label(name), value=current_enabled, key=toggle_key)
                if desired_enabled != current_enabled:
                    reason = "Enabled via local owner dashboard" if desired_enabled else "Disabled via local owner dashboard"
                    o.set_adapter(agent_id, desired_enabled, owner_actor, reason)

        tab_run, tab_review, tab_audit = st.tabs(["Run & Submit", "Review Queue", "Audit History"])

        with tab_run:
            st.subheader("Golden fixtures")
            st.caption("Publish and execute synthetic fixtures for the active edition into your persistent workspace.")
            if st.button("Run golden fixtures", type="primary", key="local_run_fixtures"):
                outcomes = []
                with st.spinner("Running golden fixtures into persistent SQLite databases…"):
                    for name in EDITIONS[edition]:
                        domain, kind, payload, _ = CASES[name]
                        o = client.domains[domain]
                        tid = client.publish(domain, "fixture", f"fixture-{uuid4().hex[:12]}", kind, payload)
                        row = _drain_task(o, tid)
                        outcomes.append(f"{_agent_label(name)} (#{tid}): {row['status']}")
                st.success("Completed golden run: " + " · ".join(outcomes))

            st.divider()
            st.subheader("Submit custom payload")
            selected_agent = st.selectbox(
                "Agent",
                list(EDITIONS[edition]),
                format_func=_agent_label,
                key="local_submit_agent",
            )
            domain, kind, sample_payload, _ = CASES[selected_agent]
            c_src, c_occ = st.columns(2)
            source = c_src.text_input("Source label", value="local-dashboard", key="local_submit_source").strip()
            occurrence = c_occ.text_input("Occurrence key (optional)", value="", key="local_submit_occurrence").strip()

            if selected_agent == "executive-operations":
                default_transcript = sample_payload["transcript"] if demo_mode else ""
                transcript = st.text_area(
                    "Authorized meeting transcript",
                    value=default_transcript,
                    height=200,
                    key=f"local_transcript:{demo_mode}",
                )
                as_of = st.text_input(
                    "As-of date (YYYY-MM-DD)",
                    value=sample_payload["as_of"],
                    key="local_exec_as_of",
                ).strip()
                if demo_mode:
                    st.caption("Demo mode is active (deterministic fixture transport). Toggle Local Ollama (Live) in the sidebar for loopback Ollama inference.")
                else:
                    st.caption(f"Live loopback Ollama active (model: `{ollama_model or 'qwen2.5:3b'}`). No external network calls or autonomous actions.")
                payload_text = None
            else:
                transcript = None
                as_of = None
                payload_text = st.text_area(
                    "Payload JSON",
                    value=json.dumps(sample_payload, indent=2),
                    height=220,
                    key=f"local_payload:{selected_agent}",
                )

            if st.button("Submit & run", type="primary", key="local_submit_run"):
                try:
                    if selected_agent == "executive-operations":
                        payload = {"transcript": transcript, "demo": demo_mode, "as_of": as_of}
                        if ollama_model:
                            payload["model"] = ollama_model
                    else:
                        payload = json.loads(payload_text)
                    occ = occurrence or f"local-{uuid4().hex[:12]}"
                    tid = client.publish(domain, source or "local-dashboard", occ, kind, payload)
                    o = client.domains[domain]
                    with st.spinner(f"Executing {_agent_label(selected_agent)} (Task #{tid})…"):
                        row = _drain_task(o, tid)
                    if row["status"] == "review":
                        st.success(f"Task #{tid} ({domain}) is ready for review.")
                    elif row["status"] == "blocked":
                        st.warning(f"Task #{tid} ({domain}) was blocked (adapter disabled or generation fenced).")
                    else:
                        err_suffix = f" ({row['error']})" if row.get("error") else ""
                        st.error(f"Task #{tid} ({domain}) finished with status: {row['status']}{err_suffix}.")
                except json.JSONDecodeError:
                    st.error("Invalid JSON payload. Fix syntax errors and try again.")
                except ValueError as exc:
                    st.error(str(exc))

        with tab_review:
            pending_items = []
            accepted_count = 0
            blocked_adapters = 0
            for domain, o in client.domains.items():
                for task in o.list_tasks(status="review", limit=100):
                    pending_items.append((domain, task))
                accepted_count += len(o.list_tasks(status="succeeded", limit=1000))
                blocked_adapters += sum(1 for a in o.adapter_status() if not a["enabled"])
            pending_items.sort(key=lambda item: item[1]["created"], reverse=True)

            m1, m2, m3 = st.columns(3)
            m1.metric("Awaiting review", len(pending_items))
            m2.metric("Accepted", accepted_count)
            m3.metric("Blocked adapters", blocked_adapters)

            if not pending_items:
                st.info("No drafts awaiting review. Submit a payload or run golden fixtures in Run & Submit.")
            else:
                for idx, (domain, task) in enumerate(pending_items):
                    o = client.domains[domain]
                    agent_name = (task["agent"] or task["kind"]).split("@")[0]
                    is_current = o.output_current(task)
                    header = f"{_agent_label(agent_name)} · Task #{task['id']} ({domain})"
                    with st.expander(f"{header} — awaiting review", expanded=(idx == 0)):
                        h_left, h_acc, h_rej = st.columns([6, 2, 2])
                        with h_left:
                            st.markdown(f"#### {header}")
                            st.caption(f"Status: review · Created: {_format_ts(task['created'])}")
                        with h_acc:
                            accept_clicked = st.button(
                                "Accept draft",
                                type="primary",
                                disabled=not is_current,
                                key=f"accept:{domain}:{task['id']}",
                                use_container_width=True,
                            )
                        with h_rej:
                            reject_clicked = st.button(
                                "Reject draft",
                                key=f"reject:{domain}:{task['id']}",
                                use_container_width=True,
                            )

                        if not is_current:
                            st.warning(
                                "Adapter generation is stale or disabled. Acceptance is blocked; "
                                "reject this draft and re-run after restoring adapter availability."
                            )

                        if accept_clicked:
                            if not reviewer:
                                st.error("Reviewer Label is required to record an owner decision.")
                            else:
                                try:
                                    o.review(task["id"], True, reviewer)
                                    st.rerun()
                                except ValueError as exc:
                                    st.error(str(exc))

                        if reject_clicked:
                            if not reviewer:
                                st.error("Reviewer Label is required to record an owner decision.")
                            else:
                                try:
                                    o.review(task["id"], False, reviewer)
                                    st.rerun()
                                except ValueError as exc:
                                    st.error(str(exc))

                        left_col, right_col = st.columns([7, 5])
                        with left_col:
                            parsed_output = json.loads(task["output"]) if task["output"] else None
                            _render_draft_preview(agent_name, parsed_output)
                        with right_col:
                            _render_plan_and_grades_card(
                                o.attempt_plans(task["id"]),
                                o.attempt_grades(task["id"]),
                            )

        with tab_audit:
            audit_items = []
            for domain, o in client.domains.items():
                for task in o.list_tasks(limit=100):
                    audit_items.append((domain, task))
            audit_items.sort(key=lambda item: item[1]["created"], reverse=True)

            if not audit_items:
                st.info("No tasks recorded yet in this workspace.")
            else:
                for domain, task in audit_items:
                    o = client.domains[domain]
                    agent_name = (task["agent"] or task["kind"]).split("@")[0]
                    title = f"{_agent_label(agent_name)} · Task #{task['id']} ({domain}) · {task['status']}"
                    with st.expander(title, expanded=False):
                        meta = f"Kind: `{task['kind']}` · Status: `{task['status']}` · Attempts: `{task['attempts']}` · Created: {_format_ts(task['created'])}"
                        if task["elapsed_ms"] is not None:
                            meta += f" · Elapsed: `{task['elapsed_ms']} ms`"
                        if task["error"]:
                            meta += f" · Error code: `{task['error']}`"
                        st.markdown(meta)

                        plans = o.attempt_plans(task["id"])
                        grades = o.attempt_grades(task["id"])
                        reviews = o.list_reviews(task["id"])

                        st.markdown("**Attempt plans (immutable)**")
                        if plans:
                            for plan_row in plans:
                                st.markdown(
                                    f"- Attempt `{plan_row['attempt']}` · Agent `{plan_row['agent_identity']}` · "
                                    f"Plan Hash: `{plan_row['plan_hash']}` · Created: {_format_ts(plan_row['created'])}"
                                )
                                st.json(json.loads(plan_row["plan"]))
                        else:
                            st.caption("No frozen attempt plans recorded.")

                        st.markdown("**Attempt grades (immutable)**")
                        if grades:
                            for grade_row in grades:
                                st.markdown(
                                    f"- Attempt `{grade_row['attempt']}` · Agent `{grade_row['agent_identity']}` · "
                                    f"Score: `{grade_row['score']}/100` · Created: {_format_ts(grade_row['created'])}"
                                )
                                st.json(json.loads(grade_row["result"]))
                        else:
                            st.caption("No attempt grades recorded.")

                        st.markdown("**Owner reviews**")
                        if reviews:
                            for rev in reviews:
                                decision = "Accepted" if rev["accepted"] else "Rejected"
                                st.markdown(
                                    f"- Decision: **{decision}** · Reviewer: `{rev['reviewer']}` · "
                                    f"Recorded: {_format_ts(rev['created'])}"
                                )
                        else:
                            st.caption("No owner review recorded yet.")
    finally:
        client.close()


st.set_page_config(page_title="Agents_365 | Owner dashboard", page_icon="📋", layout="wide")
if _is_local_owner_mode():
    _render_local_owner_mode()
else:
    _render_public_sandbox()
