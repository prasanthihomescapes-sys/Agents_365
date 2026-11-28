# SEC-003: public demo resource protection (unreleased candidate)

The Streamlit dashboard calls `DemoService.run` before creating temporary databases
or starting adapters. It admits fixed fictional transactions only. There is no
arbitrary prompt, payload, cache key, model or provider parameter.

| Bound | Per application process |
|---|---|
| Concurrent demo runs | 2 global, 1 per browser session, 1 per verified OIDC subject |
| Sliding 60-second request window | 30 global, 6 per session, 12 per verified subject |
| Tracked identity entries | 512 total session/subject hashes; no active/recent eviction |
| Cache entries | 8 LRU entries, 512 KiB total serialized bytes, 128 KiB per entry |
| Simultaneous cold cache fills | 2; only one fill per identical key |
| Work per run | At most six fixed transactions, sequential adapters |

Limits are reviewed code constants, not browser controls or environment overrides.
The monotonic-clock sliding window counts admitted attempts, including cache hits,
failed executions and grants rejected after admission. Busy/rate-rejected attempts
do not start work or consume grants. There is no waiting queue, background thread
pool, automatic retry or sleeping request. UI reports retry seconds and explicitly
labels previously completed output when the new attempt is denied. This is a
Streamlit action limit, not an HTTP 429 middleware or edge/network rate limiter.

Session IDs come from server-side Streamlit session state. Verified subjects come
only from the existing OIDC principal validation. Hashes, counters and timestamps
stay in memory; no identity or secret enters a cache key or result. Global limits
still apply if a guest reconnects; subject limits span authenticated sessions.
Expired, inactive entries are pruned; full identity storage rejects admission
instead of resetting another user's quota. Slots release on failure/cancellation.

## Cache safety and meaning

The service snapshots repository-owned fixture JSON and edition lists at import.
Keys contain the fixture digest, edition and canonical disabled-agent tuple. A
deployment starts a new process/cache; there is no cross-release persistent cache.
Only complete runs with independently passing grades (or deliberately disabled,
blocked adapters) are cached. Errors and failed grades are recomputed on a later
admitted request. Unexpected exceptions release the fill marker and admission.

Cached values are immutable JSON bytes. Every caller gets a separate decoded
object, including the first caller; another browser cannot mutate cached output.
Cache hits avoid temporary DBs and worker launches and are labelled as reused
fictional results, not a fresh execution or new independent evaluation. Disabled
adapter simulations are part of the key and cannot reuse an enabled result.

Live requests always bypass this cache and re-enter `POLICY.activate`; admission
does not create authority. A guest, expired identity, missing live configuration,
missing/used grant or disabled executive adapter is denied. The existing host
broker, durable authorization and financial reservation remain mandatory before
provider egress. No live/private/identity data is cached. No live activation or
provider calls are performed as part of this increment.

## Limits of these protections

This is single-process application admission. Restart resets rates and cache;
additional processes/instances multiply the limits. The existing deployment has
one instance, but instance count alone is not proof of a single application
process. Verify the start command and workload before release. Other entry points
(owner-local CLI and legacy apps) do not use this public service and must not be
exposed as alternative public endpoints.

Worker deadlines and output caps remain in `gateway.py`/`domain_contracts.py`:
10 seconds for ordinary adapters, 240 seconds for executive work, bounded retries
and output checks. Two admitted runs execute at most two managed workers at a
time, but OS CPU/RAM limits and descendant isolation are not established by this
change. Cache byte bounds cover retained serialized values, not the whole Python
heap, Streamlit sessions, sockets or transient JSON decoding. HTTP/WebSocket/login
and rejected-request traffic can still exhaust hosting resources. Edge rate
limits, OS quotas, realistic load testing and shared admission for multiple
processes remain separate release work; no Redis or paid service was provisioned.

## Verification and rollback

`test_resource_policy.py` exercises concurrent bursts, per-session/subject limits,
window expiry, rotating sessions, bounded identity storage, cancellation, LRU/byte
caps and fill contention. `test_demo_service.py` covers cached-copy isolation,
controls, failed grades, real fixture execution, guest/replay denial, live cache
exclusion and grant preservation under overload. The release script exercises
guest login, six drafts, cache disclosure, overload and disabled-agent changes.
Existing broker and PostgreSQL tests remain required; CI uses no real inference.

Keep the draft PR unmerged until exact CI and independent review qualify. Rollback
before merge is closing the candidate; after an approved release use a reviewed
revert and approved deploy. Preserve financial/security history and keep live off.
Do not restart as a quota-reset workaround or raise limits during an incident.
