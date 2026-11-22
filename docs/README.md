# Documentation Index

This folder explains how BrandBridge AI is organized and how future features should be added.

Start here if you are new:

1. `README.md` at the repository root for the product overview.
2. `docs/project-structure.md` for a folder-by-folder guide.
3. `backend/README.md` if you are working on FastAPI, database, AI, ML, or integrations.
4. `frontend/README.md` if you are working on React screens.
5. `docs/architecture/ai-agent-workflow.md` if you are working on LangChain, LangGraph, RAG, or agents.

Important docs:

- `architecture/technical-implementation-guide.md` provides an end-to-end technical guide, tech stack breakdown, and phased execution plan.
- `architecture/` explains system design and future workflows.
- `api/` explains backend API conventions.
- `ml/` explains the recommendation model roadmap.
- `rag/` explains retrieval-augmented generation planning.
- `integrations/` explains external integrations such as MCP and social APIs.
- `creator-setup/` is the implementation guide for creator setup (A03 → B09).
- `brand-setup/` is the implementation guide for brand setup and campaigns (D01 → D09), updated as each phase lands.
- `matching/` is the implementation guide for discovery stage 1: the eligibility rules, with SQL checks.
- `search/` explains local Docker global search, E5 indexing and actor-ID test scenarios.
- [`search/SUPABASE_HANDOVER.md`](search/SUPABASE_HANDOVER.md) documents representation schema changes and manual Supabase deployment SQL.
- `content_intelligence/` covers the content models' storage, worker, summaries and clusters (migration `0015_content_intelligence`):
  - [`content_intelligence/README.md`](content_intelligence/README.md): what it does, settings keys, commands;
  - [`content_intelligence/ARCHITECTURE.md`](content_intelligence/ARCHITECTURE.md): data flow, tables, rules, encoder, clusters, scoring, open items;
  - [`content_intelligence/RUNBOOK.md`](content_intelligence/RUNBOOK.md): model releases, environments, the next stages, rollback and prune;
  - [`content_intelligence/TEST_REPORT.md`](content_intelligence/TEST_REPORT.md): commands, counts and the end-to-end run;
  - [`content_intelligence/PORTING_FROM_MOHIT_BRANCH.md`](content_intelligence/PORTING_FROM_MOHIT_BRANCH.md): what was taken from Mohit's branch and what was not.
- [`ml/content-models.md`](ml/content-models.md) describes the three content models (Output01, Output02, Output03).
- [`ml/creator-splits.md`](ml/creator-splits.md) explains the frozen creator train / validation / test split (`creator_profiles.ml_split`).
- [`matching/content-clusters-and-reciprocal-scoring.md`](matching/content-clusters-and-reciprocal-scoring.md) explains clusters and reciprocal scoring: built and still to build.
- [`taxonomy_audit/`](taxonomy_audit/README.md) holds the taxonomy audit and the crosswalk the Output01 → app category mapping comes from.
- `observability/` explains future monitoring and tracing decisions.
- `decisions/` contains Architecture Decision Records (latest: [008 lean content intelligence storage](decisions/008-lean-content-intelligence-storage.md)).
- `demo-scenario.md` describes the future target demo flow.
