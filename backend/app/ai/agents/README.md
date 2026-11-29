# Agents

The LangGraph campaign-match flow (Build Manual F12). See `docs/architecture/langgraph-workflow.md`.

- `state.py`: `CampaignMatchState` (the manual's fields), `STATE_VERSION`, `WORKFLOW` (`MATCH_GRAPH`).
- `nodes.py`: the 11 nodes in the manual's order, each a plain function `(state, deps) -> changes`.
  They reach the database only through `WorkflowDeps`, implemented by
  `app/services/campaign_match_workflow.py`, so this package imports no model or repository.
- `graph.py`: `build_graph()`, `start()` and `resume()`; the HUMAN_APPROVAL interrupt
  (`interrupt_before=["generate_proposal_draft"]`) with an in-memory checkpointer per request.

Nodes coordinate; business rules stay in the services (matching, the PR 1 chains, proposals).
