# Prospective Studio evaluation

The grader is deterministic. Fixture mode remains the isolated rehearsal path. Frozen-cohort mode grades real skill-registry training and prospective holdout observations. Before either observation,
the controller freezes and separately pins the evaluator version, baseline
artifact, task scope, seeded-feedback reference, weights, targets,
tolerances and holdout IDs. Feedback and holdout IDs must be disjoint.
Holdout cases and expected outcomes belong in the independent evaluator,
not the builder's task context. This prototype exercises separated
synthetic cases; it does not claim statistical proof from live traffic.

Each baseline or candidate result has a separately retained evaluator
digest and must bind the exact frozen protocol, evaluator, task and artifact.
Both runs must cover every held-out case exactly once and occur after
the protocol is frozen. Missing cases and pins are reported explicitly.
The grader checks correctness, policy, provenance and spending limits as
hard gates. A high weighted gain cannot cancel these gates, a per-case
regression, or planned-versus-observed drift.

Passing comparisons return evidence only. A synthetic investigation
approval must bind the qualified evaluation before a suggestion workflow
could be considered. A later, separate synthetic promotion approval must
also bind the exact proposal and the first approval. Neither API generates
an improvement suggestion, promotes a rule, provisions anything, or
grants authorization. No real approval records, feedback or customer data
are used by this fixture.

The isolated Studio suite covers successful fixed-weight comparisons,
regression, drift, hard-gate failure, missing and stale evidence, holdout
contamination, and separation of approval stages. Skill promotion uses the
same two-step `investigate` then `promote` approvals, bound to the exact
candidate spec digest, after frozen-cohort evaluation.
