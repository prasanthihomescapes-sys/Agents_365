# Development and release standard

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
