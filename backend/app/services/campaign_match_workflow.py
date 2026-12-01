"""The campaign-match workflow (Build Manual F12) around the LangGraph graph (app/ai/agents).

- ``start``: the campaign's brand runs the graph from the brief to the HUMAN_APPROVAL stop: the
  top N stored matches with their "Why this match?". Unconfirmed requirements end the run with
  ``needs_confirmation`` (the brand confirms on D08 first, F6).
- ``approve`` / ``reject``: the brand's decision resumes the run. Approve saves one DRAFT proposal
  per picked creator (``initiated_by`` BRAND, ``match_score_id``, ``ai_assisted``, the PR 1 draft
  as the message, version 1 in proposal_versions). Nothing is submitted or sent (principle 5).
- ``get``: where a run stands.

No table of its own: every step is an ai_execution_logs row (workflow_type MATCH_GRAPH,
state_version, details with the run id, node, state and ids only), and a resume rebuilds the
state from those rows and the stored matches. Only the run's brand can see or move it (404).
The service owns the transaction; the graph and its nodes never commit.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.ai.agents import graph as match_graph
from app.ai.agents.state import STATE_VERSION, WORKFLOW, CampaignMatchState
from app.core.config import settings
from app.models.ai_execution_log import AIExecutionLog
from app.models.enums import InitiatedBy
from app.models.user import User
from app.observability.steps import current_trace_id, step, timed_step
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.proposal_repo import ProposalRepository
from app.schemas.ai_workflow import CampaignMatchRunOut, RunCandidate, RunDraft
from app.schemas.proposal import InvitationIn
from app.services.discovery import DiscoveryNotFound, DiscoveryService
from app.services.invitation import InvitationError, InvitationService, card_total
from app.services.match_explanation import MatchExplanationService
from app.services.proposal_draft import ProposalDraftService


class WorkflowNotFound(Exception):
    """No such run or campaign for this brand."""


class WorkflowConflict(Exception):
    """The run is not waiting for approval."""


# Where a run stands, from the states its log rows carry. Rows written in one request share
# created_at (the transaction's now()), so their order is not used: the furthest state wins.
STATE_ORDER = ("running", "waiting_for_approval", "approved", "needs_confirmation", "rejected",
               "completed", "failed")


def run_state(rows: list[AIExecutionLog]) -> str:
    seen = {(r.details or {}).get("state") for r in rows}
    return max((s for s in seen if s in STATE_ORDER), key=STATE_ORDER.index, default="running")


class _Deps:
    """WorkflowDeps for one request: the services the nodes call, details memoised."""

    def __init__(self, service: CampaignMatchWorkflow, actor: User) -> None:
        self._s, self._actor, self._details = service, actor, {}
        self.top_n = settings.ai_workflow_top_n
        self.explain_workers = settings.ai_parallel_explain_workers  # HPC P9 O2

    def campaign_brief(self, campaign_id: str) -> tuple[str | None, bool]:
        campaign = self._s.campaigns.get(UUID(campaign_id))
        requirements = self._s.campaigns.get_requirements(UUID(campaign_id))
        confirmed = bool(requirements is not None and requirements.confirmed_at is not None)
        return (campaign.raw_brief if campaign else None), confirmed

    def ranking(self, campaign_id: str, top_n: int) -> tuple[list[Any], int]:
        page = self._s.discovery.recommendations(UUID(campaign_id), self._actor, limit=top_n)
        if not page.items and "not_generated" in page.staleness.reasons:
            self._s.discovery.generate_for_campaign(UUID(campaign_id), self._actor)
            page = self._s.discovery.recommendations(UUID(campaign_id), self._actor, limit=top_n)
        return list(page.items), int(page.totals.get("excluded", 0))

    def match_detail(self, campaign_id: str, creator_id: str):
        key = (campaign_id, creator_id)
        if key not in self._details:
            self._details[key] = self._s.discovery.match_detail(
                UUID(campaign_id), UUID(creator_id), self._actor)
        return self._details[key]

    def explain(self, campaign_id: str, creator_id: str) -> dict[str, Any]:
        out = self._s.explanations.explain(UUID(campaign_id), UUID(creator_id), self._actor,
                                           correlation_id=self._s.correlation_id)
        return out.model_dump(mode="json")

    def explain_many(self, campaign_id: str, creator_ids: list[str],
                     workers: int) -> list[dict[str, Any]]:
        """``explain`` for each creator, model calls overlapped (HPC P9 O2)."""
        outs = self._s.explanations.explain_many(
            UUID(campaign_id), [UUID(c) for c in creator_ids], self._actor, workers=workers,
            correlation_id=self._s.correlation_id, step_name="graph.generate_explanation.item")
        return [out.model_dump(mode="json") for out in outs]

    def guideline_chunk_ids(self, campaign_id: str) -> list[str]:
        if not settings.rag_enabled:
            return []
        try:
            from app.ai.rag.scope import BrandScope
            from app.services.knowledge import default_encoder
            from app.services.retrieval import Retriever

            campaign = self._s.campaigns.get(UUID(campaign_id))
            result = Retriever(self._s.db, default_encoder()).search(
                f"content guidelines for {campaign.title}", BrandScope(campaign.brand_profile_id),
                k=settings.ai_guideline_chunks)
            return [str(c.chunk_id) for c in result.chunks]
        except Exception:  # retrieval is optional for the flow
            return []

    def shortlist(self, campaign_id: str, creator_ids: list[str]) -> list[Any]:
        rows = []
        for creator_id in creator_ids:
            try:
                detail = self.match_detail(campaign_id, creator_id)
            except DiscoveryNotFound:  # no stored match: not invitable (E05 says so)
                continue
            rows.append(SimpleNamespace(creator_id=creator_id, creator_name=detail.creator_name,
                                        rank=detail.rank, status=detail.status))
        return rows

    def draft_proposal(self, campaign_id: str, creator_id: str) -> str | None:
        """The AI draft (LangChain proposal_draft_v1) saved as E05's DRAFT invitation through
        InvitationService, the same path as E05's Save as draft. A creator with an open proposal
        or the brand's own saved draft is left as it is."""
        cid, kid = UUID(campaign_id), UUID(creator_id)
        if self._s.proposals.open_for_pairs(cid, [kid]):
            return None
        existing = self._s.proposals.drafts_for_pairs(cid, [kid], InitiatedBy.BRAND).get(kid)
        if existing is not None:
            return str(existing.id)
        detail = self.match_detail(campaign_id, creator_id)
        draft = self._s.drafts.draft(self._actor, cid, kid, correlation_id=self._s.correlation_id)
        amount = card_total(detail.terms.price_lines if detail.terms else [],
                            (detail.components.get("price") or {}).get("ask"))
        try:
            out = self._s.invitations.send(self._actor, cid, InvitationIn(
                creator_id=kid, amount=amount or None, message=draft.message, status="DRAFT",
                ai_draft_run_id=draft.run_id))
        except InvitationError:
            return None
        return str(out.proposal_id)


class CampaignMatchWorkflow:
    def __init__(self, db: Session, *, discovery: Any = None, explanations: Any = None,
                 drafts: Any = None) -> None:
        self.db = db
        self.discovery = discovery or DiscoveryService(db)
        self.explanations = explanations or MatchExplanationService(db, discovery=self.discovery)
        self.drafts = drafts or ProposalDraftService(db, discovery=self.discovery)
        self.invitations = InvitationService(db, discovery=self.discovery)
        self.campaigns = CampaignRepository(db)
        self.brands = BrandRepository(db)
        self.proposals = ProposalRepository(db)
        self.logs = AILogRepository(db)
        self.correlation_id: str | None = None

    # ---- public ------------------------------------------------------------------------

    @timed_step("graph.start")
    def start(self, actor: User, campaign_id: UUID, *, creator_ids: list[UUID] | None = None,
              correlation_id: str | None = None) -> CampaignMatchRunOut:
        """Run to the approval stop. With ``creator_ids`` (E05's shortlist) those creators are
        the candidates; without, the campaign's top N stored matches."""
        self.correlation_id = correlation_id
        with step("graph.own_campaign"):
            self._own_campaign(actor, campaign_id)
        run_id = str(uuid4())
        state: CampaignMatchState = {
            "request_id": run_id, "actor_user_id": str(actor.id), "active_role": "BRAND",
            "campaign_id": str(campaign_id), "approval_status": "pending", "errors": [],
            "shortlist": [str(c) for c in dict.fromkeys(creator_ids or [])]}
        try:
            final = match_graph.start(_Deps(self, actor), state, self._on_step(actor))
        except Exception:
            self.db.rollback()
            self._log_failure(actor, campaign_id, run_id)
            raise
        with step("graph.commit"):
            self.db.commit()
        return self._out(run_id, final)

    def approve(self, actor: User, run_id: UUID, creator_ids: list[UUID], *,
                correlation_id: str | None = None) -> CampaignMatchRunOut:
        return self._resume(actor, run_id, "approved", [str(c) for c in creator_ids],
                            correlation_id)

    def reject(self, actor: User, run_id: UUID, *,
               correlation_id: str | None = None) -> CampaignMatchRunOut:
        return self._resume(actor, run_id, "rejected", [], correlation_id)

    def get(self, actor: User, run_id: UUID) -> CampaignMatchRunOut:
        rows = self._run_rows(actor, run_id)
        candidates = next((r.details.get("candidates") for r in rows
                           if (r.details or {}).get("candidates")), [])
        proposals = next((r.details.get("proposals") for r in rows
                          if (r.details or {}).get("proposals")), [])
        return CampaignMatchRunOut(
            run_id=run_id, campaign_id=rows[0].subject_id, state=run_state(rows),
            candidates=[RunCandidate(creator_id=UUID(c)) for c in candidates],
            drafts=[RunDraft(proposal_id=UUID(p)) for p in proposals])

    # ---- internals ---------------------------------------------------------------------

    def _own_campaign(self, actor: User, campaign_id: UUID) -> None:
        campaign = self.campaigns.get(campaign_id)
        brand = self.brands.get_by_user(actor.id)
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise WorkflowNotFound("Campaign not found.")

    def _run_rows(self, actor: User, run_id: UUID) -> list[AIExecutionLog]:
        rows = self.logs.run_rows(run_id, WORKFLOW)
        if not rows or rows[0].actor_user_id != actor.id:
            raise WorkflowNotFound("Run not found.")
        return rows

    @timed_step("graph.resume")
    def _resume(self, actor: User, run_id: UUID, decision: str, picked: list[str],
                correlation_id: str | None) -> CampaignMatchRunOut:
        self.correlation_id = correlation_id
        rows = self._run_rows(actor, run_id)
        if run_state(rows) != "waiting_for_approval":
            raise WorkflowConflict("This run is not waiting for approval.")
        campaign_id = rows[0].subject_id
        self._own_campaign(actor, campaign_id)
        candidates = next((r.details.get("candidates") for r in rows
                           if (r.details or {}).get("candidates")), [])
        state: CampaignMatchState = {
            "request_id": str(run_id), "actor_user_id": str(actor.id), "active_role": "BRAND",
            "campaign_id": str(campaign_id), "confirmed_requirements": True,
            "candidates": [{"creator_id": c} for c in candidates],
            "approval_status": decision, "selected_creator_ids": picked, "errors": []}
        try:
            final = match_graph.resume(_Deps(self, actor), state, self._on_step(actor))
        except Exception:
            self.db.rollback()
            self._log_failure(actor, campaign_id, str(run_id))
            raise
        with step("graph.commit"):
            self.db.commit()
        return self._out(str(run_id), final)

    def _on_step(self, actor: User):
        def log(node: str, state: CampaignMatchState, changes: dict[str, Any]) -> None:
            merged = {**state, **changes}
            details: dict[str, Any] = {"run_id": merged["request_id"], "node": node,
                                       "state": merged.get("run_state", "running"),
                                       "trace_id": current_trace_id()}  # HPC; None when off
            if node in ("search_creators", "combine_reciprocal"):
                details["candidates"] = [c["creator_id"] for c in merged.get("candidates", [])]
            if node == "human_approval" and merged.get("selected_creator_ids"):
                details["selected"] = merged["selected_creator_ids"]
            if node == "generate_proposal_draft":
                details["proposals"] = merged.get("proposal_draft_id", [])
            self.logs.add(AIExecutionLog(
                workflow_type=WORKFLOW, state_version=STATE_VERSION, subject_type="campaign",
                subject_id=UUID(merged["campaign_id"]), actor_user_id=actor.id,
                status="OK", correlation_id=self.correlation_id, details=details,
                latency_ms=0))

        return log

    def _log_failure(self, actor: User, campaign_id: UUID, run_id: str) -> None:
        self.logs.add(AIExecutionLog(
            workflow_type=WORKFLOW, state_version=STATE_VERSION, subject_type="campaign",
            subject_id=campaign_id, actor_user_id=actor.id, status="FAILED",
            error_category="workflow_error", correlation_id=self.correlation_id,
            details={"run_id": run_id, "state": "failed"}))
        self.db.commit()

    def _out(self, run_id: str, final: CampaignMatchState) -> CampaignMatchRunOut:
        explanations = final.get("explanation_objects", {})
        candidates = []
        for c in final.get("candidates", []):
            cid = c["creator_id"]
            candidates.append(RunCandidate(
                creator_id=UUID(cid), creator_name=c.get("creator_name"), rank=c.get("rank"),
                status=c.get("status"),
                brand_side_score=final.get("structured_scores", {}).get(cid),
                creator_side_score=final.get("creator_side_scores", {}).get(cid),
                reciprocal_score=final.get("reciprocal_scores", {}).get(cid),
                explanation=explanations.get(cid)))
        return CampaignMatchRunOut(
            run_id=UUID(run_id), campaign_id=UUID(final["campaign_id"]),
            state=final.get("run_state", "running"), candidates=candidates,
            drafts=[RunDraft(proposal_id=UUID(p)) for p in final.get("proposal_draft_id", [])],
            errors=list(final.get("errors", [])))



