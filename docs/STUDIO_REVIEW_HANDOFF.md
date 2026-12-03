# Bind review to observed Studio evidence

The bound review handoff verifies three technical gates directly, rather
than consuming a pasted verification receipt:

1. **Input:** recheck canonical intake against the anchored packet digest
   in the approved work order.
2. **Tool:** independently recompute the staged work-order scope and the
   approved capsule, including the commit, files, image, profile and expiry.
3. **Output:** invoke the full Studio test profile through the isolated
   runner from the controller. Compare the returned candidate, image and
   capsule IDs, then retain only the fixed proof references.
4. **Policy:** record that a separate human precedent is still required.
   The outcome can be `ready_for_owner_review`, but it cannot be
   authorized and can never grant release permission.

Use a trusted control checkout, an approved packet, an approved local
work order and capsule, and a dedicated Docker worker. Retain the approved
capsule digest and separately reviewed **bound shadow policy digest** through
a trusted channel; never accept either from an untrusted request. Print the
versioned policy:

```sh
python orchestrator/studio_shared_gates.py policy --version studio-shared-gates-bound-v1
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
launching a second container, and it first rechecks current scope and
expiry. The controller reserves the capsule before execution and records
its redacted decision atomically with the outcome. If it stops unexpectedly
while reserved, retry **holds for reconciliation** rather than guessing
whether execution happened. This increment has no automatic reservation
reset. Keep the same private ledger; recreating it would lose replay state.

The public fixture evaluator cannot submit evidence for the bound policy.
A local receipt is not a signature, credentials, or production approval.
No GitHub writes, infrastructure provisioning, or release occurs as a result
of invoking this command. CI proves the path on the feature branch with a
synthetic staged marker and a disposable isolated worker.
