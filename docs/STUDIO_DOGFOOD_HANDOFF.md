# Studio self-build handoff

**Scope:** review-ready Engineering Studio on
`feature/engineering-studio-self-build`, not an application deployment.
CI stages but does not publish the candidate helper. The coding assistant
supplies a fixed fixture diff; there is no autonomous model code generation.

## Non-sensitive task

Build a review-summary helper that explicitly reports missing gate evidence,
refuses unknown or duplicate gate labels, and never authorizes a release.
The short intake goes through the deterministic Studio roster. A pinned work
order and a narrow child contract allow exactly one new file in a disposable
checkout. The coordinator runs five fixed behavior checks in network-free
Docker, followed by the full offline Studio suite on the same verified
snapshot. No builder-supplied command is accepted.

The exercise also records two separately audited attempts of one simulated
capability action, verifies that replay does not repeat staging or execution,
and anchors the review history to the retained audit tail. An absent
capability and an absent owner knowledge pin are declared and cannot grant
authority. The full isolated suite exercises prospective grading and the
two separate learning gates using fixtures, not live measurements or real
approvals.

## How to review the proof

Use the [feature branch's CI runs](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs?branch=feature%2Fengineering-studio-self-build).
Match the GitHub Actions head SHA in all three workflows, then open the
`studio-docker-unit-evidence` artifact on the Studio Docker run. It includes
the exact source commit, planning and work-order digests, builder receipt,
capsule and snapshot IDs, five-case behavior check, replay indicators,
redacted audit chain and explicit human-policy denial. Match the snapshot
IDs in the behavior check and full-suite receipt. A technical pass can be
ready for human review, but `release_authorized` must be false.

## Before shipping an application

Independently review the final candidate and separately approve any release.
The exercise does not validate live identities, network/database permissions,
tenant isolation, inference limits, operating alerts, rollback procedures,
or application-specific acceptance on live data. The simulated capability
and learning gates are not production credentials, sign-offs or permission
to modify rules. Keep the deployment and application-specific launch
decision separate.
