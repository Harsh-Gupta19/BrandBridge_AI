"""Post facts and fallback vectors: files, candidates, the local-only read."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from app.ml.content.engagement import PostCounts
from app.ml.training.matching_experiment.content_rebuild import post_facts as pf
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    prediction_row,
    write_predictions,
)


def test_facts_round_trip_as_post_counts(tmp_path):
    rows = [{"post_id": "b", "creator_pid": "c_1", "platform": "INSTAGRAM", "views": None, "likes": 5,
             "comments": 1, "shares": None, "followers": 900},
            {"post_id": "a", "creator_pid": "c_1", "platform": "YOUTUBE", "views": 100, "likes": 9,
             "comments": 2, "shares": 1, "followers": None}]
    path = pf.write_facts(rows, tmp_path / "facts.parquet")
    counts = pf.read_post_counts(path)
    assert counts["a"] == PostCounts("YOUTUBE", 100, 9, 2, 1, None)
    assert counts["b"] == PostCounts("INSTAGRAM", None, 5, 1, None, 900)


def test_fallback_candidates_are_completed_posts_without_a_vector(tmp_path):
    rows = [prediction_row("p1", "h", "OUTPUT01", {"status": "COMPLETED", "label": "x"}),
            prediction_row("p2", "h", "OUTPUT01", {"status": "GATED", "label": "unclear"}),
            prediction_row("p3", "h", "OUTPUT01", {"status": "COMPLETED", "label": "x"}),
            prediction_row("p3", "h", "LANGUAGE", {"status": "COMPLETED", "label": "english"})]
    path = write_predictions(rows, tmp_path / "p.parquet")
    completed = pf.completed_posts([path])
    assert completed == {"p1", "p3"}
    assert pf.fallback_candidates(completed, lambda pid: pid == "p1") == ["p3"]


def test_fallback_vectors_round_trip_sorted(tmp_path):
    vectors = {"b": np.full(384, 0.5, np.float32), "a": np.zeros(384, np.float32)}
    pf.write_fallback(vectors, tmp_path, "v.npy", "i.parquet")
    (tmp_path / pf.FALLBACK_VECTORS_FILE).write_bytes((tmp_path / "v.npy").read_bytes())
    (tmp_path / pf.FALLBACK_INDEX_FILE).write_bytes((tmp_path / "i.parquet").read_bytes())
    back = pf.read_fallback(tmp_path)
    assert list(back) == ["a", "b"] and np.array_equal(back["b"], vectors["b"])


def test_fact_rows_mirror_the_engagement_inputs():
    item = SimpleNamespace(id="p1", creator_id="x", social_account_id="acc", view_count=None, like_count=4,
                           comment_count=1, share_count=None)
    orphan = SimpleNamespace(id="p2", creator_id="x", social_account_id=None, view_count=7, like_count=0,
                             comment_count=0, share_count=0)
    rows = pf.fact_rows([item, orphan], {"acc": 1200}, {"acc": "INSTAGRAM"}, b"s" * 40)
    assert rows[0]["platform"] == "INSTAGRAM" and rows[0]["followers"] == 1200 and rows[0]["creator_pid"].startswith("c_")
    assert rows[1]["platform"] is None and rows[1]["followers"] is None


def test_fallback_uses_the_production_post_text_and_query_role():
    from app.services.content_clusters import post_text

    class Encoder:
        def __init__(self):
            self.texts = []

        def query(self, text):
            self.texts.append(text)
            return np.ones(384, np.float32)

    item = SimpleNamespace(id="p1", caption="Synthetic caption", metrics_json={"title": "Synthetic title"})
    encoder = Encoder()
    out = pf.fallback_vectors([item], encoder)
    assert encoder.texts == [post_text(item)] and out["p1"].dtype == np.float32
