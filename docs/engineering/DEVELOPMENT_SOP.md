# Development and release standard

## AUTH-001 — declared 2026-12-01 before implementation
Owner authorizes Google-free Neon email/password login with email verification;
designated administrator email is configured privately. Baseline
PR #15 cef890e188e8bc39112c26bbe21b01d22315af31, exact CI green (100 tests).
Use feature/neon-email-admin; preserve all earlier PR heads. Scope: bounded host-side
Neon REST client and verified sessions, email signup/verification/login/logout UI,
explicit administrator user-ID pin plus verified email, demo admission, negative and
interactive tests, setup instructions and engineering records. Allowed files:
orchestrator/neon_auth.py, orchestrator/neon_login.py, orchestrator/dashboard.py,
orchestrator/demo_service.py, orchestrator/tests/test_neon_auth.py,
scripts/release_check.py, docs/{NEON_AUTH,HLD,CODEINDEX,SECURITY,RUNBOOK}.md,
docs/engineering/{DEVELOPMENT_SOP,DECISIONS,CHANGELOG,CHECKPOINTS,LEARNING_KB}.md.
Use an isolated Free Neon branch to inspect the real API contract; no main schema,
existing credential changes, actual account registration or emails sent by the agent.
The account holder enters a password and email code privately after reviewed release.
New Neon identities remain separate from the existing live Principal until separately
reviewed integration with PR #10; neither Neon nor tester tokens authorize inference
or browser financial approvals. Auth provider administrator roles do not grant app
administrator authority. No Google project, paid resources, merge or deployment.
Risks: credential handling, forged claims, signup abuse, token replay, revocation,
endpoint substitution and unavailable provider. Require HTTPS fixed Neon endpoint,
bounded requests/responses/concurrency/rates/state, revalidation, fail-closed errors,
no credential logs or persisted plaintext, exact full CI with disposable PostgreSQL.
No auto-pinning the first matching email; operator verifies immutable account ID.
Rollback: leave draft unmerged; disable Neon configuration after reviewed rollout,
retain database/auth history and preserve accounting; never reset the ledger.

## Definition of ready
Declare change ID, scope, baseline commit, risk, acceptance tests, permitted files, rollback and owner decision. Record assumptions. Work only on isolated branch; no unrelated repository writes.

## Definition of done
1. Review actual diff against the plan; compile all tracked Python sources; check whitespace, dependencies, secret patterns, and unintended changes.
2. Fresh environment, temporary data and fictional fixtures; run all tests (no silent skips), negative/adversarial tests, six-agent golden transactions, CLI and interactive dashboard smoke.
3. Capture timestamped CI evidence (exact SHA, dependency versions, test results). Failure blocks promotion; fix on branch, rerun and record root cause. Do not weaken tests to obtain green status.
4. Independent reviewer checks contracts, security, migration, data exposure, user-facing behavior and rollback.
5. Require status checks and review on main via GitHub ruleset. Turn off Render automatic deploy or gate it on CI; do not deploy from development branches. These external settings must be verified separately.
6. Merge only approved green candidate; verify merge SHA, deploy only that SHA, confirm Render live SHA, run smoke and record rollback SHA. Failed deployment: retain prior known-good version.
7. Append decision/changelog/checkpoint/learning entries; maintain HLD and operating runbook.

Security: no real customer data, keys or tokens in fixtures or CI artifacts. Use scoped service credentials; no autonomous writes to external business systems. Production security sign-off requires independently tested identities, container/network/filesystem isolation, encrypted storage, broker and evaluator separation, plus data retention.

## Change declaration RG-001 — 2026-11-28
Baseline 874c37e4727ca754183ee0304bebd327aedaf109. Scope: documentation, CI and release checks only. Acceptance: compile tracked Python, dependency check, all unit tests without skips, six golden CLI transactions and public dashboard smoke, recorded evidence. Rollback: close unmerged PR or revert its merge using normal review; no production data changes. Do not merge until checked.

## Change declaration JD-001 — 2026-11-28
Baseline: 2992960c94a2e5e045abd3cc1745f9fdb7fd548f (green CI, 24 tests, no CI warning in PR job logs). Objective: recruiter-facing demonstration of explicit LangChain LCEL and LangGraph together. Scope: meeting extraction pipeline, framework dependencies, tests, public executive dashboard presentation, documentation. Use ChatPromptTemplate, RunnableLambda and JsonOutputParser; retain fixed loopback transport, no new remote credentials, deterministic fictional public fixtures. Validate both fixture and mocked model transport, malformed output and bounded correction; rerun full release CI. Live model verification on owner device remains a separate gate. Rollback: leave PR unmerged or revert the change under review. No external actions or production data. No self-approval or merge without review and release controls.

## Change declaration DX-001 — 2026-11-28
Baseline fdb920c6983a5165c430436b3f43ffe9f7c7f21a; verified PR run 46106218246 (29 tests). Scope: recruiter illustration, code index including actual dependency and blast-radius maps, root navigation, importable main-branch ruleset, stable unique CI job names and removal of path filters for required checks. Acceptance: all tracked paths indexed, diagrams distinguish actual vs target containment, JSON parses and matches exact check names, full CI passes on new SHA. No runtime change or merge; owner imports ruleset only after both new checks report. Require one independent reviewer; no bypass actors. Rollback: leave PR unmerged or revert the documentation/CI commit via review. GitHub administrative import remains owner-controlled.

## Change declaration INF-001 — 2026-11-28
Baseline d85653eedb607898c36d17735a2ce7036c38d349 (29 tests passed); separate branch so the release PR remains reviewable. Objective: optional live inference for synthetic executive job demo, no customer data or credential exposure. Scope: host-owned fixed-fixture inference broker, OpenRouter free or owner-approved LiteLLM alias, adapter capability, LCEL transport, UI, tests, HLD/index and setup. Default disabled; require dedicated provider key, bounded quota, no paid fallback, two calls per adapter invocation, public fixture only. Keep worker credentials stripped; broker authorizes loopback token and constructs fixed prompt. Acceptance: mocked provider tests, deny arbitrary/private inputs, no live calls in CI, complete release validation. No claim of hard monetary cap from local rate limit; LiteLLM operator must configure database-backed quota. No deployment until approved review and exact SHA validation. Rollback: discard feature branch or disable live environment flag. No existing release changes.

## Change declaration INF-002 — 2026-11-28
Owner approved LiteLLM-first SDK integration. Baseline 90843539c2b1ea52a9df427e7c83dd296fae01b9; PR CI 46107387197 verified 33 tests and dashboard smoke. Scope: host broker SDK transport, pinned SDK dependency, provider configuration and regression tests, HLD/index/demo/runbook audit updates. Use fixed OpenRouter free route or operator-configured scoped LiteLLM proxy alias. No automatic retries/fallbacks; no provider secrets in worker or Git; no actual provider calls in CI. Supply-chain risk: vendor incident 2026-10-21 (1.107.0); select published 1.111.0, pin exact version, record provenance source; verify dependency inventory and independently review package integrity before production. Full transitive lock and artifact attestation verification are outstanding. No release without PR approval; no paid resources. Rollback: retain existing release, disable live mode, revert candidate through review.

## Change declaration SEC-001 — 2026-11-28
Owner requests security as code, visitor login/test role, live use explicitly approved by designated super admin. Baseline bae1c91b73e2055ced14c3a6b1447547059c83fa (all four CI runs green). Scope: Streamlit native Google OIDC, host-side deny-by-default access policy, short-lived one-use session-bound grants, approval/revoke UI, inference broker enforcement, audit logging, secrets exclusion, negative tests and documentation. Super-admin email configured privately in Render, not repository. No user-supplied identity or model/provider selection; guest deterministic only. Live disabled absent verified identity, approval and provider quota. Single host/process ephemeral approval store intentionally fails closed on restart; durable audit and distributed auth remain separate production work. No external production data, paid resource or deployment. Acceptance: policy unit and broker end-to-end tests, guest login smoke, no live calls in CI, secret scan, independent review, real OIDC and provider smoke after approved release. Rollback: leave branch unmerged, disable live; no ruleset bypass.

## AUD-001 — 2026-11-28
Owner requested full codebase review and authorized existing PRs. Baseline 424d51091aa4cc7515374347279c97c440723021; audit-only scope: review report, index, checkpoint and changelog. No runtime, provider secret, infrastructure or main changes. Document evidence, residual risk, prioritized acceptance and limitations. No self-approval. Rollback discard branch or reviewed documentation revert.

## FIN-001 — 2026-11-28
Owner requests continued development with independent Claude review. Baseline 8696249b403ca26af9d094d1b1837006dfa1b5e8 (audit branch; security head 424d5109 passed 43 tests). Scope: single-host durable SQLite financial admission ledger, explicit initialization and ledger identity, hard daily/lifetime request and conservative monetary reservation limits, per-subject daily quota, persistent emergency stop, reservation and outcome audit, broker integration and regression tests. No automatic refunds or database recreation; failures deny inference. Operator must supply genuine persistent storage and independently verified provider hard limit and per-call upper bound; no Render free-disk durability claim or paid provisioning. Keep PR #1/#2 unchanged. Review contract recorded separately. Acceptance: restart/concurrency/replay/store outage/kill tests and full CI, no actual provider calls. Rollback: disable live flag, retain ledger and review branch. Distributed ledger, provider attestation and real OAuth remain release gates.

## FIN-002 — 2026-11-28
Baseline 783d50622eb2a9ee819cf140d155d608c9ca4a7c (54 tests, full CI green; PR #3 ready for independent review). Scope: external PostgreSQL ledger using same conservative financial semantics, transaction-level cross-instance lock, explicit migration and identity, least-privilege runtime role, TLS verified connections, no startup DDL, hosted outage fail closed. Preserve SQLite for local use. Add real isolated PostgreSQL CI tests including concurrent instances, replay, runtime privileges and overrun stop. No production DB provisioning, existing schema changes, secrets, paid inference or deployment. Rollback: disable live and preserve all accounting; no resetting or switching to fresh ledger. Independent review, provider hard cap, OAuth and actual hosted DB verification still required.

## SEC-002 — 2026-11-28
Baseline 177d4d4a54f19408d8e28a929cf96d9433efe12d (60 tests including 6 real PostgreSQL integrations; all release stages green). Scope: append-only durable authorization lifecycle, actor/subject/session hashes, strict event transitions, claim-linked reservation in the same financial transaction, audit outage fail closed, explicit migration, scoped DB grants and synthetic tests. Local browser session/active grants remain volatile intentionally; persisted history is not a distributed login session. No automatic schema reset, production data, provider calls, provisioning or merge. Preserve PRs #1–#4. Rollback: live off, preserve ledger and audit history. Verify SQLite and PostgreSQL lifecycle/replay/revocation/outage and privileges; full CI and independent review required.

## SEC-003 — 2026-11-28 (declared before implementation)
Owner authorizes resource protection on a separate branch stacked on PR #5,
baseline 6609a7c870def8ef5a777040a8ed1839ac292d36. Rechecked PR release run
46124080788: 10 meeting, 50 orchestrator and 7 disposable PostgreSQL tests passed.
Scope: public dashboard execution admission, bounded process/session/verified-subject
concurrency and rates, bounded immutable deterministic fixture cache, overload UI,
regressions and engineering records. Permitted files: new orchestrator resource/demo
modules and tests, orchestrator/dashboard.py, scripts/release_check.py, docs/HLD.md,
docs/CODEINDEX.md, docs/SECURITY.md, docs/RUNBOOK.md, new docs/RESOURCE_PROTECTION.md
and docs/engineering/{DEVELOPMENT_SOP,DECISIONS,CHANGELOG,CHECKPOINTS,LEARNING_KB}.md.
Preserve PR #1–#5 heads; no auth/financial schema changes, no deployment, live
activation, paid services, ruleset bypass or other repositories.
Risks: process-local counters reset on restart and multiply across processes;
browser sessions are not durable identities; caching must never include live/private
data, mutable shared output or failed results. This is application work admission,
not network DDoS protection or OS CPU/RAM isolation. Existing worker timeout and
output bounds remain in force. Acceptance: adversarial concurrent admission,
rate expiry, bounded state/cache, same-key cold-fill exclusion, exception cleanup,
independent returned copies, fixture/control key isolation, live authorization and
cache exclusion, interactive overload and six-agent smoke; full release CI including
disposable PostgreSQL on exact candidate. Rollback: close unmerged draft PR; after
an approved release use reviewed revert, retain ledgers and keep live disabled.
Assumption: one Streamlit application process/instance; distributed deployment and
edge limits need a separate design and owner approval. Independent review remains
an outstanding release gate.

## SEC-005 — declared 2026-11-28, identifier reconciled 2026-12-01
Owner requests Google-free tester01, tester02 and tester03, each demo-only. Baseline
c9b7f2a7d3dc904429e44afe83c2fa70015d8e18 (PR #6; exact push release
46136629615 and PR release 46136633540 green; 88 tests). Separate branch
feature/demo-tester-accounts preserves all prior heads. Scope: generated high-entropy
tester access codes, hash-only private configuration, bounded login attempts and
server sessions, login/logout UI, resource subject accounting, private pack generator,
negative/unit/UI tests and engineering records. Allowed files: orchestrator/tester_auth.py,
orchestrator/{dashboard,demo_service,resource_policy}.py, orchestrator/tests/test_tester_auth.py,
scripts/{create_tester_pack,release_check}.py, .gitignore, docs/{TESTER_ACCOUNTS,
POSTGRES_FINANCIAL_POLICY,HLD,CODEINDEX,SECURITY,RUNBOOK}.md and
docs/engineering/{DEVELOPMENT_SOP,DECISIONS,CHANGELOG,CHECKPOINTS,LEARNING_KB}.md.
Tester sessions are never OIDC Principals; no live/admin capability, no customer data,
no Google project, no database-backed login required. Configured tester access replaces
anonymous entry; absent config preserves the existing public demo. Malformed nonempty
config denies login. Risk: process-local limits/sessions reset on restart; codes are
bearer credentials, not identity verification or a general password system.
Acceptance: wrong/unknown/malformed/rotated credentials, expiry, logout, cross-session
replay, bounded storage and concurrent attempts, live/admin denial even with live flags
set; full existing release gate and real disposable PostgreSQL checks. Private generated
codes must remain outside Git/logs. Rollback: leave draft unmerged, or reviewed revert;
keep live disabled and retain all accounting. No deployment or merge without qualifying
independent approval and exact green CI. PostgreSQL hosting is a separate owner-requested
setup; owner selected Neon Free and requested a pack to run themselves. No schema or
runtime TLS-policy weakening is in scope. On resumption, PRs #8/#10 already used SEC-004A/B;
renamed this declaration SEC-005 to avoid conflicting change IDs. PR #6 head is unchanged.
This branch stays on that reviewed source baseline; later public-boundary and ledger
branches need a separately reviewed integration, not silent overwriting or merging here.
