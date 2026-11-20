"""Optional checksum-verified Train/validation embedding reuse; never Test caches."""

import csv
import hashlib
import json
from pathlib import Path


def load_verified_caches(root, membership_path, encoder_metadata, *, allowed_post_ids=None):
    import numpy as np

    with Path(membership_path).open() as handle:
        membership = {r["post_id"]: r["split"] for r in csv.DictReader(handle)}
    vectors = {}
    reports = []
    for split in ("train", "validation"):
        directory = Path(root) / split
        complete = json.loads((directory / "complete.json").read_text())
        job = json.loads((directory / "job.json").read_text())
        if (
            complete.get("state") != "complete"
            or job != complete["identity"]
            or job["split"] != split
        ):
            raise ValueError("Incomplete or mismatched embedding cache identity")
        if job["encoder"] != encoder_metadata:
            raise ValueError("Embedding cache encoder identity differs")
        settings = job["settings"]
        if any(
            settings[k] != v
            for k, v in {
                "max_length": 128,
                "dimension": 384,
                "dtype": "float32",
                "pooling": "attention_mask_mean",
                "normalization": "l2",
            }.items()
        ):
            raise ValueError("Embedding cache settings differ")
        if job["preprocessing_versions"] != ["output01_preprocess_v1"]:
            raise ValueError("Embedding cache preprocessing differs")
        for name in ("embeddings.npy", "index.jsonl", "job.json"):
            file = directory / name
            expected = complete["files"][name]
            if (
                file.stat().st_size != expected["bytes"]
                or hashlib.sha256(file.read_bytes()).hexdigest() != expected["sha256"]
            ):
                raise ValueError("Embedding cache checksum mismatch: " + name)
        matrix = np.load(directory / "embeddings.npy", allow_pickle=False, mmap_mode="r")
        if (
            matrix.shape != (complete["rows"], 384)
            or matrix.dtype != np.float32
            or not np.isfinite(matrix).all()
            or not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-4)
        ):
            raise ValueError("Invalid cached embedding vectors")
        with (directory / "index.jsonl").open() as f:
            index = [json.loads(line) for line in f]
        if len(index) != len(matrix):
            raise ValueError("Embedding index length mismatch")
        for position, row in enumerate(index):
            if (
                row["embedding_index"] != position
                or row["split"] != split
                or membership.get(row["post_id"]) != split
                or row["status"] != "encoded_input"
                or (allowed_post_ids is not None and row["post_id"] not in allowed_post_ids)
            ):
                raise ValueError("Embedding membership/order mismatch; Test reuse forbidden")
            vectors.setdefault(row["input_hash"], matrix[position])
        reports.append(
            {
                "split": split,
                "rows": len(index),
                "complete_sha256": hashlib.sha256(
                    (directory / "complete.json").read_bytes()
                ).hexdigest(),
                "device_of_original_encoding": settings["device"],
            }
        )
    return vectors, reports
