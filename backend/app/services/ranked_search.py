"""Search narrowed, matching ordered (screens v10, Flow 10: A04-A05c).

A brand searching is Discover with a query; a creator searching is Opportunities with a query.

- Who is listed: the built hybrid search (``SearchService``: E5 meaning + exact words, RRF),
  top ``SEARCH_DEPTH``. Creators never see creators; a brand's search is creators only.
- Who is left out: the same must-haves (eligibility-v4). Brands see the counts by rule (and E03
  for who and why); creators see counts only, never brand names.
- In which order: the two-way match (Sr) with the same rows, scores and reasons as E01 / B11.
  A stored pair is read as stored; a pair that is not stored is scored on request with the same
  code (never written). ``sort="relevance"`` keeps the words' order instead.

Read-only: nothing here writes, commits or calls an LLM.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.ai.rag.retrieve import keyword_query
from app.ai.rag.scope import BrandScope, CreatorScope
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.chunk_search_repo import ChunkSearchRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND
from app.schemas.discovery import ReviewReason
from app.schemas.ranked_search import (
    BrandSearchHit,
    CampaignSearchPage,
    CreatorSearchPage,
    CreatorSearchRow,
    DocumentSearchHit,
    LeftOutReason,
    NamedLeftOutRow,
    SearchReason,
    SearchSort,
)
from app.schemas.search import SearchHit, SearchKind, SearchRequest, SearchResponse
from app.services import eligibility_v4 as rules
from app.services.discovery import (
    LIVE_BUSY,
    DiscoveryRejected,
    DiscoveryService,
    _status,
    brand_page_published,
    components_for_storage,
    opportunity_order,
    recommendation_row,
    review_reasons_from,
    verified_from,
)
from app.services.pair_scoring import ScoringTimeout

SEARCH_DEPTH = 50  # "matched by meaning and by exact words (built search), top 50"
BRAND_HITS = 6
NAMED_LEFT_OUT = 5  # creators named by the words but left out by a must-have, listed by name
NAME_ORDER = {"exact": 0, "partial": 1}
NOT_MATCHABLE = "This campaign can't be ranked yet. Confirm its brief first."
RUNNING = {"ACTIVE", "IN_PRODUCTION", "IN_REVIEW"}  # not completed, not cancelled


def _words(text: str | None) -> str:
    return " ".join(re.findall(r"\w+", (text or "").lower()))


def name_match(query: str, name: str | None) -> str | None:
    """"exact" when the words are the name, "partial" when the name starts with them or holds
    them as whole words; None otherwise (it matched by meaning or in its description)."""
    q, n = _words(query), _words(name)
    if not q or not n:
        return None
    if q == n:
        return "exact"
    if n.startswith(q) or f" {q} " in f" {n} ":
        return "partial"
    return None


def creator_named(query: str, name: str | None) -> str | None:
    """A brand typing a creator's name: "exact", or "partial" when the name starts with the words
    ("aditi" → "Aditi Designer", "aakash ran" → "Aakash Ranison"). A topic word inside a name
    ("fitness" in "Indian Monster Fitness") is not a name search, so the list stays as Discover."""
    match = name_match(query, name)
    if match == "partial" and not _words(name).startswith(_words(query)):
        return None
    return match


class SearchHits:
    """One search's hits of one kind, with the reason each matched."""

    def __init__(self, response: SearchResponse, semantic_floor: float) -> None:
        self.response = response
        self.hits: list[SearchHit] = list(response.items)
        self._floor = semantic_floor

    @property
    def ids(self) -> list[UUID]:
        return [h.id for h in self.hits]

    def reason(self, hit: SearchHit, *, relevance: int, exact_name: bool = False) -> SearchReason:
        meaning = hit.semantic_similarity >= self._floor
        words = hit.lexical_score > 0
        matched_by = "both" if meaning and words else "meaning" if meaning else "words"
        if exact_name:
            matched_by = "name"
        return SearchReason(
            matched_by=matched_by,
            semantic_similarity=round(hit.semantic_similarity, 4) if meaning else None,
            lexical_score=round(hit.lexical_score, 4) if words else None,
            exact_name=exact_name, snippet=hit.snippet[:200] or None, relevance=relevance)


def run_search(search: Any, q: str, kind: SearchKind, *, actor_kind: SearchKind | None,
               limit: int = SEARCH_DEPTH) -> SearchHits:
    response = search.search(SearchRequest(q=q, kind=kind, limit=limit),
                             actor_kind=actor_kind)
    return SearchHits(response, getattr(search, "semantic_floor", 0.75))


class RankedSearchService(DiscoveryService):
    """E01 / B11 narrowed by a query; reuses DiscoveryService's rows and live scoring."""

    # ---- brand: creators (A04b palette, A05b results) -------------------------------------

    def creators_for_campaign(self, campaign_id: UUID, actor: User, *, search: Any, q: str,
                              sort: SearchSort = "match", platform: str | None = None,
                              verified_only: bool = False, hide_flagged: bool = False,
                              limit: int = 20, offset: int = 0) -> CreatorSearchPage:
        campaign = self._own_campaign(campaign_id, actor)
        hits = run_search(search, q, SearchKind.CREATOR, actor_kind=None)
        by_id = {h.id: h for h in hits.hits}
        ids = hits.ids
        stored = {r.creator_id: r for r in self._matches.scores_for(
            direction=BRAND_TO_CREATOR, campaign_id=campaign_id, creator_ids=ids)} if ids else {}
        missing = [i for i in ids if i not in stored]
        live: dict[UUID, Any] = {}
        run = None
        if missing:
            try:
                scored = self._scoring.score_campaign(campaign_id, creator_ids=missing,
                                                      deadline=self._deadline())
            except (rules.EligibilityV4Error, KeyError) as exc:
                raise DiscoveryRejected(NOT_MATCHABLE) from exc
            except ScoringTimeout as exc:
                raise DiscoveryRejected(LIVE_BUSY) from exc
            run = scored.run
            live = {r.creator_id: r for r in scored.ranked}
        # Left out before ranking: each rule counted once per creator (E03 lists who and why).
        per_creator: dict[UUID, set[str]] = defaultdict(set)
        why: dict[UUID, list[LeftOutReason]] = defaultdict(list)
        for row in rules.exclusion_rows(run) if run is not None else []:
            if row.outcome == "FAIL" and row.creator_id not in live:
                if row.rule_code not in per_creator[row.creator_id]:
                    why[row.creator_id].append(LeftOutReason(rule=row.rule_code,
                                                             detail=row.detail))
                per_creator[row.creator_id].add(row.rule_code)
        left_out = Counter(code for codes in per_creator.values() for code in codes)
        passed_ids = [i for i in ids if i in stored or i in live]
        # A creator the words name ("Aakash Ranison", "aditi") is what the brand is looking for:
        # listed first when they pass, and by name with the reasons when they don't.
        named = {i: m for i in ids if (m := creator_named(q, by_id[i].title)) is not None}
        review = self._review_rows(campaign_id, [i for i in passed_ids if i in stored],
                                   rows=list(stored.values()))
        evidence = self._matches.evidence_for([r.id for r in stored.values()],
                                              rows=list(stored.values()))
        snapshots = self._snapshots(passed_ids, campaign.preferred_platforms)
        names = self._names(passed_ids)
        rows: list[CreatorSearchRow] = []
        for relevance, creator_id in enumerate(ids, 1):
            hit = by_id[creator_id]
            reason = hits.reason(hit, relevance=relevance,
                                 exact_name=named.get(creator_id) == "exact")
            if creator_id in stored:
                r = stored[creator_id]
                base = recommendation_row(
                    campaign_id=campaign_id, creator_id=creator_id,
                    creator_name=names.get(creator_id), rank=r.final_rank,
                    eligibility_status=_status(r.eligibility_status),
                    sb=float(r.brand_side_score), sc=float(r.creator_side_score),
                    sr=float(r.reciprocal_score), components=r.components or {},
                    review=review.get(creator_id, []),
                    verified=verified_from(evidence.get(r.id, [])),
                    creator=snapshots.get(creator_id))
            elif creator_id in live:
                r = live[creator_id]
                base = recommendation_row(
                    campaign_id=campaign_id, creator_id=creator_id,
                    creator_name=names.get(creator_id), rank=None,
                    eligibility_status=r.eligibility_status,
                    sb=float(r.brand_side_score or 0.0), sc=float(r.creator_side_score or 0.0),
                    sr=float(r.reciprocal_score or 0.0),
                    components=components_for_storage(r, BRAND_TO_CREATOR),
                    review=review_reasons_from(run.pairs.get(creator_id) if run else None),
                    verified=verified_from(r.evidence), creator=snapshots.get(creator_id))
            else:
                continue
            rows.append(CreatorSearchRow(**base.model_dump(), search=reason))
        if platform:
            on = self._matches.creators_on_platform([r.creator_id for r in rows], platform)
            rows = [r for r in rows if r.creator_id in on]
        if verified_only:
            rows = [r for r in rows if r.verified]
        if hide_flagged:
            rows = [r for r in rows if not r.review_reasons]
        if sort == "match":
            rows.sort(key=lambda r: (NAME_ORDER.get(named.get(r.creator_id), 2),
                                     -r.reciprocal_score,
                                     -sum((r.coverage or {}).values()), str(r.creator_id)))
        page = rows[offset:offset + limit]
        for i, row in enumerate(page):
            row.position = offset + i + 1
        named_left_out = sorted(
            (NamedLeftOutRow(creator_id=i, creator_name=by_id[i].title, name_match=m,
                             reasons=why.get(i, []),
                             search=hits.reason(by_id[i], relevance=relevance,
                                                exact_name=m == "exact"))
             for relevance, i in enumerate(ids, 1)
             if (m := named.get(i)) is not None and i not in stored and i not in live),
            key=lambda r: (NAME_ORDER[r.name_match], r.search.relevance))
        return CreatorSearchPage(
            campaign=self._campaign_summary(campaign), query=hits.response.query, sort=sort,
            matched=len(ids), passed=len(passed_ids), left_out=len(ids) - len(passed_ids),
            left_out_by_rule=dict(left_out), total=len(rows), limit=limit, offset=offset,
            items=page, named_left_out=named_left_out[:NAMED_LEFT_OUT],
            keyword_only=hits.response.keyword_only)

    # ---- creator: campaigns and brands (A04 palette, A05 / A05c results) ----------------------

    def campaigns_for_creator(self, actor: User, *, search: Any, q: str,
                              sort: SearchSort = "match", platform: str | None = None,
                              limit: int = 20, offset: int = 0) -> CampaignSearchPage:
        profile = self._creator_of(actor)
        today = datetime.now(UTC).date()
        live = {c.id: c for c in self._campaigns.list_opportunity_candidates(today)}
        campaign_hits = run_search(search, q, SearchKind.CAMPAIGN, actor_kind=SearchKind.CREATOR)
        brand_hits = run_search(search, q, SearchKind.BRAND, actor_kind=SearchKind.CREATOR,
                                limit=BRAND_HITS)
        brands = self._brand_hits(profile.id, q, brand_hits, live)
        # The words' order: matching campaigns first; a brand named by the words adds its live
        # campaigns (A05c: the brand card, then its campaigns).
        order: list[UUID] = []
        reasons: dict[UUID, SearchReason] = {}
        for hit in campaign_hits.hits:
            if hit.id in live and hit.id not in reasons:
                exact = name_match(q, hit.title) == "exact"
                reasons[hit.id] = campaign_hits.reason(hit, relevance=len(order) + 1,
                                                       exact_name=exact)
                order.append(hit.id)
        named = [b for b in brands if b.name_match]
        for brand in named:
            for campaign in live.values():
                if campaign.brand_profile_id == brand.id and campaign.id not in reasons:
                    reasons[campaign.id] = SearchReason(matched_by="brand",
                                                        relevance=len(order) + 1)
                    order.append(campaign.id)
        sections, not_open = self._creator_sections(profile.id, order, live)
        cards = []
        running = self._running_collaborations(profile.id)
        for campaign_id in order:
            section = sections.get(campaign_id)
            if section is None:
                continue
            collaboration = running.get(campaign_id)
            cards.append(section | {
                "search": reasons[campaign_id].model_dump(mode="json"),
                "in_collaboration": collaboration is not None,
                "collaboration_id": str(collaboration.id) if collaboration else None,
            })
        if platform:
            wanted = platform.upper()
            cards = [c for c in cards
                     if wanted in {str(d.get("content_type", "")).split("_")[0].upper()
                                   for d in c.get("deliverables") or []}]
        if sort == "match":
            cards.sort(key=lambda c: opportunity_order(c["reciprocal_score"], c.get("coverage"),
                                                       c["campaign_id"]))
        else:
            cards.sort(key=lambda c: c["search"]["relevance"])
        # A campaign named exactly is pinned first ("Exact name"); then a named brand's campaigns
        # lead when the brand is the best match (A05c).
        lead = named[0].id if named and named[0].name_match == "exact" else None
        cards.sort(key=lambda c: (not c["search"]["exact_name"],
                                  lead is None or c.get("brand_id") != str(lead)))
        counted = Counter(code for codes in not_open.values() for code in codes)
        return CampaignSearchPage(
            query=campaign_hits.response.query, sort=sort, platform=platform, brands=brands,
            matched=len(order), total=len(cards), limit=limit, offset=offset,
            campaigns=cards[offset:offset + limit], not_open=len(not_open),
            not_open_by_rule=dict(counted), keyword_only=campaign_hits.response.keyword_only)

    def _brand_hits(self, creator_id: UUID, q: str, hits: SearchHits,
                    live: dict[UUID, Any]) -> list[BrandSearchHit]:
        open_by_brand = Counter(c.brand_profile_id for c in live.values())
        collaborations = [c for c in CollaborationRepository(self._db).list_for_creator(creator_id)
                          if _status(c.status) in RUNNING]
        out = []
        for relevance, hit in enumerate(hits.hits, 1):
            brand = self._brands.get(hit.id)
            open_now = open_by_brand.get(hit.id, 0)
            # "Not discoverable? A brand that hasn't published shows nothing here."
            if not brand_page_published(brand, has_live_campaign=open_now > 0):
                continue
            mine = [c for c in collaborations if c.brand_id == brand.id]
            latest = mine[0] if mine else None
            match = name_match(q, brand.brand_name)
            out.append(BrandSearchHit(
                id=brand.id, brand_name=brand.brand_name, industry=brand.industry,
                city=brand.city, open_campaigns=open_now, name_match=match,
                search=hits.reason(hit, relevance=relevance, exact_name=match == "exact"),
                collaborations_in_progress=len(mine),
                collaboration_id=latest.id if latest else None,
                collaboration_campaign=(self._campaigns.get(latest.campaign_id).title
                                        if latest else None)))
        out.sort(key=lambda b: ({"exact": 0, "partial": 1}.get(b.name_match or "", 2),
                                b.search.relevance))
        return out

    def _running_collaborations(self, creator_id: UUID) -> dict[UUID, Any]:
        rows = CollaborationRepository(self._db).list_for_creator(creator_id)
        return {c.campaign_id: c for c in rows if _status(c.status) in RUNNING}

    def _creator_sections(self, creator_id: UUID, campaign_ids: Sequence[UUID],
                          live: dict[UUID, Any]
                          ) -> tuple[dict[UUID, dict[str, Any]], dict[UUID, set[str]]]:
        """The B11 card of each campaign open to her (stored row, else scored on request), and
        the rules that left the others out."""
        ids = list(campaign_ids)
        if not ids:
            return {}, {}
        runs = self._live_creator_runs(creator_id, ids)
        review: dict[UUID, list[ReviewReason]] = defaultdict(list)
        fails: dict[UUID, set[str]] = defaultdict(set)
        for run in runs.values():
            for row in rules.exclusion_rows(run):
                if row.outcome == "REVIEW":
                    review[row.campaign_id].append(ReviewReason(rule=row.rule_code,
                                                                detail=row.detail))
                else:
                    fails[row.campaign_id].add(row.rule_code)
        stored = {r.campaign_id: r for r in self._matches.scores_for(
            direction=CREATOR_TO_BRAND, creator_id=creator_id, campaign_ids=ids)}
        missing = [i for i in ids if i not in stored and i not in fails and i in runs]
        scored = {r.campaign_id: r for r in
                  self._scoring.score_creator(creator_id, missing).ranked} if missing else {}
        evidence = self._matches.evidence_for([r.id for r in stored.values()],
                                              rows=list(stored.values()))
        requirements = {i: self._campaigns.get_requirements(i) for i in ids}
        brands = {live[i].brand_profile_id: self._brands.get(live[i].brand_profile_id)
                  for i in ids}
        sections: dict[UUID, dict[str, Any]] = {}
        for campaign_id in ids:
            if campaign_id in stored:
                r = stored[campaign_id]
                row = recommendation_row(
                    campaign_id=campaign_id, creator_id=creator_id, creator_name=None,
                    rank=r.final_rank, eligibility_status=_status(r.eligibility_status),
                    sb=float(r.brand_side_score), sc=float(r.creator_side_score),
                    sr=float(r.reciprocal_score), components=r.components or {},
                    review=review.get(campaign_id, []),
                    verified=verified_from(evidence.get(r.id, [])), reason_side="creator")
            elif campaign_id in scored:
                r = scored[campaign_id]
                row = recommendation_row(
                    campaign_id=campaign_id, creator_id=creator_id, creator_name=None,
                    rank=None, eligibility_status=r.eligibility_status,
                    sb=float(r.brand_side_score or 0.0), sc=float(r.creator_side_score or 0.0),
                    sr=float(r.reciprocal_score or 0.0),
                    components=components_for_storage(r, CREATOR_TO_BRAND),
                    review=review.get(campaign_id, []), verified=verified_from(r.evidence),
                    reason_side="creator")
            else:
                continue
            campaign = live[campaign_id]
            req = requirements.get(campaign_id)
            brand = brands.get(campaign.brand_profile_id)
            # The same card fields as B11 (DiscoveryService.opportunities_for_user.card).
            sections[campaign_id] = row.model_dump(mode="json") | {
                "title": campaign.title,
                "brand_id": str(campaign.brand_profile_id),
                "brand_name": brand.brand_name if brand else None,
                "starts_on": campaign.starts_on.isoformat() if campaign.starts_on else None,
                "ends_on": campaign.ends_on.isoformat() if campaign.ends_on else None,
                "budget_per_creator": float(req.max_rate_inr)
                if req is not None and req.max_rate_inr is not None else None,
                "brief_excerpt": (campaign.brief or campaign.raw_brief or "")[:280],
                "deliverables": list(req.deliverables or []) if req else [],
                "languages": list(req.languages or []) if req else []}
        not_open = {i: codes for i, codes in fails.items() if i not in sections}
        return sections, not_open


# ---- documents (A04 / A04b) -------------------------------------------------------------------

DOCUMENT_HITS = 3
SNIPPET = 90


def passage(text: str, query: str, width: int = SNIPPET) -> str:
    """About ``width`` characters of ``text`` around the first searched word, "…" where cut."""
    flat = " ".join(text.split())
    words = [w for w in _words(query).split() if len(w) >= 2]
    lower = flat.lower()
    at = min((i for i in (lower.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - 25)
    cut = flat[start:start + width]
    return ("…" if start else "") + cut + ("…" if start + width < len(flat) else "")


def documents_for(db: Any, actor: User, role: str, q: str,
                  limit: int = DOCUMENT_HITS) -> list[DocumentSearchHit]:
    """The documents the active role may read whose text matches the words, best passage first:
    a brand's own READY documents, or those shared with a creator's linked campaigns (the same
    SQL scope as Knowledge). Keyword search only; no model and no LLM call."""
    if role == "CREATOR":
        profile = CreatorRepository(db).get_by_user(actor.id)
        scope = CreatorScope(creator_id=profile.id if profile else None)
    else:
        brand = BrandRepository(db).get_by_user(actor.id)
        scope = BrandScope(brand_profile_id=brand.id if brand else None)
    words = keyword_query(q)
    if not words:
        return []
    repo = ChunkSearchRepository(db)
    candidates = repo.keyword_candidates(words, scope, n=limit * 4)
    chunks = repo.chunks([c.chunk_id for c in candidates])
    hits, seen = [], set()
    for candidate in candidates:  # best passage per document
        chunk = chunks.get(candidate.chunk_id)
        if chunk is None or chunk.document_id in seen:
            continue
        seen.add(chunk.document_id)
        hits.append(DocumentSearchHit(document_id=chunk.document_id, title=chunk.title,
                                      page=chunk.page_from, snippet=passage(chunk.text, q)))
        if len(hits) >= limit:
            break
    return hits
