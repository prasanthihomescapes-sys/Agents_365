# SEC-002 — durable authorization evidence (candidate)

The application records request, approval/rejection, run activation, broker claim, revocation, logout, expiry and consumption in an append-only lifecycle table on the financial ledger. Actor, subject and session are hashed; no raw email, session token, prompt or credential. Event sequence and policy version are validated. Broker checks current durable claim; reservation additionally verifies it inside the same serialized financial transaction. Audit unavailable denies new live execution; existing local grants fail closed. Revocation blocks future reservations; a provider request already admitted may still incur charges. Historical browser grants intentionally cannot be restored on process restart. No distributed session management is claimed.

## Explicit operator migration

After initializing the ledger and creating the runtime role, use the trusted operator CLI, never an application startup migration:
- PostgreSQL: `python orchestrator/postgres_budget.py install-security-audit --identity LEDGER_ID` (owner DSN only on authorized device).
- Local SQLite: `python orchestrator/financial_policy.py --path /private/persistent/budget.db install-security-audit --identity LEDGER_ID`.

Run once. Migration fails if table already exists. Runtime can select/insert audit events, not edit/delete/truncate; schema owner can alter history and must be separately controlled. No database was provisioned or migrated by this commit. Missing schema disables live. Audit lifecycle is mandatory for the managed singleton; direct trusted ledger APIs and fixture policies are not public interfaces. Local approval queue is still process-local. Cross-instance durable claim checks do not make local sessions transferable. If revocation audit fails, local access is revoked; orphaned durable history remains until expiry, and no new local capability is restored. Audit log is not cryptographically tamper-proof. Provider cap, real OAuth, actual hosted TLS, backup/restore, workload isolation and independent review remain gates. Keep live disabled.

## Acceptance
SQLite and PostgreSQL test the lifecycle, identity mismatch, replay, revocation, expiry, missing storage, append-only permissions and restart denial. CI uses disposable database and mocked provider only. No real credentials or inference.

SEC-004A candidate supersedes the hosted direct-insert permissions with v2 functions. See [database policy](DATABASE_POLICY.md) before any hosted setup; live remains off.
