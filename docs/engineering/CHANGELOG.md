# Changelog

Unreleased changes are not production releases. UTC timestamps are tied to Git commits or CI evidence.

## Unreleased — release governance
- Planned: clean preflight, strict test execution, complete six-agent CLI smoke, public dashboard interaction smoke, evidence artifacts, HLD and operational runbook.
- No release claim until the exact candidate commit passes required checks and deployment is verified.

## v0.4 development checkpoint — 2026-11-28T03:56:15Z
- Six domain contracts, five new domain capabilities, consolidated executive workflow, separate domain stores and deterministic signal bus.
- Unified fictional dashboard and edition selection.
- Fixed malformed adapter-control code and captured execution generation.
- Baseline commit: 874c37e4727ca754183ee0304bebd327aedaf109.
- Runtime evidence: [19-test passing run](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105156024); [subsequent passing run](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105183469).
- Hosted v0.4 not verified at this checkpoint.

## Earlier MVP — 2026-11-28
- Meeting-to-Action, independent evaluator, queue/state, process adapters and experimental crystallization.
- v0.3 integration regression: [failed run](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46104593113). See learning log.

## RG-001 checkpoint — 2026-11-28T03:59:43Z
Hardened CI verified green at 0236dbbb58b15941b1a7f0351ca1921bd22ebe9d (24 tests, CLI/dashboard smoke). Follow-on maintenance: pin Node24-compatible checkout v5.0.0, setup-python v6.0.0 and upload-artifact v6.0.0 by full commit SHA in both workflows where applicable. New candidate requires fresh CI; no release claim.

## JD-001 — 2026-11-28 (unreleased)
Add explicit LangChain Core LCEL extraction, strict JSON parsing, mocked transport and correction-loop regression tests, and readable meeting draft panels. Full release CI and independent review required.

## DX-001 — 2026-11-28 (unreleased)
Add framework illustration, complete tracked-file index, code dependency and blast-radius maps, ruleset JSON and mobile import guide. Give both CI checks unique names and remove meeting path filters so required checks always report. No runtime changes; new CI and owner import pending.

## INF-001 — 2026-11-28 (unreleased)
Optional synthetic-only inference broker, fixed free route or scoped LiteLLM alias; disabled by default. Mocked provider tests; no provider key or deployment.

## INF-002 — 2026-11-28 (unreleased)
Replace broker HTTP provider transport with pinned LiteLLM SDK, no implicit retries or fallback; add SDK import/transport and proxy policy tests. Record supply-chain risk and verification gate. Pending fresh CI and review.

## SEC-001 — 2026-11-28 (unreleased)
Login gate, guest deterministic mode, verified Google OIDC, super-admin queue, one-use revocable grants enforced at inference broker, secret exclusion, output text sanitization, negative tests and security architecture. Fresh CI and real authentication/provider smoke pending.

## AUD-001 — 2026-11-28 (audit-only)
Record static whole-codebase findings and sequenced remediation. Preserve green release heads. Owner authorization recorded; independent approval and actual deployment remain separate gates.

## FIN-001 — 2026-11-28 (unreleased)
Durable single-host financial reservations, count and conservative monetary caps, reported usage/outcome records, persistent kill switch and admin subject pin requirement; independent reviewer contract. Pending new CI and review, no paid provisioning.

## FIN-002 — 2026-11-28 (unreleased)
External PostgreSQL financial ledger, explicit owner bootstrap, scoped runtime role, transaction-level lock and required disposable DB tests; no provisioning.

## SEC-002 — 2026-11-28 (unreleased)
Durable authorization lifecycle, actor/session hashes, atomic claim-to-reservation check and explicit migration; fresh CI pending.

## SEC-003 — 2026-11-28 (unreleased)
Separate branch on green PR #5; bounded global/session/verified-subject concurrency
and sliding request windows, bounded identity storage, immutable fictional result
LRU and cold-fill exclusion, cache disclosure and overload UI. Live never cached;
existing approval/audit/budget gates retained. Add concurrency, cache, authorization
and interactive regressions plus resource operating guide. No prior head changed,
merge, deployment, live activation, secret read or paid provisioning. Exact fresh
CI evidence and independent qualifying review required.

## SEC-004A — 2026-11-28 (unreleased)
Database-enforced authorization transition and reservation functions, runtime direct-write revocation, version 2 and truncate guards. Fresh CI/review required; F-04 trust boundary only partially addressed, F-05 still open.

## SEC-004B — 2026-11-28 (unreleased)
Separate approval credential and SQL session identity guard, operator CLI, external decision sync and hosted broker gate. Fresh CI and independent review required.

## REL-002A — 2026-11-29 (unreleased)
Explicit frontend projection, generic error handling, no administrative queue or raw backend JSON, abrupt subprocess crash, concurrent submission and bounded recovery regressions. Fresh CI and independent review pending.
