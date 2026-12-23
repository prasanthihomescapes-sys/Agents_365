# Architecture and engineering decision log (append-only by procedure)

All dates UTC. Never rewrite historical entries; supersede with a new ADR. Owner approval and CI evidence are separate from authorship.

| ID | Date | Decision | Rationale | Status |
|---|---|---|---|---|
| ADR-001 | 2026-11-28 | Client-owned control plane; draft-only actions | Least privilege and human authority | Approved |
| ADR-002 | 2026-11-28 | Deterministic policy, LLM advisory planning | Prevent probabilistic authorization | Approved |
| ADR-003 | 2026-11-28 | Six outcome agents, former meeting stages internal | Meaningful independent lifecycle | Approved |
| ADR-004 | 2026-11-28 | Separate personal and business databases, edition allowlists | Reduce data exposure | Implemented application boundary; OS isolation pending |
| ADR-005 | 2026-11-28 | Independent rubrics, pre-hoc plans, golden transactions | Prevent self-grading/confabulation | Partial implementation |
| ADR-006 | 2026-11-28 | Isolated adapters, per-agent kill switches, generation fencing | Contain failures | Partial implementation |
| ADR-007 | 2026-11-28 | Branch-first engineering; no merge/deploy until evidence | Earlier CI failures reached main | Approved procedure; platform enforcement pending |
| ADR-008 | 2026-11-28 | Signal occurrence IDs plus idempotent queue submission | Preserve legitimate recurrences | Implemented, cross-source reconciliation pending |

| ADR-009 | 2026-11-28 | Pin verified Node24-compatible GitHub Actions to full commit SHAs | Reproducible CI and deprecation remediation | Implementation proposed; fresh CI required |

| ADR-010 | 2026-11-28 | LangChain LCEL inside LangGraph extraction; fixed loopback transport | Explicit framework experience without new external authority | Candidate; CI pending |

| ADR-011 | 2026-11-28 | Two unique always-run required checks from GitHub Actions; one independent approval; no bypass | Avoid ambiguous test context and skipped-check deadlock | Proposed ruleset; owner activation pending |

| ADR-023 | 2026-12-23 | Freeze training and prospective holdout evidence; exact-content deduplication and current rule validation | AUD-07 / INT-002 Studio port | Candidate; no statistical or semantic independence claim |

| ADR-024 | 2026-12-23 | Version Studio skills with two distinct human approvals bound to the candidate digest, plus atomic rollback | Human-gated RSI without paid model calls | Candidate; `@1` defaults remain until promotion |

| ADR-025 | 2026-12-23 | Adopt the proprietary Prasyn Technologies license from PR #14 as the default for eligible new material | Owner decision so Studio can merge to `main` under the proprietary license while preserving historical CC0 grants | Adopted on `feature/engineering-studio-self-build`; visibility remains an owner action |
