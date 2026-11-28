# Product documentation — v0.4 development

Agents_365 is a client-owned productivity operating layer. Personal edition: Life, Finance, Learning. Executive edition adds Executive Operations. Business edition: Executive, Growth, Operations. Enterprise: all six. No autonomous external actions.

## Current functionality
Personal reminders use owner-supplied due dates and lead times; finance summarizes same-currency expenses; learning tracks completion. Executive creates meeting drafts, commitments, risk flags and follow-ups. Growth counts conversion and flags follow-ups; Operations computes schedule and cost variance. The public demo uses synthetic examples only. No real notifications, travel booking, live connectors, financial transactions or live research yet.

## Acceptance
Every capability has a known-answer transaction and independent rubric. Exact financial amounts use integer minor units. Unknown deadlines are not invented. Personal/business data remains separate. Every result is a draft pending review. Each agent can be disabled independently.

## Future roadmap
P0: verified release pipeline, workload isolation, authenticated access and broker, independent eval deployment. P1: lineage, encrypted persistence, retention, read-only connectors and notifications. P2: private owner dashboard, onboarding and governed planning/crystallization. No production security claim until P0/P1 requirements are verified.

Job demonstration: explicit LangChain LCEL and LangGraph integration in Executive Operations, public fictional fixture and local model option. Public demo does not perform live inference; live Ollama verification is pending.
