"""The campaign-match workflow service (F12): wires the LangGraph graph to real tools, runs it
to the human-approval interrupt, resumes it with the brand's decision, and logs every run.

    start(user, campaign_id)            -> run awaiting approval (shortlist + explanations)
    decide(user, run_id, approved, ids) -> drafts (approved) or REJECTED
    get(user, run_id)                   -> the run as it stands

State lives in the graph's checkpointer (in-process MemorySaver, keyed by run id) and the
run's summary in ai_execution_logs (workflow MATCH_WORKFLOW, state_version, status). A run
survives for the life of the API process; a database-backed checkpointer is the follow-up.
Drafts are stored on the score rows (components["proposal_draft"]) until the proposals
module turns them into proposal rows. No commercial action is ever taken here.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.agents.match_graph import (
    STATE_VERSION,
    CampaignMatchState,
    Tools,
    build_graph,
    resume_with_decision,
    run_until_approval,
    template_proposal,
)
from app.ai.llm.provider import LLMError, get_provider
from app.models.ai_execution_log import AIExecutionLog
from app.models.user import User
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.brand_repo import BRAND_OWNER, BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.match_repo import MatchRepository
from app.services.discovery import DiscoveryService
from app.services.explanation import ExplanationService
from app.services.knowledge import KnowledgeService

logger = logging.getLogger(__name__)

WORKFLOW = "MATCH_WORKFLOW"
PROMPT_VERSION = "proposal-draft-v1"
_RUNS: dict[
    str, dict[str, Any]
] = {}  # run_id -> {"graph": ..., "campaign_id": ..., "user_id": ...}
_CHECKPOINTER: Any | None = None


class WorkflowError(Exception):
    pass


class WorkflowForbiddenError(WorkflowError):
    pass


@dataclass
class RunOut:
    run_id: str
    status: str
    campaign_id: UUID
    shortlist: list[dict[str, Any]]
    explanations: dict[str, str]
    guidelines: list[dict[str, Any]]
    drafts: dict[str, str]
    errors: list[str]
    state_version: str
    feature_version: str
    model_version: str


def _checkpointer():
    global _CHECKPOINTER  # noqa: PLW0603 - one in-process saver for every run
    if _CHECKPOINTER is None:
        from langgraph.checkpoint.memory import MemorySaver

        _CHECKPOINTER = MemorySaver()
    return _CHECKPOINTER


class MatchWorkflowService:
    def __init__(self, db: Session, *, top_k: int = 5) -> None:
        self._db = db
        self._top_k = top_k
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._matches = MatchRepository(db)
        self._logs = AILogRepository(db)
        self._provider = get_provider()

    # ---- tools (closures over the services) ------------------------------------------

    def _tools(self, user: User) -> Tools:
        discovery = DiscoveryService(self._db)
        explanations = ExplanationService(self._db)
        knowledge = KnowledgeService(self._db, use_configured_provider=False)

        def load_campaign(campaign_id: str) -> dict[str, Any]:
            campaign = self._campaigns.get(UUID(campaign_id))
            if campaign is None:
                return {}
            requirements = self._campaigns.get_requirements(campaign.id)
            return {
                "id": str(campaign.id),
                "title": campaign.title,
                "objective": campaign.objective,
                "status": str(getattr(campaign.status, "value", campaign.status)),
                "confirmed": bool(campaign.confirmed_at),
                "brand_id": str(campaign.brand_profile_id),
                "content_types": list(requirements.content_types or []) if requirements else [],
                "max_rate_inr": float(requirements.max_rate_inr)
                if requirements and requirements.max_rate_inr
                else None,
            }

        def discover(campaign_id: str, top_k: int) -> dict[str, Any]:
            out = discovery.generate_for_campaign(UUID(campaign_id), top_k=top_k, user=user)
            return {
                "items": [
                    {
                        "creator_id": str(i.creator.id),
                        "display_name": i.creator.display_name,
                        "rank": i.rank,
                        "reciprocal": i.scores.reciprocal,
                        "brand_side": i.scores.brand_side,
                        "creator_side": i.scores.creator_side,
                        "eligibility_status": i.eligibility_status,
                        "match_score_id": str(i.match_score_id),
                    }
                    for i in out.items
                ],
                "pipeline": out.pipeline.model_dump(),
            }

        def explain(campaign_id: str, creator_id: str) -> str:
            return explanations.for_brand(user, UUID(campaign_id), UUID(creator_id)).text

        def retrieve_guidelines(brand_id: str, query: str) -> list[dict[str, Any]]:
            try:
                hits = knowledge._retrieve(query, BRAND_OWNER, UUID(brand_id), 3)  # noqa: SLF001
            except Exception:  # noqa: BLE001 - no encoder or no documents: no context
                self._db.rollback()
                return []
            return [
                {
                    "filename": h.filename,
                    "page": h.page,
                    "text": h.text,
                    "similarity": round(h.similarity, 3),
                }
                for h in hits
            ]

        def draft_proposal(
            campaign: dict[str, Any], item: dict[str, Any], guidelines: list[dict[str, Any]]
        ) -> str:
            text = template_proposal(campaign, item, guidelines)
            if self._provider is None:
                return text
            system = (
                "You draft a short, warm invitation from a brand to a creator for a sponsored "
                "campaign. Use only the facts given; do not invent prices, dates or rules. "
                "Four sentences at most, no subject line."
            )
            facts = (
                f"Campaign: {campaign.get('title')}\nCreator: {item.get('display_name')}\n"
                f"Deliverables: {', '.join(campaign.get('content_types', [])) or 'see brief'}\n"
                f"Budget cap per creator: {campaign.get('max_rate_inr') or 'not stated'}\n"
                + ("Guideline excerpt: " + guidelines[0]["text"][:300] if guidelines else "")
            )
            try:
                result = self._provider.complete(system, facts, max_tokens=220)
                return result.text or text
            except LLMError:
                return text

        return Tools(
            load_campaign=load_campaign,
            discover=discover,
            explain=explain,
            retrieve_guidelines=retrieve_guidelines,
            draft_proposal=draft_proposal,
            top_k=self._top_k,
        )

    # ---- runs ------------------------------------------------------------------------

    def start(self, user: User, campaign_id: UUID) -> RunOut:
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get_by_user(user.id)
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise WorkflowForbiddenError("This is not your campaign.")
        run_id = uuid.uuid4().hex
        graph = build_graph(self._tools(user), checkpointer=_checkpointer())
        started = datetime.now(UTC)
        state: CampaignMatchState = {
            "run_id": run_id,
            "actor_user_id": str(user.id),
            "campaign_id": str(campaign_id),
            "errors": [],
            "status": "RUNNING",
        }
        values = run_until_approval(graph, state, run_id)
        _RUNS[run_id] = {"graph": graph, "campaign_id": campaign_id, "user_id": user.id}
        self._log(
            run_id,
            campaign_id,
            user,
            values.get("status", "FAILED"),
            started,
            error=(values.get("errors") or [None])[0],
        )
        return self._present(run_id, campaign_id, values)

    def decide(
        self,
        user: User,
        run_id: str,
        *,
        approved: bool,
        creator_ids: list[UUID],
        note: str | None = None,
    ) -> RunOut:
        run = _RUNS.get(run_id)
        if run is None:
            raise WorkflowError("Run not found (runs live for the life of the API process).")
        if run["user_id"] != user.id:
            raise WorkflowForbiddenError("This is not your run.")
        started = datetime.now(UTC)
        values = resume_with_decision(
            run["graph"],
            run_id,
            {
                "approved": approved,
                "selected_creator_ids": [str(c) for c in creator_ids],
                "decided_by": str(user.id),
                "decided_at": started.isoformat(),
                "note": note,
            },
        )
        if approved:
            for creator_id, draft in (values.get("drafts") or {}).items():
                for row in self._matches.pair_scores(run["campaign_id"], UUID(creator_id)):
                    if row.direction == "BRAND_TO_CREATOR":
                        row.components = {
                            **(row.components or {}),
                            "proposal_draft": {
                                "text": draft,
                                "run_id": run_id,
                                "prompt_version": PROMPT_VERSION,
                                "created_at": started.isoformat(),
                            },
                        }
        self._log(run_id, run["campaign_id"], user, values.get("status", "FAILED"), started)
        return self._present(run_id, run["campaign_id"], values)

    def get(self, user: User, run_id: str) -> RunOut:
        run = _RUNS.get(run_id)
        if run is None:
            raise WorkflowError("Run not found (runs live for the life of the API process).")
        if run["user_id"] != user.id:
            raise WorkflowForbiddenError("This is not your run.")
        values = run["graph"].get_state({"configurable": {"thread_id": run_id}}).values
        return self._present(run_id, run["campaign_id"], values)

    def _log(
        self,
        run_id: str,
        campaign_id: UUID,
        user: User,
        status: str,
        started: datetime,
        error: str | None = None,
    ) -> None:
        self._logs.add(
            AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type="CAMPAIGN",
                subject_id=campaign_id,
                actor_user_id=user.id,
                provider=self._provider.name if self._provider else None,
                model=self._provider.model if self._provider else None,
                prompt_version=PROMPT_VERSION,
                state_version=STATE_VERSION,
                latency_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
                status=status[:16],
                error_category=(error or "")[:40] or None,
                correlation_id=run_id,
            )
        )
        self._db.commit()

    @staticmethod
    def _present(run_id: str, campaign_id: UUID, values: CampaignMatchState) -> RunOut:
        return RunOut(
            run_id=run_id,
            status=values.get("status", "FAILED"),
            campaign_id=campaign_id,
            shortlist=list(values.get("shortlist", [])),
            explanations=dict(values.get("explanations", {})),
            guidelines=list(values.get("guidelines", [])),
            drafts=dict(values.get("drafts", {})),
            errors=list(values.get("errors", [])),
            state_version=STATE_VERSION,
            feature_version=values.get("feature_version", ""),
            model_version=values.get("model_version", ""),
        )
