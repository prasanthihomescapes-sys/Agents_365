# Full codebase review — AUD-001 — 2026-11-28 UTC

## Scope and evidence
Exact candidate 424d51091aa4cc7515374347279c97c440723021 (PR #2 stacked on PR #1). Inspected repository tree of 61 tracked files, runtime modules across meeting, control plane, domain registry, ingress, adapter gateway, access policy, inference broker, UI, legacy interfaces, evaluation code, regression tests, packaging and release CI. This is a static author-assisted engineering review and CI evidence review, NOT independent reviewer approval, penetration test, complete dependency audit, or live OAuth/provider validation. No other repositories inspected. User authorized proceeding with PRs #1 and #2 in chat. GitHub active ruleset #28279666 requires independent reviewer, latest push approval, both checks, resolved conversations and no bypass. No independent approvals found. Preserve tested heads; no merge or deploy.

Evidence: [full release gate](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46108411041) and [meeting regression](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46108410988) completed successfully at exact SHA. Release log: 10 meeting tests + 33 orchestrator tests, five release stages passed, no CI warning/error annotations in inspected PR log. All four push/PR runs passed. Render free service tracks main with checksPass; build command still runs meeting tests only, not full release script; no new deployment initiated.

## Strengths to preserve
- Deterministic ingress, closed input/output contracts, edition/domain routing and occurrence replay protection.
- Pre-execution plan and independently computed rubric with immutable attempt records and bounded retries.
- Explicit adapter generation fencing, lease checks, subprocess environment minimization and timeout.
- LangChain LCEL inside LangGraph with evidence checks; deterministic fixture and optional scoped remote broker are distinct.
- Login policy denies remote use without a verified principal, explicit admin grant, session binding, expiry and one broker claim.
- Branch-first CI, pinned Actions, release evidence, HLD and operational limitations.

## Findings and acceptance criteria

Severity here is release priority, not a CVSS assessment. P0-L = block owner-funded live enablement; P0-P = block private/production customer deployment; P1 = fix before broader pilot, P2 = maintenance. Deterministic synthetic release can be reviewed independently with live disabled.

| ID / priority | Observed code and failure mode | Required improvement / acceptance |
|---|---|---|
| AUD-01 P0-L | inference_broker.py reserve() has process-local daily count, and config() trusts operator quota flag. Restart/scale resets count; no measured monetary debit or persistent reservation. | Keep live disabled until provider hard cap verified. Persistent transactional budget reservation across replicas/restarts with idempotent request ID, max input/output and provider cap; fail closed on store outage; concurrent/restart/cap tests. No paid fallback. |
| AUD-02 P0-L | access_policy.py verified_principal() relies on OIDC claims; current CI constructs Principal fixtures, UI smoke covers guest only. Admin email allowed with optional subject pin. | Real Google OIDC staging smoke; verify issuer/audience/session expiry, pin immutable admin subject, test unauthorized user, approval, replay, revoke, logout. Enforce admin subject pin for live enablement after bootstrap. Never collect credentials in chat. |
| AUD-03 P0-P | gateway.py worker inherits host OS user; temp directory and env allowlist are not filesystem/network/process isolation. Render host and dependency share trust domain; same-user access may expose secrets/DB. | Separate trusted broker, workload identity, read-only filesystem, network egress allowlist, no host secrets mount, CPU/memory/process/disk limits; adversarial sandbox tests. No private data or untrusted adapters before verification. |
| AUD-04 P0-L/P0-P | orchestrator/requirements.txt pins LiteLLM only, other ranges float; scripts/release_check.py regex scan skips large files, no transitive hashes/SBOM/vulnerability gate; Dockerfile base tag floats. | Independently verify LiteLLM package integrity/attestation; hash-locked transitive deps per supported Python/platform, SBOM, dependency audit, secret history scan and pinned container digest. Fail on unapproved high-risk dependency. |
| AUD-05 P1 | dashboard.py run_fixture creates six subprocess tasks on every public click; no ingress/per-session concurrency or rate gate. access_policy.py queue bounded to 100 but no request cooldown. | Cache immutable synthetic results or admit bounded concurrent runs; rate limits per identity/session and host, request cooldown, backpressure and load test. Deterministic demo is zero LLM spend, not unlimited infrastructure. |
| AUD-06 P1 | core.py output_current() compares adapter generation only; workflow.py advance().accepted() checks enabled only. Re-enable or code/contract change can leave historical output eligible for consumption. | Bind immutable implementation/contract/rubric hash, generation and lineage; require current accepted upstream evidence on consumption; test disable/re-enable, schema/version changes and contaminated descendants. Preserve historical audit data. |
| AUD-07 P1 | core.py submit() includes occurrence in input_hash; _evidence() counts input_hash distinctness, so identical content with different occurrence IDs can qualify as independent training/holdout. _observations() does not segment by implementation/generation. | Separate content hash from occurrence idempotency, require distinct content and version-scoped holdouts; prohibit repeated fixtures and stale versions from promotion. Keep automatic learning advisory; test duplicate content, cross-version and holdout leakage. Current managed six-agent routes are static, not a demonstrated learned planner. |
| AUD-08 P1 | evals/meeting.py checks minutes/email prefixes, not consistency with accepted items; test_governance.py accepts prefix-only draft. Nonfixture evidence substring does not prove semantic entailment/completeness; live exact golden match rejects legitimate paraphrase. | Independently reconstruct/check rendered decisions/actions/questions, evidence and deadlines; enforce strict field shape/duplicate handling; use curated diverse holdout with canonical facts and human semantic adjudication. Test incorrect draft with correct extracted items, omissions and hallucinations. |
| AUD-09 P1 | chain.py broker_transport ignores LCEL prompt_value, broker constructs fixed prompt and discards verification feedback. Live retry is resampling, not feedback-driven correction. strict_json validates envelope but not all item fields or duplicate JSON keys. | Keep fixed fictional data; allow only bounded enumerated validation feedback through broker; strict JSON duplicate-key rejection, item limits and schema validation. Test invalid extraction followed by correction without accepting arbitrary user text. |
| AUD-10 P1 | access_policy.py grant store is volatile; audit logs contain subject hash and request ID but not approving actor, policy version or usage reservation. Broker revocation checks before/after request, cannot cancel already sent call. | Persist append-only approval/revoke/consume/usage events, actor and target identifiers, decision reason, policy/version, expiry and reservation IDs; redact secrets. Define atomic admission/revocation semantics; distinguish in-flight charges and discarded output. |
| AUD-11 P1 | core.py Registry allows trusted in-process handlers and catches broad exceptions; ExecutionGate observes one execute step only. Internal executive stages aren't individually traced. | Separate test registry and production handler allowlist, versioned stage spans, explicit declared effects including billable inference, model/latency/token/cost metadata, structured error taxonomy. Do not claim internal steps or external egress are enforced by current single execute gate. |
| AUD-12 P1 | signal_bus.py uses source/occurrence strings as labels (not authenticated identities), separate files but shared host. core.py remember() TTL only filters reads, no deletion or authenticated owner. | For real customers require tenant/workload auth, server-controlled routing, source idempotency/reconciliation, retention purge, encryption and restore drills. Test cross-tenant requests and crash recovery. |
| AUD-13 P2 | Render build command only tests meeting suite; CI artifact upload if-no-files-found warn, requirements not frozen; CLI local paths are trusted. | After reviewed merge, enforce same validated build inputs, full pre-deploy gate or immutable CI-built artifact, fail-closed evidence verification, exact SHA health and browser smoke, rollback ID. Do not mutate Render build from this audit. |
| AUD-14 P2 | Legacy app.py/cli.py/workflow.py and six-agent UI coexist; public_demo.py renders markdown; sys.path imports and shared adapter schemas create coupling. | Explicit supported entrypoints, package layout, schema module independent from LangGraph imports, retire or quarantine legacy surface, API contracts and generated code graph. No private legacy UI exposed. |
| AUD-15 P2 | Date schemas regex match invalid calendar dates; signals only top-level entity duplicate checks; metrics omit provider attempt metadata. | Semantic date/currency/domain checks, bounded payload validation before parsing, property/fuzz tests for empty/invalid/extreme data, structured eval/latency metrics. |

## Target execution architecture
```mermaid
flowchart TD
  U[Verified principal or fixture-only guest] --> P[Policy decision and admission]
  P -->|Guest| D[Cached or bounded deterministic execution]
  P -->|Approved live| G[One-use grant and durable budget reservation]
  G --> B[Isolated inference broker / LiteLLM]
  B --> Q[Provider key hard cap and no paid fallback]
  G --> W[Isolated worker with scoped identity]
  W --> E[Independent evaluator and evidence lineage]
  B --> E
  E --> R[Owner review]
  P --> A[(Append-only security audit)]
  G --> A
  B --> A
  E --> A
```
This is target architecture, not present production capability. Financial authority must be distinct from task execution authority.

## Recommended sequence
1. Independently review and merge PR #1, then retarget/recheck PR #2. Deploy only approved main with live flags 0; verify exact SHA and login/guest path. No release from a feature branch.
2. AUD-01/02/04/10: provider budget, durable accounting, immutable admin identity, real auth, supply-chain verification. Only then enable one approved synthetic live call. Record model/provider, usage, cost, grade, SHA and rollback.
3. AUD-05/06/07/08/09/11: bounded public load, evidence lineage, corrected learning gates, evaluation corpus, feedback and internal stage observability.
4. AUD-03/12: before any private customer data, enforce true workload/tenant isolation and data lifecycle. Production security review separate.
5. AUD-13/14/15: repeatable releases, packaging, maintainability and comprehensive regression/property/load tests.

## Acceptance and rollback
Each remediation has its own change declaration, test plan, exact commit and independent approval. Keep PR #1/#2 heads unchanged until reviewers act. This audit-only branch changes no runtime, secrets, infrastructure or policy settings. Discard branch or revert documentation via review if needed. A green CI is evidence of tested behavior, not a security certification.
