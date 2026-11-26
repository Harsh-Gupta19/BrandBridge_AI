# 006 - LangGraph Orchestration

## Status

Accepted

## Context

Future workflows may require multiple steps: parsing, validation, retrieval, scoring, explanation, approval, and proposal generation.

## Decision

Use LangGraph for future agentic workflow orchestration.

## Alternatives Considered

- One large imperative service method
- Prompt chaining without explicit graph state
- Fully autonomous agents without human approval

## Consequences

Workflows can be represented as explicit, testable nodes. Important actions must include human approval steps.

## Implementation (26 Nov 2026)

Built as `backend/app/ai/agents` (graph, 11 nodes, state) and `app/services/campaign_match_workflow.py`,
behind `AI_WORKFLOW_ENABLED`; see `docs/architecture/langgraph-workflow.md`. No new table: a run is
its `ai_execution_logs` rows (`MATCH_GRAPH`, `state_version`) and approval writes `DRAFT` proposals,
so the checkpointer stays in memory for one request and a resume rebuilds the state from the database.
