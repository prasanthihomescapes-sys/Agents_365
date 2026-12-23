# Dispatch an approved Studio builder

This local CLI closes the handoff from a verified Studio review to a
builder-generated patch. The controller checks the approved work order
and child contract **before** invoking the adapter. It sends only the
projected child context and a stable dispatch ID. It does not send a
checkout path, raw source, approval digests, or credentials.

The CLI only enables a fixed, deterministic **offline coding recipe**.
The recipe generates a small Python helper; it is not an LLM and is not
general-purpose coding. The controller treats its output as untrusted:
it validates the patch and paths, stages only in a disposable local
checkout, checks the staged digest, and returns a receipt for independent
verification. It does not run candidate code, approve, merge, or deploy.

## Run the offline proof

Use the Studio form on an authorized clean Agents_365 checkout with a
non-fictional brief:

- Goal: `Create a local draft helper that lists outstanding acceptance checks.`
- Acceptance criteria, in order: `List missing and failed checks in original order.`
  and `Do not list passed checks or grant authority.`
- Allowed new path: `orchestrator/studio_dispatch_probe.py`

Export the review packet and draft work order. Independently review the
order's scope and retain the approved digest. Prepare the child contract
with the existing [builder handoff](STUDIO_BUILDER_HANDOFF.md) and
independently retain its approved digest. Then:

```sh
python orchestrator/studio_builder_dispatch.py /tmp/packet.json /tmp/order.json /tmp/child.json \
  --repo /path/to/clean-source --jobs-root /tmp/private-dispatch \
  --approved-order-digest '<reviewed order digest>' \
  --approved-contract-digest '<reviewed child digest>'
```

Keep the same private dispatch directory for replay. A valid repeat reuses
the recorded patch and the staged receipt without invoking the adapter
again. Invalid output is terminal for that contract. An interrupted call
is recorded as started; Studio holds for reconciliation rather than
assuming it failed and calling again. It also denies changing adapters
under the same recorded contract. Deleting the directory loses this
local protection; do not reset it to bypass an unresolved result.

Provider selection belongs to trusted host policy, not to a brief. No
live OpenRouter, BYOK, external coding tool, external traces, or spend is
enabled by this proof. A live adapter needs separate approval, scoped
context and credentials, throttles, timeouts, and usage accounting.
