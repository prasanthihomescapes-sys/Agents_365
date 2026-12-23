# Pin a Studio plan to a local staged patch

This local gate checks scope, not correctness. It does not run source code,
start an agent, access a remote, write Git refs, or approve a release.

1. Create a custom planning packet in Studio. Keep its canonical digest
   separately. Switch to a clean local checkout of the approved Agents_365
   commit with the canonical GitHub origin. Keep all proof files **outside**
   the checkout.
2. Draft an order with the exact allowed files and a bounded deadline:

```sh
python orchestrator/studio_work_order.py draft /tmp/packet.json \
  --repo /path/to/checkout --packet-digest '<trusted packet digest>' \
  --allow-path orchestrator/example.py --allow-path docs/example.md \
  --ttl 1800 > /tmp/work-order.json
```

3. An operator reviews the repo, base, file list and deadline. If approved,
   retain the order digest in an independent trusted record. An approval flag
   or digest embedded in an untrusted artifact is not authority. Do not let
   the build worker select the approved digest.
4. Stage only the patch to be reviewed. Run:

```sh
python orchestrator/studio_work_order.py check /tmp/packet.json /tmp/work-order.json \
  --repo /path/to/checkout --approved-order-digest '<operator-retained digest>'
```

The receipt includes the base commit/tree, allowed-order digest, and observed
before/after blob IDs. It rejects a different plan or revision, expired orders,
unexpected files, mixed unstaged work, deletion, and non-regular or executable
staged objects. Scope is limited to exact regular files under `orchestrator/`
and `docs/`, and `studio_app.py`. Duplicate checks of the same candidate
produce the same receipt without writing any repository state. A change after
the check needs a new readback; ignored files and runtime environment are not
attested.

Pass the candidate to code review and independent tests in a fresh, isolated
checkout. This manually retained digest is not a signature, user
authentication, or permission broker. Never trust it by itself as authority to
run code with production credentials. Push, merge, provision, change network
rules, and deploy remain separate decisions.

See [isolated candidate verification](STUDIO_VERIFICATION_RUNNER.md) for the
separate capsule approval and fixed checks. Scope approval alone never
authorizes the runner or releases the candidate.
