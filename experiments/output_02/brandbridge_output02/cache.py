"""Read-only post-ID cache alignment. Existing vectors are never regenerated."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    validate_vectors,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest


class Cache:
    def __init__(self, paths: dict, config: dict, *, allow_test: bool = False):
        self.rows = {}
        self.revisions = {}
        self.identities = {}
        self.roots = []
        flattened = [
            (split, path)
            for split, value in paths.items()
            for path in (value if isinstance(value, list) else [value])
        ]
        for split, path in flattened:
            if split == "test" and not allow_test:
                raise ValueError("Test cache forbidden in normal workflow")
            if split not in ("train", "validation", "test"):
                raise ValueError("Invalid cache partition")
            root = Path(path)
            self.roots.append(root.resolve())
            complete = json.loads((root / "complete.json").read_text())
            job = json.loads((root / "job.json").read_text())
            e = config["embedding"]
            settings = job["settings"]
            encoder = job["encoder"]
            if (
                complete.get("state") != "complete"
                or job != complete["identity"]
                or job["split"] != split
            ):
                raise ValueError("Incomplete/mismatched cache identity")
            if (
                encoder["model_id"] != e["model_id"]
                or encoder["encoder_revision"] != e["revision"]
                or encoder["tokenizer_revision"] != e["revision"]
            ):
                raise ValueError("Pinned encoder/tokenizer mismatch")
            if any(
                settings[k] != e[k]
                for k in (
                    "dimension",
                    "dtype",
                    "max_length",
                    "pooling",
                    "normalization",
                )
            ):
                raise ValueError("Embedding configuration mismatch")
            if job["preprocessing_versions"] != ["output01_preprocess_v1"]:
                raise ValueError("Preprocessing version mismatch")
            for name in ("job.json", "index.jsonl", "embeddings.npy"):
                file = root / name
                expected = complete["files"][name]
                if (
                    file.stat().st_size != expected["bytes"]
                    or digest(file) != expected["sha256"]
                ):
                    raise ValueError("Cache checksum mismatch")
            array = np.load(root / "embeddings.npy", mmap_mode="r", allow_pickle=False)
            validate_vectors(array, complete["rows"])
            with (root / "index.jsonl").open() as f:
                index = [json.loads(line) for line in f]
            if len(index) != len(array):
                raise ValueError("Cache index row count mismatch")
            for position, row in enumerate(index):
                if (
                    row["embedding_index"] != position
                    or row["split"] != split
                    or row["status"] != "encoded_input"
                ):
                    raise ValueError("Cache order/post uniqueness/partition mismatch")
                key = (row["post_id"], row["input_hash"], split)
                if (
                    row["post_id"] in self.rows
                    and self.rows[row["post_id"]][1] != split
                ):
                    raise ValueError("Post crosses cache partitions")
                if key in self.revisions and not np.array_equal(
                    self.revisions[key], array[position]
                ):
                    raise ValueError("Conflicting vectors for identical cached input")
                self.revisions[key] = array[position]
                self.rows[row["post_id"]] = (row["input_hash"], split, array[position])
            self.identities.setdefault(split, []).append(
                {
                    "complete_sha256": digest(root / "complete.json"),
                    "rows": len(array),
                    "encoder_revision": e["revision"],
                }
            )

    def lookup(self, row: dict) -> np.ndarray:
        if row["post_id"] not in self.rows:
            raise ValueError("Missing cached embedding; use explicit cache extension")
        text = row["_pre"]["model_text"]
        if not text.startswith("query: "):
            raise ValueError("Missing exact Output01 query prefix")
        key = (row["post_id"], hashlib.sha256(text.encode()).hexdigest(), row["split"])
        if key not in self.revisions:
            raise ValueError("Stale or misaligned post embedding")
        return self.revisions[key]
