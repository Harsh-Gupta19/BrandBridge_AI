"""The 11 nodes of the campaign-match graph (Build Manual F12), in the manual's order and names.

Each node is a plain function ``(state, deps) -> changes``: testable without LangGraph, and it
reaches the database only through ``deps`` (``WorkflowDeps``, implemented by the service), so the
ai layer imports no model or repository. The scoring nodes read the matching engine's stored
output and never recompute it, so the graph can never disagree with the screens.
"""

from __future__ import annotations

from typing import Any, Protocol

from app.ai.agents.state import CampaignMatchState, Candidate
from app.observability.steps import step


class WorkflowDeps(Protocol):
    top_n: int

    def campaign_brief(self, campaign_id: str) -> tuple[str | None, bool]:
        """(raw brief, requirements confirmed on D08)."""

    def ranking(self, campaign_id: str, top_n: int) -> tuple[list[Any], int]:
        """(top stored recommendation rows, excluded count); generated first when missing."""

    def shortlist(self, campaign_id: str, creator_ids: list[str]) -> list[Any]:
        """The shortlisted creators that have a stored match, as ranking rows."""

    def match_detail(self, campaign_id: str, creator_id: str) -> Any:
        """The brand's MatchDetail of one stored pair."""

    def explain(self, campaign_id: str, creator_id: str) -> dict[str, Any]:
        """PR 1's "Why this match?" for the brand."""

    # Optional (HPC P9 O2): ``explain_workers`` > 1 and ``explain_many(campaign_id,
    # creator_ids, workers)`` returning the same dicts as ``explain``, in order.

    def guideline_chunk_ids(self, campaign_id: str) -> list[str]:
        """Brand-document chunks for the campaign (empty when RAG is off or no documents)."""

    def draft_proposal(self, campaign_id: str, creator_id: str) -> str | None:
        """Save a DRAFT invitation with the AI draft; returns the proposal id (None: skipped)."""


def _feature(detail: Any, *needles: str) -> float | None:
    for side in ("brand", "creator"):
        for feature in detail.components.get(side) or []:
            name = str(feature.get("name", "")).lower() if isinstance(feature, dict) else ""
            if any(n in name for n in needles) and feature.get("value") is not None:
                return float(feature["value"])
    return None


def parse_campaign(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    brief, confirmed = deps.campaign_brief(state["campaign_id"])
    return {"raw_brief": brief, "confirmed_requirements": confirmed, "run_state": "running"}


def validate_requirements(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    # F6: only requirements the brand confirmed on D08 feed matching; never an LLM guess.
    if not state.get("confirmed_requirements"):
        return {"run_state": "needs_confirmation",
                "errors": [*state.get("errors", []), "requirements_not_confirmed"]}
    return {}


def search_creators(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    # E05: the brand's shortlist (from E01 / E02 / E04) is the candidate set; else the top N.
    if state.get("shortlist"):
        rows, excluded = deps.shortlist(state["campaign_id"], state["shortlist"]), 0
    else:
        rows, excluded = deps.ranking(state["campaign_id"], deps.top_n)
    candidates: list[Candidate] = [
        {"creator_id": str(r.creator_id), "creator_name": r.creator_name, "rank": r.rank,
         "status": r.status} for r in rows]
    return {"candidates": candidates, "excluded": excluded,
            "eligible_creator_ids": [c["creator_id"] for c in candidates
                                     if c["status"] == "eligible"]}


def load_cached_metrics(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    snapshot_ids: list[str] = []
    candidates, feature_version, model_version = [], None, None
    for candidate in state.get("candidates", []):
        detail = deps.match_detail(state["campaign_id"], candidate["creator_id"])
        snapshot_ids.extend(str(e.id) for e in detail.evidence)
        versions = detail.components.get("versions") or {}
        feature_version = feature_version or versions.get("feature")
        model_version = model_version or versions.get("model")
        candidates.append({**candidate, "match_score_id": str(detail.match_score_id)
                           if detail.match_score_id else None})
    return {"candidates": candidates, "snapshot_ids": snapshot_ids,
            "feature_version": feature_version, "model_version": model_version}


def calculate_ml_match(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    scores = {}
    for candidate in state.get("candidates", []):
        detail = deps.match_detail(state["campaign_id"], candidate["creator_id"])
        if detail.brand_side_score is not None:
            scores[candidate["creator_id"]] = float(detail.brand_side_score)
    return {"structured_scores": scores}


def calculate_semantic_similarity(state: CampaignMatchState,
                                  deps: WorkflowDeps) -> dict[str, Any]:
    scores = {}
    for candidate in state.get("candidates", []):
        detail = deps.match_detail(state["campaign_id"], candidate["creator_id"])
        value = _feature(detail, "semantic", "content_fit")
        if value is not None:
            scores[candidate["creator_id"]] = value
    return {"semantic_scores": scores}


def combine_reciprocal(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    creator_side, reciprocal = {}, {}
    for candidate in state.get("candidates", []):
        detail = deps.match_detail(state["campaign_id"], candidate["creator_id"])
        creator_side[candidate["creator_id"]] = float(detail.creator_side_score)
        reciprocal[candidate["creator_id"]] = float(detail.reciprocal_score)
    ordered = sorted(state.get("candidates", []),
                     key=lambda c: (c.get("rank") is None, c.get("rank") or 0))
    return {"creator_side_scores": creator_side, "reciprocal_scores": reciprocal,
            "candidates": ordered}


def generate_explanation(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    # One explain call per candidate; each is a profiler step (HPC P4). With
    # AI_PARALLEL_EXPLAIN_WORKERS > 1 (HPC P9 O2) and a deps that offers ``explain_many``, the
    # model calls overlap; the outputs and their order are the same.
    candidates = state.get("candidates", [])
    workers = getattr(deps, "explain_workers", 0) or 0
    if workers > 1 and len(candidates) > 1 and hasattr(deps, "explain_many"):
        ids = [c["creator_id"] for c in candidates]
        with step("graph.generate_explanation.parallel", workers=min(workers, len(ids)),
                  items=len(ids)):
            outs = deps.explain_many(state["campaign_id"], ids, workers)
        return {"explanation_objects": dict(zip(ids, outs, strict=True))}
    objects: dict[str, dict[str, Any]] = {}
    for i, c in enumerate(candidates):
        with step(f"graph.generate_explanation.item[{i}]", rank=c.get("rank")):
            objects[c["creator_id"]] = deps.explain(state["campaign_id"], c["creator_id"])
    return {"explanation_objects": objects}


def retrieve_brand_guidelines(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    return {"retrieved_chunk_ids": deps.guideline_chunk_ids(state["campaign_id"])}


def human_approval(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    """The brand's decision. On the first pass it is pending and the graph stops before
    generate_proposal_draft; a resume brings approved (with picked creators) or rejected."""
    decision = state.get("approval_status", "pending")
    if decision == "rejected":
        return {"run_state": "rejected"}
    if decision != "approved":
        return {"approval_status": "pending", "run_state": "waiting_for_approval"}
    offered = {c["creator_id"] for c in state.get("candidates", [])}
    picked = [c for c in state.get("selected_creator_ids", []) if c in offered]
    if not picked:
        return {"approval_status": "rejected", "run_state": "rejected",
                "errors": [*state.get("errors", []), "no_valid_selection"]}
    return {"selected_creator_ids": picked, "run_state": "approved"}


def generate_proposal_draft(state: CampaignMatchState, deps: WorkflowDeps) -> dict[str, Any]:
    ids = []
    for i, creator_id in enumerate(state.get("selected_creator_ids", [])):
        with step(f"graph.generate_proposal_draft.item[{i}]"):
            ids.append(deps.draft_proposal(state["campaign_id"], creator_id))
    return {"proposal_draft_id": [i for i in ids if i], "run_state": "completed"}


# The manual's order (F12); graph.py wires them.
ORDER = (parse_campaign, validate_requirements, search_creators, load_cached_metrics,
         calculate_ml_match, calculate_semantic_similarity, combine_reciprocal,
         generate_explanation, retrieve_brand_guidelines, human_approval,
         generate_proposal_draft)
