"""Cache reuse requires exact hashes, frozen settings and non-Test membership."""

import hashlib
import json

import numpy as np
import pytest

from app.services.output01_cache import load_verified_caches
from app.services.output01_shadow import CaptureEncoder


def test_capture_encoder_preserves_vectors_deduplicates_and_reuses():
    class Encoder:
        def lengths(self, texts):
            return [3] * len(texts)

        def encode(self, texts):
            return np.tile(np.r_[1.0, np.zeros(383)].astype(np.float32), (len(texts), 1))

    e = CaptureEncoder(Encoder())
    h = hashlib.sha256(b"cached").hexdigest()
    e.frozen[h] = np.r_[1.0, np.zeros(383)].astype(np.float32)
    result = e.encode(["cached", "new", "new"])
    assert result.shape == (3, 384) and e.encoded == 1 and e.frozen_hits == 1
    assert np.array_equal(e.vectors[h], result[0])
    assert np.array_equal(result, e.encode(["cached", "new", "new"]))
    assert e.encoded == 1


def fixture_caches(root):
    membership = root / "membership.csv"
    membership.write_text("post_id,split\np0,train\np1,validation\n")
    for i, split in enumerate(("train", "validation")):
        d = root / split
        d.mkdir()
        job = {
            "split": split,
            "encoder": {"revision": "fixed"},
            "preprocessing_versions": ["output01_preprocess_v1"],
            "settings": {
                "max_length": 128,
                "dimension": 384,
                "dtype": "float32",
                "pooling": "attention_mask_mean",
                "normalization": "l2",
                "device": "cuda",
            },
        }
        (d / "job.json").write_text(json.dumps(job))
        (d / "index.jsonl").write_text(
            json.dumps(
                {
                    "post_id": f"p{i}",
                    "split": split,
                    "embedding_index": 0,
                    "status": "encoded_input",
                    "input_hash": str(i) * 64,
                }
            )
            + "\n"
        )
        np.save(
            d / "embeddings.npy",
            np.array([[1.0] + [0.0] * 383], dtype=np.float32),
            allow_pickle=False,
        )
        files = {
            p.name: {
                "bytes": p.stat().st_size,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in d.iterdir()
        }
        (d / "complete.json").write_text(
            json.dumps({"state": "complete", "identity": job, "files": files, "rows": 1})
        )
    return membership


def test_cache_verification_rejects_test_membership_and_corruption(tmp_path):
    membership = fixture_caches(tmp_path)
    vectors, reports = load_verified_caches(tmp_path, membership, {"revision": "fixed"})
    assert len(vectors) == 2 and len(reports) == 2
    with pytest.raises(ValueError, match="Test reuse forbidden"):
        load_verified_caches(tmp_path, membership, {"revision": "fixed"}, allowed_post_ids=set())
    membership.write_text("post_id,split\np0,test\np1,validation\n")
    with pytest.raises(ValueError, match="Test reuse forbidden"):
        load_verified_caches(tmp_path, membership, {"revision": "fixed"})
    membership.write_text("post_id,split\np0,train\np1,validation\n")
    with (tmp_path / "train/embeddings.npy").open("ab") as f:
        f.write(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_verified_caches(tmp_path, membership, {"revision": "fixed"})
