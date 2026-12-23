# Budget preflight for a model-backed Studio builder

This is an offline calculation and evidence check, not a provider adapter
or permission to send. Studio's existing offline dispatch is unchanged.

## Inputs

- The exact active work order and child contract, each with a separately
  retained approval digest. The existing builder gate rechecks the clean
  checkout, verified brief and file scope.
- An owner-approved one-attempt budget, tied to the exact child contract and
  quote. All prices are integer millionths of one US dollar. The approved
  budget cannot outlive the builder's authority.
- A fresh quote for an exact gateway/model/provider, anchored to the actual
  request bytes and independently reviewed pricing evidence. Supply a
  conservative billable input bound, a provider-enforceable output limit,
  and upper bounds for all extra fees. Unknown pricing is not zero.

The check rounds token charges up, adds the extra fee bound, and returns the
effective expiry. It rejects missing or changed approval, stale pricing,
scope drift and over-budget requests. It sends no bytes, reserves no funds,
and never reports that provider enforcement has been verified.

## Before wiring a paid call

Verify the route and pricing independently. The future transport must
enforce the exact pinned request and output cap, include billable reasoning
and other overhead in the verified bound, disallow retries and silent
fallback, and reserve the one attempt durably before sending. If that upper
bound cannot be verified, do not run. Use an expiring, narrowly scoped key
kept out of chat and source control.

[OpenRouter's key-limit guide](https://learn.openrouter.ai/courses/first-request/create-an-api-key)
notes that an in-flight request can still finish above a key's credit limit.
Treat a key limit as a second guard, not proof of a hard ceiling.
