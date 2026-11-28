# SEC-004B — independent database approval authority (candidate)

Hosted runtime uses a dedicated ordinary PostgreSQL login named agents365_budget_runtime. The separate operator uses agents365_budget_approver from a trusted device. Neither login may inherit roles, own ledger objects, or have elevated role attributes. The schema owner is a third credential. Never put the approver/owner DSN in Render or share it with the public runtime.

The explicit migration on an unused, disabled v2 ledger adds a marker and a statement guard on authorization event inserts. The authenticated PostgreSQL session identity must be the approver for approve/reject/revoke and the runtime for other transitions. A compromised runtime credential cannot issue its own approval even if it knows the pinned subject hash. The approver cannot reserve funds. The runtime still needs a genuine, independently recorded approval for each claim; approval is limited by expiry, subject, session, and transaction caps. The browser only requests and refreshes; a local in-memory grant is never restored after restart.

## Operator setup (not yet approved for real hosted migration)
1. Create a dedicated Neon Free project and database; never use Hive/OrgAI. Use direct TLS verify-full endpoints; verify role permissions. Create the runtime and approver as ordinary SQL login roles (not elevated provider-admin roles), with distinct unique secrets.
2. Initialize the ledger, apply runtime grants, install security audit and database policy v2 using the separate schema-owner DSN on your PC. Keep ledger disabled.
3. Run `python orchestrator/postgres_budget.py install-separate-authority --identity LEDGER_ID` using the owner DSN. No history reset is permitted.
4. On the trusted PC only set AGENTS365_APPROVER_DSN privately; run `python orchestrator/approval_operator.py --identity LEDGER_ID list`. After verifying the grant ID and the requester's subject fingerprint out of band, use `approve --grant GRANT_ID --subject-hash HASH` (or reject/revoke) after the identity argument. Never approve an unexplained request.
5. Render only receives its runtime DSN and ledger identity. No provider key or live enablement until release, provider cap, dependency verification, actual OAuth, TLS and operational tests pass.

## Limits
The public host still asserts requester identity, and the administrator must independently verify that the grant and fingerprint belong to the intended person. The owner can change schema; a compromised runtime host holding a provider key could bypass the broker entirely. No claim of hostile-code isolation, independently verified OIDC, or absolute monetary cap. In-flight requests cannot be recalled; F-05 global I/O lock and audit reconciliation are outstanding. This is an implemented candidate tested only in disposable CI, not a real Neon setup.
