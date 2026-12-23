# Agents_365 rollback evidence and staging handoff

The engineering studio's existing runtime persists its state in SQLite. This
PostgreSQL drill applies the Studio backup/restore and reconciliation rules to
an equivalent synthetic queue. It does not introduce a PostgreSQL runtime
adapter, migrate app data, connect to Neon, or exercise the hosted service.

Run `python scripts/studio_postgres_rollback.py` as a non-root user in a clean
tracked checkout with PostgreSQL client and server tools on PATH. The runner
initializes a fresh cluster in a private temporary directory, disables TCP,
uses only its private Unix socket, enables page checksums, and destroys the
fixture after stopping it. No database URL or credentials are accepted.
Orchestrator CI publishes its JSON alongside the normal release evidence.

Both cases back up the baseline, restore it into a candidate, change the
candidate schema, archive the candidate, and restore and compare the original
schema and rows. After acceptance the archive must retain exactly one
candidate-only action, which stays on hold and is never replayed. Absent,
digest-mismatched and incompatible backups must all be rejected explicitly.
The verified archive exists only during the drill; no synthetic DB or dump is
exported. The JSON carries exact commit and tree, server version, both cases,
backup and archive digests, and explicit non-authorization flags. The runner
returns nonzero if required evidence is missing or unverifiable. Trust the
artifact only from the Orchestrator CI run whose head matches the commit and
tree being reviewed; check the job conclusion and both recorded cases.

## What is still missing

All eight live release gates remain open. Attach exact-app, exact-release,
environment-bound, time-valid evidence from the required independent source;
record missing or nonpassing evidence explicitly. The application contract
and release gate define the required source identities.

| Gate | Evidence needed |
|---|---|
| Production access | Scoped access/denial and expiry evidence against the intended release environment |
| Data isolation | Isolation verification on the intended identity and data boundaries with synthetic accounts |
| Live app acceptance | Fixed application cases verified against the exact staged build |
| Spend limits | Enforced provider limit and deny behavior verified in the selected configuration |
| Operational monitoring | Health, queue and alert drill with expected signals and recorded results |
| Production-like rollback | Independently verified baseline restore, accepted-work archive and reconciliation hold on the approved staging stack |
| Independent release review | Exact-head independent review of the complete release evidence |
| Owner release approval | Explicit approval for the exact release candidate and intended destination |

No hosted staging target has been verified in this handoff. Before a staging
drill, obtain explicit target and drill authorization. Confirm separate
service/database identities, no production credentials or data, a synthetic
dataset, the app's actual persistence backend, and no unapproved costs.
Capture the exact approved baseline/candidate versions, verify a backup
before the rehearsal, exercise failure before and after an accepted action,
restore and compare the selected app and persistent state, and document
reconciliation without automatic replay. Stop for ambiguous environment
identity, a mismatched backend, unexpected live access or any failed
verification. Host-specific access, rollback and release authority remain
out of scope until separately approved.
