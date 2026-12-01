"""The campaign-match graph (Build Manual F12): the 11 nodes in order, a stop when requirements
are not confirmed, and the HUMAN_APPROVAL interrupt: ``interrupt_before=["generate_proposal_draft"]``.

The checkpointer is in memory and lives inside one request. A resume (the brand approves or
rejects) rebuilds the state from the database, writes it as the step before ``human_approval`` with
``update_state`` and continues, so a restart or another backend loses nothing. Every node
transition is reported to ``on_step`` (the service logs it to ai_execution_logs as MATCH_GRAPH).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.ai.agents import nodes
from app.ai.agents.nodes import WorkflowDeps
from app.ai.agents.state import CampaignMatchState
from app.observability.steps import step

StepHook = Callable[[str, CampaignMatchState, dict[str, Any]], None]
INTERRUPT_BEFORE = "generate_proposal_draft"


def _after_validation(state: CampaignMatchState) -> str:
    return END if state.get("run_state") == "needs_confirmation" else "search_creators"


def _after_approval(state: CampaignMatchState) -> str:
    # pending: the next node is the draft, and the graph stops before it (the interrupt).
    return END if state.get("approval_status") == "rejected" else INTERRUPT_BEFORE


def build_graph(deps: WorkflowDeps, on_step: StepHook | None = None):
    """Compile the graph with an in-memory checkpointer (one request)."""

    def wrap(fn):
        def run(state: CampaignMatchState) -> dict[str, Any]:
            # HPC profiler: each node is a step graph.<node> (a no-op when profiling is off)
            with step(f"graph.{fn.__name__}"):
                changes = fn(state, deps)
                if on_step is not None:
                    with step("graph.log_step"):  # the node's ai_execution_logs row
                        on_step(fn.__name__, state, changes)
            return changes

        run.__name__ = fn.__name__
        return run

    graph = StateGraph(CampaignMatchState)
    for fn in nodes.ORDER:
        graph.add_node(fn.__name__, wrap(fn))
    graph.add_edge(START, "parse_campaign")
    graph.add_edge("parse_campaign", "validate_requirements")
    graph.add_conditional_edges("validate_requirements", _after_validation,
                                ["search_creators", END])
    chain = ["search_creators", "load_cached_metrics", "calculate_ml_match",
             "calculate_semantic_similarity", "combine_reciprocal", "generate_explanation",
             "retrieve_brand_guidelines", "human_approval"]
    for first, second in zip(chain, chain[1:], strict=False):
        graph.add_edge(first, second)
    graph.add_conditional_edges("human_approval", _after_approval, [INTERRUPT_BEFORE, END])
    graph.add_edge(INTERRUPT_BEFORE, END)
    return graph.compile(checkpointer=InMemorySaver(), interrupt_before=[INTERRUPT_BEFORE])


def config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


def start(deps: WorkflowDeps, state: CampaignMatchState, on_step: StepHook | None = None):
    """Run from the brief to the approval stop (or an earlier end). Returns the state."""
    with step("graph.build"):  # compiled on every request
        graph = build_graph(deps, on_step)
    graph.invoke(state, config(state["request_id"]))
    return graph.get_state(config(state["request_id"])).values


def resume(deps: WorkflowDeps, state: CampaignMatchState, on_step: StepHook | None = None):
    """Continue a paused run from a state rebuilt from the database, with the brand's decision
    in ``approval_status`` / ``selected_creator_ids``. Returns the final state."""
    with step("graph.build"):
        graph = build_graph(deps, on_step)
    cfg = config(state["request_id"])
    graph.update_state(cfg, state, as_node="retrieve_brand_guidelines")
    graph.invoke(None, cfg)  # human_approval checks the decision
    snapshot = graph.get_state(cfg)
    if INTERRUPT_BEFORE in snapshot.next and snapshot.values.get("run_state") == "approved":
        graph.invoke(None, cfg)  # the approve request is the explicit resume past the interrupt
    return graph.get_state(cfg).values
