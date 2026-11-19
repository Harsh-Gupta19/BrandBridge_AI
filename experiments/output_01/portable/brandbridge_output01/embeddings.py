"""Train/validation-only chunked frozen encoding. Explicit roots/resume, no fitting."""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .embedding_cache import (
    atomic_json,
    atomic_jsonl,
    atomic_npy,
    canonical,
    completed_chunk,
    publish,
    validate_vectors,
    verify_completion,
)
from .embedding_runtime import EmbeddingOOM
from .reader import digest, verify_package
from .schema import HEADS


def hashed(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def plan(package, split):
    if split not in ("train", "validation"):
        raise ValueError("only prepared Train/validation may be staged/encoded")
    columns = (
        [
            "post_id",
            "split",
            "model_text",
            "input_hash",
            "gate_unclear",
            "reason",
            "language_group",
            "preprocessing_version",
        ]
        + [h + "_train_eligible" for h in HEADS]
        + [h + "_eval_eligible" for h in HEADS]
    )
    selected = []
    index = []
    seen = set()
    for batch in pq.ParquetFile(Path(package) / (split + ".parquet")).iter_batches(
        batch_size=1024, columns=columns
    ):
        for row in batch.to_pylist():
            if row["split"] != split or row["post_id"] in seen:
                raise ValueError("duplicate/mismatched partition rows")
            seen.add(row["post_id"])
            if (
                hashlib.sha256(row["model_text"].encode()).hexdigest()
                != row["input_hash"]
            ):
                raise ValueError("prepared input hash mismatch")
            suffix = "_train_eligible" if split == "train" else "_eval_eligible"
            eligible = (
                not row["gate_unclear"]
                and not row["reason"]
                and any(row[h + suffix] for h in HEADS)
            )
            record = {
                "post_id": row["post_id"],
                "split": split,
                "input_hash": row["input_hash"],
                "embedding_index": len(selected) if eligible else None,
                "status": "encoded_input"
                if eligible
                else "gate"
                if row["gate_unclear"]
                else "excluded"
                if row["reason"]
                else "unlabelled_or_no_eligible_head",
                "language": row["language_group"] or "unknown",
                "preprocessing_version": row["preprocessing_version"],
            }
            index.append(record)
            if eligible:
                selected.append(
                    {
                        "post_id": row["post_id"],
                        "input_hash": row["input_hash"],
                        "model_text": row["model_text"],
                        "language": record["language"],
                    }
                )
    return selected, index


def length_audit(selected, index, backend, max_length):
    lengths = []
    for start in range(0, len(selected), 128):
        lengths.extend(
            int(v)
            for v in backend.lengths(
                [r["model_text"] for r in selected[start : start + 128]]
            )
        )
    if len(lengths) != len(selected):
        raise ValueError("tokenizer length alignment mismatch")
    groups = defaultdict(list)
    for row, length in zip(selected, lengths, strict=True):
        groups[row["language"]].append(length)
    for record in index:
        i = record["embedding_index"]
        record.update(
            token_count=lengths[i] if i is not None else None,
            truncated=lengths[i] > max_length if i is not None else None,
            encoded_token_count=min(lengths[i], max_length) if i is not None else None,
        )

    def stats(values):
        return {
            "rows": len(values),
            "truncated": sum(v > max_length for v in values),
            "truncation_fraction": sum(v > max_length for v in values)
            / max(len(values), 1),
            "max_tokens": max(values, default=0),
            "p50": float(np.percentile(values, 50)) if values else None,
            "p95": float(np.percentile(values, 95)) if values else None,
            "p99": float(np.percentile(values, 99)) if values else None,
        }

    return {
        "all": stats(lengths),
        "by_language": {k: stats(v) for k, v in sorted(groups.items())},
        "max_length": max_length,
        "includes_special_tokens": True,
        "skipped_rows": len(index) - len(selected),
    }


def identity_for(selected, index, config, model_metadata, split):
    implementation = {
        name: digest(Path(__file__).parent / name)
        for name in ("embeddings.py", "embedding_cache.py", "embedding_runtime.py")
    }
    return {
        "version": "output01_frozen_cache_v1",
        "split": split,
        "ordered_input_hash": hashed(
            [(r["post_id"], r["input_hash"]) for r in selected]
        ),
        "index_membership_hash": hashed(
            [
                (r["post_id"], r["input_hash"], r["embedding_index"], r["status"])
                for r in index
            ]
        ),
        "preprocessing_versions": sorted({r["preprocessing_version"] for r in index}),
        "encoder": model_metadata,
        "settings": config,
        "implementation": implementation,
    }


def encode_partition(
    package,
    split,
    backend,
    config,
    local_root,
    drive_cache_root,
    *,
    resume=False,
    environment=None,
):
    """Write only to explicit cache root. Fake backends support offline fault tests."""
    if drive_cache_root is None or not str(drive_cache_root).strip():
        raise ValueError("an explicit Drive cache destination is required")
    manifest = verify_package(package)
    if config["max_length"] != backend.max_length:
        raise ValueError("backend max length disagrees with cache config")
    if (
        config.get("dtype") != "float32"
        or config.get("dimension") != 384
        or config.get("pooling") != "attention_mask_mean"
        or config.get("normalization") != "l2"
    ):
        raise ValueError("unsupported embedding contract")
    if (
        config["batch_size"] < 1
        or config["chunk_size"] < 1
        or not 1 <= config["minimum_batch_size"] <= config["batch_size"]
    ):
        raise ValueError("invalid batch/chunk limits")
    selected, index = plan(package, split)
    identity = identity_for(selected, index, config, backend.metadata, split)
    cache_id = hashed(identity)
    local = Path(local_root) / cache_id / split
    remote = Path(drive_cache_root) / cache_id / split
    local.mkdir(parents=True, exist_ok=True)
    existed = remote.exists() and any(remote.iterdir())
    if resume and not existed:
        raise ValueError(
            "Resume requested but this input/config/model cache does not exist; review identity and explicitly start fresh"
        )
    if existed and not resume:
        raise ValueError(
            "cache exists; explicitly set RESUME=True or select a new destination"
        )
    remote.mkdir(parents=True, exist_ok=True)
    job = remote / "job.json"
    if job.exists() and json.loads(job.read_text()) != identity:
        raise ValueError("cache input/config/model mismatch")
    if not job.exists():
        if existed:
            raise ValueError(
                "partial cache lacks identity marker; choose a fresh directory after reviewing incomplete copy"
            )
        atomic_json(local / "job.json", identity)
        publish(local / "job.json", job)
    # References bind labels/splits to supervised runs but do not feed/cache the encoder.
    reference = {
        "package_manifest_sha256": digest(Path(package) / "manifest.json"),
        "split_file_sha256": manifest["files"][split + ".parquet"]["sha256"],
        "membership_sha256": manifest["files"]["membership_train_validation.csv"][
            "sha256"
        ],
        "taxonomy_sha256": manifest["files"]["taxonomy.json"]["sha256"],
    }
    refname = "supervised_references/" + hashed(reference) + ".json"
    atomic_json(local / refname, reference)
    publish(local / refname, remote / refname)
    finished = verify_completion(remote, identity)
    if finished:
        return {
            "cache_id": cache_id,
            "split": split,
            "rows": finished["rows"],
            "resumed_complete": True,
            "path": str(remote),
        }
    audit = length_audit(selected, index, backend, config["max_length"])
    atomic_json(local / "length_audit.json", {"split": split, **audit})
    publish(local / "length_audit.json", remote / "length_audit.json")
    atomic_jsonl(local / "index.jsonl", index)
    publish(local / "index.jsonl", remote / "index.jsonl")
    chunk_markers = []
    batch_size = config["batch_size"]
    reductions = 0
    events = []
    for start in range(0, len(selected), config["chunk_size"]):
        stop = min(len(selected), start + config["chunk_size"])
        name = f"chunks/{start:09d}_{stop:09d}.npy"
        expected = {
            "cache_id": cache_id,
            "start": start,
            "stop": stop,
            "ordered_inputs_hash": hashed(
                [(r["post_id"], r["input_hash"]) for r in selected[start:stop]]
            ),
        }
        previous = completed_chunk(remote / name, expected)
        if previous:
            batch_size = min(batch_size, previous["final_batch_size"])
            for event in previous.get("events", []):
                if event not in events:
                    events.append(event)
            reductions = len(events)
            chunk_markers.append(str(Path(name).with_suffix(".complete.json")))
            continue
        vectors = []
        position = start
        try:
            while position < stop:
                end = min(stop, position + batch_size)
                try:
                    batch = backend.encode(
                        [r["model_text"] for r in selected[position:end]]
                    )
                except EmbeddingOOM:
                    if (
                        not config["allow_batch_reduction"]
                        or batch_size <= config["minimum_batch_size"]
                        or reductions >= config["maximum_batch_reductions"]
                    ):
                        raise
                    new = max(config["minimum_batch_size"], batch_size // 2)
                    events.append(
                        {
                            "event": "explicit_policy_batch_reduction",
                            "from": batch_size,
                            "to": new,
                            "chunk_start": start,
                        }
                    )
                    batch_size = new
                    reductions += 1
                    continue
                validate_vectors(batch, end - position)
                vectors.append(batch)
                position = end
        except EmbeddingOOM:
            status = {
                "state": "recoverable_oom",
                "cache_id": cache_id,
                "completed_chunks": len(chunk_markers),
                "batch_size": batch_size,
                "max_length": config["max_length"],
                "dtype": "float32",
                "events": events,
                "action": "Completed chunk markers remain valid. Explicit resume retries the unfinished chunk. A changed batch policy creates a new cache identity; no dtype/length/weight/CPU fallback occurs.",
            }
            atomic_json(local / "recoverable_status.json", status)
            publish(
                local / "recoverable_status.json", remote / "recoverable_status.json"
            )
            raise
        matrix = np.concatenate(vectors, axis=0)
        validate_vectors(matrix, stop - start)
        atomic_npy(local / name, matrix)
        file_info = publish(local / name, remote / name)
        meta = {
            **expected,
            "file": file_info,
            "final_batch_size": batch_size,
            "events": list(events),
            "environment": environment or {},
        }
        marker = str(Path(name).with_suffix(".complete.json"))
        atomic_json(local / marker, meta)
        publish(local / marker, remote / marker)
        completed_chunk(remote / name, expected)
        chunk_markers.append(marker)
        print(
            json.dumps(
                {
                    "split": split,
                    "completed_rows": stop,
                    "total_rows": len(selected),
                    "batch_size": batch_size,
                }
            )
        )
    # Assemble ONLY verified chunks. Incomplete .partial files never count.
    target = local / "embeddings.npy"
    temp = local / "embeddings.partial.npy"
    if selected:
        full = np.lib.format.open_memmap(
            temp, mode="w+", dtype=np.float32, shape=(len(selected), 384)
        )
        for marker in chunk_markers:
            meta = json.loads((remote / marker).read_text())
            name = str(Path(marker).with_suffix("").with_suffix(".npy"))
            completed_chunk(
                remote / name,
                {
                    k: meta[k]
                    for k in ("cache_id", "start", "stop", "ordered_inputs_hash")
                },
            )
            chunk = np.load(remote / name, mmap_mode="r", allow_pickle=False)
            full[meta["start"] : meta["stop"]] = chunk
        full.flush()
        del full
        with temp.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(temp, target)
    else:
        atomic_npy(target, np.empty((0, 384), dtype=np.float32))
    file_info = publish(target, remote / "embeddings.npy")
    files = {"embeddings.npy": file_info}
    for name in ["index.jsonl", "length_audit.json", "job.json", *chunk_markers]:
        files[name] = {
            "sha256": digest(remote / name),
            "bytes": (remote / name).stat().st_size,
        }
    # Chunk markers themselves bind the chunk bytes; verify them on completion too.
    for marker in chunk_markers:
        meta = json.loads((remote / marker).read_text())
        name = str(Path(marker).with_suffix("").with_suffix(".npy"))
        files[name] = meta["file"]
    complete = {
        "state": "complete",
        "identity": identity,
        "rows": len(selected),
        "skipped_rows": len(index) - len(selected),
        "files": files,
        "environment": environment or {},
        "batch_events": events,
        "model_artifact_bytes": backend.metadata.get("artifact_bytes"),
        "accuracy_claim": None,
    }
    atomic_json(local / "complete.json", complete)
    publish(local / "complete.json", remote / "complete.json")
    verify_completion(remote, identity)
    return {
        "cache_id": cache_id,
        "split": split,
        "rows": len(selected),
        "skipped_rows": len(index) - len(selected),
        "resumed_complete": False,
        "path": str(remote),
        "length_audit": audit,
    }
