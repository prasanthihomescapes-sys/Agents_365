# Engineering learning knowledge base

## KB-001 — 2026-11-28T03:48:48Z — malformed source
Evidence: [run 46104593113](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46104593113), job 140854389869. SyntaxError in core.py prevented test modules from importing. Root cause: overly broad text replacement modified both adapter event construction and runtime identity assignment. Corrective change b1cca463f69e314cbcb9947d30785b1bfc6113ff. Prevention: compile every tracked Python file before tests; use exact replacement anchors and inspect full diff.

## KB-002 — 2026-11-28T03:48:17Z — unit tests insufficient
Evidence: [run 46104545170](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46104545170), job 140854242323. Eleven tests passed but CLI review failed: task not awaiting review. Prevention: smoke-test real CLI lifecycle and assert intermediate state; never infer release readiness from a green subset.

## KB-003 — 2026-11-28T03:56:23Z — CI runner warnings
Evidence: [run 46105156024](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105156024). Node.js 20 action runtime deprecation warning. Track supported action upgrades and verify them in isolated PRs.

## KB-004 — 2026-11-28 — deployment and release mismatch
Render reported live on the original meeting-demo SHA even though the repository had moved forward. A public URL or configured auto-deploy is not evidence of current code deployment. Always compare deployed SHA and candidate SHA and exercise the deployed UI.

## KB-005 — 2026-11-28 — architectural gaps
A subprocess is not a hostile-code sandbox; domain DB separation is not authenticated RBAC; golden arithmetic is not proof of general semantic correctness. These remain explicit release blockers for real customer data.

## KB-006 — 2026-11-28T03:58:26Z — release workflow validation failure
Evidence: [run 46105337474](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105337474) completed with failure and no jobs. Likely cause: runner.temp was referenced in job-level env, before the runner context exists. Correction: move path resolution into the release-validation step using RUNNER_TEMP (commit 10b4cea6ffccf9f300d5cd97b42b3b7961f4e694). [Corrected run](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs/46105366620) was queued at inspection; success not asserted. Prevention: add workflow-specific validation (e.g. actionlint) to preflight in a later change and inspect run/job creation before interpreting status.

## KB-007 — 2026-11-28T03:59:40Z — action runtime warning
Run 46105380590 passed all stages, but the runner forced Node20-targeted actions to Node24. Verified upstream action.yml runtime declarations at pinned SHAs. Remediation: upgrade both workflows to explicit Node24-compatible actions, preserving validation requirements. Validate the new candidate and inspect warnings before closing this finding. Avoid silencing runtime warnings through environment flags.

## KB-008 — 2026-11-28 — required-check ambiguity
At fdb920c, GitHub check-runs reports four checks named test, app github-actions ID 15368. Meeting workflow was path-filtered. Two required checks with shared names or skipped workflows can produce ambiguous/pending merge status. DX-001 gives both stable unique job names and removes path filters. Verify check-runs on new head before activating ruleset.

## KB-009 — 2026-11-28 — LiteLLM dependency risk
Vendor disclosed compromised PyPI/Docker release 1.107.0 on 2026-10-21: https://docs.litellm.ai/blog/security-incident-oct-21-2026. Select exact published 1.111.0 (https://pypi.org/project/litellm/1.111.0/); provenance listed by PyPI but not independently verified here. Avoid floating versions and unreviewed production installation. Full hash lock, attestation review, isolation and credential scope remain release work. No affected version installed by this change.

## KB-010 — 2026-11-28
Process-local request counters reset on restart; provider timeouts may still incur charges. FIN-001 uses conservative durable reservations before egress and no automatic refund. Missing/mismatched ledger fails closed. Persistent storage attestation and provider-side cap are separately required; do not trust ephemeral hosting or SDK reported costs as invoice proof.

## KB-011 — 2026-11-28T05:30:25Z
FIN-002 run 46112384325 failed before dependency install because the new PostgreSQL setup document contained trailing whitespace on three blank lines. Remove whitespace without weakening the gate. Check whitespace in all new documents before committing. PostgreSQL integration still requires a successful fresh run.

## KB-012 — 2026-11-28T05:32:18Z
PR run 46112501812 passed whitespace and dependency installation but failed PostgreSQL integration: four of five tests errored with TypeError in financial_policy.py reserve(). Root cause: tuple-unpacking a dict-derived PostgreSQL row returns column names rather than values. Fix shared aggregate queries with explicit aliases and named reads, preserving both SQLite and PostgreSQL contracts. Also force READ COMMITTED and synchronous_commit=on before the shared lock, with integration regression against a different role default. Re-run full CI; no pass assumed.

## KB-013 — 2026-11-28 — fixture caching is an execution boundary
Caching public results is safe only with closed fixed inputs, immutable stored
values, copied returns, complete control keys and explicit live exclusion. Cache
hits still consume admission to bound serialization; concurrent cold misses need
fill exclusion to avoid duplicate workers. Acquire resource admission before a
one-use grant so overload does not spend approval. Session churn cannot bypass
the global cap, but process restarts/multiple instances reset or multiply it.
Application limits are not edge DDoS or OS CPU/RAM guarantees. SEC-003 regressions
exercise these distinctions; tests and authorship do not constitute independent
approval.

## KB-014 — 2026-11-28 — platform and checkout evidence
Windows Python 3.12 local release execution exposes existing POSIX ledger mode,
open-SQLite cleanup and fixture text-decoding assumptions. Untouched PR #5
reproduced financial/domain failures. Do not weaken fail-closed storage checks or
skip tests to fit the workstation; use the declared Linux Python 3.11 CI and track
Windows support separately. PR workflow metadata identifies the head but default
checkout tests a synthetic merge commit. Inspect the evidence `commit` and record
the push-run head and PR merge separately. A dirty working tree is now explicit in
release evidence to prevent a local baseline SHA being mistaken for tested source.

## SEC-005 — 2026-12-01
Demo access codes are not verified identities. Keep their session type outside
live Principal/admin policy and revalidate on every run. Hashing is appropriate
here only for generated high-entropy codes, not memorable passwords. Configuration
errors must not silently reopen anonymous access. Temporary test files must use a
writable directory outside the Git checkout so the generator's no-secrets-in-Git
guard remains exercised, not disabled. On resuming parallel work, inspect newer
PRs before assigning change IDs or offering hosted migrations: SEC-004A/B already
owns the database policy; SEC-005 must not initialize an obsolete ledger.

## KB-AUTH-001 — 2026-12-01
A known admin email identifies the designated person, not a verified login session.
Provider role claims and a matching email cannot replace immutable user-ID pinning.
Keep staged identity outside financial authority; a new login must not accidentally
activate old approval controls. Local UI test startup can block in Windows socketpair
before application code: use a bounded traceback diagnostic and authoritative Linux CI,
without dropping UI coverage. API mocks prove the client contract, not real email
ownership, provider-version behavior or deployed TLS. Record these gates separately.

AUTH-001 CI caught a UI lifecycle regression after pin changes: clearing results
without clearing edition invalidates an initialization guard based only on edition.
Initialize whenever any required state key is absent; retain the reauthentication
regression. Check prior successful exact-head evidence before retrying a failed
candidate, distinguishing new failure from baseline/environment limitations.
