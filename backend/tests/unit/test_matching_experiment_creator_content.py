"""Creator content per generation: production summaries / clusters / centroids / engagement, and
parity of the ContentSignals builder with PairScoringService._content_for."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import numpy as np

from app.ml.content.engagement import PostCounts
from app.ml.content.signals import plan_clusters
from app.ml.training.matching_experiment.config import CreatorContentConfig
from app.ml.training.matching_experiment.content_rebuild import creator_content as cc
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    prediction_row,
    predictions_by_post,
)
from app.repositories.content_intelligence_repo import CONTENT_TASKS
from app.services.content_clusters import centroid
from app.services.pair_scoring import PairScoringService

DIM = 384
CONFIG = CreatorContentConfig()
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"


def _pid(i: int) -> str:
    return str(uuid.UUID(int=1000 + i))


def _rows(i: int, category: str, sponsored: str = "ORGANIC", status: str = "COMPLETED") -> list[dict]:
    pid = _pid(i)
    return [prediction_row(pid, f"h{i}", "OUTPUT01", {
                "status": status, "label": category if status == "COMPLETED" else "unclear",
                "label_score": 0.5 + (i % 5) / 10 if status == "COMPLETED" else None,
                "sublabel": f"{category}__sub" if status == "COMPLETED" else None, "decided_by": "MODEL",
                "result": {"subject_tags": [{"id": f"tag{i % 3}", "score": 0.9}], "editorial_formats": [],
                           "intent": {"id": "teach" if i % 2 else "entertain", "score": 0.8}}}),
            prediction_row(pid, f"h{i}", "COMMERCIAL_INTENT", {
                "status": "COMPLETED", "label": "brand_sponsored" if sponsored == "SPONSORED" else "organic",
                "label_score": 0.9, "decided_by": "MODEL", "result": {"sponsored_candidate": sponsored}}),
            prediction_row(pid, f"h{i}", "LANGUAGE", {"status": "COMPLETED", "label": "english" if i % 3 else "hinglish",
                                                      "label_score": 0.9, "sublabel": "Latin", "decided_by": "MODEL"})]


def _fixture():
    rows = []
    for i in range(14):
        rows += _rows(i, "food_and_cooking", sponsored="SPONSORED" if i < 3 else "ORGANIC")
    for i in range(14, 20):
        rows += _rows(i, "travel")
    rows += _rows(20, "fashion")
    rows += _rows(21, "food_and_cooking", status="GATED")
    post_ids = [_pid(i) for i in range(23)]  # _pid(22) has no rows at all: PENDING
    rng = np.random.default_rng(5)
    vectors = {pid: (v := rng.standard_normal(DIM).astype(np.float32)) / np.linalg.norm(v) for pid in post_ids if pid not in (_pid(18), _pid(19))}
    counts = {pid: PostCounts("instagram", 1000 + 10 * i, 50 + i, 5, None, 2000) for i, pid in enumerate(post_ids)}
    return post_ids, predictions_by_post(rows), vectors, counts


def _build(generation="new", encode_missing=None):
    post_ids, predictions, vectors, counts = _fixture()
    fallback = encode_missing or (lambda ids: {pid: np.full(DIM, 1 / np.sqrt(DIM), np.float32) for pid in ids})
    return cc.build_creator("c_x", post_ids, predictions, vectors, counts, generation, CONFIG,
                            encoder_revision=REVISION, encode_missing=fallback), vectors


def test_summary_and_clusters_come_from_the_production_functions():
    content, vectors = _build()
    summary = content.summary
    assert summary["posts"] == {"total": 23, "completed": 21, "gated": 1, "failed": 0, "pending": 1}
    assert summary["category_shares"]["food_and_cooking"] == round(14 / 21, 4)
    assert summary["sponsored_share"] == round(3 / 22, 4)
    assert set(summary["model_versions"]) == set(cc.TASKS)
    assert [c.label for c in content.clusters] == ["food_and_cooking", "travel"]  # fashion: too few posts
    food = content.clusters[0]
    expected = centroid(np.stack([vectors[_pid(i)] for i in range(14)]))
    assert np.allclose(food.embedding, expected) and food.embedding.dtype == np.float32
    assert food.item_count == 14 and food.engagement["posts_with_counts"] == 14


def test_posts_without_a_stored_vector_use_the_fallback_encoder_and_are_counted():
    asked = []

    def fallback(ids):
        asked.extend(ids)
        return {pid: np.full(DIM, 1 / np.sqrt(DIM), np.float32) for pid in ids}

    content, _ = _build(encode_missing=fallback)
    assert asked == [_pid(18), _pid(19)] and content.counts["vectors_reencoded"] == 2


def test_ids_are_stable_per_generation():
    a, _ = _build("new")
    b, _ = _build("new")
    c, _ = _build("old")
    assert [x.id for x in a.clusters] == [x.id for x in b.clusters] != [x.id for x in c.clusters]
    assert a.summary["model_versions"] != c.summary["model_versions"]


def test_content_signals_equal_what_content_for_builds_from_the_same_rows():
    content, _ = _build()
    summary = dict(content.summary, removed_categories=["travel"])
    active = {task: SimpleNamespace(id=uuid.UUID(content.summary["model_versions"][key]))
              for task, key in zip(sorted(CONTENT_TASKS), ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"), strict=False)}
    stored_rows = [SimpleNamespace(label=c.label, share=c.share, embedding=list(c.embedding),
                                   encoder_revision=c.encoder_revision, id=c.id, category_id=c.category_id,
                                   engagement=c.engagement, exemplar_item_ids=list(c.exemplar_item_ids))
                   for c in content.clusters]
    creator_id = uuid.UUID(int=1)
    service = SimpleNamespace(_content=SimpleNamespace(active_models=lambda: active),
                              _matches=SimpleNamespace(current_clusters_for=lambda ids: {creator_id: stored_rows}))
    creators = [SimpleNamespace(creator_id=creator_id, content_summary=summary)]
    production, reason = PairScoringService._content_for(service, creators)[creator_id]
    ours = cc.content_signals(summary, content.clusters, [str(m.id) for m in active.values()])
    assert production is not None and ours == production
    assert [c.label for c in ours.clusters] == ["food_and_cooking"]


def test_a_generation_round_trips_through_its_files(tmp_path):
    content, _ = _build()
    other = cc.build_creator("c_y", [], {}, {}, {}, "new", CONFIG, encoder_revision=REVISION,
                             encode_missing=lambda ids: {})
    manifest = cc.write_generation([content, other], tmp_path, CONFIG)
    assert manifest["creators"] == 2 and manifest["clusters"] == 2 and manifest["creators_with_clusters"] == 1
    back = cc.read_generation(tmp_path, CONFIG)
    summary, clusters = back["c_x"]
    assert summary == content.summary and [c.id for c in clusters] == [c.id for c in content.clusters]
    assert np.array_equal(clusters[0].embedding, content.clusters[0].embedding)
    assert back["c_y"][1] == []
    again = cc.write_generation([other, content], tmp_path / "b", CONFIG)
    assert again["files"] == manifest["files"]


def test_plan_clusters_is_the_production_rule():
    post_ids, predictions, _, _ = _fixture()
    plans = plan_clusters(cc.item_signals(post_ids, predictions))
    assert [p.label for p in plans] == ["food_and_cooking", "travel"]
