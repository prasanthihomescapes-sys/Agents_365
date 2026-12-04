# Provider-neutral Studio model evaluation

This read-only layer does not dispatch workers, select providers, change
weights, promote models, or authorize a release. Use the same versioned
evidence contract for any provider, starting with ChatGPT.

Record **where inference happened** separately from **how Studio got the
output**. A real ChatGPT run imported by an operator is
`origin: chatgpt, dispatch: operator_replay`. A future automated API
request can be `origin: api, dispatch: automated`. Use `fixture` for
synthetic outputs. A real ChatGPT session is not itself a simulation.
When no paid API call was made, record zero incremental API cost only
with evidence; do not assign zero to subscription cost. API adapters can
supply measured cost in millionths of a US dollar once enabled.

| Metric | Meaning |
|---|---|
| Cost | Observed API charge with a source digest, or unmeasured; subscription allocation stays unknown. |
| Reliability | Valid result on the first attempt among observed cases, with coverage and failed receipts shown separately. |
| Precision | Reference-positive results divided by predicted positives. No positives means no precision score. |
| Accuracy | Correct predictions divided by returned predictions, not all planned cases. Unobserved cases are reported. |
| Regression | Lost and gained correctness, degraded first attempts, and missing pairs on the same pinned suite, model, origin, and dispatch mode. Different providers, models, or modes retain separate scorecards. |

## Evidence and use

Freeze the binary reference cases, rubric and suite digest before running
the models. A reviewed observation names the case, observed binary outcome
(or null for no result), number of attempts, and the digest of actual
evidence. Pin the suite and run separately from their suppliers. The
evaluator checks content against those pins; this is not a signature or a
claim that an issuer was independently authenticated.

The input fields are declared in `studio_model_evaluation.py` and examples
live in its tests. With the pinned artifacts:

```sh
python orchestrator/studio_model_evaluation.py suite.json run.json \
  --suite-digest '<independently reviewed suite digest>' \
  --run-digest '<independently reviewed run digest>' \
  --baseline baseline.json --baseline-digest '<reviewed baseline digest>'
```

Omit both baseline arguments when none exists. A scorecard is review
evidence only, not proof of production accuracy, total operating cost,
or permission to change routing. Add representative negative cases and
repeat the same suite before trusting a comparative ranking.
