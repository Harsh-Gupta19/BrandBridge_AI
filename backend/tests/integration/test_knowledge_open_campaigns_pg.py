"""A creator can ask about a published campaign's product sheet without applying.

Reuses the knowledge API world: brand b has one campaign with a shared product sheet and an
internal guide; ``loner`` is a creator with no link to anything. Publishing campaign b opens its
product sheet to loner, and nothing else of brand b's: not an internal document, not a shared
brand-wide guideline, not a campaign-attached document, not an AI sample guideline.

Set TEST_DATABASE_URL to run.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.ai.rag.scope import CreatorScope
from app.api.v1.endpoints import knowledge as endpoint
from app.core.config import settings
from app.database.session import get_db
from app.repositories.chunk_search_repo import ChunkSearchRepository
from app.services.knowledge_campaigns import KnowledgeCampaignNotFound, KnowledgeCampaignsService
from tests.integration import test_knowledge_api_pg as knowledge

engine, db, world = knowledge.engine, knowledge.db, knowledge.world
_ask = knowledge._ask


@pytest.fixture(autouse=True)
def use_test_session(world, db):
    overrides = world["client"].app.dependency_overrides
    overrides[get_db] = lambda: db
    overrides[endpoint.get_knowledge_campaigns_service] = lambda: KnowledgeCampaignsService(db)
    yield
    overrides.pop(get_db, None)
    overrides.pop(endpoint.get_knowledge_campaigns_service, None)


def publish(db, who, *, campaign=True, brand=True):
    db.execute(sa.text(
        "UPDATE campaigns SET status = 'PUBLISHED', is_discoverable = :c WHERE id = :i"),
        {"c": campaign, "i": who["campaign"]})
    db.execute(sa.text("UPDATE brand_profiles SET is_discoverable = :b WHERE id = :i"),
               {"b": brand, "i": who["brand"]})
    db.flush()


def extra_documents(world, db, tmp_path):
    """A shared brand-wide guideline and a shared campaign document of brand b."""
    b = world["b"]
    guideline = knowledge._sheet(db, tmp_path, b["brand"], b["user"].id, "Shared guideline b",
                                 visibility="SHARED_WITH_CREATORS", product_id=None)
    attached = knowledge._sheet(db, tmp_path, b["brand"], b["user"].id, "Campaign brief b",
                                visibility="SHARED_WITH_CREATORS", product_id=None)
    db.execute(sa.text("UPDATE documents SET campaign_id = :c WHERE id = :d"),
               {"c": b["campaign"], "d": attached})
    db.flush()
    return guideline, attached


def test_an_unpublished_campaign_stays_closed_to_an_unlinked_creator(world, db):
    for kwargs in ({}, {"campaign": False}, {"brand": False}):
        publish(db, world["b"], campaign=kwargs.get("campaign", True), brand=kwargs.get("brand", True))
        if kwargs:
            assert _ask(world, "loner", campaign_id=world["b"]["campaign"]).status_code == 404
    db.execute(sa.text("UPDATE campaigns SET status = 'DRAFT' WHERE id = :i"),
               {"i": world["b"]["campaign"]})
    assert _ask(world, "loner", campaign_id=world["b"]["campaign"]).status_code == 404


def test_published_campaign_opens_its_product_sheet_to_any_creator(world, db):
    publish(db, world["b"])
    response = _ask(world, "loner", campaign_id=world["b"]["campaign"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ANSWERED"
    assert {c["document_id"] for c in body["citations"]} == {str(world["b"]["sheet"])}
    # the product of that campaign may be named too; another brand's (unpublished) may not
    assert _ask(world, "loner", campaign_id=world["b"]["campaign"],
                product_id=world["b"]["product"]).status_code == 200
    assert _ask(world, "loner", campaign_id=world["b"]["campaign"],
                product_id=world["a"]["product"]).status_code == 404
    assert _ask(world, "loner", campaign_id=world["a"]["campaign"]).status_code == 404
    assert _ask(world, "loner", product_id=world["b"]["product"]).status_code == 404


def test_without_a_campaign_an_unlinked_creator_still_gets_nothing(world, db):
    publish(db, world["b"])
    body = _ask(world, "loner").json()
    assert (body["status"], body["citations"]) == ("NOT_COVERED", [])


def test_only_the_product_sheet_is_open_never_a_guideline_or_campaign_document(world, db, tmp_path):
    guideline, attached = extra_documents(world, db, tmp_path)
    publish(db, world["b"])
    scope = CreatorScope(world["loner"]["creator"], open_campaign_id=world["b"]["campaign"])
    found = ChunkSearchRepository(db).keyword_candidates("humid weather", scope, 50)
    documents = {c.document_id for c in found}
    assert documents == {world["b"]["sheet"]}
    assert not documents & {world["b"]["internal"], guideline, attached}
    # without the open campaign the same creator sees nothing at all
    assert ChunkSearchRepository(db).keyword_candidates(
        "humid weather", CreatorScope(world["loner"]["creator"]), 50) == []


def test_a_linked_creator_keeps_full_access(world, db, tmp_path):
    _guideline, attached = extra_documents(world, db, tmp_path)
    db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, status, "
                       "initiated_by) VALUES (:i, :c, :cr, 'SUBMITTED', 'CREATOR')"),
               {"i": uuid4(), "c": world["b"]["campaign"], "cr": world["creator"]["creator"]})
    publish(db, world["b"])
    scope = CreatorScope(world["creator"]["creator"])
    documents = {c.document_id for c in ChunkSearchRepository(db).keyword_candidates(
        "humid weather", scope, 50)}
    # linked: the product sheet and the campaign's own document, as before this change
    assert {attached, world["b"]["sheet"]} <= documents


def test_the_brand_list_and_the_campaign_say_open_with_only_the_product_sheet(world, db, tmp_path):
    extra_documents(world, db, tmp_path)
    publish(db, world["b"])
    service = KnowledgeCampaignsService(db)
    me = world["loner"]["user"]
    # not published to anyone else: the unfiltered list (the creator's own campaigns) is empty
    assert service.list(me).items == []
    listed = service.list(me, brand_id=world["b"]["brand"]).items
    assert [(i.campaign_id, i.link, i.askable) for i in listed] == [
        (world["b"]["campaign"], "open", True)]
    assert (listed[0].documents.ready, listed[0].documents.failed) == (1, 0)
    item = service.get(me, world["b"]["campaign"])
    assert item.link == "open" and item.askable
    assert [d.document_type for d in item.shared_documents] == ["PRODUCT_SHEET"]
    with pytest.raises(KnowledgeCampaignNotFound):
        service.get(me, world["a"]["campaign"])  # brand a's is not published
    assert service.list(me, brand_id=world["a"]["brand"]).items == []


def test_an_open_campaign_never_offers_an_ai_sample(world, db, monkeypatch):
    monkeypatch.setattr(settings, "rag_sample_guidelines_enabled", True)
    publish(db, world["b"])
    sample = knowledge.uuid4()
    db.execute(sa.text(
        "INSERT INTO documents (id, owner_type, owner_id, brand_profile_id, document_type, "
        "visibility, title, filename, storage_uri, mime_type, checksum, uploaded_by, ingest_status) "
        "VALUES (:i, 'BRAND', :b, :b, 'GUIDELINE', 'SHARED_WITH_CREATORS', 'b - sample', :f, "
        "'file:///x', 'text/markdown', :ck, :u, 'READY')"),
        {"i": sample, "b": world["b"]["brand"], "f": f"ai-sample-guideline-{world['b']['brand']}.md",
         "ck": uuid4().hex, "u": world["b"]["user"].id})
    db.execute(sa.text(
        "INSERT INTO document_chunks (id, document_id, chunk_index, chunk_text, metadata) "
        "VALUES (:c, :d, 0, 'Sample guideline. Payment within 15 days.', "
        "'{\"provenance\": \"AI_SAMPLE\"}'::jsonb)"), {"c": uuid4(), "d": sample})
    item = KnowledgeCampaignsService(db).get(world["loner"]["user"], world["b"]["campaign"])
    assert {d.source_kind for d in item.shared_documents} == {"DOCUMENT"}
    scope = CreatorScope(world["loner"]["creator"], include_ai_samples=True,
                         open_campaign_id=world["b"]["campaign"])
    found = ChunkSearchRepository(db).keyword_candidates("payment sample guideline days", scope, 20)
    assert UUID(str(sample)) not in {c.document_id for c in found}
