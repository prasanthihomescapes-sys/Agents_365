# Isolated Studio candidate verification

This handoff runs only from a validated [staged work order](STUDIO_WORK_ORDERS.md).
It does not build a new patch, decide release policy, or authorize a release.

## Who owns the gate?

- The human policy owner approves what counts as acceptable evidence and the
  exact candidate/runner policy. The deterministic coordinator enforces
  those constraints; it does not create or waive them.
- Parent–child relationships define delegation scope. A child gets no
  authority beyond the parent-approved work order. The independent verifier
  grades the candidate against a fixed profile, outside the builder's
  decision process. A teacher/evaluator does not approve scope or release.
- A precedent is an approved, versioned human decision with evidence, not an
  agent's last successful run. This increment has a fixed profile policy in
  code; it is not yet a shared policy registry or an improvement loop.

## Operator workflow

Use a dedicated local Linux Docker engine and a dependency-only image vetted
by the operator. Keep the packet, approved digests, and control tool outside
the candidate workspace. Run the trusted verifier checkout's script, not a
copy supplied by the candidate. The worker does not receive the approved
digests, Docker socket, Git metadata, host environment, or review packet.

1. Review the scoped staged candidate. Obtain the exact full image ID
   (`sha256:` plus 64 hex characters) of a **preloaded** trusted image.
   The runner never pulls a tag. The image must include `/usr/bin/env` and
   `/usr/local/bin/python`. The `studio-unit` profile additionally needs the
   candidate's approved dependencies. Don't bake any credentials into it.
2. Prepare a capsule and review its candidate digest, image identity, profile,
   policy digest, and expiry:

```sh
python orchestrator/studio_verification_runner.py prepare /tmp/packet.json /tmp/order.json \
  --repo /path/to/candidate --approved-order-digest '<trusted order digest>' \
  --image-id 'sha256:<full local image ID>' --profile studio-unit > /tmp/capsule.json
```

3. Retain the approved capsule digest separately and invoke verification:

```sh
python orchestrator/studio_verification_runner.py run /tmp/packet.json /tmp/order.json /tmp/capsule.json \
  --repo /path/to/candidate --approved-capsule-digest '<operator-retained digest>'
```

The `syntax` profile compiles Python sources only; it doesn't run tests.
The `studio-unit` profile runs the fixed Studio test suite and rejects an
empty, failed, or skipped suite. Neither profile accepts a command from the
brief. The candidate snapshot contains only the approved staged/base Git
blobs, mounted read-only. The runner disables container networking, drops
capabilities, clears the program environment, and bounds CPU, memory,
processes, time, output and scratch space. It refuses unavailable isolation
and never falls back to executing candidate code on the host.

The receipt identifies the approved capsule, candidate, snapshot and image,
plus exit status and an output digest. It does not publish untrusted test
output, assert correctness beyond the selected profile, or act as a signature.
A human must still check evidence, including whether the candidate weakened
its tests. Containers share the kernel; use a dedicated hardened worker and
only non-sensitive commits. No credential issuance, remote Git writes, or
deploys are performed by this command.

## Positive smoke on the disposable CI worker

The Studio feature branch runs a separate `Studio Docker smoke` workflow on
an ephemeral Linux runner. The CI host preloads the public Python image by
manifest digest and compares its local image ID with the pinned config
digest. The verification capsules themselves cannot pull images and run
without networking. The check uses only a disposable synthetic Git checkout.

It exercises the real `boundary-smoke` profile: no inherited canary, no
Docker socket or Git metadata mounted, loopback only, no effective
capabilities, no privilege escalation, read-only root and candidate, and
writeable temporary scratch. It also verifies valid syntax, refusal of a
changed candidate under stale approval, and failure of invalid syntax.
Receipts are uploaded for the exact CI run. These checks do not certify a production worker. A separate CI job executes
the dependency-bearing `studio-unit` profile against the exact feature-branch
snapshot plus a disposable staged review-summary helper. It requires all Studio
test modules and rejects an empty module, skips, failures, or a total below
the minimum in the versioned profile.

The CI host downloads the Debian-based official Python base by immutable
manifest digest and checks the config ID. It verifies the hashes of every
wheel in the Linux amd64 / Python 3.11 lock before staging a wheelhouse. The
image builds without network access in build steps, and the test capsule
runs with networking disabled and no worker credentials. The receipt binds
the source commit, image identity, lock hash, recipe hash and capsule
identity. The observed image ID is pinned per run; repeat builds are not
claimed to have byte-for-byte identical image IDs. This is not a release
approval and does not execute the rest of the repository's suite in Docker.

The version-3 profile includes the [shared-gate shadow and audit tests](STUDIO_SHARED_GATES.md).

The version-4 Studio profile includes the [bound review handoff and replay checks](STUDIO_REVIEW_HANDOFF.md).

The version-5 profile exercises the [narrow builder contract and local staging](STUDIO_BUILDER_HANDOFF.md) before the same independently isolated review.

The version-6 profile checks the three-layer context digest before binding the staged candidate to the review.

The version-7 profile checks provenance against the approved snapshot
manifest and exercises explicit missing, stale and audit-failure denials.

The version-8 profile adds [review memory isolation](STUDIO_REVIEW_HANDOFF.md#three-memory-layers).
The version-9 profile also tests [simulated capability expiry and replay](STUDIO_SIMULATED_CAPABILITY.md).
The version-10 profile also exercises [prospective grading and human gates](STUDIO_EVAL_GATE.md).
The version-11 profile verifies the [end-to-end self-build fixture](STUDIO_DOGFOOD_HANDOFF.md) with a dedicated five-case capsule and the full Studio suite.
