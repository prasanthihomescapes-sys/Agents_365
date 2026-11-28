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
