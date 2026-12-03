# Agents_365 Studio workbench

From a clean checkout with the project requirements installed:

```sh
python -m streamlit run studio_app.py --server.address 127.0.0.1
```

| Workflow | Input | What you get |
|---|---|---|
| Engineering review | A short, non-sensitive brief or the included coding fixture | A review packet and a verified run timeline. Switch on **Use LangGraph role routing** to use the actual Studio StateGraph under the same deterministic rules. |
| Meeting follow-up | One built-in fictional transcript | Verified draft minutes and a draft email. The real LangGraph workflow and the independent reference rubric must both pass before exports appear. |

The meeting path is a functional preview, not a transcript upload or a live
model feature. It cannot send email, schedule meetings, or write back to an
external application. No LangSmith trace is uploaded. The engineering review
accepts a brief but does not edit or release a real repository from this screen.
Both views keep their outputs separate in each browser session. Changes to
the engineering timeline reflect the SQLite role receipts, not an autonomous
background worker.

The portfolio [case study and CI instructions](PORTFOLIO_LANGGRAPH_LANGSMITH.md)
describe how both routes are evaluated. This workbench is local, not a
production deployment or multi-tenant service.

## Hand off an engineering review

After the engineering roles and their exact local receipts verify, the
**Build handoff** section shows the goal, scope constraints, acceptance
checklist, and what a human must decide next. **Download build handoff** exports
a structured JSON draft for a developer, with the packet digest and proposed
architecture, build and independent review notes.

A real brief has no approved repository, base commit or file list until a human
sets that scope separately. That brief's acceptance checks are explicitly
**not run**. The fictional invoice example reports its own fixture checks
separately; those checks cannot be counted as evidence for a real build. The
handoff is not an executable work order and cannot grant execution or release
authority. It is withheld when the reviewed packet does not match the exact
verified local receipts.
