# Studio shared gates: fixture-only foundation

One versioned registry defines which evidence a candidate-review operation
requires. `studio-shared-gates-v1` is **shadow-only**: a passing evaluation
returns `would_pass` and cannot authorize a tool, patch, merge, or release.

| Layer | Required gate | Fixture trust boundary |
|---|---|---|
| Input | Intake scoped | Validated, minimized input and known request scope |
| Tool | Work order scoped | Approved candidate, action scope, and runtime limits |
| Output | Independent output check | Verification evidence separate from the builder |
| Policy | Owner precedent bound | Approved policy version and precedent reference |

Every required gate must pass. A missing receipt, wrong issuer, expired
evidence, different task, changed candidate, unknown policy, or unpinned
policy digest denies by default. Scores are advisory only. Never interpret
a prompt, agent note, or delivery artifact as authority.

## Roles and authority

The responsible human approves a policy version or exception. The
deterministic orchestrator enforces the approved decision. Specialist roles
define proof for their area, and an independent verifier checks it. Parent
to child delegation may narrow authority, not expand it. A teacher result
grades evidence; it cannot grant permissions. Human-approved precedents are
versioned decisions, not whatever worked last time.

The current fixture issuer labels are **not credentials, identities or
signatures**. Operators must pin a trusted digest separately; do not accept
one embedded in an untrusted request. Future live integration must verify
evidence at the proper trust boundaries. Do not wire fixture results as real
approval or activate a release policy from this registry.

## Local shadow use

Run from the repository root. Print the known policy and canonical digest:

```sh
python orchestrator/studio_shared_gates.py policy
```

A fixture request file has exactly `request`, `evidence`, and
`advisory_score`. Use the fixture builder in
`orchestrator/tests/test_studio_shared_gates.py` as the schema example. Supply
the operator-pinned fixture policy digest and a private local audit path:

```sh
python orchestrator/studio_shared_gates.py shadow /tmp/fixture.json \
  --policy-digest '<trusted fixture-policy digest>' --ledger /tmp/gates.sqlite
python orchestrator/studio_shared_gates.py audit --ledger /tmp/gates.sqlite \
  --expected-tail '<trusted retained chain digest>'
```

The audit ledger records redacted decision codes, per-gate results, hashed
references, timestamp and hash chain. It omits raw prompts, credentials and
payloads. Exact replays of the same logical decision return its existing
receipt; a changed decision needs a new attempt ID. SQL triggers reject
normal edits and deletes. With no separately retained tail, a matching chain
only attests internal consistency; SQLite admins can replace the file.

The [bound review handoff](STUDIO_REVIEW_HANDOFF.md) pins a separate policy
and obtains technical evidence from controller-owned adapters. The fixture
entrypoint deliberately refuses caller evidence for that policy.
