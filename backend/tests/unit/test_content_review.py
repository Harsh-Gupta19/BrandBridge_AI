"""Output01 review CSV loop: export the review sample, import corrections as REVIEWER labels."""

import csv
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.content_intelligence import ContentItemHumanLabel
from app.models.enums import UserRole
from app.services.content_review import ContentReviewService, ReviewError
from app.services.content_worker import OUTPUT01, ContentWorker
from tests.support.content_db import creator, register, user
from tests.support.content_worker_stubs import StubRuntimes


@pytest.fixture
def db(content_db):
    return content_db


def rows(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write(path, data):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def test_round_trip_writes_reviewer_labels_for_the_exported_revision_only(db, tmp_path):
    models = register(db, OUTPUT01)
    profile, items = creator(db, ["Paneer tikka at home", "=HYPERLINK(1) masala",
                                  "Morning yoga flow", "GATE"])
    ContentWorker(db, StubRuntimes(), store_vectors=False).run()
    reviewer = user(db, UserRole.CREATOR)
    db.commit()
    service = ContentReviewService(db, root=tmp_path)
    export = tmp_path / "review.csv"
    assert service.export(models[OUTPUT01].id, export, below=0.95) == {
        "rows": 3, "skipped_edited_captions": 0}  # the gated post has no score to review
    exported = rows(export)
    by_item = {r["content_item_id"]: r for r in exported}
    assert by_item[str(items[1].id)]["caption"].startswith("'=")  # never a live formula
    first = by_item[str(items[0].id)]
    assert first["category"] == "food_and_cooking" and first["subject_tags"] == '["paneer"]'

    first.update(correction_category="health_and_wellness",
                 correction_subject_tags="asana; paneer", note="tikka with a yoga twist")
    by_item[str(items[1].id)].update(correction_category="not_a_category")
    by_item[str(items[2].id)].update(correction_intent="inspire")
    write(export, exported)
    items[2].caption = "Morning yoga flow (edited after export)"
    db.commit()

    result = service.import_corrections(export, reviewer.id)
    assert result["rows"] == 3 and result["labels_written"] == 2
    assert sorted(r["reason"][:20] for r in result["refused"]) == [
        "Unknown category id(", "caption changed sinc"]
    labels = list(db.scalars(select(ContentItemHumanLabel)))
    assert {(lb.field, str(lb.value)) for lb in labels} == {
        ("CATEGORY", "health_and_wellness"), ("SUBJECT_TAGS", "['asana', 'paneer']")}
    assert {lb.content_item_id for lb in labels} == {items[0].id}
    assert all(lb.source == "REVIEWER" and lb.labelled_by == reviewer.id
               and lb.input_hash == first["input_hash"]
               and str(lb.prediction_id) == first["prediction_id"] for lb in labels)
    assert labels[0].note == "tikka with a yoga twist"

    # The labelled post leaves the sample; the edited post waits for the worker to rerun.
    again = tmp_path / "review_2.csv"
    assert service.export(models[OUTPUT01].id, again, below=0.95) == {
        "rows": 1, "skipped_edited_captions": 1}


def test_files_stay_private_and_are_never_overwritten(db, tmp_path):
    models = register(db, OUTPUT01)
    creator(db, ["Paneer tikka at home"])
    ContentWorker(db, StubRuntimes(), store_vectors=False).run()
    service = ContentReviewService(db, root=tmp_path / "review")
    with pytest.raises(ReviewError, match="must stay under"):
        service.export(models[OUTPUT01].id, tmp_path / "elsewhere.csv")
    path = tmp_path / "review" / "a.csv"
    service.export(models[OUTPUT01].id, path, below=0.95)
    with pytest.raises(ReviewError, match="never overwrite"):
        service.export(models[OUTPUT01].id, path, below=0.95)
    with pytest.raises(ReviewError, match="Unknown reviewer"):
        service.import_corrections(path, uuid4())
