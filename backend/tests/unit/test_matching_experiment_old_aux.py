"""OLD Output02/03 runner: the worker's dependency rules, records, batching and map_* parity."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from app.core.output01_inputs import prepare_input
from app.ml.training.matching_experiment.config import OldAuxConfig
from app.ml.training.matching_experiment.content_rebuild import old_aux as oa
from app.ml.training.matching_experiment.content_rebuild.prediction_store import prediction_row
from app.ml.training.matching_experiment.posts_export import PostRow
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.content_worker import map_commercial, map_language

DIM = 384


def _post(pid: str, creator: str = "c_a", platform: str | None = "INSTAGRAM", caption: str = "Synthetic") -> PostRow:
    return PostRow(post_id=pid, creator_pid=creator, platform=platform, caption=caption,
                   stored_hashtags_json='["tag"]', input_hash="h-" + pid)


def _dep(pid: str, status: str, input_hash: str | None = None) -> dict:
    return {"post_id": pid, "output_type": "OUTPUT01", "status": status, "input_hash": input_hash or "h-" + pid}


def _unit() -> np.ndarray:
    v = np.ones(DIM, dtype=np.float32)
    return v / np.linalg.norm(v)


_COMMON = {"model_version": "m", "preprocessing_version": "p", "output_schema_version": "s"}


def _commercial(record: dict) -> CommercialPrediction:
    return CommercialPrediction(content_item_id=record["content_item_id"], input_index=record["input_index"],
                                status="completed", score=0.9, commercial_intent="brand_sponsored",
                                confidence_band="high", decided_by="MODEL",
                                organic_or_sponsored_candidate="SPONSORED",
                                probabilities={"brand_sponsored": 0.9, "organic": 0.1}, **_COMMON)


def _language(record: dict) -> LanguagePrediction:
    return LanguagePrediction(content_item_id=record["content_item_id"], input_index=record["input_index"],
                              status="completed", score=0.8, language_group="english", script="Latin",
                              iso_languages=["en"], label_source="MODEL",
                              evidence={"script_shares": {"Latin": 1.0}}, **_COMMON)


class _Runtime:
    def __init__(self, make):
        self.make = make
        self.batches = []

    def predict_batch(self, records):
        self.batches.append([r["content_item_id"] for r in records])
        return [self.make(r) for r in records]


def test_output02_follows_the_worker_dependency_rules():
    posts = [_post("1"), _post("2"), _post("3"), _post("4"), _post("5"), _post("6")]
    deps = {"1": _dep("1", "COMPLETED"), "2": _dep("2", "GATED"), "3": _dep("3", "FAILED"),
            "5": _dep("5", "COMPLETED", input_hash="other"), "6": _dep("6", "COMPLETED")}
    vectors = {"1": _unit()}
    counts = Counter()
    ready = oa.commercial_queue(posts, deps, vectors, prepare_input, counts)
    assert [r.post.post_id for r in ready] == ["1", "2"]
    assert counts == {"missing_output01": 3, "missing_vector": 1, "vector_from_run": 1}
    completed, gated = ready
    assert len(completed.record["embedding"]) == DIM
    assert completed.record["embedding_model_text_hash"] == prepare_input("Synthetic", {"hashtags": ["tag"]})["model_text_hash"]
    assert "embedding" not in gated.record and gated.record["stored_hashtags"] == ["tag"]


def test_output03_takes_every_post_whatever_the_platform():
    posts = [_post("1"), _post("2", platform="TIKTOK"), _post("3", platform=None)]
    assert [r.post.post_id for r in oa.language_queue(posts)] == ["1", "2", "3"]


def test_rows_equal_the_worker_mapping_and_batches_follow_creators():
    posts = [_post("1"), _post("2"), _post("3", creator="c_b")]
    runtime = _Runtime(_language)
    result = oa.run_batches(oa.language_queue(posts), runtime, oa.LANGUAGE, 2, map_language)
    assert runtime.batches == [["1", "2"], ["3"]]
    expected = [prediction_row(p.post_id, p.input_hash, "LANGUAGE",
                               map_language(_language({"content_item_id": p.post_id, "input_index": i})))
                for p, i in zip(posts, [0, 1, 0], strict=True)]
    assert result.rows == expected and result.counts == {"completed": 3}


def test_misaligned_rows_are_refused():
    class Shuffled(_Runtime):
        def predict_batch(self, records):
            return list(reversed(super().predict_batch(records)))

    with pytest.raises(oa.RuntimeMismatchError):
        oa.run_batches(oa.language_queue([_post("1"), _post("2")]), Shuffled(_language), oa.LANGUAGE, 8, map_language)


def test_run_aux_runs_commercial_then_language_with_counts():
    posts = [_post("1"), _post("2", platform="TIKTOK")]
    deps = {"1": _dep("1", "COMPLETED")}
    runtimes = {"02": _Runtime(_commercial), "03": _Runtime(_language)}
    result = oa.run_aux(posts, deps, {"1": _unit()}, runtimes, OldAuxConfig(), prepare=prepare_input)
    assert [(r["post_id"], r["output_type"]) for r in result.rows] == [
        ("1", "COMMERCIAL_INTENT"), ("1", "LANGUAGE"), ("2", "LANGUAGE")]
    commercial = result.rows[0]
    assert commercial == prediction_row("1", "h-1", "COMMERCIAL_INTENT", map_commercial(
        _commercial({"content_item_id": "1", "input_index": 0})))
    assert result.counts["missing_output01"] == 1 and result.counts["language_completed"] == 2


def test_vector_lookup_reads_a_memory_mapped_run(tmp_path):
    matrix = np.stack([_unit(), -_unit()]).astype(np.float32)
    np.save(tmp_path / "v.npy", matrix)
    lookup = oa.VectorLookup(np.load(tmp_path / "v.npy", mmap_mode="r"), {"a": 0, "b": 1})
    assert np.array_equal(lookup.get("b"), -_unit()) and lookup.get("zz") is None


def test_run_folder_records_a_limited_run_and_closes_the_runtimes(tmp_path):
    import json

    from app.ml.training.matching_experiment.config import RebuildConfig
    from app.ml.training.matching_experiment.content_rebuild import old_output01 as oo
    from app.ml.training.matching_experiment.posts_export import build_rows, write_export
    from tests.unit.test_matching_experiment_old_output01 import _Runtime as Output01Runtime

    export = build_rows([{"post_id": f"00000000-0000-0000-0000-0000000000{i:02d}", "creator_id": f"x{i % 2}",
                          "platform": "INSTAGRAM", "caption": f"Synthetic caption {i}", "hashtags": None}
                         for i in range(6)], b"s" * 40)
    write_export(export, tmp_path / "posts", RebuildConfig().posts_export, {})
    o1 = oo.run_folder(tmp_path / "posts", tmp_path / "b", tmp_path / "e", tmp_path / "o1", RebuildConfig(),
                       runtime_loader=lambda *a: Output01Runtime())
    closed = []

    class Closing(_Runtime):
        version = "v"

        def close(self):
            closed.append(True)

    makers = {"02": _commercial, "03": _language}
    folder = oa.run_folder(tmp_path / "posts", o1, tmp_path / "runs", RebuildConfig(), limit=4,
                           runtime_loader=lambda output, cfg: Closing(makers[output]))
    metrics = json.loads((folder / "metrics.json").read_text())
    assert metrics["counts"]["commercial_completed"] == 4 and metrics["counts"]["language_completed"] == 4
    assert metrics["counts"]["vector_from_run"] == 4 and len(closed) == 2
    assert json.loads((folder / "progress.json").read_text())["posts_finished"] == 4
