"""The campaign-match workflow on PostgreSQL at head with the real repositories (fake matching
reads and fake chains): MATCH_GRAPH log rows per node, approve writes DRAFT proposals with a
version 1 and nothing else, a second approve is refused, another brand cannot see the run, and
regenerating the matches keeps the drafts (their match link is cleared).

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models.ai_execution_log import AIExecutionLog
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import CampaignStatus, ContentType, Platform
from app.models.rate_card_item import RateCardItem
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.match_repo import MatchRepository
from app.schemas.ai import MatchExplanationOut, ProposalDraftOut
from app.schemas.discovery import PriceLine
from app.services.campaign_match_workflow import (
    CampaignMatchWorkflow,
    WorkflowConflict,
    WorkflowNotFound,
)
from tests.integration import test_ai_chains_pg as pair_setup
from tests.integration import test_content_intelligence_cli_pg as base

engine = base.engine
db = base.db
count = base.count


class FakeDiscovery:
    def __init__(self, detail):
        self.detail = detail

    def recommendations(self, campaign_id, actor, limit=20):
        row = SimpleNamespace(creator_id=self.detail.creator_id, creator_name="Kabita", rank=1,
                              status="eligible")
        return SimpleNamespace(items=[row], totals={"excluded": 4},
                               staleness=SimpleNamespace(reasons=[]))

    def match_detail(self, campaign_id, creator_id, actor):
        if creator_id != self.detail.creator_id:
            raise AssertionError("unexpected creator")
        return self.detail


class FakeExplanations:
    def explain(self, campaign_id, creator_id, actor, *, correlation_id=None):
        return MatchExplanationOut(summary="A 72 % match.", source="ai",
                                   prompt_version="explain_match_v1")


class FakeDrafts:
    """The chain's answer and its PROPOSAL_DRAFT log row (InvitationService checks the run)."""

    def __init__(self, db):
        self.db = db

    def draft(self, actor, campaign_id, creator_id, *, correlation_id=None):
        row = AILogRepository(self.db).add(AIExecutionLog(
            workflow_type="PROPOSAL_DRAFT", status="OK", prompt_version="proposal_draft_v1",
            actor_user_id=actor.id, subject_type="campaign", subject_id=campaign_id, details={}))
        return ProposalDraftOut(sender="brand", subject="Invite", message="Hi Kabita.",
                                source="ai", prompt_version="proposal_draft_v1", run_id=row.id)


def workflow(db, detail):
    return CampaignMatchWorkflow(db, discovery=FakeDiscovery(detail),
                                 explanations=FakeExplanations(), drafts=FakeDrafts(db))


def setup(db):
    actor, campaign, creator, score = pair_setup._pair(db)
    campaign.status = CampaignStatus.READY  # confirmed: E05 can save drafts
    db.add(CampaignRequirement(campaign_id=campaign.id, confirmed_at=datetime.now(UTC),
                               deliverables=[{"content_type": "INSTAGRAM_REEL", "count": 2}]))
    # The draft offer is the creator's own card now (card_price), not the stored match's ask.
    db.add(RateCardItem(creator_id=creator.id, platform=Platform.INSTAGRAM, content_type=ContentType.REEL,
                        rate_amount=Decimal("20500"), effective_from=date(2026, 1, 1)))
    db.flush()
    detail = pair_setup._detail(campaign, creator, score)
    detail.terms.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    detail.terms.price_lines = [PriceLine(content_type="INSTAGRAM_REEL", count=2)]
    detail.components["price"] = {"ask": 41000}
    return actor, campaign, creator, score, detail


def test_start_approve_and_regenerate(db):
    actor, campaign, creator, score, detail = setup(db)
    run = workflow(db, detail).start(actor, campaign.id, correlation_id="pg-run")
    assert run.state == "waiting_for_approval" and run.candidates[0].creator_id == creator.id
    assert count(db, "ai_execution_logs", "workflow_type = 'MATCH_GRAPH'") == 10
    assert count(db, "ai_execution_logs", "state_version = 'campaign_match_graph_v1'") == 10
    assert count(db, "proposals") == 0  # nothing before approval

    done = workflow(db, detail).approve(actor, run.run_id, [creator.id])
    assert done.state == "completed" and len(done.drafts) == 1
    assert count(db, "proposals", "status = 'DRAFT' AND initiated_by = 'BRAND' AND ai_assisted "
                                  "AND match_score_id = :s AND commercial_offer = 41000",
                 s=score.id) == 1
    assert count(db, "proposal_versions", "version_no = 1 AND created_by_role = 'BRAND'") == 1
    # E05's shortlist run: only the chosen creator is a candidate, and the saved draft is kept.
    short = workflow(db, detail).start(actor, campaign.id, creator_ids=[creator.id])
    assert [c.creator_id for c in short.candidates] == [creator.id]
    again = workflow(db, detail).approve(actor, short.run_id, [creator.id])
    assert again.drafts[0].proposal_id == done.drafts[0].proposal_id
    assert count(db, "proposals") == 1
    with pytest.raises(WorkflowConflict):
        workflow(db, detail).approve(actor, run.run_id, [creator.id])
    assert workflow(db, detail).get(actor, run.run_id).state == "completed"

    # Regenerating the campaign's matches keeps the draft and clears its link to the old row.
    MatchRepository(db).replace_scores(campaign_id=campaign.id, direction="BRAND_TO_CREATOR",
                                       scores=[])
    assert count(db, "proposals", "match_score_id IS NULL") == 1


def test_reject_unconfirmed_and_other_brands(db):
    actor, campaign, creator, _score, detail = setup(db)
    run = workflow(db, detail).start(actor, campaign.id)
    assert workflow(db, detail).reject(actor, run.run_id).state == "rejected"
    assert count(db, "proposals") == 0
    with pytest.raises(WorkflowNotFound):
        workflow(db, detail).get(SimpleNamespace(id=uuid4()), run.run_id)
    with pytest.raises(WorkflowNotFound):
        workflow(db, detail).start(SimpleNamespace(id=uuid4()), campaign.id)
    db.get(CampaignRequirement, campaign.id).confirmed_at = None
    db.flush()
    assert workflow(db, detail).start(actor, campaign.id).state == "needs_confirmation"
