# Provider-shaped coding replay without provider calls

Studio can exercise a coding patch through either the
[OpenAI chat request format](https://developers.openai.com/api/reference/resources/chat)
or the [OpenRouter chat request format](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request).
The local adapter builds an exact request body, verifies its digest against
a local replay, parses one structured unified diff, and passes only those
bytes to the existing scoped Git dispatcher. It has no credentials, HTTP
client, SDK, or sender hook. The CLI still defaults to the offline recipe.

A ChatGPT-authored patch can be wrapped in either response format for
local verification. This does not prove live model behavior, billing, wire
compatibility with a specific live endpoint or production readiness.
An exact model ID, one completion, and patch-only output are required.
OpenRouter requests pin one upstream and disable fallback. Refusal,
truncation, extra fields, unknown routing, tool calls, and mismatched
request bytes are rejected. The existing Git gate still checks paths
and stages only in the disposable checkout.

## Engineering practices selected for Studio

- **Make corrections executable.** A rule like “don't use another model” belongs
  in a request constraint and a failing regression test, not merely a prompt.
  The adapter tests cover wrong models, route mismatch, unexpected tools,
  malformed patches and duplicate dispatch.
- **Put boundaries behind small tools.** Provider request/response formatting,
  dispatch, staged Git effects and independent verification have different
  responsibilities. Keep adapters small and expose reviewed examples so agents
  copy supported patterns rather than old workarounds.
- **Review behavior and the diff.** Tie verification to the exact staged bytes.
  Show the real CLI or UI result and checks. Keep diff review for security,
  architecture and surprising changes. Comments still earn their place when
  they explain a non-obvious constraint, not when they excuse a workaround.

The included tests exercise both formats through real local Git with network
access blocked. Live transport, provider enforcement and external context
sharing remain disabled.

## Use the local command

First prepare and separately approve a real Studio work order and child
contract as described in the [builder handoff](STUDIO_BUILDER_HANDOFF.md).
From the checkout with the replay tool installed, prepare the wire request:

```sh
python orchestrator/studio_model_replay_cli.py prepare packet.json order.json child.json \
  --repo /path/to/clean-source --approved-order-digest '<reviewed order digest>' \
  --approved-contract-digest '<reviewed child digest>' \
  --format openai_direct --model synthetic-test --max-completion-tokens 256 > plan.json
```

For `openrouter`, additionally set the exact `--provider-slug` and
`--provider-label` expected in the replay. The test model names are labels,
not promises of live availability. `prepare` prints the exact request, but
sends nothing. Review the plan and retain its digest separately. Save a
locally prepared response in the selected chat completion format with one
`stop` choice, an assistant message whose content is a JSON string containing
`unified_diff`, and the matching model (plus provider label for OpenRouter).
Review the response separately and retain the SHA-256 of its exact file bytes.

```sh
python orchestrator/studio_model_replay_cli.py run packet.json order.json child.json \
  --repo /path/to/clean-source --approved-order-digest '<reviewed order digest>' \
  --approved-contract-digest '<reviewed child digest>' \
  --plan plan.json --approved-plan-digest '<reviewed plan digest>' \
  --response response.json --response-sha256 '<reviewed response SHA-256>' \
  --jobs-root /path/to/private-local-dispatch
```

The command uses the original staging gate and dispatch journal. Re-run
with the same inputs and private directory to confirm that no work is
repeated. Changed or missing evidence produces a blocked result, never an
automatic retry, route switch, or promotion. Review the staged candidate
independently before any further action. Live inference is not enabled.
