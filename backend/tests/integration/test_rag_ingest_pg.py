"""RAG ingestion on PostgreSQL (0017_rag_documents): chunks, vectors and the generated tsv,
and re-ingesting an unchanged document re-embeds nothing.

Set TEST_DATABASE_URL to run; each test migrates its own schema to head and rolls back.
"""

from uuid import uuid4

import sqlalchemy as sa

from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.user import User
from app.services.knowledge import READY, KnowledgeService
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.rag_pdf import make_pdf
from tests.unit.test_knowledge_service import SECTIONS, FakeEncoder

engine = base.engine
db = base.db
count = base.count


def _product_sheet(db, tmp_path) -> Document:
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name=f"Aurum {uuid4().hex[:6]}")
    db.add(user)
    db.flush()
    db.add(brand)
    db.flush()
    product = BrandProduct(id=uuid4(), brand_id=brand.id, name="Aurum Millet Bar")
    db.add(product)
    db.flush()
    path = tmp_path / "millet-bar.pdf"
    path.write_bytes(make_pdf(SECTIONS))
    document = Document(
        id=uuid4(), owner_type="BRAND", owner_id=brand.id, brand_profile_id=brand.id,
        product_id=product.id, document_type="PRODUCT_SHEET",
        visibility="SHARED_WITH_CREATORS", title="Aurum Millet Bar", filename=path.name,
        storage_uri=path.as_uri(), mime_type="application/pdf", checksum=uuid4().hex,
        uploaded_by=user.id, ingest_status="PENDING",
    )
    return KnowledgeService(db, None).register([document])[0]


def test_ingest_populates_chunks_vectors_and_tsv_and_reingest_is_a_no_op(db, tmp_path):
    document = _product_sheet(db, tmp_path)
    encoder = FakeEncoder()
    service = KnowledgeService(db, encoder)

    first = service.ingest(document.id)
    assert first.status == READY and first.chunks > 1 and first.embedded == first.chunks
    where = "document_id = :d"
    assert count(db, "document_chunks", where, d=document.id) == first.chunks
    assert count(db, "document_chunks", f"{where} AND embedding IS NULL", d=document.id) == 0
    assert count(db, "document_chunks", f"{where} AND tsv IS NULL", d=document.id) == 0
    assert count(db, "document_chunks",
                 f"{where} AND tsv @@ plainto_tsquery('simple', 'millet crunch')",
                 d=document.id) > 0
    assert db.scalar(sa.text("SELECT vector_dims(embedding) FROM document_chunks "
                             "WHERE document_id = :d LIMIT 1"), {"d": document.id}) == 384
    nearest = db.scalar(sa.text(
        "SELECT chunk_index FROM document_chunks WHERE document_id = :d "
        "ORDER BY embedding <=> (SELECT embedding FROM document_chunks "
        "WHERE document_id = :d AND chunk_index = 1) LIMIT 1"), {"d": document.id})
    assert nearest == 1  # cosine search over the stored vectors
    assert db.scalar(sa.text("SELECT ingest_status FROM documents WHERE id = :d"),
                     {"d": document.id}) == READY

    before = db.execute(sa.text(
        "SELECT text_sha256, embedding::text FROM document_chunks WHERE document_id = :d "
        "ORDER BY chunk_index"), {"d": document.id}).all()
    encoder.embedded.clear()
    second = service.ingest(document.id)
    assert second.status == READY and encoder.embedded == []
    assert (second.chunks, second.embedded, second.reused) == (first.chunks, 0, first.chunks)
    after = db.execute(sa.text(
        "SELECT text_sha256, embedding::text FROM document_chunks WHERE document_id = :d "
        "ORDER BY chunk_index"), {"d": document.id}).all()
    assert after == before
    assert service.embed_pending() == 0
