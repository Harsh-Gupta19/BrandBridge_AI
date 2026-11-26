"""Hybrid retrieval on PostgreSQL: access scope enforced in SQL, and an exact term (a promo
code) among near-identical chunks: keyword search ranks it first and fusion never ranks it
below vector search alone. (With the real E5 model the code's subword tokens also put it
first for vector search on this fixture, so vector-only doesn't miss it here.)

Set TEST_DATABASE_URL to run; each test migrates its own schema to head and rolls back. The
exact-term test also needs the pinned E5 snapshot (SEARCH_MODEL_PATH).
"""

from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from app.ai.embeddings.search_encoder import pinned_snapshot_available
from app.ai.rag.scope import BrandScope, CreatorScope
from app.core.config import settings
from app.models.document import Document
from app.services.knowledge import READY, KnowledgeService
from app.services.retrieval import Retriever
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.rag_pdf import make_pdf
from tests.unit.test_knowledge_service import FakeEncoder

engine = base.engine
db = base.db

SHEET = [["Overview", *(f"Sentence {i}: the {{name}} keeps well in humid weather and travels "
                         f"well on long commutes." for i in range(6))]]


class QueryEncoder:
    """FakeEncoder's passage vectors as query vectors (only scoping is tested here)."""

    def __init__(self, encoder: FakeEncoder):
        self._encoder = encoder

    def query(self, text: str):
        return self._encoder.passages([text])[0]


def _user(db) -> UUID:
    user_id = uuid4()
    db.execute(sa.text("INSERT INTO users (id, email, hashed_password) VALUES (:i, :e, 'x')"),
               {"i": user_id, "e": f"{uuid4().hex}@example.test"})
    return user_id


def _brand(db, name: str) -> tuple[UUID, UUID]:
    user_id, brand_id = _user(db), uuid4()
    db.execute(sa.text("INSERT INTO brand_profiles (id, user_id, brand_name) VALUES (:i, :u, :n)"),
               {"i": brand_id, "u": user_id, "n": f"{name} {uuid4().hex[:6]}"})
    return brand_id, user_id


def _product(db, brand_id: UUID, name: str) -> UUID:
    product_id = uuid4()
    db.execute(sa.text("INSERT INTO brand_products (id, brand_id, name) VALUES (:i, :b, :n)"),
               {"i": product_id, "b": brand_id, "n": name})
    return product_id


def _document(db, tmp_path, brand: tuple[UUID, UUID], title: str, *, visibility: str,
              product_id: UUID | None, pages: list[list[str]], encoder) -> UUID:
    brand_id, user_id = brand
    path = tmp_path / f"{uuid4()}.pdf"
    path.write_bytes(make_pdf([[line.replace("{name}", title) for line in page]
                               for page in pages]))
    document = Document(
        id=uuid4(), owner_type="BRAND", owner_id=brand_id, brand_profile_id=brand_id,
        product_id=product_id, document_type="PRODUCT_SHEET" if product_id else "GUIDELINE",
        visibility=visibility, title=title, filename=path.name, storage_uri=path.as_uri(),
        mime_type="application/pdf", checksum=uuid4().hex, uploaded_by=user_id,
        ingest_status="PENDING",
    )
    service = KnowledgeService(db, encoder)
    service.register([document])
    assert service.ingest(document.id).status == READY
    return document.id


def _documents_seen(db, scope) -> set[UUID]:
    retriever = Retriever(db, None, candidates=50, neighbours=False)
    result = retriever.search("millet bar humid weather commutes", scope, k=50, mode="keyword")
    return {c.document_id for c in result.chunks}


def test_scope_is_enforced_in_sql_for_brands_and_creators(db, tmp_path):
    encoder = FakeEncoder()
    brand_a, brand_b = _brand(db, "Aurum"), _brand(db, "Bolt")
    bar, gum = _product(db, brand_a[0], "Millet bar"), _product(db, brand_a[0], "Millet gum")
    drink = _product(db, brand_b[0], "Millet drink")
    a_bar = _document(db, tmp_path, brand_a, "Aurum millet bar", visibility="SHARED_WITH_CREATORS",
                      product_id=bar, pages=SHEET, encoder=encoder)
    a_gum = _document(db, tmp_path, brand_a, "Aurum millet gum", visibility="SHARED_WITH_CREATORS",
                      product_id=gum, pages=SHEET, encoder=encoder)
    a_internal = _document(db, tmp_path, brand_a, "Aurum millet bar internal guide",
                           visibility="INTERNAL", product_id=None, pages=SHEET, encoder=encoder)
    b_drink = _document(db, tmp_path, brand_b, "Bolt millet drink",
                        visibility="SHARED_WITH_CREATORS", product_id=drink, pages=SHEET,
                        encoder=encoder)

    # A creator linked (by a submitted proposal) to brand A's millet-bar campaign only.
    creator_user, creator = _user(db), uuid4()
    db.execute(sa.text("INSERT INTO creator_profiles (id, user_id, display_name) "
                       "VALUES (:i, :u, 'Priya')"), {"i": creator, "u": creator_user})
    campaign = uuid4()
    db.execute(sa.text("INSERT INTO campaigns (id, brand_profile_id, title, product_id) "
                       "VALUES (:i, :b, 'Bar launch', :p)"),
               {"i": campaign, "b": brand_a[0], "p": bar})
    proposal = uuid4()
    db.execute(sa.text("INSERT INTO proposals (id, campaign_id, creator_profile_id, status, "
                       "initiated_by) VALUES (:i, :c, :cr, 'SUBMITTED', 'CREATOR')"),
               {"i": proposal, "c": campaign, "cr": creator})

    assert _documents_seen(db, BrandScope(brand_a[0])) == {a_bar, a_gum, a_internal}
    assert _documents_seen(db, BrandScope(brand_b[0])) == {b_drink}  # B never sees A
    assert _documents_seen(db, CreatorScope(creator)) == {a_bar}  # SHARED + linked product
    assert _documents_seen(db, BrandScope(brand_a[0], product_id=gum)) == {a_gum}
    assert _documents_seen(db, CreatorScope(uuid4())) == set()  # an unlinked creator
    assert _documents_seen(db, BrandScope(None)) == set()

    # Vector search is scoped the same way.
    vector = Retriever(db, QueryEncoder(encoder), candidates=50, neighbours=False)
    seen = {c.document_id for c in vector.search("millet bar", CreatorScope(creator), 50,
                                                 "vector").chunks}
    assert seen == {a_bar}

    # A withdrawn proposal unlinks the campaign; a passed match links it again.
    db.execute(sa.text("UPDATE proposals SET status = 'WITHDRAWN' WHERE id = :i"), {"i": proposal})
    assert _documents_seen(db, CreatorScope(creator)) == set()
    db.execute(sa.text(
        "INSERT INTO match_scores (id, campaign_id, creator_id, direction, eligibility_status, "
        "feature_version, model_version, scoring_profile) "
        "VALUES (:i, :c, :cr, 'BRAND_TO_CREATOR', 'PASS', 'test', 'test', 'test')"),
        {"i": uuid4(), "c": campaign, "cr": creator})
    assert _documents_seen(db, CreatorScope(creator)) == {a_bar}


needs_encoder = pytest.mark.skipif(
    not pinned_snapshot_available(settings.search_model_path),
    reason="pinned E5 snapshot not downloaded (SEARCH_MODEL_PATH)")


@needs_encoder
def test_hybrid_finds_an_exact_code_that_vector_search_ranks_lower(db, tmp_path):
    from app.ai.embeddings.search_encoder import E5SearchEncoder

    encoder = E5SearchEncoder(settings.search_model_path)
    brand = _brand(db, "Aurum")
    product = _product(db, brand[0], "Millet bar")
    # Nine near-identical offer sections; only one has the code MILLET40.
    # One page (repeated lines across pages would be dropped as a header/footer).
    offers = [[line for n in range(1, 10) for line in (
        f"Offer {n}",
        *(f"Use the code MILLET{n}0 at checkout for {n}0 percent off any millet bar pack "
          f"this festive season, valid for creators' followers only." for _ in range(3)))]]
    document_id = _document(db, tmp_path, brand, "Aurum millet bar offers",
                            visibility="SHARED_WITH_CREATORS", product_id=product,
                            pages=offers, encoder=encoder)
    question = "What discount does the code MILLET40 give?"
    scope = BrandScope(brand[0])

    def rank(mode: str) -> int | None:
        chunks = Retriever(db, encoder, candidates=30, rrf_k=60, neighbours=False).search(
            question, scope, k=10, mode=mode).chunks
        return next((i for i, c in enumerate(chunks, start=1)
                     if c.document_id == document_id and "millet40" in c.text.lower()), None)

    keyword, vector, hybrid = rank("keyword"), rank("vector"), rank("hybrid")
    print(f"exact-code rank: keyword={keyword} vector={vector} hybrid={hybrid}")
    assert keyword == 1  # the exact token matches only one chunk
    assert hybrid is not None and hybrid <= 2
    assert vector is None or hybrid <= vector  # fusion never ranks it worse than vector alone
