"""The figures the ranked list (E01) reads back from stored rows: the same reach and left-out
counts as the run that produced them, the card total for the campaign's deliverables, and the
as-of date and quote of rows stored before those two were kept on the score.

    pytest tests/unit/test_discovery_list_figures.py
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import InitiatedBy, ProposalStatus
from app.models.match_score import MatchScore
from app.models.proposal import Proposal
from app.services.discovery import DiscoveryService
from app.services.invite_drafts import deliverable_name
from tests.unit.test_discovery_service import session_factory, world  # noqa: F401 (fixtures)


def test_stored_read_counts_creators_like_the_run(session_factory, world):  # noqa: F811
    with session_factory() as db:
        run = DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
    with session_factory() as db:
        stored = DiscoveryService(db).recommendations(world["campaign"], top_k=10)

    # Four creators in reach, two left out (people, not reasons; Tara's review flag is not one).
    assert (run.pipeline.eligible, run.pipeline.excluded) == (2, 2)
    assert (stored.pipeline.eligible, stored.pipeline.excluded) == (2, 2)
    assert stored.pipeline.scored == 2 and stored.pipeline.review_required == 1


def test_bundle_total_is_the_card_total_for_the_deliverables(session_factory, world):  # noqa: F811
    with session_factory() as db:
        out = DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
    by_name = {i.creator.display_name: i.creator for i in out.items}
    # The campaign asks for one Instagram Reel; the card total is that creator's Reel rate.
    assert by_name["Priya"].bundle_total == 7000.0
    assert by_name["Tara"].bundle_total == 19000.0


def test_older_rows_still_give_the_as_of_date_and_quote(session_factory, world):  # noqa: F811
    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        row = db.execute(
            select(MatchScore).where(MatchScore.creator_id == world["priya"])
        ).scalar_one()
        expected = row.computed_at - timedelta(days=float(row.components["metric_age_days"]))
        # A row written before as_of and quote were stored on the score.
        row.components = {
            k: v for k, v in row.components.items() if k not in {"as_of", "quote", "verified"}
        }
        db.commit()
    with session_factory() as db:
        out = DiscoveryService(db).recommendations(world["campaign"], top_k=10)
        card = next(i.creator for i in out.items if i.creator.id == world["priya"])
        assert card.quote == 7000.0  # from the budget evidence line
        assert card.as_of is not None
        assert abs(card.as_of.replace(tzinfo=None) - expected.replace(tzinfo=None)) < timedelta(
            seconds=1
        )

        # No snapshot behind the score: the date stays unknown rather than invented.
        row = db.execute(
            select(MatchScore).where(MatchScore.creator_id == world["priya"])
        ).scalar_one()
        row.components = {**row.components, "has_api_metrics": 0.0, "metric_age_days": 999.0}
        db.commit()
    with session_factory() as db:
        out = DiscoveryService(db).recommendations(world["campaign"], top_k=10)
        card = next(i.creator for i in out.items if i.creator.id == world["priya"])
        assert card.as_of is None


def test_draft_messages_name_deliverables_in_words():
    assert deliverable_name("INSTAGRAM_REEL") == "Instagram reel"
    assert deliverable_name("YOUTUBE_VIDEO") == "YouTube video"
    assert deliverable_name("INSTAGRAM_STATIC_POST") == "Instagram static post"
    assert deliverable_name("podcast_mention") == "podcast mention"


def test_a_creator_who_blocked_the_brand_is_counted_never_named(session_factory, world):  # noqa: F811
    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        db.add(
            EligibilityExclusion(
                campaign_id=world["campaign"],
                creator_id=world["priya"],
                rule_code="CREATOR_BLOCK",
                rule_version="eligibility-v4",
                detail="Creator blocked this brand",
                confidence=Decimal("1.000"),
            )
        )
        db.commit()
    with session_factory() as db:
        out = DiscoveryService(db).exclusions(world["campaign"])
    assert out.counts["CREATOR_BLOCK"] == 1
    assert all(i.rule_code != "CREATOR_BLOCK" for i in out.items)
    assert world["priya"] not in {i.creator_id for i in out.items}


def test_a_rerun_keeps_proposals_linked_to_the_pairs_new_score(session_factory, world):  # noqa: F811
    """A re-run ("Run again") replaces the score rows. A proposal sent from the list points at one of them
    (a foreign key on Postgres), so it is moved to the new row of the same pair, not left
    dangling and not allowed to block the run."""
    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
        old = db.execute(
            select(MatchScore).where(MatchScore.creator_id == world["priya"])
        ).scalar_one()
        old_id = old.id
        proposal = Proposal(
            campaign_id=world["campaign"],
            creator_profile_id=world["priya"],
            status=ProposalStatus.SUBMITTED,
            initiated_by=InitiatedBy.BRAND,
            match_score_id=old_id,
        )
        db.add(proposal)
        db.commit()
        proposal_id = proposal.id
    with session_factory() as db:
        DiscoveryService(db).generate_for_campaign(world["campaign"], top_k=10)
    with session_factory() as db:
        new = db.execute(
            select(MatchScore).where(MatchScore.creator_id == world["priya"])
        ).scalar_one()
        kept = db.get(Proposal, proposal_id)
        assert new.id != old_id
        assert kept.match_score_id == new.id
