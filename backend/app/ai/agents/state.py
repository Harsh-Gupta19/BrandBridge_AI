"""CampaignMatchState: the LangGraph state of one campaign-match run (Build Manual F12).

The field names are the manual's. The state lives only inside one request: everything a paused
run needs again (the campaign, its stored matches, the run's candidates and the brand's choice)
is in tables of the data dictionary (campaigns, match_scores, match_evidence, ai_execution_logs,
proposals), so a resume rebuilds the state from them. No text is logged from it.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

STATE_VERSION = "campaign_match_graph_v1"  # ai_execution_logs.state_version
WORKFLOW = "MATCH_GRAPH"  # ai_execution_logs.workflow_type (data dictionary)

RunState = Literal["running", "needs_confirmation", "waiting_for_approval", "approved",
                   "rejected", "completed", "failed"]
Approval = Literal["pending", "approved", "rejected"]


class Candidate(TypedDict, total=False):
    creator_id: str
    creator_name: str | None
    rank: int | None
    status: str  # eligible | review
    match_score_id: str | None


class CampaignMatchState(TypedDict, total=False):
    # who and what (manual fields)
    request_id: str  # the run id
    actor_user_id: str
    active_role: Literal["BRAND"]
    campaign_id: str
    raw_brief: str | None
    confirmed_requirements: bool
    # search and scores, read from the stored engine output
    eligible_creator_ids: list[str]
    excluded: int
    snapshot_ids: list[str]  # match_evidence ids behind the candidates
    feature_version: str | None
    model_version: str | None
    structured_scores: dict[str, float]  # Sb, the brand side
    semantic_scores: dict[str, float]
    creator_side_scores: dict[str, float]  # Sc
    reciprocal_scores: dict[str, float]  # Sr
    # language steps
    retrieved_chunk_ids: list[str]
    explanation_objects: dict[str, dict[str, Any]]  # creator id -> "Why this match?"
    # the human step: E05's shortlist (the creators the brand chose to invite) and the approval
    shortlist: list[str]
    selected_creator_ids: list[str]
    approval_status: Approval
    proposal_draft_id: list[str]  # one DRAFT proposal per picked creator
    errors: list[str]
    # not in the manual's list: the run's position and the candidates shown to the brand
    run_state: RunState
    candidates: list[Candidate]
