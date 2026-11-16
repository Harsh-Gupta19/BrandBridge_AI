"""Global search (step 13): one box, four groups, two ways to match.

1. **Name matches** come first: the words in the box matched a creator's name, headline or
   handle, a campaign title, a brand name or industry, a product name or category (ILIKE).
2. **Meaning matches** follow: the query is encoded once with the same multilingual encoder
   that built every stored vector (role ``query``), and each group's current vectors are
   searched by cosine similarity through the existing HNSW indexes. Hindi, Hinglish and
   English queries work because the encoder does.

Brands have no vectors of their own until Global Search's indexer runs, so brand meaning
matches are rolled up from their campaigns' and products' similarities. Groups are ranked
separately: a 0.78 creator and a 0.78 campaign are not equally good hits because the text
recipes differ. Without the ML stack (the base API image) the service returns name matches
only and says so (``semantic: false``). No Elasticsearch: Postgres covers both.

Visibility is applied in the repository's SQL (discoverable and published rows only).
Read-only: nothing here writes.
"""

from __future__ import annotations

import time
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import EncoderUnavailableError, TextEncoder, get_encoder
from app.core.config import settings
from app.models.user import User
from app.repositories.search_repo import SearchRepository
from app.repositories.social_repo import SocialRepository
from app.schemas.search import SEARCH_KINDS, SearchHitOut, SearchOut

MIN_QUERY = 2
MAX_QUERY = 200


class SearchError(Exception):
    pass


class SearchService:
    def __init__(self, db: Session, encoder: TextEncoder | None = None) -> None:
        self._db = db
        self._repo = SearchRepository(db)
        self._social = SocialRepository(db)
        self._encoder = encoder
        self._encoder_tried = encoder is not None

    def _get_encoder(self) -> TextEncoder | None:
        if not self._encoder_tried:
            self._encoder_tried = True
            try:
                self._encoder = get_encoder()
            except EncoderUnavailableError:
                self._encoder = None
        return self._encoder

    def search(
        self, user: User, query: str, *, kinds: list[str] | None = None, limit: int = 5
    ) -> SearchOut:
        del user  # every signed-in account sees the same public rows; kept for later rules
        term = " ".join(query.split())
        if len(term) < MIN_QUERY:
            raise SearchError("Type at least two characters.")
        term = term[:MAX_QUERY]
        wanted = [k for k in (kinds or SEARCH_KINDS) if k in SEARCH_KINDS] or list(SEARCH_KINDS)
        started = time.perf_counter()

        encoder = self._get_encoder()
        vector: list[float] | None = None
        if encoder is not None:
            [vector] = encoder.encode([term], kind="query")

        groups: dict[str, list[SearchHitOut]] = {}
        for kind in wanted:
            groups[kind] = self._group(kind, term, vector, limit)
        latency = int((time.perf_counter() - started) * 1000)
        return SearchOut(
            query=term,
            groups=groups,
            semantic=vector is not None,
            encoder=encoder.name if encoder is not None else None,
            latency_ms=latency,
        )

    # ---- one group -------------------------------------------------------------------

    def _group(
        self, kind: str, term: str, vector: list[float] | None, limit: int
    ) -> list[SearchHitOut]:
        by_name = getattr(self._repo, f"{kind}_by_name")(term, limit)
        ordered: list[tuple[UUID, str, float | None]] = [(i, "name", None) for i in by_name]
        seen = set(by_name)
        if vector is not None:
            for owner_id, similarity in self._nearest(kind, vector, limit):
                if owner_id not in seen and len(ordered) < limit * 2:
                    ordered.append((owner_id, "similar", round(similarity, 3)))
                    seen.add(owner_id)
        return self._hydrate(kind, ordered)[:limit]

    def _nearest(self, kind: str, vector: list[float], limit: int) -> list[tuple[UUID, float]]:
        if kind != "brands":
            return self._repo.nearest(kind, vector, limit=limit, ef_search=settings.hnsw_ef_search)
        # Brands: their own vectors when the search indexer has written them, else a roll-up
        # of what their campaigns and products matched.
        own = self._repo.nearest("brands", vector, limit=limit, ef_search=settings.hnsw_ef_search)
        if own:
            return own
        best: dict[UUID, float] = {}
        campaigns = self._repo.campaigns(
            [c for c, _ in self._repo.nearest("campaigns", vector, limit=limit * 3)]
        )
        for campaign_id, similarity in self._repo.nearest("campaigns", vector, limit=limit * 3):
            campaign = campaigns.get(campaign_id)
            if campaign is not None:
                best[campaign.brand_profile_id] = max(
                    best.get(campaign.brand_profile_id, 0.0), similarity
                )
        products = self._repo.products(
            [p for p, _ in self._repo.nearest("products", vector, limit=limit * 3)]
        )
        for product_id, similarity in self._repo.nearest("products", vector, limit=limit * 3):
            product = products.get(product_id)
            if product is not None:
                best[product.brand_id] = max(best.get(product.brand_id, 0.0), similarity)
        return sorted(best.items(), key=lambda kv: kv[1], reverse=True)[:limit]

    # ---- rows to hits ----------------------------------------------------------------

    def _hydrate(
        self, kind: str, ordered: list[tuple[UUID, str, float | None]]
    ) -> list[SearchHitOut]:
        ids = [i for i, _, _ in ordered]
        hits: list[SearchHitOut] = []
        if kind == "creators":
            rows = self._repo.creators(ids)
            accounts = self._social.accounts_for(ids)
            for creator_id, reason, similarity in ordered:
                c = rows.get(creator_id)
                if c is None:
                    continue
                platforms = sorted({str(getattr(a.platform, "value", a.platform)) for a in accounts.get(creator_id, [])})  # fmt: skip
                hits.append(SearchHitOut(
                    kind=kind, id=c.id, title=c.display_name,
                    subtitle=" · ".join(x for x in [c.headline, c.city] if x) or None,
                    reason=reason, similarity=similarity,
                    tags=[*list(c.categories or [])[:4], *platforms],
                    brand_id=None, campaign_id=None,
                ))  # fmt: skip
        elif kind == "campaigns":
            rows = self._repo.campaigns(ids)
            brands = self._repo.brands([c.brand_profile_id for c in rows.values()])
            for campaign_id, reason, similarity in ordered:
                c = rows.get(campaign_id)
                if c is None:
                    continue
                brand = brands.get(c.brand_profile_id)
                hits.append(SearchHitOut(
                    kind=kind, id=c.id, title=c.title,
                    subtitle=" · ".join(x for x in [brand.brand_name if brand else None, c.objective] if x) or None,
                    reason=reason, similarity=similarity,
                    tags=list(c.creator_categories or [])[:4] + list(c.preferred_platforms or [])[:3],
                    brand_id=c.brand_profile_id, campaign_id=c.id,
                ))  # fmt: skip
        elif kind == "brands":
            rows = self._repo.brands(ids)
            opener = self._repo.published_campaign_per_brand(list(rows))
            for brand_id, reason, similarity in ordered:
                b = rows.get(brand_id)
                if b is None:
                    continue
                hits.append(SearchHitOut(
                    kind=kind, id=b.id, title=b.brand_name,
                    subtitle=" · ".join(x for x in [b.industry, b.city] if x) or None,
                    reason=reason, similarity=similarity,
                    tags=[b.vertical] if getattr(b, "vertical", None) else [],
                    brand_id=b.id, campaign_id=opener.get(b.id),
                ))  # fmt: skip
        elif kind == "products":
            rows = self._repo.products(ids)
            brands = self._repo.brands([p.brand_id for p in rows.values()])
            opener = self._repo.published_campaign_per_brand(list(brands))
            for product_id, reason, similarity in ordered:
                p = rows.get(product_id)
                if p is None:
                    continue
                brand = brands.get(p.brand_id)
                hits.append(SearchHitOut(
                    kind=kind, id=p.id, title=p.name,
                    subtitle=" · ".join(x for x in [brand.brand_name if brand else None, p.category] if x) or None,
                    reason=reason, similarity=similarity,
                    tags=[p.category] if p.category else [],
                    brand_id=p.brand_id, campaign_id=opener.get(p.brand_id),
                ))  # fmt: skip
        return hits
