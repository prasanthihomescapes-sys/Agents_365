# Studio task-scoped simulated capabilities

This fixture-only controller has one fixed simulated operation. It cannot
run an arbitrary command, use a provider, or grant a live credential. An
operator retains the approved work-order and permit digests independently;
a digest supplied by an untrusted requester is not approval. Do not use any
of these fixture records as production credentials or release permission.

Issuance and use verify the current work order, canonical packet and exact
staged candidate. A non-secret permit is bound to the approved job, work
order, candidate, operation and attempt. It expires at the earlier of the
parent deadline and 120 seconds from issuance. The broker rechecks time and
candidate provenance after obtaining the local audit lock. Invalid,
expired or incomplete evidence returns an explicit denial before any
simulated result is recorded.

A retry keeps the logical action ID but has a distinct attempt ID and
receipt. At most two attempts are allowed, in order. A second attempt
requires a verified first receipt with a known simulated transient and no
external effect. A completed action cannot be retried, and changing the
scenario cannot create a new action for the same approved scope. Exact
replay uses the existing receipt, only while the permit is still current.
Each new attempt's reference and redacted audit receipt are written in one
SQLite transaction. A recording failure is explicit and requires checking
the same audit state, not inventing a result or issuing a new logical action.

The isolated v9 Studio tests execute this boundary on a disposable Git
fixture, including expiry, scope drift, missing evidence, restart replay,
and failure during audit recording. No network or live credential is needed.
