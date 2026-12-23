# Changelog

Unreleased changes are not production releases. UTC timestamps are tied to Git commits or CI evidence.

## Unreleased — Studio launch hardening
- Adopt the proprietary Prasyn Technologies license from PR #14, preserving historical CC0 grants in `LICENSES/CC0-1.0.txt`.
- Commit stale skill-candidate expiry in its own transaction so a later proposal failure cannot roll the expiry back.
- Apply the local-only Ollama model guard at every model entry point, including Executive Operations, client publish, and the meeting CLI.

## Unreleased — Studio skill registry and dogfood runner
- Port INT-002 frozen learning cohorts and prospective holdout gates onto the Studio control plane.
- Add a durable versioned skill registry with investigate/promote approvals, digest binding, rollback, and a receipted training-window lower bound so rejected or oversized lifetime cohorts can start a new window.
- Reject sized Ollama cloud tags such as `gpt-oss:120b-cloud` in the local dogfood runner.
- Reconcile the 15-role `studio-v2` Ollama polling runner without duplicating Engineering Studio role contracts.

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
