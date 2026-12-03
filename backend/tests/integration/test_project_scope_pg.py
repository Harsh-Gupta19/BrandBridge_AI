"""ProjectScope on PostgreSQL (public project assistant): it returns only the listed project
documents, and brand / creator / global scopes never return project chunks.

Set TEST_DATABASE_URL to run; each test migrates its own schema to head and rolls back.
"""

from uuid import UUID, uuid4

import sqlalchemy as sa

from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope, ProjectScope
from app.repositories.chunk_search_repo import ChunkSearchRepository
from tests.integration import test_content_intelligence_cli_pg as base

engine = base.engine
db = base.db

PROJECT_OWNER = UUID("00000000-0000-0000-0000-00000000b2b2")
TEXT = "the millet bar keeps well in humid weather"


def _user(db) -> UUID:
    user_id = uuid4()
    db.execute(sa.text("INSERT INTO users (id, email, hashed_password) VALUES (:i, :e, 'x')"),
               {"i": user_id, "e": f"{uuid4().hex}@example.test"})
    return user_id


def _document(db, user_id: UUID, *, owner_type: str, owner_id: UUID, document_type: str,
              brand_id: UUID | None, visibility: str, chunks: int) -> UUID:
    doc_id = uuid4()
    db.execute(sa.text(
        "INSERT INTO documents (id, owner_type, owner_id, document_type, filename, storage_uri, "
        "checksum, ingest_status, uploaded_by, brand_profile_id, visibility, title) VALUES "
        "(:i, :ot, :oi, :dt, 'f.pdf', 'file:///f.pdf', :ck, 'READY', :u, :b, :v, 'Doc')"),
        {"i": doc_id, "ot": owner_type, "oi": owner_id, "dt": document_type, "ck": uuid4().hex,
         "u": user_id, "b": brand_id, "v": visibility})
    for index in range(chunks):
        db.execute(sa.text(
            "INSERT INTO document_chunks (id, document_id, chunk_index, chunk_text, page_from, "
            "page_to) VALUES (:i, :d, :n, :t, 1, 1)"),
            {"i": uuid4(), "d": doc_id, "n": index, "t": f"{TEXT} {index}"})
    return doc_id


def _seen(db, scope) -> list[UUID]:
    rows = ChunkSearchRepository(db).keyword_candidates("millet or humid", scope, 50)
    return [row.document_id for row in rows]


def test_project_chunks_are_reachable_only_through_project_scope(db):
    user_id = _user(db)
    brand_id = uuid4()
    db.execute(sa.text("INSERT INTO brand_profiles (id, user_id, brand_name) VALUES (:i, :u, :n)"),
               {"i": brand_id, "u": user_id, "n": f"Aurum {uuid4().hex[:6]}"})
    project = _document(db, user_id, owner_type="PROJECT", owner_id=PROJECT_OWNER,
                        document_type="OTHER", brand_id=None, visibility="INTERNAL", chunks=2)
    sheet = _document(db, user_id, owner_type="BRAND", owner_id=brand_id,
                      document_type="PRODUCT_SHEET", brand_id=brand_id,
                      visibility="SHARED_WITH_CREATORS", chunks=1)

    seen = _seen(db, ProjectScope(document_ids=(project,)))
    assert len(seen) == 2 and set(seen) == {project}
    # A project document that is not listed in the settings is not reachable either.
    assert _seen(db, ProjectScope(document_ids=(uuid4(),))) == []
    assert _seen(db, ProjectScope(document_ids=(sheet,))) == []  # not a PROJECT row
    assert _seen(db, ProjectScope()) == []

    assert set(_seen(db, BrandScope(brand_id))) == {sheet}
    assert project not in _seen(db, CreatorScope(uuid4()))
    assert set(_seen(db, GlobalScope())) == {sheet}  # offline evaluations stay as they were
