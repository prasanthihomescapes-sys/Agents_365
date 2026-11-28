# Guarded live inference (INF-001 candidate)
Default disabled. Public demo only accepts the fixed fictional meeting. The host broker owns credentials and a fixed provider prompt; workers get only a short-lived loopback token and port. The LCEL transport calls the broker, then parses JSON. LangGraph validates and retries; the independent exact golden rubric may reject valid paraphrases or incorrect results. Do not claim a live success from a fixture run. The broker currently does not transmit retry feedback upstream; retries are independent samples of the same fixed prompt. No paid fallback is configured by the app.

## Owner configuration in Render
Use a dedicated OpenRouter API key restricted to free usage (https://openrouter.ai/keys). Add env vars directly in Render, never in Git or chat:
- AGENTS365_INFERENCE_PROVIDER=openrouter
- AGENTS365_INFERENCE_KEY=your dedicated secret
- AGENTS365_QUOTA_CONFIRMED=1 only after verifying provider quota and free-only routing
- AGENTS365_LIVE_ENABLED=1 only after release and quota verification

OpenRouter path is hardcoded to openrouter/free. For an existing owner-controlled LiteLLM gateway instead, set provider=litellm, AGENTS365_INFERENCE_BASE to the HTTPS OpenAI-compatible base, AGENTS365_INFERENCE_MODEL to a dedicated allowed alias, and use a scoped virtual key with DB-backed budget, rate limits and no paid fallback. Do not reuse a master key. No gateway is provisioned by this change. The admin must verify actual provider/model limits; quota confirmation is an operator declaration, not remote attestation. Local guard: eight requests per host process per UTC day; two per adapter invocation; 1,200 completion tokens, 15-second transport timeout. Process quota resets on restart and does not span instances. Provider-side controls are mandatory. Disabling env flag stops new brokers after restart. In-flight provider calls may finish even when worker is killed; output is fenced.

## Verification
CI mocks provider only; no real credentials. Verify one actual live synthetic transaction and record model/provider response metadata, observed costs, grade and exact deployed SHA before claiming live inference. Failed live runs remain failed; explicitly uncheck live and rerun the deterministic demo. Private transcripts retain local Ollama route and must never be sent to this broker. Process isolation is not a hostile-code sandbox; no private customer use yet.
