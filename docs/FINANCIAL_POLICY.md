# FIN-001 — durable financial admission (candidate)

## Enforced by code
The broker requires: verified Google sign-in → admin approval → one-use grant with approver identity → immutable pinned admin subject → provider config and quota confirmation → pre-existing enabled financial ledger with matching identity and route → committed reservation BEFORE every provider call. Missing/corrupt/unavailable ledger denies live. Guest/deterministic execution does not access the ledger. No replay/refund: timeout, crash, unknown charge, revoked grant or missing outcome retains the reservation. Limits: per grant 2, per subject per UTC day 2, global daily <=8, explicit lifetime call cap, daily/lifetime conservative monetary reservation limits in integer micro-US dollars. Provider/SDK reported cost is recorded separately from reserved amount, unknown stays unknown. Reported charge exceeding the reservation persistently disables the ledger; no second call after detection. This is not an independently reconciled invoice or a guarantee of provider pricing.

## Provisioning — trusted local operator
Use existing genuine persistent, private storage. Do not use the ephemeral Render free filesystem. No paid disk or DB has been provisioned. A single-host SQLite ledger is for DIY/local deployments or a supported durable single-host mount; do not share across replicas or use unsupported network filesystems. For Render free hosting, live remains disabled until a durable external transactional ledger is available and implemented (next phase). Never create a fresh ledger on restart or after exhaustion. Backups/restore must preserve all reservations; lost ledger or stale backup requires owner reconciliation and disablement.

Initialize once with explicit caps (example free route, not a user-approved paid budget):
```sh
python orchestrator/financial_policy.py --path /private/persistent/budget.db init --route openrouter-free --daily-calls 8 --lifetime-calls 40 --per-call-microusd 0 --daily-microusd 0 --lifetime-microusd 0
```
Store returned ledger identity and path in host-only environment:
- AGENTS365_BUDGET_DB
- AGENTS365_BUDGET_LEDGER_ID
- AGENTS365_PERSISTENT_LEDGER_CONFIRMED=1 only after verifying real durable storage
- AGENTS365_SUPER_ADMIN_SUB (immutable verified Google subject)
- Existing live and quota flags remain 0 until all release checks.

Ledger starts disabled. After verifying provider hard spending cap, free route, OAuth and reviewed release, trusted operator can run status / enable / disable with --identity returned value. Enable does not authorize a user run. Disable is a persistent emergency stop; also set AGENTS365_LIVE_ENABLED=0 and revoke provider key at provider for emergency shutdown. A request already sent cannot be recalled. Paid proxy mode requires explicit owner-approved conservative positive per-call upper bound and daily/lifetime monetary limits plus independently enforced provider cap; not approved or enabled by this implementation.

## Audit and limitations
Reservations store UTC timestamp, opaque grant/attempt ID, hashed user and approving subject, model/route and conservative bound, never prompt, email or key. Outcomes record status, optional token counts and optional provider/SDK-reported cost. SQLite triggers prevent ordinary history mutation; host operator can still alter the file/schema. Approval/revoke lifecycle remains process-local; this is durable financial audit, not complete durable security audit. Durable distributed PostgreSQL admission and full immutable security event log remain pending. Provider caps, actual cost/route, SDK provenance and real OAuth must still be verified. Operator attestations are not automated proof. CI uses fictional identities and mocked responses only.

## FIN-002 candidate
External PostgreSQL support supersedes the hosted storage blocker at code level only; [setup and limitations](POSTGRES_FINANCIAL_POLICY.md). Actual durable database configuration and release gates remain pending.
