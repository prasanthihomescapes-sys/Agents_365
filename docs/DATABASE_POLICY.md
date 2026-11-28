# SEC-004A database policy migration (candidate)

PostgreSQL schema version 2 requires owner-pinned administrator subject hash, append-only validated authorization events, and database-enforced reservation against an unexpired claim, a fixed grant attempt identifier, route and shared daily/lifetime/user/grant quotas. Runtime direct INSERT on reservations and security events is revoked. The two SECURITY DEFINER functions use qualified names and a pinned search path; shared advisory transaction lock, READ COMMITTED and synchronous commit are required. Statement-level TRUNCATE triggers protect config, ledger history and security history from accidental owner truncation.

## Explicit operator sequence (not yet approved for hosted use)
Keep inference and quota flags off and ledger disabled. For a newly initialized version 1 ledger, install security audit, then run `python orchestrator/postgres_budget.py install-database-policy --identity LEDGER_ID` with owner DSN and privately verified AGENTS365_SUPER_ADMIN_SUB. The migration refuses nonempty authorization or reservation history and cannot be rerun or downgraded; existing used ledgers require a separate reviewed migration. Do not reapply legacy grants. No real database has been migrated.

## Trust boundary and residual risks
The DB verifies lifecycle and pinned hashes, but the trusted application runtime still asserts actor identity. A fully compromised runtime DB credential can synthesize a complete sequence using known hashes; SQL cannot independently verify Google OIDC. Dedicated independently authenticated approval service/credentials and restriction of outcome writes remain future work. Owner can still alter schema/disable triggers. The provider hard cap remains essential. SQLite remains local and does not acquire these PostgreSQL-specific permissions. F-05 slow global lock and orphan lifecycle reconciliation remain open. No live enablement or private-data deployment until these and other review blockers are resolved.

SEC-004B adds a mandatory separate approval role for hosted inference. See [operator workflow](SEPARATE_APPROVAL.md).
