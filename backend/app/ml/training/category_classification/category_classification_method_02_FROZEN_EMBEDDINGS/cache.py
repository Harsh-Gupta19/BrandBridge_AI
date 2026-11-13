"""Chunked, checksummed frozen features with explicit post-ID alignment and resume."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from filelock import FileLock

from app.ml.training.category_classification.config import digest, file_hash

from .encoder import encoder_input


def atomic_json(path: Path, value: Any) -> None:
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temp.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def validate_vectors(values: np.ndarray, rows: int) -> None:
    if values.shape != (rows, 768) or values.dtype != np.float32 or not np.isfinite(values).all():
        raise ValueError("Embedding cache requires finite float32 vectors of shape (rows, 768)")
    if not np.allclose(np.linalg.norm(values, axis=1), 1, rtol=1e-4, atol=1e-5):
        raise ValueError("Embedding vectors must have unit L2 norms")


def prepare_mapping(data: pd.DataFrame, encoder: Any) -> tuple[pd.DataFrame, list[str]]:
    if data.post_id.duplicated().any() or not data.creator_role.eq("pool").all():
        raise ValueError("Duplicate IDs or protected records cannot enter embedding cache")
    if not set(data.split) <= {"Train", "Development"}:
        raise ValueError("No Test encoding is permitted")
    ordered = data.sort_values("post_id").reset_index(drop=True)
    inputs = ordered.processed_caption.map(encoder_input).tolist()
    lengths = []
    for start in range(0, len(inputs), 256):
        lengths.extend(encoder.lengths(inputs[start : start + 256]))
    if len(lengths) != len(inputs):
        raise ValueError("Tokenizer lengths do not align with input IDs")
    mapping = ordered[["post_id", "split", "data_provenance"]].copy()
    mapping["row_index"] = np.arange(len(mapping))
    mapping["original_text_hash"] = ordered.original_caption.map(digest)
    mapping["cleaned_text_hash"] = ordered.processed_caption.map(digest)
    mapping["encoder_input_hash"] = list(map(digest, inputs))
    mapping["token_count"] = lengths
    mapping["truncated"] = mapping.token_count > 512
    return mapping, inputs


def token_summary(mapping: pd.DataFrame) -> list[dict[str, Any]]:
    result = []
    for (split, origin), group in mapping.groupby(["split", "data_provenance"]):
        result.append(
            {
                "split": split,
                "record_provenance": origin,
                "posts": len(group),
                "median": float(group.token_count.median()),
                "p90": float(group.token_count.quantile(0.9)),
                "p95": float(group.token_count.quantile(0.95)),
                "max": int(group.token_count.max()),
                "over_512": int(group.truncated.sum()),
                "truncation_rate": float(group.truncated.mean()),
            }
        )
    return result


def representative_indices(data: pd.DataFrame, mapping: pd.DataFrame, count: int) -> list[int]:
    """Length/provenance/script/emoji coverage; language buckets are heuristics only."""
    joined = mapping.merge(
        data[["post_id", "processed_caption"]], on="post_id", validate="one_to_one"
    )
    chosen: set[int] = set()
    for _, group in joined.groupby(["split", "data_provenance"]):
        chosen.update(group.nsmallest(1, "token_count").row_index)
        chosen.update(group.nlargest(1, "token_count").row_index)
    for mask in [
        joined.processed_caption.str.contains(r"[\u0900-\u097f]", regex=True),
        joined.processed_caption.str.contains(r"[\U0001F000-\U0001FAFF]", regex=True),
        joined.processed_caption.str.contains(r"[A-Za-z]", regex=True),
    ]:
        chosen.update(joined.loc[mask].sort_values("post_id").head(2).row_index)
    remaining = (
        joined.assign(rank=joined.post_id.map(lambda x: digest([42, str(x)])))
        .sort_values("rank")
        .row_index
    )
    for value in remaining:
        if len(chosen) >= count:
            break
        chosen.add(int(value))
    return sorted(chosen)[: max(count, len(chosen))]


def smoke(
    encoder: Any, data: pd.DataFrame, mapping: pd.DataFrame, inputs: list[str], count: int
) -> dict[str, Any]:
    indices = representative_indices(data, mapping, count)
    started = time.perf_counter()
    values = encoder.encode([inputs[i] for i in indices])
    elapsed = time.perf_counter() - started
    validate_vectors(values, len(indices))
    return {
        "posts": len(indices),
        "post_id_fingerprint": digest(mapping.iloc[indices].post_id.tolist()),
        "seconds": elapsed,
        "captions_per_second": len(indices) / elapsed,
        "estimated_full_seconds": len(mapping) * elapsed / len(indices),
        "estimate_assumptions": "sample includes long/script/emoji/provenance extremes; estimate, not a processing promise",
        "memory_after": encoder.memory(),
        "dimension": 768,
        "finite_unit_norm_float32": True,
    }


def cache_identity(mapping: pd.DataFrame, encoder: Any, context: dict[str, Any]) -> dict[str, Any]:
    return {
        "cache_version": "frozen_e5_chunks_v1",
        "encoder": encoder.identity,
        "dataset_context": context,
        "row_mapping_fingerprint": digest(mapping.to_dict("records")),
        "text_hash_scope": "SHA-256 of JSON-encoded UTF-8 strings via shared digest(); rows sorted by post_id",
        "truncation": "tokenizer truncation to 512 including query prefix and special tokens",
    }


def encode_cache(
    root: Path, mapping: pd.DataFrame, inputs: list[str], encoder: Any, context: dict[str, Any]
) -> Path:
    identity = cache_identity(mapping, encoder, context)
    key = digest(identity)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / key
    with FileLock(str(root / f"{key}.lock"), timeout=1):
        destination.mkdir(exist_ok=True, mode=0o700)
        manifest_file = destination / "manifest.json"
        if manifest_file.exists():
            state = json.loads(manifest_file.read_text())
            if state["identity"] != identity:
                raise ValueError(
                    "Cache identity changed; never resume incompatible encoder/text state"
                )
            if file_hash(destination / "row_mapping.parquet") != state["mapping_sha256"]:
                raise ValueError("Cache row mapping checksum mismatch")
            pd.testing.assert_frame_equal(
                mapping, pd.read_parquet(destination / "row_mapping.parquet")
            )
            if state["status"] == "complete":
                load_vectors(destination, mapping.post_id.tolist())
                return destination
        else:
            mapping.to_parquet(destination / "row_mapping.parquet", index=False)
            state = {
                "cache_key": key,
                "identity": identity,
                "status": "pending",
                "rows": len(mapping),
                "mapping_sha256": file_hash(destination / "row_mapping.parquet"),
                "chunks": [],
                "embedding_seconds": 0.0,
            }
            atomic_json(manifest_file, state)
        state["status"] = "encoding"
        if "failure" in state:
            state.setdefault("failure_history", []).append(state.pop("failure"))
        atomic_json(manifest_file, state)
        size = encoder.config.chunk_size
        try:
            for start in range(0, len(mapping), size):
                stop = min(start + size, len(mapping))
                name = f"chunk_{start:08d}_{stop:08d}.npy"
                path = destination / name
                recorded = next((row for row in state["chunks"] if row["start"] == start), None)
                if recorded:
                    if recorded["stop"] != stop or file_hash(path) != recorded["sha256"]:
                        raise ValueError("Stale or corrupt cache chunk; do not overwrite it")
                    validate_vectors(np.load(path, allow_pickle=False), stop - start)
                    continue
                recovered = path.exists()
                if recovered:
                    values = np.load(path, allow_pickle=False)
                    seconds = 0.0
                else:
                    started = time.perf_counter()
                    values = encoder.encode(inputs[start:stop])
                    seconds = time.perf_counter() - started
                validate_vectors(values, stop - start)
                if not recovered:
                    temp = destination / (name + "." + uuid.uuid4().hex + ".tmp")
                    with temp.open("xb") as stream:
                        np.save(stream, values, allow_pickle=False)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temp, path)
                state["chunks"].append(
                    {
                        "start": start,
                        "stop": stop,
                        "file": name,
                        "sha256": file_hash(path),
                        "seconds": seconds,
                        "recovered_orphan": recovered,
                    }
                )
                state["embedding_seconds"] += seconds
                atomic_json(manifest_file, state)
                print(f"Embeddings {stop}/{len(mapping)} ({stop / len(mapping):.1%})", flush=True)
            state["status"] = "validating"
            atomic_json(manifest_file, state)
            _read_checked(destination, state)
            state["status"] = "complete"
            atomic_json(manifest_file, state)
        except Exception as error:
            state.update(status="failed", failure=f"{type(error).__name__}: {error}")
            atomic_json(manifest_file, state)
            raise
    return destination


def _read_checked(path: Path, manifest: dict[str, Any]) -> tuple[np.ndarray, pd.DataFrame]:
    if digest(manifest["identity"]) != manifest["cache_key"]:
        raise ValueError("Cache identity fingerprint mismatch")
    mapping = pd.read_parquet(path / "row_mapping.parquet")
    if mapping.post_id.duplicated().any() or list(mapping.row_index) != list(range(len(mapping))):
        raise ValueError("Invalid post-ID-to-row mapping")
    if (
        len(mapping) != manifest["rows"]
        or file_hash(path / "row_mapping.parquet") != manifest["mapping_sha256"]
    ):
        raise ValueError("Cache mapping corrupted")
    arrays = []
    next_row = 0
    for chunk in sorted(manifest["chunks"], key=lambda x: x["start"]):
        if chunk["start"] != next_row or Path(chunk["file"]).name != chunk["file"]:
            raise ValueError("Duplicate/omitted/unsafe cache chunk")
        file = path / chunk["file"]
        if file_hash(file) != chunk["sha256"]:
            raise ValueError("Cache array checksum mismatch")
        values = np.load(file, allow_pickle=False)
        validate_vectors(values, chunk["stop"] - chunk["start"])
        arrays.append(values)
        next_row = chunk["stop"]
    if next_row != len(mapping):
        raise ValueError("Cache has missing rows")
    return np.concatenate(arrays, axis=0), mapping


def load_vectors(
    path: Path, post_ids: list[str]
) -> tuple[np.ndarray, pd.DataFrame, dict[str, Any]]:
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["status"] != "complete":
        raise ValueError("Embedding cache is incomplete; resume encoding first")
    values, mapping = _read_checked(path, manifest)
    if len(set(post_ids)) != len(post_ids):
        raise ValueError("Duplicate requested post IDs")
    positions = dict(zip(mapping.post_id, mapping.row_index, strict=True))
    if not set(post_ids) <= positions.keys():
        raise ValueError("Requested post IDs missing from cache")
    indices = [positions[value] for value in post_ids]
    return values[indices], mapping.iloc[indices].reset_index(drop=True), manifest
