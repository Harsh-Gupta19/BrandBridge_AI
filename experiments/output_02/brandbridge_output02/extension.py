"""Explicit new-input cache extension using the unchanged Output01 encoder/contract."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
    atomic_npy,
    validate_vectors,
)
from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
    FrozenE5,
)
from experiments.output_01.portable.brandbridge_output01.embeddings import identity_for
from experiments.output_01.portable.brandbridge_output01.reader import digest

from .workflow import unique


def extend(
    records: list[dict],
    existing,
    encoder_root: Path,
    encoder_reference: Path,
    output: Path,
    *,
    device: str,
    allow_encoding: bool = False,
) -> Path:
    if not allow_encoding:
        raise ValueError(
            "Cache extension requires --allow-encoding; no implicit encoder pass"
        )
    missing = []
    for row in records:
        if row["_rule"].class_id is not None:
            continue
        try:
            existing.lookup(row)
        except ValueError:
            missing.append(row)
    if any(output.resolve().is_relative_to(p) for p in existing.roots):
        raise ValueError("Extension destination must be separate from frozen caches")
    root = unique(output, "cache_extension")
    if not missing:
        atomic_json(
            root / "extension.json", {"new_vectors": 0, "encoder_loaded": False}
        )
        return root
    metadata = json.loads(encoder_reference.read_text())
    # Stage model explicitly first; FrozenE5 is local_files_only with no download fallback.
    for name, info in metadata["files"].items():
        p = encoder_root / name
        if (
            p.is_symlink()
            or not p.resolve().is_relative_to(encoder_root.resolve())
            or digest(p) != info["sha256"]
        ):
            raise ValueError("Staged encoder file checksum mismatch")
    backend = FrozenE5(encoder_root, device, metadata, max_length=128)
    settings = {
        "device": device,
        "max_length": 128,
        "dimension": 384,
        "dtype": "float32",
        "pooling": "attention_mask_mean",
        "normalization": "l2",
        "batch_size": 64,
        "chunk_size": 512,
        "allow_batch_reduction": False,
        "minimum_batch_size": 16,
        "maximum_batch_reductions": 0,
    }
    for split in sorted({r["split"] for r in missing}):
        if split not in ("train", "validation"):
            raise ValueError("Normal extension cannot open Test inputs")
        rows = [r for r in missing if r["split"] == split]
        destination = root / split
        destination.mkdir()
        selected = [
            {
                "post_id": r["post_id"],
                "model_text": r["_pre"]["model_text"],
                "input_hash": __import__("hashlib")
                .sha256(r["_pre"]["model_text"].encode())
                .hexdigest(),
                "preprocessing_version": "output01_preprocess_v1",
            }
            for r in rows
        ]
        index = []
        vectors = []
        for start in range(0, len(rows), 64):
            batch = selected[start : start + 64]
            texts = [r["model_text"] for r in batch]
            lengths = backend.lengths(texts)
            values = backend.encode(texts)
            validate_vectors(values, len(batch))
            vectors.append(values)
            for j, (r, n) in enumerate(zip(batch, lengths, strict=True)):
                index.append(
                    {
                        "post_id": r["post_id"],
                        "input_hash": r["input_hash"],
                        "split": split,
                        "embedding_index": start + j,
                        "status": "encoded_input",
                        "token_count": int(n),
                        "encoded_token_count": min(128, int(n)),
                        "truncated": int(n) > 128,
                    }
                )
        array = np.concatenate(vectors)
        job = identity_for(selected, index, settings, metadata, split)
        atomic_npy(destination / "embeddings.npy", array)
        atomic_json(destination / "job.json", job)
        (destination / "index.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in index)
        )
        files = {
            p.name: {"bytes": p.stat().st_size, "sha256": digest(p)}
            for p in destination.iterdir()
        }
        atomic_json(
            destination / "complete.json",
            {"state": "complete", "rows": len(rows), "identity": job, "files": files},
        )
    atomic_json(
        root / "extension.json",
        {
            "new_vectors": len(missing),
            "encoder_loaded": True,
            "existing_vectors_not_reencoded": True,
            "device": device,
        },
    )
    return root
