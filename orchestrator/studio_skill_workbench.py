"""Local Streamlit controls for the versioned Studio skill registry."""
import json

import streamlit as st

from engineering_roles import normalize
from studio_skill_registry import ROLE_FOR_SKILL, SKILL_IDS, SkillBlocked, SkillRegistry, default_spec


def registry_path(home):
    return str(home).rstrip("/") + "/skill-registry.sqlite"


def render_skill_registry(home):
    st.subheader("Versioned skill registry")
    st.info("Deterministic @1 skills stay active until two distinct humans investigate and promote an exact candidate digest. Rollback restores the prior version. Nothing here releases software or calls a paid model.")
    registry = SkillRegistry(registry_path(home))
    try:
        skills = registry.list_skills()
        st.caption(f"{sum(1 for row in skills if row['active'] and row['active']['version'] == 1)} of {len(skills)} skills remain on the deterministic @1 default.")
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
                label = (note or "Skill case").strip()[:80]
                request = normalize(label, "Maintenance", f"Evaluate the active skill against {label}.",
                                    f"{label} remains traceable")
                payload = {"request": request, "note": label}
                case_id = registry.submit_case(selected, payload)
                registry.review_case(case_id, True, reviewer or "owner")
                st.success(f"Accepted case {case_id}.")
            except (SkillBlocked, ValueError) as exc:
                st.error(str(exc))

        st.markdown("**Propose a candidate**")
        notes = st.text_area("Candidate notes", key="skill_candidate_notes")
        if st.button("Propose next version", key="skill_propose"):
            try:
                spec = default_spec(selected, (active["version"] + 1))
                spec["notes"] = notes or "Human-reviewed candidate"
                proposed = registry.propose(selected, spec)
                st.success(f"Proposed {proposed['identity']} · {proposed['digest']}")
            except (SkillBlocked, ValueError) as exc:
                st.error(str(exc))

        candidate = registry.candidate(selected)
        if candidate:
            if st.button("Evaluate candidate on frozen cohorts", key="skill_evaluate"):
                try:
                    result = registry.evaluate(candidate["digest"])
                    st.session_state["skill_eval"] = result
                except (SkillBlocked, ValueError) as exc:
                    st.error(str(exc))
            result = st.session_state.get("skill_eval")
            if result:
                st.text(f"Evaluation: {result['status']}")
                st.caption(json.dumps({"blockers": result["blockers"], "holdout_count": result["holdout_count"]}))

            investigator = st.text_input("Investigator", key="skill_investigator")
            if st.button("Record investigate approval", key="skill_investigate"):
                try:
                    registry.investigate(candidate["digest"], investigator)
                    st.success("Investigation approval bound to the candidate digest.")
                except (SkillBlocked, ValueError) as exc:
                    st.error(str(exc))

            promoter = st.text_input("Promoter", key="skill_promoter")
            digest = st.text_input("Exact candidate digest", key="skill_promote_digest")
            if st.button("Promote candidate", key="skill_promote"):
                try:
                    if digest != candidate["digest"]:
                        raise SkillBlocked("Promotion digest does not match the current candidate.")
                    promoted = registry.promote(candidate["digest"], promoter)
                    st.success(f"Promoted {promoted['identity']}.")
                except (SkillBlocked, ValueError) as exc:
                    st.error(str(exc))

        rollback_owner = st.text_input("Rollback owner", key="skill_rollback_owner")
        if st.button("Rollback to prior version", key="skill_rollback"):
            try:
                restored = registry.rollback(selected, rollback_owner)
                st.success(f"Restored {restored['identity']}.")
            except (SkillBlocked, ValueError) as exc:
                st.error(str(exc))

        with st.expander("Audit receipts"):
            for receipt in registry.receipts(20):
                st.text(f"{receipt['event']} · {receipt['details']}")
    finally:
        registry.close()
