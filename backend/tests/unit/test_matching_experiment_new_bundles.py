"""NEW (bundles v1.1) runner: shadow-equivalent queue, schema_v2 rows, failures, resumable parts."""

from __future__ import annotations

import json

import pytest

from app.ml.inference.content_bundles.runtime import PostResult
from app.ml.training.matching_experiment.config import RebuildConfig, from_mapping
from app.ml.training.matching_experiment.content_rebuild import new_bundles as nb
from app.ml.training.matching_experiment.content_rebuild.prediction_store import read_rows
from app.ml.training.matching_experiment.posts_export import PostRow, build_rows, write_export

TAU = 0.8


def _post(pid: str, platform: str | None = "INSTAGRAM", caption: str = "Synthetic caption") -> PostRow:
    return PostRow(post_id=pid, creator_pid="c_a", platform=platform, caption=caption,
                   stored_hashtags_json="null", input_hash="h-" + pid)


def _single(label: str, confidence: float = 0.9, decided_by: str = "MODEL") -> dict:
    return {"label": label, "confidence": confidence, "abstain": False, "decided_by": decided_by,
            "rule_name": None, "component": "c1", "calibrated": {label: confidence}}


def _result(gate: bool = False) -> PostResult:
    final = {"category": {**_single("food_and_cooking"), "top3": [{"id": "food_and_cooking", "score": 2.0}]},
             "subcategory": _single("food_and_cooking__recipes"), "intent": _single("teach"),
             "subject_tags": {"labels": [], "scores": [], "decided_by": "MODEL", "component": "c1"},
             "editorial_format": {"labels": ["tutorial"], "scores": [0.7], "decided_by": "MODEL", "component": "c1"},
             "commercial_intent": _single("brand_sponsored", 0.95), "language": _single("english")}
    return PostResult(gate_unclear=gate, preprocess={"tokens": 9, "body_tokens": 7, "truncated": False,
                                                     "language_input_empty": False}, final=final)


class _Runtime:
    """Stands in for BundleRuntime: gates captions containing GATE, raises on BOOM."""

    decisions = {"commercial_intent": {"tau": TAU}}
    bundle_ids = {"output01": "x", "commercial_intent": "y", "language": "z"}

    def __init__(self):
        self.calls = []

    def predict_batch(self, posts):
        self.calls.append(len(posts))
        if any("BOOM" in (p["caption"] or "") for p in posts):
            raise RuntimeError("synthetic failure")
        return [_result(gate="GATE" in (p["caption"] or "")) for p in posts]


def test_the_queue_keeps_instagram_and_youtube_in_post_id_order():
    posts = [_post("3"), _post("1", "YOUTUBE"), _post("2", "TIKTOK"), _post("0", None)]
    assert [p.post_id for p in nb.queue(posts, ("instagram", "youtube"))] == ["1", "3"]


def test_the_runtime_record_matches_the_shadow_record():
    post = PostRow("p", "c_a", "INSTAGRAM", "Text", '["t"]', "h")
    assert nb.runtime_post(post) == {"caption": "Text", "stored_hashtags": ["t"]}


def test_each_post_gives_the_three_schema_v2_rows():
    rows = nb.result_rows(_post("1"), _result(), TAU)
    assert [r["output_type"] for r in rows] == ["OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"]
    out01, commercial, language = rows
    assert out01["status"] == "COMPLETED" and out01["label"] == "food_and_cooking"
    assert out01["sublabel"] == "food_and_cooking__recipes" and out01["input_hash"] == "h-1"
    assert json.loads(commercial["result_json"])["sponsored_candidate"] == "SPONSORED"
    assert language["label"] == "english" and language["sublabel"] == "Latin"


def test_a_gated_post_is_gated_by_rule_like_the_shadow():
    out01 = nb.result_rows(_post("1"), _result(gate=True), TAU)[0]
    assert (out01["status"], out01["label"], out01["decided_by"], out01["rule_name"]) == (
        "GATED", "unclear", "RULE", "gate_unclear")


def test_a_failed_batch_fails_only_its_posts():
    posts = [_post("1"), _post("2", caption="BOOM"), _post("3")]
    rows = nb.predict_posts(posts, _Runtime(), batch_size=2)
    failed = [r for r in rows if r["status"] == "FAILED"]
    assert [r["post_id"] for r in failed] == ["1", "2"]
    assert all(r["output_type"] == "OUTPUT01" and r["input_hash"] is None and r["error_code"] == "RuntimeError"
               for r in failed)
    assert sum(r["post_id"] == "3" for r in rows) == 3


def test_a_failing_mapper_fails_only_that_post(monkeypatch):
    real = nb.result_rows

    def flaky(post, result, tau):
        if post.post_id == "2":
            raise KeyError("x")
        return real(post, result, tau)

    monkeypatch.setattr(nb, "result_rows", flaky)
    rows = nb.predict_posts([_post("1"), _post("2"), _post("3")], _Runtime(), batch_size=8)
    assert [r["post_id"] for r in rows if r["status"] == "FAILED"] == ["2"]


def test_parts_resume_where_they_stopped(tmp_path):
    parts = nb.split_parts([_post(str(i)) for i in range(5)], part_size=2)
    assert [len(p) for p in parts] == [2, 2, 1]
    first = nb.run_parts(parts, _Runtime(), tmp_path, batch_size=2)
    assert first == {"done": 3}
    nb.part_path(tmp_path, 1).unlink()
    runtime = _Runtime()
    second = nb.run_parts(parts, runtime, tmp_path, batch_size=2)
    assert second == {"done": 1, "skipped": 2} and runtime.calls == [2]
    assert not list(tmp_path.glob("*.tmp"))


def test_merge_is_deterministic_and_refuses_missing_parts(tmp_path):
    parts = nb.split_parts([_post(str(i)) for i in range(5)], part_size=2)
    nb.run_parts(parts, _Runtime(), tmp_path / "parts", batch_size=2)
    cfg = RebuildConfig().new_bundles
    a = nb.merge_parts(tmp_path / "parts", len(parts), tmp_path / "a", cfg, {})
    b = nb.merge_parts(tmp_path / "parts", len(parts), tmp_path / "b", cfg, {})
    assert a["files"] == b["files"] and a["counts"]["posts"] == 5 and a["counts"]["rows"] == 15
    nb.part_path(tmp_path / "parts", 0).unlink()
    with pytest.raises(FileNotFoundError):
        nb.merge_parts(tmp_path / "parts", len(parts), tmp_path / "c", cfg, {})


def test_run_folder_records_a_limited_run(tmp_path):
    rows = build_rows([{"post_id": f"p{i}", "creator_id": "x", "platform": "INSTAGRAM",
                        "caption": f"Synthetic caption {i}", "hashtags": None} for i in range(6)], b"s" * 40)
    write_export(rows, tmp_path / "posts", RebuildConfig().posts_export, {})
    config = from_mapping({"new_bundles": {"part_size": 2}})
    folder = nb.run_folder(tmp_path / "posts", tmp_path / "runs", tmp_path / "work", config, limit=4,
                           runtime_loader=lambda cfg: _Runtime())
    metrics = json.loads((folder / "metrics.json").read_text())
    assert metrics["counts"]["posts"] == 4 and metrics["parts_done_this_run"] == 2
    assert json.loads((folder / "progress.json").read_text())["posts_finished"] == 4
    assert len(read_rows([folder / config.new_bundles.predictions_file])) == 12
    again = nb.run_folder(tmp_path / "posts", tmp_path / "runs", tmp_path / "work", config, limit=4,
                          runtime_loader=lambda cfg: _Runtime())
    assert json.loads((again / "metrics.json").read_text())["parts_skipped"] == 2


def test_merged_file_equals_writing_all_rows_at_once(tmp_path):
    from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
        write_predictions,
    )

    posts = [_post(f"{i:02d}") for i in range(7)]
    parts = nb.split_parts(posts, part_size=3)
    nb.run_parts(parts, _Runtime(), tmp_path / "parts", batch_size=2)
    cfg = RebuildConfig().new_bundles
    nb.merge_parts(tmp_path / "parts", len(parts), tmp_path / "merged", cfg, {})
    whole = write_predictions(nb.predict_posts(posts, _Runtime(), 2), tmp_path / "whole.parquet")
    assert (tmp_path / "merged" / cfg.predictions_file).read_bytes() == whole.read_bytes()
