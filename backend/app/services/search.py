"""Search ranking and shared representation indexing. Rebuilds write all vectors; a brand or
campaign save refreshes its own (app/services/search_refresh.py)."""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.embeddings.search_encoder import SearchEncoder
from app.core import perf
from app.core.config import settings
from app.repositories.search_repo import SearchRepository, SearchRepresentationRepository
from app.schemas.search import SearchDocument, SearchHit, SearchKind, SearchRequest, SearchResponse
from app.services.search_cache import CorpusEntry, SearchCorpusCache, keyword_tokens


def _normalise(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def lexical_score(query: str, title: str, text: str) -> float:
    tokens = set(re.findall(r"\w+", _normalise(query)))
    if not tokens:
        return 0.0
    # Display names remain keyword-searchable without being part of embedding input.
    words = set(re.findall(r"\w+", _normalise(f"{title}\n{text}")))
    overlap = len(tokens & words) / len(tokens)
    title_match = float(_normalise(query) in _normalise(title))
    return overlap + 2 * title_match


# ---- Shared representation indexing -----------------------------------------

class SearchIndexUnavailable(Exception):
    pass


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def representation_version(doc: SearchDocument, encoder: SearchEncoder) -> str:
    payload = [source_hash(doc.text), encoder.name, encoder.revision, encoder.recipe, "passage"]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:32]


def corpus_version(docs: list[SearchDocument], encoder: SearchEncoder) -> str:
    return hashlib.sha256(json.dumps([
        [doc.kind.value, str(doc.id), doc.title, str(doc.brand_id),
         representation_version(doc, encoder)] for doc in docs
    ]).encode()).hexdigest()


class SearchIndexService:
    def __init__(self, db: Session, encoder: SearchEncoder):
        self.db = db
        self.encoder = encoder
        self.sources = SearchRepository(db)
        self.representations = SearchRepresentationRepository(db)
        self.batch_stats: dict = {}  # T5_SEARCH_BATCH: pieces, batches, tokens (harness)

    def rebuild(self) -> dict[str, int]:
        return self.index(self.sources.documents())

    @staticmethod
    def documents_for(
        db: Session, entity_ids: set[tuple[SearchKind, UUID]]
    ) -> list[SearchDocument]:
        """The search documents of these entities only (see search_refresh)."""
        if not entity_ids:
            return []
        kinds = {kind for kind, _ in entity_ids}
        return SearchRepository(db).documents(kinds=kinds, entity_ids=entity_ids)

    def index(self, docs: list[SearchDocument]) -> dict[str, int]:
        current = self.representations.current(docs)
        # Source contracts and vectors are plain data, independent of ORM expiration.
        self.db.rollback()
        if settings.t5_search_bulkwrite or (
                settings.t5_search_batch and hasattr(self.encoder, "documents_batched")):
            return self._index_grouped(docs, current)
        written = unchanged = 0
        for doc in docs:
            version = representation_version(doc, self.encoder)
            existing = current.get((doc.kind, doc.id))
            if existing and existing.version == version:
                unchanged += 1
                continue
            # Encoder runs outside the write transaction; each entity swap is atomic.
            vector = self.encoder.documents([doc])[0]
            if vector.shape != (384,) or not np.isfinite(vector).all():
                raise ValueError("Expected a finite 384-dimensional embedding.")
            norm = float(np.linalg.norm(vector))
            if not np.isclose(norm, 1.0, atol=1e-4):
                raise ValueError("Expected a unit-normalized embedding.")
            try:
                changed = self.representations.save(
                    doc, vector=vector, version=version, source_hash=source_hash(doc.text),
                    encoder_name=self.encoder.name, encoder_revision=self.encoder.revision,
                    recipe=self.encoder.recipe,
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            written += int(changed)
            unchanged += int(not changed)
        return {"total": len(docs), "written": written, "unchanged": unchanged}

    @staticmethod
    def _check_vector(vector: np.ndarray) -> None:
        if vector.shape != (384,) or not np.isfinite(vector).all():
            raise ValueError("Expected a finite 384-dimensional embedding.")
        if not np.isclose(float(np.linalg.norm(vector)), 1.0, atol=1e-4):
            raise ValueError("Expected a unit-normalized embedding.")

    def _index_grouped(self, docs: list[SearchDocument], current: dict) -> dict[str, int]:
        """T5_SEARCH_BULKWRITE and / or T5_SEARCH_BATCH: like ``index`` (the same skips), but
        the changed documents go a group at a time (at most T5_SEARCH_GROUP consecutive
        documents of one kind). Encoding: one encoder call per document as before, or with
        T5_SEARCH_BATCH the group's pieces batched by length. Writing: with T5_SEARCH_BULKWRITE
        set-based statements and one commit per group, else one save and commit per document."""
        todo, unchanged = [], 0
        for doc in docs:
            version = representation_version(doc, self.encoder)
            existing = current.get((doc.kind, doc.id))
            if existing and existing.version == version:
                unchanged += 1
            else:
                todo.append((doc, version))
        size = max(1, settings.t5_search_group)
        groups: list[list] = []
        for item in todo:
            if not groups or len(groups[-1]) >= size or groups[-1][0][0].kind != item[0].kind:
                groups.append([])
            groups[-1].append(item)
        batch = settings.t5_search_batch and hasattr(self.encoder, "documents_batched")
        written = 0
        for part in groups:
            # the encoder runs outside the write transaction
            if batch:
                vectors = list(self.encoder.documents_batched(
                    [doc for doc, _ in part], batch_size=settings.t5_search_batch_size,
                    stats=self.batch_stats))
            else:
                vectors = [self.encoder.documents([doc])[0] for doc, _ in part]
            rows = []
            for (doc, version), vector in zip(part, vectors, strict=True):
                self._check_vector(vector)
                rows.append((doc, vector, version))
            if settings.t5_search_bulkwrite:
                try:
                    changed = self.representations.save_many(
                        rows, encoder_name=self.encoder.name,
                        encoder_revision=self.encoder.revision, recipe=self.encoder.recipe,
                        mode=settings.t5_search_write_mode)
                    self.db.commit()
                except Exception:
                    self.db.rollback()
                    raise
                written += changed
                unchanged += len(rows) - changed
                continue
            for doc, vector, version in rows:
                try:
                    changed = self.representations.save(
                        doc, vector=vector, version=version, source_hash=source_hash(doc.text),
                        encoder_name=self.encoder.name, encoder_revision=self.encoder.revision,
                        recipe=self.encoder.recipe,
                    )
                    self.db.commit()
                except Exception:
                    self.db.rollback()
                    raise
                written += int(changed)
                unchanged += int(not changed)
        return {"total": len(docs), "written": written, "unchanged": unchanged}

    def read_partial(self, docs: list[SearchDocument]) -> tuple[np.ndarray, set[int], str]:
        """Like ``read``, but an entity without a current vector does not fail the whole read:
        its row is zeros and its index is returned in the missing set (keyword-only)."""
        current = self.representations.current(docs)
        vectors, missing = [], set()
        for i, doc in enumerate(docs):
            row = current.get((doc.kind, doc.id))
            if row is None or row.version != representation_version(doc, self.encoder):
                missing.add(i)
                vectors.append(np.zeros(384, dtype=np.float32))
            else:
                vectors.append(row.vector)
        return (
            np.stack(vectors) if vectors else np.empty((0, 384), dtype=np.float32),
            missing, corpus_version(docs, self.encoder),
        )

    def read(self, docs: list[SearchDocument]) -> tuple[np.ndarray, str]:
        current = self.representations.current(docs)
        vectors = []
        for doc in docs:
            row = current.get((doc.kind, doc.id))
            if row is None or row.version != representation_version(doc, self.encoder):
                raise SearchIndexUnavailable("Search representations need an index refresh.")
            vectors.append(row.vector)
        return (
            np.stack(vectors) if vectors else np.empty((0, 384), dtype=np.float32),
            corpus_version(docs, self.encoder),
        )


# ---- Query relevance ranking ------------------------------------------------

class SearchService:
    def __init__(self, db: Session, encoder: SearchEncoder, *, semantic_floor: float = 0.75,
                 keyword_fallback: bool = False,
                 corpus_cache: SearchCorpusCache | None = None):
        self.repository = SearchRepository(db)
        self.encoder = encoder
        self.index = SearchIndexService(db, encoder)
        self.semantic_floor = semantic_floor
        # Matching v3.1 (MATCHING_V2_ENABLED): an entity without a current vector is matched by
        # keyword only instead of making the whole search unavailable.
        self.keyword_fallback = keyword_fallback
        self.corpus_cache = corpus_cache  # E1, None = read the corpus on every search

    def search(
        self, request: SearchRequest, *, actor_kind: SearchKind | None = None
    ) -> SearchResponse:
        query = " ".join(request.q.split())
        kinds = {SearchKind.BRAND, SearchKind.CAMPAIGN} if actor_kind == SearchKind.CREATOR else None
        if self.corpus_cache is not None:
            return self._search_cached(request, query, kinds, actor_kind)
        with perf.stage("corpus"):
            docs = self._audience_docs(kinds, actor_kind)
            missing: set[int] = set()
            if self.keyword_fallback:
                matrix, missing, version = self.index.read_partial(docs)
            else:
                matrix, version = self.index.read(docs)
        with perf.stage("encode"):
            vector = self.encoder.query(query)
        with perf.stage("rank"):
            similarity = matrix @ vector if docs else np.array([])
            lexical = [lexical_score(query, doc.title, doc.text) for doc in docs]
            return self._respond(request, query, actor_kind, docs, similarity, lexical,
                                 missing, version)

    def _audience_docs(
        self, kinds: set[SearchKind] | None, actor_kind: SearchKind | None
    ) -> list[SearchDocument]:
        docs = self.repository.documents(kinds=kinds)
        if actor_kind == SearchKind.CREATOR:
            # Apply audience scope before vector loading, ranking, counts and pagination.
            # A kind=creator filter must never override this restriction.
            docs = [doc for doc in docs if doc.kind != SearchKind.CREATOR]
        return docs

    def _search_cached(
        self, request: SearchRequest, query: str, kinds: set[SearchKind] | None,
        actor_kind: SearchKind | None,
    ) -> SearchResponse:
        """E1 (PERF_SEARCH_CORPUS_CACHE): the same ranking over a corpus kept in memory
        (app/services/search_cache.py). Keyword scores use each document's precomputed tokens,
        which gives exactly ``lexical_score``."""
        def build() -> CorpusEntry:
            docs = self._audience_docs(kinds, actor_kind)
            missing: set[int] = set()
            if self.keyword_fallback:
                matrix, missing, version = self.index.read_partial(docs)
            else:
                matrix, version = self.index.read(docs)
            matrix = np.ascontiguousarray(matrix, dtype=np.float32)
            matrix.setflags(write=False)
            return CorpusEntry(
                docs=docs, matrix=matrix, missing=frozenset(missing), version=version,
                words=[keyword_tokens(_normalise, doc) for doc in docs],
                titles=[_normalise(doc.title) for doc in docs], built_at=0.0, generation=0,
            )

        key = (frozenset(kinds) if kinds else None, actor_kind, self.keyword_fallback,
               self.encoder.name, self.encoder.revision)
        with perf.stage("corpus"):
            entry, hit = self.corpus_cache.get(key, build)
        with perf.stage("corpus_hit" if hit else "corpus_miss"):
            pass
        with perf.stage("encode"):
            vector = self.encoder.query(query)
        with perf.stage("rank"):
            docs = entry.docs
            similarity = entry.matrix @ vector if docs else np.array([])
            tokens = set(re.findall(r"\w+", _normalise(query)))
            normal_query = _normalise(query)
            lexical = ([len(tokens & words) / len(tokens) + 2 * float(normal_query in title)
                        for words, title in zip(entry.words, entry.titles, strict=True)]
                       if tokens else [0.0] * len(docs))
            return self._respond(request, query, actor_kind, docs, similarity, lexical,
                                 set(entry.missing), entry.version)

    def _respond(
        self, request: SearchRequest, query: str, actor_kind: SearchKind | None,
        docs: list[SearchDocument], similarity: np.ndarray, lexical: list[float],
        missing: set[int], version: str,
    ) -> SearchResponse:
        if missing:
            similarity = similarity.copy()
        for i in missing:
            similarity[i] = -1.0  # never semantic: keyword relevance only
        # Both lists are ranked independently per entity type: creator volume cannot
        # crowd all brands/campaigns out of the candidate set. RRF scores are not probabilities.
        scores: dict[int, float] = {}
        for kind in SearchKind:
            indices = [i for i, doc in enumerate(docs) if doc.kind == kind]
            semantic_order = sorted(
                (i for i in indices if similarity[i] >= self.semantic_floor),
                key=lambda i: (-float(similarity[i]), str(docs[i].id)),
            )
            lexical_order = sorted(
                (i for i in indices if lexical[i] > 0),
                key=lambda i: (-lexical[i], str(docs[i].id)),
            )
            for ordering in (semantic_order, lexical_order):
                for rank, index in enumerate(ordering, 1):
                    scores[index] = scores.get(index, 0.0) + 1 / (60 + rank)
        ordered = sorted(scores, key=lambda i: (-scores[i], -float(similarity[i]),
                                                docs[i].kind.value, str(docs[i].id)))
        counts = Counter(docs[i].kind for i in ordered)
        if request.kind:
            ordered = [i for i in ordered if docs[i].kind == request.kind]
        items = []
        for i in ordered[request.offset:request.offset + request.limit]:
            doc = docs[i]
            items.append(SearchHit(
                kind=doc.kind, id=doc.id, title=doc.title,
                snippet=doc.text[:360], brand_id=doc.brand_id,
                semantic_similarity=round(float(similarity[i]), 6),
                lexical_score=round(lexical[i], 6), rank_score=round(scores[i], 8),
                reason=("Keyword relevance (no current vector for this entry)" if i in missing
                        else "Keyword and semantic relevance" if lexical[i] > 0
                        and similarity[i] >= self.semantic_floor else (
                            "Keyword relevance" if lexical[i] > 0 else "Semantic relevance"
                        )),
            ))
        return SearchResponse(
            query=query, items=items, total=len(ordered),
            counts={kind: counts[kind] for kind in SearchKind},
            encoder=self.encoder.name, encoder_revision=self.encoder.revision,
            corpus_version=version,
            keyword_only=len(missing) if self.keyword_fallback else None,
            scope="Public brands and published campaigns" if actor_kind == SearchKind.CREATOR
            else "Public brands, published campaigns and discoverable creators",
        )
