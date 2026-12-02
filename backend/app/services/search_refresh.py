"""Keep brand, campaign and creator search vectors current after a save.

A brand's vector reads its description, industry, vertical and active products (name,
description, category); a campaign's reads its brief, category and product; a creator's reads
the profile (name, headline, bio, categories, topics) and the captions of the newest posts.
Saving a brand (products included), a campaign or a creator profile (connecting an account
included, which brings new posts) re-encodes the affected rows after the response is sent.
Only rows whose source text changed are written, and only public brands, published campaigns
and discoverable creators have vectors (app/repositories/search_repo.py). A missing model or any
failure is logged and never fails the save: ``python -m scripts.search_index rebuild`` catches up.
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models.campaign import Campaign
from app.schemas.search import SearchKind

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _encoder():
    """One encoder per process: the model weights load once, on the first refresh."""
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings

    return E5SearchEncoder(settings.search_model_path)


def refresh_brand(bind: Engine, brand_id: UUID) -> None:
    """The brand's vector and its campaigns' (their text carries the product description).
    ``bind`` is the engine the request saved through, so the refresh reads the same database."""
    _refresh(bind, brand_id=brand_id)


def refresh_campaign(bind: Engine, campaign_id: UUID) -> None:
    _refresh(bind, campaign_id=campaign_id)


def refresh_creator(bind: Engine, creator_id: UUID) -> None:
    _refresh(bind, creator_id=creator_id)


_in_flight: set[tuple[SearchKind, UUID]] = set()
_in_flight_lock = threading.Lock()


def refresh_missing(bind: Engine, ids: set[tuple[SearchKind, UUID]]) -> None:
    """Self-heal: encode the entities a search found without a current vector (saved through a
    backend without the model, or by a script). Entities already being encoded in this process
    are skipped, so concurrent searches do not encode the same rows twice."""
    from app.core.config import settings

    if not settings.search_refresh_on_save:
        return
    with _in_flight_lock:
        todo = ids - _in_flight
        _in_flight.update(todo)
    if not todo:
        return
    try:
        db = Session(bind=bind)
        try:
            _index(db, todo)
        finally:
            db.close()
    finally:
        with _in_flight_lock:
            _in_flight.difference_update(todo)


def _refresh(
    bind: Engine, *, brand_id: UUID | None = None, campaign_id: UUID | None = None,
    creator_id: UUID | None = None,
) -> None:
    from app.core.config import settings

    if not settings.search_refresh_on_save:
        return
    db = Session(bind=bind)
    try:
        ids: set[tuple[SearchKind, UUID]] = set()
        if brand_id is not None:
            ids.add((SearchKind.BRAND, brand_id))
            ids.update(
                (SearchKind.CAMPAIGN, cid)
                for cid in db.scalars(
                    select(Campaign.id).where(Campaign.brand_profile_id == brand_id)
                )
            )
        if campaign_id is not None:
            ids.add((SearchKind.CAMPAIGN, campaign_id))
        if creator_id is not None:
            ids.add((SearchKind.CREATOR, creator_id))
    except Exception:
        db.close()
        logger.exception("Search vector refresh failed")
        return
    try:
        _index(db, ids)
    finally:
        db.close()


def _index(db: Session, ids: set[tuple[SearchKind, UUID]]) -> None:
    """Encode these entities' changed vectors. Never raises: a failure is logged."""
    from app.ai.embeddings.search_encoder import EncoderUnavailable
    from app.services.search import SearchIndexService

    try:
        # Only public brands, published campaigns and discoverable creators have vectors: nothing
        # to encode otherwise, and the model is not loaded.
        docs = SearchIndexService.documents_for(db, ids)
        if not docs:
            return
        result = SearchIndexService(db, _encoder()).index(docs)
        if result["written"]:
            logger.info("Search vectors refreshed: %s", result)
    except EncoderUnavailable:
        logger.warning("Search model unavailable; vectors not refreshed (run a rebuild later)")
    except Exception:
        db.rollback()
        logger.exception("Search vector refresh failed")
