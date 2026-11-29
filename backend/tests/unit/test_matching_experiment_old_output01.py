"""OLD Output01 runner: worker-equivalent batching, vector capture, outputs and the M22 parity check."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.core.output01_inputs import prepare_input
from app.ml.training.matching_experiment.config import (
    Output01RunConfig,
    ParityConfig,
    RebuildConfig,
)
from app.ml.training.matching_experiment.content_rebuild import old_output01 as oo
from app.ml.training.matching_experiment.posts_export import PostRow, build_rows, write_export
from app.services.content_worker import CaptureEncoder, map_output01

DIM = 384


def _post(pid: str, creator: str, platform: str | None = "INSTAGRAM", caption: str = "Synthetic text") -> PostRow:
    return PostRow(post_id=pid, creator_pid=creator, platform=platform, caption=caption,
                   stored_hashtags_json="null", input_hash="h-" + pid)


def _label(label_id: str, score: float = 0.9):
    return SimpleNamespace(id=label_id, score=score)


def _row(i: int, record: dict, status: str):
    category = _label("food_and_cooking") if status == "completed" else _label("unclear", None)
    return SimpleNamespace(
        input_index=i, content_item_id=record["content_item_id"], status=status, category=category,
        category_top3=[category], subcategory=_label("food_and_cooking__recipes") if status == "completed" else None,
        subject_tags=[], editorial_format=[], intent=None, head_execution_status={}, truncated=False,
        original_token_count=5, review_flags=[], error_code=None)


class _Encoder:
    def lengths(self, texts):
        return [len(t) for t in texts]

    def encode(self, texts):
        out = []
        for text in texts:
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            v = np.random.default_rng(seed).standard_normal(DIM).astype(np.float32)
            out.append(v / np.linalg.norm(v))
        return out


class _Runtime:
    """Stands in for the Output01 runtime: encodes the worker's model_text, gates captions with 'GATE'."""

    def __init__(self):
        self.encoder = CaptureEncoder(_Encoder())
        self.batches = []

    def predict_batch(self, records):
        self.batches.append([r["content_item_id"] for r in records])
        rows = []
        for i, record in enumerate(records):
            gated = "GATE" in (record["caption"] or "")
            if not gated:
                prepared = prepare_input(record["caption"], {"hashtags": record["stored_hashtags"]})
                self.encoder.encode([prepared["model_text"]])
            rows.append(_row(i, record, "gated" if gated else "completed"))
        return rows


def test_only_instagram_and_youtube_posts_are_scored():
    posts = [_post("1", "c_a"), _post("2", "c_a", "YOUTUBE"), _post("3", "c_a", "TIKTOK"), _post("4", "c_a", None)]
    queue, skipped = oo.split_by_platform(posts, Output01RunConfig().platforms)
    assert [p.post_id for p in queue] == ["1", "2"] and skipped == 2


def test_batches_never_mix_creators_and_keep_post_order():
    posts = [_post(str(i), "c_a") for i in range(5)] + [_post(str(i), "c_b") for i in range(5, 8)]
    batches = list(oo.creator_batches(posts, batch_size=2))
    assert [[p.post_id for p in b] for b in batches] == [["0", "1"], ["2", "3"], ["4"], ["5", "6"], ["7"]]


def test_the_runtime_record_matches_the_worker_record():
    post = PostRow("p1", "c_a", "INSTAGRAM", "Text", '["x"]', "h")
    assert oo.runtime_record(post) == {"content_item_id": "p1", "caption": "Text", "platform": "instagram",
                                       "stored_hashtags": ["x"]}


def test_mismatched_rows_are_refused():
    batch = [_post("1", "c_a"), _post("2", "c_a")]
    with pytest.raises(oo.RuntimeMismatchError):
        oo.check_rows(batch, [SimpleNamespace(input_index=0, content_item_id="1")])
    with pytest.raises(oo.RuntimeMismatchError):
        oo.check_rows(batch, [SimpleNamespace(input_index=0, content_item_id="2"),
                              SimpleNamespace(input_index=1, content_item_id="1")])


def test_vectors_are_kept_for_completed_posts_only_with_the_worker_lookup():
    posts = [_post("1", "c_a", caption="Synthetic one"), _post("2", "c_a", caption="GATE me"),
             _post("3", "c_b", caption="Synthetic three"), _post("4", "c_b", "TIKTOK")]
    runtime = _Runtime()
    result = oo.run_output01(posts, runtime, Output01RunConfig(batch_size=64), map_row=map_output01,
                             prepare=prepare_input)
    assert runtime.batches == [["1", "2"], ["3"]]
    assert result.counts["completed"] == 2 and result.counts["gated"] == 1
    assert result.counts["skipped_platform"] == 1 and result.counts["vectors"] == 2
    assert [v["post_id"] for v in result.vector_index] == ["1", "3"]
    gated = next(p for p in result.predictions if p["post_id"] == "2")
    assert gated["label"] == "unclear" and gated["decided_by"] == "GATE_DEFAULT"
    expected = _Encoder().encode([prepare_input("Synthetic one", {"hashtags": None})["model_text"]])[0]
    assert np.array_equal(result.vectors[0], expected) and result.vectors[0].dtype == np.float32


def test_a_vector_missing_from_the_capture_is_counted_not_invented():
    runtime = _Runtime()
    runtime.encoder.vectors.clear()
    result = oo.run_output01([_post("1", "c_a")], SimpleNamespace(
        encoder=runtime.encoder, predict_batch=lambda recs: [_row(0, recs[0], "completed")]),
        Output01RunConfig(), map_row=map_output01, prepare=prepare_input)
    assert result.counts["vector_not_captured"] == 1 and not result.vectors


def test_outputs_are_written_with_sums_and_are_byte_identical(tmp_path):
    posts = [_post("1", "c_a", caption="Synthetic one"), _post("2", "c_a", caption="Synthetic two")]
    result = oo.run_output01(posts, _Runtime(), Output01RunConfig(), map_row=map_output01, prepare=prepare_input)
    a = oo.write_outputs(result, tmp_path / "a", Output01RunConfig(), {"model_version": "m"})
    b = oo.write_outputs(result, tmp_path / "b", Output01RunConfig(), {"model_version": "m"})
    assert a["files"] == b["files"] and a["vector_shape"] == [2, DIM]
    matrix = np.load(tmp_path / "a" / Output01RunConfig().vectors_file)
    assert matrix.dtype == np.float32 and matrix.shape == (2, DIM)


def test_run_folder_records_a_complete_run(tmp_path):
    rows = build_rows([{"post_id": f"00000000-0000-0000-0000-00000000000{i}", "creator_id": "x",
                        "platform": "INSTAGRAM", "caption": f"Synthetic caption {i}", "hashtags": None}
                       for i in range(3)], b"s" * 40)
    posts_dir = tmp_path / "posts"
    write_export(rows, posts_dir, RebuildConfig().posts_export, {})
    folder = oo.run_folder(posts_dir, tmp_path / "bundle", tmp_path / "encoder", tmp_path / "runs",
                           RebuildConfig(), runtime_loader=lambda *a: _Runtime())
    metrics = json.loads((folder / "metrics.json").read_text())
    assert metrics["counts"]["completed"] == 3 and metrics["vector_shape"] == [3, DIM]
    assert json.loads((folder / "status.json").read_text())["status"] == "completed"
    assert "predict_and_encode" in (folder / "timings.json").read_text()


def test_a_tampered_export_is_refused(tmp_path):
    rows = build_rows([{"post_id": "p", "creator_id": "x", "platform": "INSTAGRAM", "caption": "c",
                        "hashtags": None}], b"s" * 40)
    write_export(rows, tmp_path, RebuildConfig().posts_export, {})
    (tmp_path / RebuildConfig().posts_export.file_name).write_bytes(b"changed")
    with pytest.raises(Exception, match="hash check failed"):
        oo.verify_export(tmp_path, RebuildConfig().posts_export.file_name)


def test_parity_sample_is_seeded_sorted_and_sized():
    ids = [f"p{i}" for i in range(100)]
    config = ParityConfig(sample_size=10)
    sample = oo.parity_sample(ids, config)
    assert sample == oo.parity_sample(list(reversed(ids)), config)
    assert len(sample) == 10 and sample == sorted(sample)
    assert sample != oo.parity_sample(ids, ParityConfig(sample_size=10, seed="other"))


def _unit(seed: int) -> np.ndarray:
    v = np.random.default_rng(seed).standard_normal(DIM)
    return v / np.linalg.norm(v)


def test_parity_passes_on_tiny_float_noise_and_lists_flips():
    ref = {f"p{i}": _unit(i) for i in range(1000)}
    cand = {k: v + 1e-7 for k, v in ref.items()}
    labels = {k: "a" for k in ref}
    cand_labels = dict(labels, p0="b")
    out = oo.parity(ref, cand, labels, cand_labels, ParityConfig())
    assert out["vectors_pass"] and out["labels_pass"] and out["passed"]
    assert out["label_agreement"] == pytest.approx(0.999)
    assert out["flips"] == [{"post_id": "p0", "reference": "a", "candidate": "b"}]


def test_parity_fails_on_a_distant_vector_or_too_many_flips():
    ref = {f"p{i}": _unit(i) for i in range(10)}
    cand = dict(ref, p3=_unit(99))
    labels = {k: "a" for k in ref}
    out = oo.parity(ref, cand, labels, dict(labels, p1="b"), ParityConfig())
    assert not out["vectors_pass"] and out["below_min_cosine"] == 1
    assert not out["labels_pass"] and not out["passed"]


def _sums(folder):
    from app.ml.training.matching_experiment.runs import sha256_file

    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(p)}  {p.relative_to(folder)}\n" for p in files))


def _drive(tmp_path):
    from app.ml.training.content_understanding.colab import ENCODER_FOLDER
    from app.ml.training.matching_experiment.runs import sha256_file

    drive = tmp_path / "drive" / "matching_experiment"
    rows = build_rows([{"post_id": "p", "creator_id": "x", "platform": "INSTAGRAM", "caption": "c",
                        "hashtags": None}], b"s" * 40)
    write_export(rows, drive / "inputs" / "posts_run", RebuildConfig().posts_export, {})
    bundle = drive / "assets" / "old_output01" / "bundle"
    (bundle / "models").mkdir(parents=True)
    (bundle / "manifest.json").write_text("{}")
    (bundle / "models" / "epoch_1.pt").write_bytes(b"weights")
    _sums(drive / "assets" / "old_output01")
    encoder = tmp_path / "drive" / "content_understanding" / "encoder" / ENCODER_FOLDER
    encoder.mkdir(parents=True)
    (encoder / "model.safetensors").write_bytes(b"w")
    (encoder / "manifest.json").write_text("{}")
    (encoder / "encoder_reference.json").write_text(json.dumps(
        {"files": {"model.safetensors": {"sha256": sha256_file(encoder / "model.safetensors")}}}))
    return drive, encoder


def test_staging_copies_and_verifies_posts_bundle_and_encoder(tmp_path):
    drive, encoder = _drive(tmp_path)
    staged = oo.stage_inputs(drive, encoder.parent, "posts_run", tmp_path / "work")
    assert (staged["posts"] / RebuildConfig().posts_export.file_name).exists()
    assert (staged["bundle"] / "models" / "epoch_1.pt").exists()
    assert {p.name for p in staged["encoder"].iterdir()} == {"model.safetensors", "manifest.json",
                                                            "encoder_reference.json"}


def test_staging_refuses_a_changed_bundle_or_encoder(tmp_path):
    drive, encoder = _drive(tmp_path)
    (drive / "assets" / "old_output01" / "bundle" / "models" / "epoch_1.pt").write_bytes(b"other")
    with pytest.raises(Exception, match="hash check failed"):
        oo.stage_inputs(drive, encoder.parent, "posts_run", tmp_path / "work")
    drive, encoder = _drive(tmp_path / "again")
    (encoder / "model.safetensors").write_bytes(b"changed")
    with pytest.raises(Exception, match="hash check failed"):
        oo.stage_inputs(drive, encoder.parent, "posts_run", tmp_path / "work2")


def test_parity_run_compares_a_rerun_with_the_reference(tmp_path):
    rows = build_rows([{"post_id": f"00000000-0000-0000-0000-0000000000{i:02d}", "creator_id": f"x{i % 3}",
                        "platform": "INSTAGRAM", "caption": f"Synthetic caption {i}", "hashtags": None}
                       for i in range(12)], b"s" * 40)
    posts_dir = tmp_path / "posts"
    write_export(rows, posts_dir, RebuildConfig().posts_export, {})
    from app.ml.training.matching_experiment.config import from_mapping

    config = from_mapping({"parity": {"sample_size": 5}})
    reference = oo.run_folder(posts_dir, tmp_path / "b", tmp_path / "e", tmp_path / "ref", config,
                              runtime_loader=lambda *a: _Runtime())
    folder = oo.parity_run(posts_dir, reference, tmp_path / "runs", config,
                           runtime_loader=lambda *a: _Runtime(), root=tmp_path)
    report = json.loads((folder / "parity.json").read_text())
    assert report["vectors_compared"] == 5 and report["labels_compared"] == 5
    assert report["min_cosine"] == pytest.approx(1.0) and report["passed"] and report["flips"] == []
