# LiteLLM-first guarded live inference — INF-002 candidate

Default disabled. The existing Render Python service uses the LiteLLM SDK inside the host-owned inference broker; a separate proxy is optional, not needed for this demo. The SDK is not a model provider. Public live requests only use the exact fictional meeting. Worker receives a short-lived loopback token and never the provider key. LangChain LCEL calls the broker; LangGraph verifies and retries; independent exact golden rubric grades the result. The broker does not forward correction feedback, so live retries are independent samples. A failed live run is never labelled successful because the fixture works.

## Configuration in Render (after review and release)
Use dedicated provider credentials, never commit them or paste into chat.
- AGENTS365_INFERENCE_PROVIDER=openrouter
- AGENTS365_INFERENCE_KEY=dedicated OpenRouter secret (create at https://openrouter.ai/keys)
- AGENTS365_QUOTA_CONFIRMED=1 only after checking free-only routing and quota
- AGENTS365_LIVE_ENABLED=1 only after release, quota and dependency integrity verification

LiteLLM SDK route is fixed to openrouter/openrouter/free; the OpenRouter model name is openrouter/free. No paid model fallback is configured by our application. For an existing owner-controlled LiteLLM proxy instead, set provider=litellm, AGENTS365_INFERENCE_BASE to its HTTPS OpenAI-compatible base (no completion suffix), AGENTS365_INFERENCE_MODEL to a dedicated simple alias (letters/numbers/dot/underscore/hyphen), and use a scoped virtual key with persistent budget and rate limits. Do not reuse a master key. SDK prefixes the proxy alias with openai/. Proxy operator must disable paid fallbacks. No proxy or provider key was provisioned by this change.

## Guardrails and caveats
Eight broker requests per host process per UTC day, two per adapter invocation, 1,200 output tokens per request, 15-second SDK timeout, SDK and provider SDK retries set to zero, no tools or fallback supplied. Provider-side quotas mandatory; local counter resets on restart and is not monetary enforcement. SDK telemetry disabled and bundled model maps requested; no guarantee against all SDK network activity. In-flight calls may finish after worker termination; output fenced. Shared host/SDK remains a potential blast radius; process separation is not hostile-code isolation.

## Supply-chain release gate
LiteLLM reported compromised release 1.107.0 on 2026-10-21. Never use that version or floating latest. The candidate pins 1.111.0, published 2026-11-25 with PyPI provenance. Review package integrity/attestations and transitive dependency inventory before deployment; an exact pin alone is not proof of safety. No full hash lock or independent attestation verification yet. References: https://docs.litellm.ai/blog/security-incident-oct-21-2026 and https://pypi.org/project/litellm/1.111.0/.

## Verification
CI imports the SDK and mocks completion and the provider; no real credentials or paid calls. Verify one real synthetic transaction, actual provider/model metadata, observed charges, independent grade and deployed SHA before asserting live inference. If live fails, explicitly uncheck live and rerun deterministic demo. Private transcript remains local Ollama only. No customer production use yet.

SEC-001 adds mandatory Google OIDC and server-side one-use grant to live broker. Follow [SECURITY.md](SECURITY.md) for private admin and secret file setup. Provider flag alone cannot authorize a live run.

## FIN-001 supersedes the process-local quota
Persistent ledger mandatory; see [financial policy](FINANCIAL_POLICY.md). Render free disk is not durable; keep live off. No provider charge authorization granted by code alone.
