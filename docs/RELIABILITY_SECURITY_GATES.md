# REL-002 — reliability, security and public boundary release contract

Owner mandate: idempotency, atomicity, concurrency, rate limits, retry errors, penetration testing, server reloads/crashes and zero direct backend exposure in the frontend. All are release gates with objective evidence, not feature labels.

| Gate | Existing/candidate controls | Required remaining evidence |
|---|---|---|
| Idempotency | Stable submission keys, occurrence replay, durable pre-egress reservations | Concurrent duplicate and changed-payload test, browser reconnect and provider ambiguity exercise |
| Atomicity | SQLite transaction, PG serialized reservation and authorization | Actual abrupt process exit rollback, committed reservation survival; hosted fault injection before/after commit |
| Concurrency | Lease fencing, PG advisory transaction lock, bounded process-local admission | Concurrent workers, duplicate requests, slow DB and lock contention, distributed load test |
| Rate limiting | Per session/subject and global local windows; budget lifetime limits | Ingress request/WebSocket size and rate caps, cross-instance/restart persistence for hosted live paths |
| Retries | Max 2 workflow attempts, no SDK automatic retries, uncertain charge retained | Provider timeout, 429, 5xx, malformed output; no ambiguous retry without newly authorized reservation |
| Reload/crash | Durable financial ledger, expired lease recovery, no restored live grants | Real process exit regression; staging restart, backup/restore and database connectivity/timeout exercises |
| Frontend | Server-side explicit public view projection, no raw logs/grades/backend JSON, no admin queue or identity fingerprint | Browser network/DOM inspection, unauthorized endpoint and role escalation tests, no public credentials/connection data |
| Pen test | Synthetic negative tests, OIDC and SQL role restrictions | Independent scoped staging penetration test, XSS/CSRF, broken access control, injection, SSRF, replay, abuse, secret scanning; document severity and retest |
| Deployment | Protected main, CI, exact reviewer approval | Verified deployed SHA, health smoke, rollback/restore exercise, independent review and release authorization |

## Public UI policy
Only bounded fictional user-facing metrics and known fictional draft facts are projected. Raw backend payloads, SQL, infrastructure URLs, stack traces, internal errors, audit records, full rubric JSON, admin identities and provider keys must not be serialized. A signed user's opaque request reference is for communication to the approver, never authentication. The backend remains server-side; public source code is intentionally public but does not contain secrets. Existing hosted provider key isolation, distributed ingress controls, actual TLS and staging penetration test remain blocked. No claim that the application is penetration-tested or production-ready from these automated regressions alone.

## Acceptance and stop conditions
Fresh exact-head CI; all negative tests pass, no skipped regressions, no unresolved critical/high findings for release scope. Independently verify all hosted controls before live. Never conduct load or offensive tests against shared systems or public deployment without explicitly scoped approval. If database state/authorization is uncertain, fail closed and retain reservations; no silent restart of spend. Keep live disabled.
