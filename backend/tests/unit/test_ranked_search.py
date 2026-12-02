"""v10 A04-A05c: search narrows, the two-way match orders (SQLite, a fake search).

The search hits are given (the E5 encoder is not loaded in unit tests); everything after them is
the real code: eligibility-v4, the pair engine, stored rows read as stored and missing pairs
scored on request, never written.

    pytest tests/unit/test_ranked_search.py
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.brand_profile import BrandProfile
from app.models.enums import UserRole
from app.models.match_score import MatchScore
from app.schemas.search import SearchHit, SearchKind, SearchResponse
from app.services.discovery import DiscoveryNotFound, DiscoveryService
from app.services.ranked_search import RankedSearchService, creator_named, name_match
from tests.unit import test_discovery as d
from tests.unit import test_eligibility_service as v3

db = d.db


class FakeSearch:
    """Returns the given hits per kind, in order, like SearchService.search."""

    semantic_floor = 0.75

    def __init__(self, hits: dict[SearchKind, list[tuple]]) -> None:
        self.hits = hits
        self.calls: list[tuple] = []

    def search(self, request, *, actor_kind=None):
        self.calls.append((request.kind, actor_kind))
        items = [SearchHit(kind=request.kind, id=i, title=title, snippet=f"about {title}",
                           semantic_similarity=sim, lexical_score=lex, rank_score=0.01,
                           reason="r")
                 for i, title, sim, lex in self.hits.get(request.kind, [])][:request.limit]
        return SearchResponse(query=" ".join(request.q.split()), items=items, total=len(items),
                              counts={}, encoder="e5", encoder_revision="r", corpus_version="c")


def creator_hit(person, sim=0.8, lex=1.0):
    return (person.id, person.display_name, sim, lex)


def count_scores(db) -> int:
    return db.scalar(select(func.count()).select_from(MatchScore))


# ---- brand: creators for a campaign (A05b) ----------------------------------------------------


def test_brand_search_lists_matching_creators_ranked_like_discover(db):
    campaign, _, fits, pricey, abroad = d.world(db)
    search = FakeSearch({SearchKind.CREATOR: [creator_hit(fits[2], 0.9, 0.0), creator_hit(pricey),
                                              creator_hit(fits[0], 0.5, 2.0),
                                              creator_hit(abroad)]})
    page = RankedSearchService(db).creators_for_campaign(
        campaign.id, d.owner(db, campaign), search=search, q="millet")
    # a brand's search: creators only, nobody's visibility narrowed by the caller
    assert search.calls == [(SearchKind.CREATOR, None)]
    assert (page.matched, page.passed, page.left_out) == (4, 2, 2)
    assert page.left_out_by_rule == {"BUDGET": 1, "GEOGRAPHY": 1}
    assert {r.creator_id for r in page.items} == {fits[0].id, fits[2].id}
    # best match first, numbered 1, 2 like E01; scored on request, nothing written
    assert [r.reciprocal_score for r in page.items] == sorted(
        (r.reciprocal_score for r in page.items), reverse=True)
    assert [r.position for r in page.items] == [1, 2] and count_scores(db) == 0
    assert all(r.rank is None for r in page.items)
    reasons = {r.creator_id: r.search for r in page.items}
    assert reasons[fits[2].id].matched_by == "meaning" and reasons[fits[2].id].relevance == 1
    assert reasons[fits[0].id].matched_by == "words" and reasons[fits[0].id].relevance == 3
    assert page.campaign.id == campaign.id
    assert page.named_left_out == []  # a topic search names nobody who was left out
    # "Most relevant" keeps the words' order
    relevant = RankedSearchService(db).creators_for_campaign(
        campaign.id, d.owner(db, campaign), search=search, q="millet", sort="relevance")
    assert [r.creator_id for r in relevant.items] == [fits[2].id, fits[0].id]


def test_a_creator_searched_by_name_is_listed_even_when_left_out(db):
    """Typing a creator's name never comes back empty: a named creator who passes leads the list;
    one a must-have leaves out is listed by name with the rule (exact names first)."""
    campaign, _, fits, pricey, abroad = d.world(db)
    search = FakeSearch({SearchKind.CREATOR: [
        (fits[2].id, "Millet Kitchen", 0.95, 0.0),   # best by meaning, not named
        (abroad.id, "Asha Travels", 0.8, 1.0),       # named (starts with it), GEOGRAPHY
        (fits[0].id, "Asha Rao", 0.8, 1.0),          # named (starts with it), passes
        (pricey.id, "Asha", 0.8, 3.0),               # named (exact), BUDGET
    ]})
    page = RankedSearchService(db).creators_for_campaign(
        campaign.id, d.owner(db, campaign), search=search, q="Asha")
    # the counts are unchanged: two still left out by rule
    assert (page.matched, page.passed, page.left_out) == (4, 2, 2)
    assert page.left_out_by_rule == {"BUDGET": 1, "GEOGRAPHY": 1}
    # the named creator who passes comes before the better match by meaning
    assert [r.creator_id for r in page.items] == [fits[0].id, fits[2].id]
    # the left-out ones are named, exact name first, with the rule that left them out
    named = page.named_left_out
    assert [(r.creator_id, r.creator_name, r.name_match) for r in named] == [
        (pricey.id, "Asha", "exact"), (abroad.id, "Asha Travels", "partial")]
    assert [x.rule for x in named[0].reasons] == ["BUDGET"]
    assert [x.rule for x in named[1].reasons] == ["GEOGRAPHY"]
    assert named[0].reasons[0].detail and named[0].search.exact_name
    assert named[0].search.matched_by == "name" and named[1].search.relevance == 2
    assert count_scores(db) == 0  # still read-only


def test_a_topic_word_inside_a_name_is_not_a_name_search(db):
    """"fitness" in "Indian Monster Fitness" is a topic: the list stays exactly as Discover's."""
    campaign, _, fits, pricey, _ = d.world(db)
    search = FakeSearch({SearchKind.CREATOR: [(fits[0].id, "Desi Fitness Club", 0.9, 1.0),
                                              (pricey.id, "Indian Monster Fitness", 0.9, 1.0)]})
    page = RankedSearchService(db).creators_for_campaign(
        campaign.id, d.owner(db, campaign), search=search, q="fitness")
    assert page.named_left_out == [] and page.left_out == 1
    assert [r.creator_id for r in page.items] == [fits[0].id]
    assert creator_named("aakash ran", "Aakash Ranison") == "partial"
    assert creator_named("aditi", "Toys With Aditi") is None
    assert creator_named("Toys with aditi", "Toys With Aditi") == "exact"


def test_brand_search_shows_the_same_scores_as_discover_once_stored(db):
    campaign, _, fits, *_ = d.world(db)
    owner = d.owner(db, campaign)
    DiscoveryService(db).generate_for_campaign(campaign.id, owner)
    discover = {r.creator_id: r for r in DiscoveryService(db).recommendations(
        campaign.id, owner).items}
    search = FakeSearch({SearchKind.CREATOR: [creator_hit(f) for f in fits]})
    page = RankedSearchService(db).creators_for_campaign(campaign.id, owner, search=search,
                                                         q="millet", limit=2)
    assert page.total == 3 and len(page.items) == 2
    for row in page.items:
        same = discover[row.creator_id]
        assert (row.reciprocal_score, row.brand_side_score, row.creator_side_score, row.rank) == (
            same.reciprocal_score, same.brand_side_score, same.creator_side_score, same.rank)
        assert row.reason == same.reason
    assert [r.rank for r in page.items] == [1, 2]


def test_brand_search_is_the_owners_only(db):
    campaign, _, fits, *_ = d.world(db)
    stranger = d.owner(db, v3.campaign(db))
    search = FakeSearch({SearchKind.CREATOR: [creator_hit(fits[0])]})
    with pytest.raises(DiscoveryNotFound):
        RankedSearchService(db).creators_for_campaign(campaign.id, stranger, search=search,
                                                      q="millet")


# ---- creator: campaigns and brands (A05 / A05c) -----------------------------------------------


def test_creator_search_lists_open_campaigns_with_her_opportunities_scores(db):
    campaign, brand, fits, pricey, _ = d.world(db)
    her = d.as_user(fits[0].user_id, UserRole.CREATOR)
    service = DiscoveryService(db)
    service.refresh_for_creator(fits[0].id)
    feed = service.opportunities_for_user(her)
    search = FakeSearch({SearchKind.CAMPAIGN: [(campaign.id, campaign.title, 0.82, 0.0)]})
    page = RankedSearchService(db).campaigns_for_creator(her, search=search, q="millet snacks")
    # a creator's search never asks for creators
    assert {actor for _, actor in search.calls} == {SearchKind.CREATOR}
    assert page.matched == 1 and page.total == 1 and page.not_open == 0
    card = page.campaigns[0]
    same = feed.recommended[0]
    for key in ("reciprocal_score", "brand_side_score", "creator_side_score", "reason",
                "title", "brand_name", "budget_per_creator", "deliverables"):
        assert card[key] == same[key], key
    assert card["search"]["matched_by"] == "meaning" and card["in_collaboration"] is False
    # an over-budget creator: the campaign is not open to her, counted by rule, never named
    other = d.as_user(pricey.user_id, UserRole.CREATOR)
    left = RankedSearchService(db).campaigns_for_creator(other, search=search, q="millet")
    assert left.campaigns == [] and left.not_open == 1 and left.not_open_by_rule == {"BUDGET": 1}
    assert campaign.title not in left.model_dump_json()  # counts only, no names
    assert count_scores(db) == 1  # her refresh only; the search wrote nothing


def test_typing_a_brand_name_puts_the_brand_first_with_its_campaigns(db):
    campaign, brand, fits, *_ = d.world(db)
    brand.brand_name, brand.city = "Aurum Foods", "Mumbai"
    other = db.get(BrandProfile, v3.campaign(db).brand_profile_id)  # not published: never shown
    db.commit()
    her = d.as_user(fits[0].user_id, UserRole.CREATOR)
    search = FakeSearch({SearchKind.BRAND: [(other.id, other.brand_name, 0.9, 1.0),
                                            (brand.id, brand.brand_name, 0.8, 1.0)]})
    page = RankedSearchService(db).campaigns_for_creator(her, search=search, q="aurum foods")
    assert [b.id for b in page.brands] == [brand.id]
    top = page.brands[0]
    assert top.name_match == "exact" and top.open_campaigns == 1 and top.city == "Mumbai"
    # no campaign matched the words, but the named brand's live campaign is listed
    assert [c["campaign_id"] for c in page.campaigns] == [str(campaign.id)]
    assert page.campaigns[0]["search"]["matched_by"] == "brand"


def test_name_match():
    assert name_match("aurum foods", "Aurum Foods") == "exact"
    assert name_match("aurum", "Aurum Foods") == "partial"
    assert name_match("foods", "Aurum Foods") == "partial"
    assert name_match("millet", "Aurum Foods") is None


# ---- the API and the flag ---------------------------------------------------------------------


def test_routes_are_behind_the_flag_and_roles(db, monkeypatch):
    from app.api.v1.endpoints import search as search_endpoints
    from app.core.config import settings

    campaign, _, fits, *_ = d.world(db, budget_max=Decimal(50000))
    fake = FakeSearch({SearchKind.CREATOR: [creator_hit(fits[0])],
                       SearchKind.CAMPAIGN: [(campaign.id, campaign.title, 0.8, 1.0)]})
    brand = d.client_for(db, d.owner(db, campaign))
    creator = d.client_for(db, d.as_user(fits[0].user_id, UserRole.CREATOR))
    for client in (brand, creator):
        client.app.dependency_overrides[search_endpoints.search_service] = lambda: fake
    brand_path = f"/campaigns/{campaign.id}/search/creators"
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    assert brand.get(brand_path, params={"q": "millet"}).status_code == 404
    assert creator.get("/creators/me/search/campaigns", params={"q": "millet"}).status_code == 404
    monkeypatch.setattr(settings, "matching_v2_enabled", True)
    found = brand.get(brand_path, params={"q": "millet", "sort": "relevance"})
    assert found.status_code == 200, found.text
    assert found.json()["items"][0]["creator_id"] == str(fits[0].id)
    assert brand.get(brand_path, params={"q": "m"}).status_code == 422
    mine = creator.get("/creators/me/search/campaigns", params={"q": "millet"})
    assert mine.status_code == 200, mine.text
    assert mine.json()["campaigns"][0]["campaign_id"] == str(campaign.id)
    # a creator cannot search a campaign's creators; a brand has no "me" campaigns search
    assert creator.get(brand_path, params={"q": "millet"}).status_code == 404
    assert brand.get("/creators/me/search/campaigns", params={"q": "millet"}).status_code == 403


# ---- documents (A04 / A04b) -------------------------------------------------------------------


def test_documents_are_scoped_to_the_role_one_passage_per_document(db, monkeypatch):
    from uuid import uuid4

    from app.ai.rag.scope import BrandScope, CreatorScope
    from app.repositories import chunk_search_repo
    from app.services import ranked_search

    campaign, brand, fits, *_ = d.world(db)
    doc, other = uuid4(), uuid4()
    first, second, third = uuid4(), uuid4(), uuid4()
    seen = {}

    def candidates(self, query, scope, n):
        seen["query"], seen["scope"] = query, scope
        return [chunk_search_repo.Candidate(c, dd, i, 1.0)
                for i, (c, dd) in enumerate([(first, doc), (second, doc), (third, other)], 1)]

    def chunks(self, ids):
        text = "Brand rules. " * 8 + "Say millet-based, not millet-only, in every caption."
        return {c: chunk_search_repo.ChunkRow(c, dd, 0, title, None, page, None, text)
                for c, dd, title, page in ((first, doc, "Guidelines", 7), (second, doc, "Guidelines", 8),
                                           (third, other, "Moodboard", None))}

    monkeypatch.setattr(chunk_search_repo.ChunkSearchRepository, "keyword_candidates", candidates)
    monkeypatch.setattr(chunk_search_repo.ChunkSearchRepository, "chunks", chunks)
    hits = ranked_search.documents_for(db, d.owner(db, campaign), "BRAND", "millet based")
    assert [(h.title, h.page) for h in hits] == [("Guidelines", 7), ("Moodboard", None)]
    assert seen["query"] == "millet or based" and seen["scope"] == BrandScope(brand_profile_id=brand.id)
    assert hits[0].snippet.startswith("…") and "millet-based" in hits[0].snippet
    ranked_search.documents_for(db, d.as_user(fits[0].user_id, UserRole.CREATOR), "CREATOR", "millet")
    assert seen["scope"] == CreatorScope(creator_id=fits[0].id)
    assert ranked_search.documents_for(db, d.owner(db, campaign), "BRAND", "a") == []
