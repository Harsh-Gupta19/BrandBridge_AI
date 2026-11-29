"""Generations: scopes, views, metrics and the profile accuracy report on synthetic data."""

from __future__ import annotations

import uuid

import numpy as np

from app.ml.content.engagement import PostCounts
from app.ml.training.matching_experiment.config import CreatorContentConfig
from app.ml.training.matching_experiment.content_rebuild import generations as gn
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    prediction_row,
    write_predictions,
)

CONFIG = CreatorContentConfig()


def _pid(i: int) -> str:
    return str(uuid.UUID(int=500 + i))


def _rows(i: int, category: str, sponsored: str) -> list[dict]:
    pid = _pid(i)
    return [prediction_row(pid, "h", "OUTPUT01", {"status": "COMPLETED", "label": category, "label_score": 0.9,
                                                  "sublabel": None, "decided_by": "MODEL",
                                                  "result": {"subject_tags": [], "editorial_formats": [],
                                                             "intent": {"id": "teach", "score": 0.9}}}),
            prediction_row(pid, "h", "COMMERCIAL_INTENT", {"status": "COMPLETED", "label": "organic",
                                                           "label_score": 0.9, "result": {"sponsored_candidate": sponsored}}),
            prediction_row(pid, "h", "LANGUAGE", {"status": "COMPLETED", "label": "english", "label_score": 0.9})]


def _files(tmp_path):
    gold, new = [], []
    for i in range(12):
        gold += _rows(i, "food_and_cooking", "ORGANIC")
        new += _rows(i, "food_and_cooking" if i < 9 else "travel", "SPONSORED" if i < 3 else "ORGANIC")
    for i in range(12, 16):  # posts without gold: only NEW sees them
        new += _rows(i, "travel", "ORGANIC")
    return write_predictions(gold, tmp_path / "gold.parquet"), write_predictions(new, tmp_path / "new.parquet")


def test_restrict_keeps_only_allowed_posts_and_drops_empty_creators():
    assert gn.restrict({"c1": ["a", "b"], "c2": ["z"]}, {"a"}) == {"c1": ["a"]}


def test_views_come_from_the_gold_split():
    records = [{"creator_pid": "c1", "split": "train"}, {"creator_pid": "c2", "split": "validation"},
               {"creator_pid": "c1", "split": "train"}]
    assert gn.creator_views(records) == {"c1": "in_sample", "c2": "clean"}


def test_generations_and_profile_report(tmp_path):
    gold_file, new_file = _files(tmp_path)
    per_creator = {"c_x": [_pid(i) for i in range(16)]}
    gold_posts = {_pid(i) for i in range(12)}
    rng = np.random.default_rng(3)
    vectors = {_pid(i): (v := rng.standard_normal(384).astype(np.float32)) / np.linalg.norm(v) for i in range(16)}
    counts = {_pid(i): PostCounts("instagram", 100, 10, 1, None, 500) for i in range(16)}
    folders = {}
    for gen, files, gold_only in (("oracle", (gold_file,), True), ("new_on_gold", (new_file,), True),
                                  ("new", (new_file,), False), ("old_on_gold", (gold_file,), True),
                                  ("old", (gold_file,), False)):
        scope = gn.restrict(per_creator, gold_posts) if gold_only else per_creator
        folders[gen] = tmp_path / gen
        metrics = gn.build_generation(gn.Generation(gen, files, gold_only), scope, vectors, {}, counts,
                                      folders[gen], CONFIG, "rev")
        assert metrics["creators_with_summary"] == 1 and metrics["fallback_encodes_used"] == 0
    assert metrics["posts_in_scope"] == 16 and metrics["posts_with_predictions"] == 12
    report = gn.profile_report(folders, {"c_x": "clean"}, CONFIG, old_views=False)
    assert report["gold_creators"] == 1 and report["view_counts"] == {"clean": 1}
    new_on_gold = report["new_on_gold"]["clean"]
    assert new_on_gold["top_niche_accuracy"] == 1.0
    assert abs(new_on_gold["category_share_error"] - 0.25) < 1e-9
    assert abs(new_on_gold["sponsored_share_error"] - 0.25) < 1e-9
    assert report["old_on_gold"] == {"all": report["old_on_gold"]["all"]}  # OLD: "all" view only (M26)
    assert report["old_on_gold"]["all"]["category_share_error"] == 0.0
