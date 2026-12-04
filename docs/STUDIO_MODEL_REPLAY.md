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
