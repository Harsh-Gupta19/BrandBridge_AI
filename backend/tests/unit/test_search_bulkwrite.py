"""T5_SEARCH_BULKWRITE (Topic 5, P2b): the grouped rebuild writes the same rows, versions and
history as the per-document rebuild, with one commit per group."""

import numpy as np
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.search_representation import BrandRepresentation, CampaignRepresentation
from app.repositories.search_repo import SearchRepository
from app.services.search import SearchIndexService, representation_version
from tests.unit.test_global_search import FakeEncoder, db  # noqa: F401  (fixture)


class CountingEncoder(FakeEncoder):
    def __init__(self):
        super().__init__()
        self.calls = []

    def documents(self, documents):
        self.calls.append(len(documents))
        return super().documents(documents)


@pytest.mark.parametrize("mode", ["insert"])
def test_grouped_rebuild_matches_the_per_document_rebuild(db, monkeypatch, mode):  # noqa: F811
    monkeypatch.setattr(settings, "t5_search_bulkwrite", True)
    monkeypatch.setattr(settings, "t5_search_group", 2)
    monkeypatch.setattr(settings, "t5_search_write_mode", mode)
    encoder = CountingEncoder()
    encoder.revision = "grouped-revision"  # every document changes once
    index = SearchIndexService(db, encoder)
    commits = []
    commit = db.commit
    monkeypatch.setattr(db, "commit", lambda: (commits.append(1), commit())[1])
    batches = []
    save_many = index.representations.save_many
    monkeypatch.setattr(index.representations, "save_many",
                        lambda rows, **kw: (batches.append({r[0].kind for r in rows} | {
                            len(rows)}), save_many(rows, **kw))[1])
    assert index.rebuild() == {"total": 4, "written": 4, "unchanged": 0}
    assert encoder.calls == [1, 1, 1, 1]  # one encoder call per document, as before
    assert len(commits) == len(batches) == 3  # 2 brands, 1 campaign, 1 creator
    assert index.rebuild() == {"total": 4, "written": 0, "unchanged": 4}
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.description = "New protein product description"
    db.commit()
    assert index.rebuild() == {"total": 4, "written": 1, "unchanged": 3}
    rows = db.scalars(select(BrandRepresentation).where(
        BrandRepresentation.brand_id == brand.id)).all()
    assert len(rows) == 3 and sum(r.is_current for r in rows) == 1
    for model in (BrandRepresentation, CampaignRepresentation, CreatorRepresentation):
        current = db.scalars(select(model).where(model.is_current.is_(True))).all()
        assert all(r.encoder_revision == "grouped-revision" for r in current)
        assert all(len(r.source_hash) == 64 for r in current)
    docs = {(d.kind, d.id): d for d in SearchRepository(db).documents()}
    stored = index.representations.current(list(docs.values()))
    for key, rep in stored.items():
        np.testing.assert_array_equal(rep.vector, FakeEncoder.vector(docs[key].text))


def test_save_many_skips_rows_already_at_that_version(db):  # noqa: F811
    encoder = FakeEncoder()
    docs = SearchRepository(db).documents()
    repo = SearchIndexService(db, encoder).representations
    rows = [(d, FakeEncoder.vector(d.text), representation_version(d, encoder)) for d in docs]
    assert repo.save_many(rows, encoder_name=encoder.name, encoder_revision=encoder.revision,
                          recipe=encoder.recipe) == 0


def test_save_many_refuses_a_document_twice(db):  # noqa: F811
    encoder = FakeEncoder()
    encoder.revision = "other"
    doc = SearchRepository(db).documents()[0]
    row = (doc, FakeEncoder.vector(doc.text), representation_version(doc, encoder))
    repo = SearchIndexService(db, encoder).representations
    with pytest.raises(ValueError):
        repo.save_many([row, row], encoder_name=encoder.name, encoder_revision="other",
                       recipe=encoder.recipe)
