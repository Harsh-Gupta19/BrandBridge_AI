"""Search visibility, hybrid ranking, cache invalidation and authenticated API contracts."""

import json
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable
from app.api.deps import get_current_user
from app.api.v1.endpoints import search as endpoints
from app.core import content_policy as policy
from app.core.config import Settings
from app.database.base import Base
from app.database.session import get_db
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import BrandProductStatus, CampaignStatus, DataProvenance, UserRole
from app.models.search_representation import BrandRepresentation
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.search_repo import SearchRepository
from app.schemas.search import SearchDocument, SearchKind, SearchRequest
from app.services.search import (
    SearchIndexService,
    SearchIndexUnavailable,
    SearchService,
    representation_version,
)


@compiles(JSONB, "sqlite")
def compile_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


class FakeEncoder:
    name = "test-e5"
    revision = "fixed"
    recipe = "test-recipe-v1"

    def __init__(self):
        self.encoded = 0

    @staticmethod
    def vector(text):
        vector = np.zeros(384, dtype=np.float32)
        index = 0 if "protein" in text.lower() else (1 if "gadget" in text.lower() else 2)
        vector[index] = 1
        return vector

    def documents(self, documents):
        self.encoded += len(documents)
        return np.stack([self.vector(doc.text) for doc in documents])

    def query(self, text):
        return self.vector(text)


def _pinned_folder(tmp_path):
    """A model folder named like the pinned snapshot (the weights are never loaded here)."""
    folder = tmp_path / policy.ENCODER_REVISION
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    return folder


def test_search_rag_and_content_pin_one_encoder_revision(tmp_path, monkeypatch):
    """One encoder for the whole system: search (documents and queries), RAG and content
    intelligence read the same name and revision, and any other snapshot is refused."""
    from app.core.config import settings
    from app.ml.inference.content_encoder import PinnedContentEncoder
    from app.services import knowledge

    assert policy.ENCODER_REVISION == "fd1525a9fd15316a2d503bf26ab031a61d056e98"
    assert E5SearchEncoder.name == policy.ENCODER_NAME == settings.embedding_model
    assert issubclass(PinnedContentEncoder, E5SearchEncoder)  # content clusters: the same class

    pinned = _pinned_folder(tmp_path)
    assert E5SearchEncoder(pinned).revision == policy.ENCODER_REVISION  # search

    monkeypatch.setattr(settings, "search_model_path", pinned)  # RAG: the same class and folder
    knowledge._build_default_encoder.cache_clear()
    try:
        rag = knowledge._build_default_encoder()
        assert (rag.name, rag.revision) == (policy.ENCODER_NAME, policy.ENCODER_REVISION)
    finally:
        knowledge._build_default_encoder.cache_clear()

    staged = tmp_path / "encoder_staged"  # the Output01 folder names its revision in a file
    staged.mkdir()
    (staged / "config.json").write_text("{}")
    (staged / "encoder_reference.json").write_text(
        json.dumps({"encoder_revision": policy.ENCODER_REVISION}))
    assert E5SearchEncoder(staged).revision == policy.ENCODER_REVISION

    other = tmp_path / "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    other.mkdir()
    (other / "config.json").write_text("{}")
    with pytest.raises(EncoderUnavailable, match="different revision"):
        E5SearchEncoder(other)
    (staged / "encoder_reference.json").write_text(json.dumps({"encoder_revision": other.name}))
    with pytest.raises(EncoderUnavailable, match="different revision"):
        E5SearchEncoder(staged)


def test_a_row_stored_under_another_revision_is_stale():
    doc = SearchDocument(kind=SearchKind.BRAND, id=uuid4(), title="t", text="x",
                         brand_id=None)
    now, old = FakeEncoder(), FakeEncoder()
    old.revision = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    assert representation_version(doc, now) != representation_version(doc, old)


def test_encoder_defers_loading_weights_until_text_encoding(tmp_path, monkeypatch):
    tmp_path = _pinned_folder(tmp_path)
    loaded = []

    def unavailable(*args, **kwargs):
        loaded.append(True)
        raise RuntimeError("No weights installed")

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(
        SentenceTransformer=unavailable,
    ))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    encoder = E5SearchEncoder(tmp_path)
    assert encoder.revision == tmp_path.name == policy.ENCODER_REVISION
    assert encoder.model is None and not loaded
    with pytest.raises(EncoderUnavailable, match="could not be loaded"):
        encoder.query("protein")
    assert loaded == [True]


def test_lazy_encoder_reuses_model_and_preserves_chunk_pooling(tmp_path, monkeypatch):
    tmp_path = _pinned_folder(tmp_path)
    loads = []
    encoded = []

    class Model:
        def __init__(self, path, local_files_only):
            loads.append((path, local_files_only))
            self.tokenizer = SimpleNamespace(
                encode=lambda *args, **kwargs: list(range(401)),
                decode=lambda tokens: str(len(tokens)),
            )

        def encode(self, chunks, **kwargs):
            encoded.append(chunks)
            assert kwargs["normalize_embeddings"] is True
            vectors = np.zeros((2, 384), dtype=np.float32)
            vectors[0, 0] = vectors[1, 1] = 1
            return vectors

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(
        SentenceTransformer=Model,
    ))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    encoder = E5SearchEncoder(tmp_path)
    first = encoder.query("protein")
    second = encoder.query("recipes")
    assert loads == [(str(tmp_path), True)]
    assert encoded == [["query: 400", "query: 1"], ["query: 400", "query: 1"]]
    np.testing.assert_allclose(first[:2], [2 ** -0.5, 2 ** -0.5])
    np.testing.assert_array_equal(first, second)
    assert np.isclose(np.linalg.norm(first), 1)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def add_now(connection, _record):
        connection.create_function("now", 0, lambda: datetime.now(UTC).isoformat())

    names = {"users", "brand_profiles", "brand_products", "creator_profiles",
             "campaigns", "campaign_requirements", "creator_content_items",
             "creator_representations", "brand_representations", "campaign_representations"}
    Base.metadata.create_all(engine, tables=[
        table for name, table in Base.metadata.tables.items() if name in names
    ])
    with Session(engine) as session:
        def user():
            row = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
            session.add(row)
            session.flush()
            return row

        food = BrandProfile(user_id=user().id, brand_name="Protein Kitchen",
                            description="Protein recipes and nutrition", is_discoverable=True,
                            contact_email="private-contact@example.com", gstin=None)
        tech = BrandProfile(user_id=user().id, brand_name="Gadget House",
                            description="Gadget reviews", is_discoverable=True)
        hidden = BrandProfile(user_id=user().id, brand_name="Secret Brand",
                              description="protein", is_discoverable=False)
        session.add_all([food, tech, hidden])
        session.flush()
        session.add(BrandProduct(brand_id=food.id, name="Protein snack",
                                 description="Millet snack", category="food"))
        session.add_all([
            CreatorProfile(user_id=user().id, display_name="Recipe Creator",
                           bio="Protein recipes", is_discoverable=True),
            CreatorProfile(user_id=user().id, display_name="Hidden Creator",
                           bio="protein", is_discoverable=False),
        ])
        for title, status, visible, confirmed, brand in [
            ("Protein launch", CampaignStatus.PUBLISHED, True, True, food),
            ("Draft secret", CampaignStatus.DRAFT, True, True, food),
            ("Invitation secret", CampaignStatus.PUBLISHED, False, True, food),
            ("Unconfirmed secret", CampaignStatus.PUBLISHED, True, False, food),
            ("Hidden brand campaign", CampaignStatus.PUBLISHED, True, True, hidden),
        ]:
            campaign = Campaign(brand_profile_id=brand.id, title=title, brief="protein",
                                status=status, is_discoverable=visible)
            session.add(campaign)
            session.flush()
            session.add(CampaignRequirement(
                campaign_id=campaign.id,
                confirmed_at=datetime.now(UTC) if confirmed else None,
            ))
        session.commit()
        SearchIndexService(session, FakeEncoder()).rebuild()
        yield session
    engine.dispose()


def test_corpus_contains_only_public_entities_and_no_private_fields(db):
    docs = SearchRepository(db).documents()
    assert {doc.title for doc in docs} == {
        "Protein Kitchen", "Gadget House", "Recipe Creator", "Protein launch"
    }
    payload = " ".join(doc.model_dump_json() for doc in docs)
    assert "private-contact" not in payload
    assert "Millet snack" in payload


def test_categories_in_the_search_text_are_taxonomy_display_names(db):
    creator = db.scalar(select(CreatorProfile).where(CreatorProfile.display_name == "Recipe Creator"))
    creator.categories = ["food", "beauty_and_personal_care__skincare", "fitness", "Knitting"]
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.vertical = "fitness"
    show = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Gadget House"))
    show.vertical = "entertainment"
    campaign = db.scalar(select(Campaign).where(Campaign.title == "Protein launch"))
    requirements = db.get(CampaignRequirement, campaign.id)
    requirements.category, requirements.preferred_categories = "entertainment", ["comedy", "yoga"]
    db.flush()
    docs = {doc.title: doc.text.split("\n") for doc in SearchRepository(db).documents()}

    assert "Food & cooking, Beauty & personal care / Skincare, Health & wellness, Knitting" in (
        docs["Recipe Creator"])
    assert "Health & wellness" in docs["Protein Kitchen"]
    # an ambiguous stored word is resolved: by the campaign's preferred categories ...
    assert "Comedy" in docs["Protein launch"]
    assert "Comedy, Health & wellness" in docs["Protein launch"]
    # ... and for a brand with no campaigns, by the default
    assert "Film & TV" in docs["Gadget House"]
    text = " ".join(line for lines in docs.values() for line in lines)
    for raw in ("food_and_cooking", "beauty_and_personal_care", "entertainment", "fitness", "yoga"):
        assert raw not in text, raw


def test_caption_projection_preserves_the_same_400_unicode_characters(db):
    creator = db.scalar(select(CreatorProfile).where(CreatorProfile.display_name == "Recipe Creator"))
    caption = "कखग" * 140 + "NotPartOfEmbedding"
    db.add(CreatorContentItem(
        creator_id=creator.id, caption=caption, published_at=datetime.now(UTC),
        data_provenance=DataProvenance.CREATOR_PROVIDED,
    ))
    db.commit()
    doc = next(doc for doc in SearchRepository(db).documents()
               if doc.kind == SearchKind.CREATOR and doc.id == creator.id)
    assert doc.text.splitlines()[-1] == caption[:400]
    assert "NotPartOfEmbedding" not in doc.text


def test_brand_embedding_uses_active_products_and_excludes_brand_name(db):
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    db.add(BrandProduct(
        brand_id=brand.id, name="RetiredProductMarker", description="RetiredDescriptionMarker",
        category="retired-category", status=BrandProductStatus.RETIRED,
    ))
    db.commit()
    doc = next(doc for doc in SearchRepository(db).documents()
               if doc.kind == SearchKind.BRAND and doc.id == brand.id)
    assert doc.title == "Protein Kitchen"
    assert "Protein Kitchen" not in doc.text
    assert all(value in doc.text for value in [
        "Protein recipes and nutrition", "Protein snack", "Millet snack", "food",
    ])
    assert "RetiredProductMarker" not in doc.text
    assert "RetiredDescriptionMarker" not in doc.text
    assert "retired-category" not in doc.text
    stored = db.scalar(select(BrandRepresentation).where(
        BrandRepresentation.brand_id == brand.id, BrandRepresentation.is_current.is_(True),
    ))
    assert stored.source_text == doc.text
    # A partial brand-name query still matches through keywords, independent of embeddings.
    result = SearchService(db, FakeEncoder()).search(SearchRequest(q="Kitchen", kind="brand"))
    assert result.items[0].id == brand.id and result.items[0].lexical_score == 3
    assert result.items[0].reason == "Keyword relevance"


def test_product_change_refreshes_brand_vector_and_product_semantic_search(db):
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Gadget House"))
    db.add(BrandProduct(
        brand_id=brand.id, name="Protein supplement", description="Nutrition mix", category="food",
    ))
    db.commit()
    encoder = FakeEncoder()
    with pytest.raises(SearchIndexUnavailable):
        SearchService(db, encoder).search(SearchRequest(q="protein", kind="brand"))
    assert SearchIndexService(db, encoder).rebuild() == {
        "total": 4, "written": 1, "unchanged": 3,
    }
    result = SearchService(db, encoder).search(SearchRequest(q="protein", kind="brand"))
    hit = next(item for item in result.items if item.id == brand.id)
    assert hit.semantic_similarity == 1


def test_both_semantic_and_keyword_results_are_searchable(db):
    service = SearchService(db, FakeEncoder())
    response = service.search(SearchRequest(q="protein"))
    assert len(response.items) == 3
    assert {hit.kind for hit in response.items} == set(SearchKind)
    assert all(hit.semantic_similarity == 1 for hit in response.items)
    exact = service.search(SearchRequest(q="Gadget House"))
    assert exact.items[0].title == "Gadget House"
    assert exact.items[0].lexical_score > 2


def test_kind_filter_pagination_and_counts(db):
    service = SearchService(db, FakeEncoder())
    response = service.search(SearchRequest(q="protein", kind="brand", limit=1))
    assert response.total == 1
    assert response.counts[SearchKind.CAMPAIGN] == 1
    assert response.items[0].kind == SearchKind.BRAND
    assert service.search(SearchRequest(q="protein", offset=3)).items == []


def test_creator_search_scope_filters_before_counts_and_pagination(db):
    service = SearchService(db, FakeEncoder())
    response = service.search(SearchRequest(q="protein"), actor_kind=SearchKind.CREATOR)
    assert {item.kind for item in response.items} == {SearchKind.BRAND, SearchKind.CAMPAIGN}
    assert response.total == 2
    assert response.counts[SearchKind.CREATOR] == 0
    assert service.search(
        SearchRequest(q="protein", offset=1, limit=1), actor_kind=SearchKind.CREATOR,
    ).items == response.items[1:]
    forbidden = service.search(
        SearchRequest(q="protein", kind=SearchKind.CREATOR), actor_kind=SearchKind.CREATOR,
    )
    assert forbidden.total == 0 and forbidden.items == []


def test_api_uses_authenticated_creator_role_for_search_scope(db):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[endpoints.search_service] = lambda: SearchService(db, FakeEncoder())
    api.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(), roles=[UserRoleRow(role=UserRole.CREATOR)],
    )
    with TestClient(api) as client:
        response = client.get("/search?q=protein").json()
        assert {item["kind"] for item in response["items"]} == {"brand", "campaign"}
        assert response["counts"]["creator"] == 0
        assert client.get("/search?q=protein&kind=creator").json()["items"] == []


def test_dual_role_search_uses_validated_active_role(db):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[endpoints.search_service] = lambda: SearchService(db, FakeEncoder())
    api.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(), roles=[UserRoleRow(role=UserRole.CREATOR), UserRoleRow(role=UserRole.BRAND)],
    )
    with TestClient(api) as client:
        path = "/search?q=protein&kind=creator"
        assert client.get(path, headers={"X-Active-Role": "CREATOR"}).json()["items"] == []
        assert len(client.get(path, headers={"X-Active-Role": "BRAND"}).json()["items"]) == 1
        assert client.get(path, headers={"X-Active-Role": "ADMIN"}).status_code == 403
        assert client.get(path, headers={"X-Active-Role": "invalid"}).status_code == 422


def test_creator_identity_does_not_change_global_relevance_or_write(db):
    service = SearchService(db, FakeEncoder())
    service.search(SearchRequest(q="protein"))
    assert not db.new and not db.dirty and not db.deleted
    assert SearchRepository(db).actor_user_id(SearchKind.CREATOR, uuid4()) is None


def test_rebuild_versions_changed_sources_and_preserves_history_in_database(db):
    encoder = FakeEncoder()
    index = SearchIndexService(db, encoder)
    assert index.rebuild() == {"total": 4, "written": 0, "unchanged": 4}
    assert encoder.encoded == 0
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.description = "New protein product description"
    db.commit()
    with pytest.raises(SearchIndexUnavailable):
        SearchService(db, encoder).search(SearchRequest(q="protein"))
    assert index.rebuild() == {"total": 4, "written": 1, "unchanged": 3}
    assert encoder.encoded == 1
    rows = db.scalars(select(BrandRepresentation).where(
        BrandRepresentation.brand_id == brand.id
    )).all()
    assert len(rows) == 2
    assert sum(row.is_current for row in rows) == 1
    assert all(row.encoder_revision == "fixed" for row in rows)
    assert all(len(row.source_hash) == 64 for row in rows)
    assert all(row.embedding_role == "passage" for row in rows)
    assert SearchService(db, encoder).search(SearchRequest(q="protein")).total == 3


def test_model_revision_change_requires_explicit_reindex(db):
    encoder = FakeEncoder()
    encoder.revision = "new-revision"
    with pytest.raises(SearchIndexUnavailable):
        SearchService(db, encoder).search(SearchRequest(q="protein"))
    assert SearchIndexService(db, encoder).rebuild()["written"] == 4


def test_search_reads_vectors_from_database_without_encoding_documents(db):
    encoder = FakeEncoder()
    service = SearchService(db, encoder)
    service.search(SearchRequest(q="protein"))
    assert encoder.encoded == 0
    assert db.scalar(select(func.count()).select_from(BrandRepresentation)) == 2


def test_real_search_service_setup_reads_restored_configuration(db, monkeypatch, tmp_path):
    monkeypatch.setenv("SEARCH_MODEL_PATH", str(tmp_path))
    monkeypatch.setenv("SEARCH_SEMANTIC_FLOOR", "0.6")
    configured = Settings(_env_file=None)
    assert configured.search_model_path == tmp_path
    assert configured.search_semantic_floor == 0.6
    monkeypatch.setattr(endpoints, "settings", configured)
    monkeypatch.setattr(endpoints, "get_search_encoder", lambda: FakeEncoder())
    service = endpoints.search_service(db)
    assert service.semantic_floor == 0.6
    assert service.search(SearchRequest(q="protein")).items


def test_failed_swap_restores_previous_current_representation(db, monkeypatch):
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.description = "Changed protein description"
    db.commit()
    index = SearchIndexService(db, FakeEncoder())
    save = index.representations.save

    def fail_after_insert(*args, **kwargs):
        save(*args, **kwargs)
        raise RuntimeError("Simulated write failure")

    monkeypatch.setattr(index.representations, "save", fail_after_insert)
    with pytest.raises(RuntimeError):
        index.rebuild()
    assert db.scalar(select(func.count()).select_from(BrandRepresentation)) == 2
    assert db.scalar(select(func.count()).select_from(BrandRepresentation).where(
        BrandRepresentation.is_current.is_(True)
    )) == 2


def test_empty_corpus(db):
    repository = SearchRepository(db)
    service = SearchService(db, FakeEncoder())
    service.repository = repository
    repository.documents = lambda **kwargs: []
    response = service.search(SearchRequest(q="protein"))
    assert response.total == 0 and response.items == []


def test_scoped_sources_preserve_exact_text_and_visibility(db):
    repository = SearchRepository(db)
    all_docs = repository.documents()
    kinds = {SearchKind.BRAND, SearchKind.CAMPAIGN}
    assert repository.documents(kinds=kinds) == [d for d in all_docs if d.kind in kinds]
    wanted = {(d.kind, d.id) for d in all_docs[::2]}
    assert repository.documents(entity_ids=wanted) == [
        d for d in all_docs if (d.kind, d.id) in wanted
    ]
    hidden = db.scalar(select(CreatorProfile).where(CreatorProfile.is_discoverable.is_(False)))
    assert repository.documents(entity_ids={(SearchKind.CREATOR, hidden.id)}) == []
    assert repository.documents(entity_ids=set()) == []


def test_creator_search_matches_full_corpus_ranking_without_creator_source_reads(db, monkeypatch):
    service = SearchService(db, FakeEncoder())
    request = SearchRequest(q="protein")
    scoped = service.search(request, actor_kind=SearchKind.CREATOR)
    original = service.repository.documents
    monkeypatch.setattr(service.repository, "documents", lambda **kwargs: original())
    assert service.search(request, actor_kind=SearchKind.CREATOR) == scoped


def test_api_auth_validation_and_response(db):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[endpoints.search_service] = lambda: SearchService(db, FakeEncoder())
    with TestClient(api) as client:
        assert client.get("/search?q=protein").status_code == 401
        api.dependency_overrides[get_current_user] = lambda: User(id=uuid4())
        assert client.get("/search?q=protein&kind=brand").json()["total"] == 1
        for params in ["q=", "q=%20%20", "q=protein&kind=invalid", "q=protein&limit=51"]:
            assert client.get(f"/search?{params}").status_code == 422
        brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
        brand.description = "Updated protein text"
        db.commit()
        assert client.get("/search?q=protein").status_code == 503
