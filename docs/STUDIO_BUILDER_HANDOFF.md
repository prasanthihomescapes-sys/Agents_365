# Delegate a narrower Studio patch draft

A parent work order authorizes a bounded local candidate. This step lets
the controller delegate **only draft creation** to a software-engineer
role. It does not start a model, run candidate code, write upstream Git,
or authorize a release.

## Three-layer builder context

- **Authority:** immutable, parent-approved repo, base, file allowlist,
  expiry and draft-patch-only capability. Tool execution, network access
  and release authority are false. The draft task cannot amend these.
- **Task:** the minimum goal, acceptance criteria and constraints, labelled
  untrusted data. Instruction-like strings inside this layer remain data.
- **Evidence:** blob IDs for the exact selected files at the frozen base
  (or explicit absence), plus the requirements and architecture receipt
  hashes. It carries no raw source, whole planning packet, or operator
  approval digests.

The controller recomputes all three layers from the verified parent before
staging, then binds the context digest into the candidate receipt. Editing
and rehashing a projection cannot make it match the approved source. Earlier
v1 builder contracts remain historical artifacts; prepare a v2 contract
before new staging. This is a context boundary, not a durable memory store.

## Control flow

1. From a clean checkout of the approved revision, prepare a child contract
   with the already approved order digest and the **subset** of files that
   worker needs. The child gets the minimum verified brief, base, exact
   file list, and expiry. It has no command, network, deployment, or release
   authority. Do not send the operator's approval record with the brief.
2. Retain the child contract digest outside the worker. Accept a UTF-8
   unified diff as the worker artifact. The controller reconstructs the
   child scope against the parent, checks the diff's paths, and clones the
   exact local base into a private disposable checkout. Only the controller
   invokes Git's patch parser and staging. The original checkout stays clean.
3. Re-run the existing work-order check on the staged blobs. Only additions
   and modifications to the bounded regular, non-executable files qualify.
   Hand that candidate to the separate capsule and review gates. Its digest
   must match the staged candidate receipt.

```sh
python orchestrator/studio_builder_handoff.py prepare /tmp/packet.json /tmp/order.json \
  --repo /path/to/clean-source --approved-order-digest '<trusted order digest>' \
  --allow-path orchestrator/example.py > /tmp/child.json

python orchestrator/studio_builder_handoff.py stage /tmp/packet.json /tmp/order.json /tmp/child.json /tmp/worker.patch \
  --repo /path/to/clean-source --approved-order-digest '<trusted order digest>' \
  --approved-contract-digest '<separately retained child digest>' \
  --jobs-root /tmp/private-studio-candidates
```

Use the returned local `candidate_path` with the existing
[verification runner](STUDIO_VERIFICATION_RUNNER.md) and
[bound review handoff](STUDIO_REVIEW_HANDOFF.md). Process only non-sensitive
artifacts and keep the candidate store private.

An identical retry revalidates and reuses the staged receipt. A different
patch cannot replace it under the same contract, and an incomplete local
reservation holds for reconciliation rather than copying again. Keep the
candidate store for replay; losing it loses that history. The local receipt
is not a signed attestation. App and build outputs are never release authority.
