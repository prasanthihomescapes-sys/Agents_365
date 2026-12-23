"""Local Streamlit controls for the versioned Studio skill registry."""
import json
import sqlite3

import streamlit as st

from engineering_roles import normalize
from studio_skill_registry import (
    ROLE_FOR_SKILL, SKILL_IDS, SkillBlocked, SkillRegistry, configured_path, default_spec,
)


def render_skill_registry(_home=None):
    st.subheader("Versioned skill registry")
    st.info("Deterministic @1 skills stay active until two distinct attestations investigate and promote an exact candidate digest. Rollback restores the prior version. Nothing here releases software or calls a paid model.")
    path = configured_path()
    if path is None:
        st.warning("No durable skill registry path is configured. Set AGENTS365_STUDIO_HOME or AGENTS365_STUDIO_SKILL_REGISTRY. This page is an ephemeral rehearsal; promotion is disabled.")
        st.caption("15 of 15 skills remain on the deterministic @1 default.")
        for skill_id in SKILL_IDS:
            st.text(f"{skill_id}@1")
        return
    registry = SkillRegistry(path)
    try:
        skills = registry.list_skills()
        st.caption(f"{sum(1 for row in skills if row['active'] and row['active']['version'] == 1)} of {len(skills)} skills remain on the deterministic @1 default.")
        st.caption(f"Durable registry: {path}")
        selected = st.selectbox("Skill", SKILL_IDS, format_func=lambda skill_id: f"{ROLE_FOR_SKILL[skill_id]} · {skill_id}")
        current = next(row for row in skills if row["skill_id"] == selected)
        active = current["active"]
        st.text(f"Active: {active['identity']} · {active['status']} · {active['digest']}")
        if current["candidate"]:
            candidate = current["candidate"]
            st.text(f"Candidate: {candidate['identity']} · {candidate['digest']}")
        with st.expander("Version history"):
            for version in current["versions"]:
                st.text(f"@{version['version']} · {version['status']} · supersedes {version['supersedes'] or '-'} · rollback {version['rollback_to'] or '-'}")
                st.caption(version["digest"])

        st.markdown("**Record a frozen cohort case**")
        note = st.text_input("Distinct case label", key="skill_case_label")
        reviewer = st.text_input("Reviewer", key="skill_case_reviewer")
        if st.button("Submit and accept case", key="skill_submit_case"):
            try:
                if not (reviewer or "").strip():
                    raise SkillBlocked("Reviewer attestation is required.")
                label = (note or "Skill case").strip()[:80]
                request = normalize(label, "Maintenance", f"Evaluate the active skill against {label}.",
                                    f"{label} remains traceable")
                payload = {"request": request, "note": label}
                case_id = registry.submit_case(selected, payload)
                registry.review_case(case_id, True, reviewer.strip())
                st.success(f"Accepted case {case_id}.")
            except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                st.error(str(exc))

        st.markdown("**Start a new training cohort**")
        st.caption("Advances the durable training-window lower bound past every case already recorded for this skill. Historical cases stay in the audit trail. Cases inside the new window still must be reviewed and accepted.")
        reset_owner = st.text_input("Cohort reset owner", key="skill_reset_owner")
        if st.button("Start new training cohort", key="skill_reset_window"):
            try:
                floor = registry.reset_training_window(selected, (reset_owner or "").strip())
                st.success(f"Training window now starts after case {floor}.")
            except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                st.error(str(exc))

        st.markdown("**Propose a candidate**")
        notes = st.text_area("Candidate notes", key="skill_candidate_notes")
        if st.button("Propose next version", key="skill_propose"):
            try:
                spec = default_spec(selected, current["next_version"])
                spec["notes"] = notes or "Human-reviewed candidate"
                proposed = registry.propose(selected, spec)
                st.success(f"Proposed {proposed['identity']} · {proposed['digest']}")
            except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                st.error(str(exc))

        candidate = registry.candidate(selected)
        if candidate:
            if st.button("Evaluate candidate on frozen cohorts", key="skill_evaluate"):
                try:
                    registry.evaluate(candidate["digest"])
                except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                    st.error(str(exc))
            result = registry.stored_evaluation(candidate["digest"])
            if result and result.get("candidate_sha256") == candidate["digest"]:
                st.text(f"Evaluation: {result['status']}")
                st.caption(json.dumps({"blockers": result["blockers"], "holdout_count": result["holdout_count"],
                                       "candidate_sha256": result["candidate_sha256"]}))

            investigator = st.text_input("Investigator", key="skill_investigator")
            if st.button("Record investigate approval", key="skill_investigate"):
                try:
                    registry.investigate(candidate["digest"], investigator)
                    st.success("Investigation approval bound to the candidate digest.")
                except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                    st.error(str(exc))

            promoter = st.text_input("Promoter", key="skill_promoter")
            digest = st.text_input("Exact candidate digest", key="skill_promote_digest")
            if st.button("Promote candidate", key="skill_promote"):
                try:
                    if digest != candidate["digest"]:
                        raise SkillBlocked("Promotion digest does not match the current candidate.")
                    promoted = registry.promote(candidate["digest"], promoter)
                    st.success(f"Promoted {promoted['identity']}.")
                except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                    st.error(str(exc))

            closer = st.text_input("Withdraw owner", key="skill_withdraw_owner")
            if st.button("Withdraw candidate", key="skill_withdraw"):
                try:
                    registry.close_candidate(candidate["digest"], closer, "withdrawn")
                    st.success("Candidate withdrawn.")
                except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                    st.error(str(exc))

        rollback_owner = st.text_input("Rollback owner", key="skill_rollback_owner")
        if st.button("Rollback to prior version", key="skill_rollback"):
            try:
                restored = registry.rollback(selected, rollback_owner)
                st.success(f"Restored {restored['identity']}.")
            except (SkillBlocked, ValueError, sqlite3.Error) as exc:
                st.error(str(exc))

        with st.expander("Audit receipts"):
            for receipt in registry.receipts(20):
                st.text(f"{receipt['event']} · {receipt['details']}")
    finally:
        registry.close()
