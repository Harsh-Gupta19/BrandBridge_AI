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
- `creator-portal/` is the implementation guide for the creator's week-to-week screens (B10 → B16): home, opportunities, campaign detail, brand page, my profile, availability, knowledge.
- `discovery/` is the implementation guide for finding and inviting creators (E01 → E05): ranked list, why this creator, creators left out, creator profile, invite, and the approval step.
- `proposals/` is the implementation guide for proposals and the deal (C01 → C06, E06): apply, invitation, negotiation, accept, the proposal states and who can do what.
- `collaborations/` is the implementation guide for delivery and results (C07, C08, E07, E08): the workspace, delivered view, collaborations board and campaign results.
- `wall/` is the implementation guide for the Wall (F01 → F05): feed, open calls, new post, the brand's responses view and my activity.
- `shell-search-settings/` is the implementation guide for the signed-in shell (header, role switcher, menu per role) and search, notifications and settings (A04 → A07).
- `matching/` is the implementation guide for discovery stage 1: the eligibility rules and the creator representations (multilingual embeddings + language profiles), with SQL checks.
- `search/` explains local Docker global search, E5 indexing and actor-ID test scenarios.
- [`search/SUPABASE_HANDOVER.md`](search/SUPABASE_HANDOVER.md) documents representation schema changes and manual Supabase deployment SQL.
- `observability/` explains future monitoring and tracing decisions.
- `decisions/` contains Architecture Decision Records.
- `demo-scenario.md` describes the future target demo flow.
