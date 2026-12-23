# Studio module boundaries

This is an implementation map of the agreed design, not a new control plane.
The [high-level design](HLD.md) and approved requirements remain authoritative.

| Boundary | Owns | Must not own |
|---|---|---|
| Entry points | Local Streamlit views, CLI argument parsing, file download | Role decisions, capability grants, release approval |
| Studio control plane | Deterministic LangGraph routing, role contracts, verified run receipts, prerequisites and policy | Network credentials, package rendering or provider-specific behavior |
| Product services | Translate a product brief into existing Studio requirements and consume its verified plan | Bypassing policy or claiming planning is independent QA |
| Adapters / recipes | Bounded tools and one versioned implementation of a declared capability | Routing, authority changes, shared writable state |
| Evidence / evaluation | Candidate provenance, independent checks, layered memory and human-approved improvement | Silent fallback, unsupervised promotion, approval by absence |
| Distribution | Recoverable, manifest-bound outputs | Deploying, publishing, merging, or sending without separate authorization |

## Runnable package boundary

`studio_app.py` and the compatibility CLI call `orchestrator/studio_packages`.
The package does not create another scheduler or role registry:

- `workbench.py`: view and download only.
- `service.py`: validates the scoped brief, runs the existing 15-role LangGraph
  workflow and verifies its independent ledger before export.
- `archive.py`: writes the standalone ZIP and manifest.
- `recipes/`: fixed offline editor-owned runtime templates and portable tests.
  Exported recipe code depends only on the Python standard library.

The planning receipt records the exact brief's packet and role receipts. The
archive is a local artifact, not a staged repository edit. Builder, independent
QA and release approvals for real repository work stay on their existing path.
New product modules belong at the matching boundary; move adjacent legacy code
when it is touched rather than renaming the entire checkout and breaking tools.

The fixed `catalog.py` presents a versioned recipe to both entry points. The
selected recipe is included in the scoped requirements, control-plane receipt,
runtime contract and archive manifest. The writer does not select recipes or
grant capabilities. A new recipe supplies an offline runtime, example, and tests
without adding another workflow graph.

Release Review composes two already-versioned recipe modules, with their order
declared in the fixed catalog, planning requirements, build receipt, and
runtime contract. Its offline entry point sequences those skills for the
user-supplied candidate; it adds no scheduler, role registry, or release gate
authority. Both module files are covered by the ZIP manifest.
