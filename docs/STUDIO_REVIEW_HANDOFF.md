# Bind review to observed Studio evidence

The bound review handoff checks four gates, verifying the three technical gates directly, rather
than consuming a pasted verification receipt:

1. **Input:** recheck canonical intake against the anchored packet digest
   in the approved work order.
2. **Tool:** independently recompute the staged work-order scope and the
   approved capsule, including the commit, files, image, profile and expiry.
3. **Output:** invoke the full Studio test profile through the isolated
   runner from the controller. Compare candidate, image, capsule and the
   independently derived Git snapshot manifest. A matching digest format
   or a caller's source claim alone is not proof. Retain only fixed proof
   fields from a verified result.
4. **Policy:** record that a separate human precedent is still required.
   The outcome can be `ready_for_owner_review`, but it cannot be
   authorized and can never grant release permission.

Use a trusted control checkout, an approved packet, an approved local
work order and capsule, and a dedicated Docker worker. Retain the approved
capsule digest and separately reviewed **bound shadow policy digest** through
a trusted channel; never accept either from an untrusted request. Print the
versioned policy:

```sh
python orchestrator/studio_shared_gates.py policy --version studio-shared-gates-bound-v2
```

Then run the local handoff. Keep the evidence files and private audit ledger
outside the candidate checkout:

```sh
python orchestrator/studio_review_handoff.py /tmp/packet.json /tmp/order.json /tmp/capsule.json \
  --repo /path/to/candidate --ledger /tmp/review-audit.sqlite \
  --approved-capsule-digest '<operator-retained capsule digest>' \
  --review-policy-digest '<operator-retained bound policy digest>'
```

There is no CLI field for purported test results. A syntax-only pass is not
accepted. A completed exact replay returns the stored evidence without
launching a second container. First it rechecks current scope and expiry,
then validates the audit chain and compares the stored outcome with a
reconstructed receipt for the current approved manifest. The controller reserves the capsule before execution and records
its redacted decision atomically with the outcome. If it stops unexpectedly
while reserved, retry **holds for reconciliation** rather than guessing
whether execution happened. This increment has no automatic reservation
reset. Keep the same private ledger; recreating it would lose replay state.

Missing results and fields are named in the redacted receipt. Wrong
snapshot provenance, an expired result, a failed suite and an unavailable
verifier have different denial codes. Missing owner precedent is always
declared and never authorizes anything. Confirmed absence at an approved
Git baseline is a fact about the snapshot, not a substitute for approval.
If launch evidence or the audit ledger cannot be verified, the CLI
returns an explicit denial and exits nonzero; it does not claim an audit
receipt was written. A recording failure requires reconciliation rather
than a blind retry. The v2 review policy and v8 verifier require fresh,
separately retained digests; older receipts are not used as v2 evidence.

### Three memory layers

- **Attempt scratch** holds only the expected snapshot digest for the exact
  reserved request and approved capsule. It is kept in process, consumed
  once, dropped on every exit, and cannot be read after its deadline. A
  changed request or capsule cannot use it. This is reference isolation,
  not secure memory erasure or storage for build contents.
- **Run history** reuses the existing local append-only audit ledger. The
  read-only reference API needs an independently retained current audit
  tail and exact request, packet, candidate and capsule digests. It checks
  the chain and the committed outcome binding. A reference can be reused
  for at most seven days; this does not delete the operator's audit log.
  The result does not expose verifier output, scratch, raw prompts or a
  permission. Exact review replay still has its separate work-order expiry.
- **Approved knowledge** verifies a versioned precedent reference against a
  separately retained owner pin, exact scope, and independently verified
  source evidence, within a bounded lifetime. The verifier does not create
  precedents, read untrusted raw notes, promote history into knowledge, or
  grant authority. No live knowledge catalog is connected, and the review
  policy still requires separate human approval.

The v8 offline Studio profile covers these memory boundaries. Missing
required references fail explicitly and are never interpreted as approval.

The public fixture evaluator cannot submit evidence for the bound policy.
A local receipt is not a signature, credentials, or production approval.
No GitHub writes, infrastructure provisioning, or release occurs as a result
of invoking this command. CI proves the path on the feature branch with a
synthetic staged marker and a disposable isolated worker.
