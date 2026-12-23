# Agents_365
Agents that you need 365 days a year

Originally developed and stewarded by [Prasyn Technologies](https://prasyn.com). See [NOTICE](NOTICE) for provenance and [IP and licensing governance](docs/IP_GOVERNANCE.md). The adopted [Prasyn Technologies proprietary license](LICENSE) is the default for eligible new material. Historical [CC0 1.0 Universal](LICENSES/CC0-1.0.txt) grants remain unchanged. The product can continue to offer a public fictional demo without publishing new proprietary source.

## v0.4 — personal and business operating system

Six outcome-oriented agents: Life Management, Personal Finance, Learning & Growth, Executive Operations, Business Growth and Business Operations. The prior meeting workflows are consolidated inside Executive Operations. All six managed agents run through process adapters, with pre-hoc plans, independent rubrics, generation-fenced kill switches and owner review.

- [Architecture and DIY client setup](orchestrator/README.md)
- [Edition and agent contracts](orchestrator/domain_contracts.py)
- [Signal Bus](orchestrator/signal_bus.py)
- [Golden transactions](orchestrator/evals/golden_domains.py)
- [Regression tests](orchestrator/tests/test_domains.py)
- [Public demo](https://agents365.onrender.com) (check deployment version; fictional only)
- [CI status](https://github.com/prasanthihomescapes-sys/Agents_365/actions)

Personal and business domain databases are separate. Source authorization, true workload identities and hostile-code isolation are not yet complete. No autonomous external actions. v0.4 source committed; runtime verification and deployment confirmation pending.

The [original meeting MVP](meeting-to-action/README.md) is retained for compatibility, not a separate managed agent in v0.4.

## Local Studio workbench

[Choose an engineering review or a fictional meeting follow-up in one screen](docs/STUDIO_WORKBENCH.md). Both outputs stay in human review.

## Portfolio: LangGraph workflow + LangSmith evaluation

[Run the reproducible portfolio case study](docs/PORTFOLIO_LANGGRAPH_LANGSMITH.md): a real LangGraph meeting workflow, bounded retries, source checks, and LangSmith SDK regression evaluation without uploading any data.

## Job demo: LangGraph + LangChain Core (candidate)
The executive workflow uses LangChain LCEL for prompts, transport and structured JSON, and LangGraph for state, evidence verification and bounded conditional retries. Public fixture uses deterministic transport; live local Ollama requires separate validation. See [job demo guide](docs/JOB_DEMO.md). Candidate not released until CI and review pass.

## Engineering navigation
- [Recruiter demo with framework illustration](docs/JOB_DEMO.md)
- [Code index, dependency graphs and blast radius](docs/CODEINDEX.md)
- [High-level design](docs/HLD.md)
- [Offline agent execution harness and three-node proof](docs/agent-harness/README.md)
- [Main branch ruleset and import instructions](docs/engineering/RULESET_SETUP.md)
