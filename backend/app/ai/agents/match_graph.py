"""The LangGraph campaign-match workflow with a human-approval interrupt (Build Manual F12).

    load_campaign -> validate_requirements -> discover -> explain_shortlist
        -> retrieve_guidelines -> [HUMAN_APPROVAL interrupt] -> draft_proposals -> END

Every node is a small function over ``CampaignMatchState`` that calls one *tool*: a plain
callable injected by the service (``Tools``). The graph itself knows nothing about the
database, the encoder or the provider, so it is unit-tested with fakes and the layer rule
(app.ai never imports app.models / repositories / database) holds.

The interrupt is the point of the design: the graph stops before ``draft_proposals`` and
only continues when a person approves (``approved=True`` with the creators they picked).
Rejection ends the run without drafting. LangGraph is imported lazily inside ``build_graph``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict

STATE_VERSION = "match-state-v1"
APPROVAL_NODE = "draft_proposals"


class CampaignMatchState(TypedDict, total=False):
    run_id: str
    actor_user_id: str
    campaign_id: str
    campaign: dict[str, Any]  # title, objective, status, confirmed, brand_id
    errors: list[str]
    requirements_ok: bool
    shortlist: list[dict[str, Any]]  # creator_id, display_name, scores, rank
    pipeline: dict[str, Any]
    explanations: dict[str, str]  # creator_id -> text
    guidelines: list[dict[str, Any]]  # retrieved chunks (filename, page, text)
    approval: dict[str, Any]  # approved, selected_creator_ids, decided_by, note
    drafts: dict[str, str]  # creator_id -> proposal text
    status: str  # RUNNING | AWAITING_APPROVAL | DRAFTED | REJECTED | FAILED
    feature_version: str
    model_version: str


@dataclass(frozen=True)
class Tools:
    """What the nodes may call. Each is deterministic or already validated elsewhere."""

    load_campaign: Callable[[str], dict[str, Any]]
    discover: Callable[[str, int], dict[str, Any]]  # -> {"items": [...], "pipeline": {...}}
    explain: Callable[[str, str], str]  # (campaign_id, creator_id) -> text
    retrieve_guidelines: Callable[[str, str], list[dict[str, Any]]]  # (brand_id, query)
    draft_proposal: Callable[[dict[str, Any], dict[str, Any], list[dict[str, Any]]], str]
    top_k: int = 5


# ---- nodes --------------------------------------------------------------------------------


def load_campaign(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    campaign = tools.load_campaign(state["campaign_id"])
    return {"campaign": campaign, "status": "RUNNING", "errors": list(state.get("errors", []))}


def validate_requirements(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    campaign = state.get("campaign", {})
    errors = list(state.get("errors", []))
    if not campaign:
        errors.append("Campaign not found.")
    elif not campaign.get("confirmed"):
        errors.append("The brief has not been confirmed by a person.")
    elif campaign.get("status") not in {"PUBLISHED", "READY"}:
        errors.append(f"Campaign is {campaign.get('status')}, not open for matching.")
    ok = not errors
    return {"requirements_ok": ok, "errors": errors, "status": "RUNNING" if ok else "FAILED"}


def discover(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    result = tools.discover(state["campaign_id"], tools.top_k)
    items = result.get("items", [])
    return {
        "shortlist": items,
        "pipeline": result.get("pipeline", {}),
        "feature_version": result.get("pipeline", {}).get("feature_version", ""),
        "model_version": result.get("pipeline", {}).get("model_version", ""),
    }


def explain_shortlist(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    explanations: dict[str, str] = {}
    for item in state.get("shortlist", []):
        creator_id = str(item["creator_id"])
        try:
            explanations[creator_id] = tools.explain(state["campaign_id"], creator_id)
        except Exception as exc:  # noqa: BLE001 - one failed explanation must not stop the run
            explanations[creator_id] = f"(explanation unavailable: {exc})"
    return {"explanations": explanations}


def retrieve_guidelines(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    campaign = state.get("campaign", {})
    brand_id = str(campaign.get("brand_id", ""))
    query = f"{campaign.get('title', '')} creator guidelines deliverables disclosure"
    try:
        chunks = tools.retrieve_guidelines(brand_id, query) if brand_id else []
    except Exception:  # noqa: BLE001 - guidelines are optional context
        chunks = []
    return {"guidelines": chunks, "status": "AWAITING_APPROVAL"}


def draft_proposals(state: CampaignMatchState, tools: Tools) -> CampaignMatchState:
    approval = state.get("approval") or {}
    if not approval.get("approved"):
        return {"drafts": {}, "status": "REJECTED"}
    selected = {str(c) for c in approval.get("selected_creator_ids", [])}
    drafts: dict[str, str] = {}
    for item in state.get("shortlist", []):
        creator_id = str(item["creator_id"])
        if selected and creator_id not in selected:
            continue
        drafts[creator_id] = tools.draft_proposal(
            state.get("campaign", {}), item, state.get("guidelines", [])
        )
    return {"drafts": drafts, "status": "DRAFTED"}


def _route_after_validation(state: CampaignMatchState) -> str:
    return "discover" if state.get("requirements_ok") else "__end__"


# ---- graph ---------------------------------------------------------------------------------


def build_graph(tools: Tools, *, checkpointer: Any | None = None):
    """A compiled LangGraph that interrupts before ``draft_proposals``."""
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(CampaignMatchState)
    graph.add_node("load_campaign", lambda s: load_campaign(s, tools))
    graph.add_node("validate_requirements", lambda s: validate_requirements(s, tools))
    graph.add_node("discover", lambda s: discover(s, tools))
    graph.add_node("explain_shortlist", lambda s: explain_shortlist(s, tools))
    graph.add_node("retrieve_guidelines", lambda s: retrieve_guidelines(s, tools))
    graph.add_node(APPROVAL_NODE, lambda s: draft_proposals(s, tools))
    graph.add_edge(START, "load_campaign")
    graph.add_edge("load_campaign", "validate_requirements")
    graph.add_conditional_edges(
        "validate_requirements", _route_after_validation, {"discover": "discover", "__end__": END}
    )
    graph.add_edge("discover", "explain_shortlist")
    graph.add_edge("explain_shortlist", "retrieve_guidelines")
    graph.add_edge("retrieve_guidelines", APPROVAL_NODE)
    graph.add_edge(APPROVAL_NODE, END)
    if checkpointer is None:
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer, interrupt_before=[APPROVAL_NODE])


def run_until_approval(graph, state: CampaignMatchState, thread_id: str) -> CampaignMatchState:
    config = {"configurable": {"thread_id": thread_id}}
    graph.invoke(state, config)
    return graph.get_state(config).values


def resume_with_decision(graph, thread_id: str, approval: dict[str, Any]) -> CampaignMatchState:
    config = {"configurable": {"thread_id": thread_id}}
    graph.update_state(config, {"approval": approval})
    graph.invoke(None, config)
    return graph.get_state(config).values


def template_proposal(
    campaign: dict[str, Any], item: dict[str, Any], guidelines: list[dict[str, Any]]
) -> str:
    """The deterministic draft used when no provider is configured (and the fallback)."""
    name = item.get("display_name") or "there"
    title = campaign.get("title", "our campaign")
    deliverables = ", ".join(campaign.get("content_types", [])) or "the deliverables in the brief"
    cap = campaign.get("max_rate_inr")
    pay = f" The budget is up to ₹{int(cap):,} per creator." if cap else ""
    rule = ""
    for g in guidelines[:1]:
        text = str(g.get("text", "")).strip()
        if text:
            excerpt = text if len(text) <= 160 else text[:160].rsplit(" ", 1)[0] + "…"
            rule = f" Please note from our guidelines: “{excerpt}”"
    return (
        f"Hi {name}, we would like to invite you to {title}. Your recent content fits what we "
        f"are looking for, and we would love {deliverables} from you.{pay}{rule} "
        "Reply here if you are interested and we will confirm the details."
    )
