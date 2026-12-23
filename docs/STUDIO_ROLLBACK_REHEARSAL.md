# Agents_365 isolated rollback rehearsal

This rehearsal is tied to the exact CI source commit and tree, the verified
staged candidate snapshot, and its review receipt. The controller freezes
those references in an independently retained plan digest before starting.
It uses a fresh temporary directory, a mock release selector and SQLite
fixture data. The API accepts no database URL, deployment target, live
credentials, or existing data path. It does not run a rollback in Render.

The exercise verifies a backup against the baseline's schema and rows,
selects a separate migrated fixture, archives candidate state, restores the
baseline into a fresh database and verifies the restored state before
switching the mock selector. It runs two cases:

- **Failure before acceptance:** rollback restores the baseline without
  replay or pending fixture work.
- **Failure after acceptance:** rollback restores the same baseline but
  preserves the candidate-only action in a separate temporary archive for
  the duration of the exercise. The report explicitly holds for
  reconciliation; the action is not replayed or counted as restored.

Tests refuse changed backups, mismatched restores, wrong scope and missing
plan evidence. They only exercise this model; they do not measure outage
time, verify provider deployment behavior, prove crash durability of a
real selector, or decide how production data should be reconciled.
The temporary fixture is discarded, leaving only redacted evidence.

## What remains before release

The Studio Docker artifact field `isolated_rollback_rehearsal` records both
cases and their source digests. This is **not** evidence for the live
rollback gate. Before that gate can pass, run a separately authorized
staging drill on the intended application stack, without production
traffic or customer data. Verify the intended rollback target, a
provider-supported backup and restore, an explicit write-reconciliation
procedure, and measured recovery objectives. Retain independent evidence
for the exact release candidate.

The application assessment still declares all eight production gates
unmet: production access, data isolation, live application acceptance,
spend limits, live observability, production-like rollback rehearsal,
independent release review, and owner release approval. Nothing in this
rehearsal authorizes deployment.
