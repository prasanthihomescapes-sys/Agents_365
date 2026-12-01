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

| ADR-012 | 2026-11-28 | Host-owned synthetic-only broker, scoped provider key and quota | Live demo without worker secrets or private transcript egress | Candidate; independent review and provider verification pending |

| ADR-013 | 2026-11-28 | LiteLLM SDK first; optional separate proxy; exact version pin and provenance review | Provider independence and supply-chain containment | Owner approved architecture; release pending |

| ADR-014 | 2026-11-28 | Verified Google identity, privately configured admin and broker-enforced one-use grant; guest deterministic only | Security as code and no public key exposure | Owner approved direction; candidate, deployment pending |

| ADR-015 | 2026-11-28 | Reserve budget durably before inference; never refund uncertain charges; fail closed on missing storage | Protect owner funds across restart and concurrency | Candidate; hosted durability and provider cap pending |

| ADR-016 | 2026-11-28 | External PostgreSQL for hosted financial ledger; retain SQLite locally | Durable cross-instance admission without Render disk | Candidate; actual hosted TLS/DB and independent review pending |

| ADR-017 | 2026-11-28 | Persist authorization lifecycle and require claimed evidence at financial reservation | Auditability and fail closed | Candidate; no session restoration |

| ADR-018 | 2026-11-28 | Bound public execution before DB/workers/grant activation; cache only immutable fixed fictional passed results; live always uncached | Limit demo resource use without weakening authorization, consuming grants on overload or sharing mutable/private output | SEC-003 candidate; process-local only, edge/OS/distributed protection and independent review outstanding |

| ADR-SEC005 | 2026-12-01 | Separate generated bearer-code demo accounts from OIDC Principals; bounded private hash configuration and volatile server sessions | Owner defers Google; testers need distinct access without admin or inference authority | Candidate on unchanged PR #6; owner-run Neon Free setup is separate; later PR integration, exact CI and independent review remain gates |

## ADR-AUTH-001 — 2026-12-01 — Neon email identity remains separate from live authority
Owner authorized Google-free sign-in and explicitly designated the admin email.
Use the existing Streamlit host and managed REST contract with no new dependency.
Require email verification plus operator-pinned immutable user ID and exact issuer;
never auto-promote the first email match. Keep new identity outside live Principal
until separately reviewed integration of PR #10/#13. Financial approval remains on
the trusted operator PC. A test Auth branch is allowed within the existing Free
project; keep main empty, signup closed and no account/email action by the agent.
