# FIN-002 external financial ledger (candidate)
The Render application can use a dedicated external PostgreSQL database, without persistent local disk. All cooperating replicas serialize financial admission via a transaction-level advisory lock in the same database, reserve before egress, and count every committed reservation including failures. DB clock supplies UTC day. SQLite remains for trusted local persistent DIY installations. No automatic schema initialization, fallback, reset or switching ledger after exhaustion.

## Operator-only bootstrap
Use a new dedicated database or isolated schema in a database you own. Do not reuse production Hive/OrgAI data or credentials. Configure a private owner DSN in your local environment, with sslmode=verify-full and the provider CA/trust configuration. Initialize once, with explicit owner-approved limits, e.g. free route:
```sh
python orchestrator/postgres_budget.py init --route openrouter-free --daily-calls 8 --lifetime-calls 40 --per-call-microusd 0 --daily-microusd 0 --lifetime-microusd 0
```
Create a dedicated login role agents365_budget_runtime with a unique password via secure database administration; apply orchestrator/sql/runtime_grants.sql as schema owner. Runtime role must not own objects or inherit admin roles; only read config/reservations/outcomes, insert reservations/outcomes, and call stop_overrun() which only disables. Never supply owner DSN to the Render app. Operator enables/disables using postgres_budget.py enable/disable --identity returned-value and AGENTS365_BUDGET_ADMIN_DSN on an authorized device. No implicit renewal or accounting reset.

Private Render environment: AGENTS365_BUDGET_BACKEND=postgres; AGENTS365_BUDGET_POSTGRES_DSN=<runtime DSN with sslmode=verify-full>; AGENTS365_BUDGET_LEDGER_ID=<returned identity>; AGENTS365_PERSISTENT_LEDGER_CONFIRMED=1 only after verifying storage, backups and privileges. Live flags stay off until approved release, verified OAuth/admin subject and provider hard cap. No database was provisioned. Do not paste DSNs in chat or Git.

## Tests and limitations
Required CI runs a disposable PostgreSQL service and separate least-privilege runtime role, checking concurrency, replay, missing schema, wrong identity, caps and no runtime enable/delete. CI explicitly uses localhost without TLS; runtime enforces verify-full. Real external TLS, provider network policies, backups and failover require verification. Advisory lock is cooperative, not protection against compromised runtime SQL credentials or database owner. Runtime has insert permissions; do not expose arbitrary SQL or untrusted code. No distributed approval-state persistence yet; a restart invalidates approvals. Already-admitted provider requests can finish after a stop. Provider-side hard cap remains mandatory; reservation bounds are not independently verified pricing. Use dedicated credentials and network restrictions. No paid resources authorized.

SEC-002 requires explicit authorization audit migration and a current durable claim before reservation. See [security audit](SECURITY_AUDIT.md).

## Hosted setup hold — 2026-12-01
Owner selected Neon Free and requested an owner-run preparation pack. This branch
does not provision a database or verify hosted TLS/backups. Above v1 bootstrap
instructions are historical candidate context: PR #8 and PR #10 introduce database
policy enforcement and separate approval authority and must be integrated/reviewed
before initializing a real hosted ledger. Do not create an obsolete permissive
ledger from this branch. Never put owner/approver credentials into Render. Free
hosting has usage and recovery limits; it does not itself establish the persistent
ledger confirmation. Keep AGENTS365_LIVE_ENABLED, AGENTS365_QUOTA_CONFIRMED and
AGENTS365_PERSISTENT_LEDGER_CONFIRMED at 0. Google-free tester accounts require no DB.
