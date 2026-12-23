# Proving an application with Engineering Studio

The first application is **Agents_365 Engineering Studio itself**. Its
[application contract](engineering/agents365-application-contract.json)
defines a concrete outcome: turn a maintenance brief into a scoped,
independently verified review handoff without repeating work or deploying
it. The contract specifies responsibilities, permitted review actions,
application acceptance cases and observable signals.

Applications can give specialists their own roles and handoffs. The gate
rejects cycles, unconnected roles, shared control identities, and any route
that bypasses requirements, architecture, implementation, independent
verification, operations or the human release owner. Applications supply
their own acceptance cases and signals; they do not inherit approval or
evidence from another application or commit.

## Review proof

The repository's isolated CI controller derives seven review receipts from
its direct observations: architecture, coordination, control, governance,
application-specific evals, observability and governed learning. Its
end-to-end self-build stages a review-summary helper only in a disposable
checkout, verifies its five behavior cases and full regression suite in
offline Docker, and checks redacted audit history and replay. The architect
produces an anchored planning artifact; it neither signs for the release
owner nor broadens a builder's permissions. Learning tests cover frozen
comparisons and separate approvals before investigation and promotion.
They do not show a real autonomous suggestion or mutation.

In the [feature branch's CI results](https://github.com/prasanthihomescapes-sys/Agents_365/actions/runs?branch=feature%2Fengineering-studio-self-build),
open the Studio Docker run for the exact commit and download
`studio-docker-unit-evidence`. Its `application_release_assessment` records the
contract identity, commit, source and artifact references, seven passing
review gates and the production gate decisions. Review pins come from the
controller, not the staged candidate. The prototype does not provide
cryptographic attestations from production systems.

## Launch verification

Studio launch on this branch does not use Maya or `MAYA_RUNBOOK.md`, and it
does not make paid LLM API calls. Local execution is deterministic or
loopback Ollama only. Cloud and remote Ollama model tags are rejected.

Automatic CI gates for a candidate commit are the always-run meeting
regression, the Agents365 release gate (`scripts/release_check.py` plus
Studio Docker unit, 15-skill dogfood, and product-delivery checks), and the
Studio isolated runner smoke on `feature/engineering-studio-self-build`.

Live owner actions remain separate: an independent GitHub reviewer on
`main`, Render deploy verification of the approved SHA, and a live local
Ollama dogfood run on the owner machine.

## Production remains blocked

An offline pass cannot fill live gates. For each exact application and
release candidate, the gate separately requires evidence of production
access, data isolation, live application acceptance, enforced spend
limits, operational observability, rollback rehearsal, independent
release review, and explicit owner release approval. Missing, stale,
mis-scoped or rejected evidence is reported and blocks the corresponding
decision. Even satisfying the checks only makes the application eligible
for a separate release decision; this code cannot deploy anything.
