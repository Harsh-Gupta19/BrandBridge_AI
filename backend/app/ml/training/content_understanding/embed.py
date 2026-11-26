"""Frozen pinned e5-small vectors for train + validation (Phase 3, approach B / Z).

    python -m app.ml.training.content_understanding.embed \
        --features /content/preprocess_v2 --encoder /content/encoder_fd1525a9... --out /content/vectors

- The encoder folder is verified by PinnedContentEncoder (model id, revision, weights SHA-256);
  the sentence-transformers model is then loaded directly with max_seq_length=256 and mean
  pooling, L2-normalised, fp16 on GPU. No 400-token chunking, no extra prefix.
- Texts: `model_input_256` (already starts with "query: ", never prefixed again) and
  "query: " + `language_input` for the language heads. Label texts for Z use "passage: ".
- Only train and validation exist in the features file; the test split is never embedded here.
- Output: float16 .npy per text kind, a post_id index, label vectors and a manifest with hashes.
"""

import argparse
import hashlib
import json
import platform
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.core import content_policy as policy
from app.ml.training.content_understanding.preprocess.run import FEATURES_FILE
from app.ml.training.content_understanding.taxonomy import (
    GATE_CATEGORY,
    TAXONOMY_SHA256,
    load_taxonomy,
)

QUERY, PASSAGE = "query: ", "passage: "
MAX_SEQ_LENGTH = 256
KIND_COLUMNS = {"model_input": "model_input_256", "language_input": "language_input"}
DIM_KIND = {
    "category": "category",
    "subcategory": "subcategory",
    "subject_tags": "subject_tag",
    "editorial_format": "editorial_format",
    "intent": "intent",
    "commercial_intent": "commercial_intent",
    "language": "language",
}
VARIANTS = ("name", "name_definition", "name_definition_cues")


class PrefixError(ValueError):
    pass


def query_texts(frame: pd.DataFrame, kind: str) -> list[str]:
    """Encoder inputs with exactly one "query: " prefix."""
    if kind == "model_input":
        texts = frame[KIND_COLUMNS[kind]].tolist()
        # preprocess_v2 renders an empty, gated post as exactly "query:" (whitespace collapsed).
        if not all(t.startswith(QUERY) or t == QUERY.strip() for t in texts):
            raise PrefixError("model_input_256 must already start with 'query: '")
    elif kind == "language_input":
        texts = [QUERY + t for t in frame[KIND_COLUMNS[kind]]]
    else:
        raise ValueError(kind)
    if any(t.startswith(QUERY + QUERY.strip()) for t in texts):
        raise PrefixError("double 'query:' prefix")
    return texts


def _cues_from_regex(pattern: str | None) -> list[str]:
    if not pattern:
        return []
    words = [re.sub(r"[\\^$()?*+\[\]{}.]", "", w).strip() for w in pattern.split("|")]
    return [w for w in words if w]


def label_texts(variant: str) -> dict[str, list[tuple[str, str]]]:
    """Per dimension: [(label id, "passage: ..." text)] for the zero-shot labels.

    Head classes only: category and intent leave out `unclear`. Keyword cues come from the
    taxonomy: tag/format regex rules; a category's cues are its subcategory names.
    """
    if variant not in VARIANTS:
        raise ValueError(variant)
    terms = load_taxonomy()["terms"]
    children: dict[str, list[str]] = {}
    for t in terms:
        if t["kind"] == "subcategory" and t.get("parent_id"):
            children.setdefault(t["parent_id"], []).append(t["name"])
    out: dict[str, list[tuple[str, str]]] = {}
    for dim, kind in DIM_KIND.items():
        rows = []
        for t in terms:
            if t["kind"] != kind or (dim in ("category", "intent") and t["id"] == GATE_CATEGORY):
                continue
            text = t["name"]
            if variant != "name" and t.get("definition"):
                text += ": " + t["definition"]
            if variant == "name_definition_cues":
                rules = t.get("rules") or {}
                cues = _cues_from_regex(rules.get("regex") or rules.get("topic_regex"))
                if kind == "category":
                    cues = children.get(t["id"], [])
                if cues:
                    text += " Keywords: " + ", ".join(cues[:20]) + "."
            rows.append((t["id"], PASSAGE + text))
        out[dim] = rows
    return out


def load_model(encoder_dir: Path, device: str):
    """Verify the pinned folder, then load sentence-transformers directly (no chunking)."""
    from sentence_transformers import SentenceTransformer

    from app.ml.inference.content_encoder import PinnedContentEncoder

    pinned = PinnedContentEncoder(encoder_dir)  # raises unless id, revision and weights match
    model = SentenceTransformer(str(encoder_dir), device=device, local_files_only=True)
    model.max_seq_length = MAX_SEQ_LENGTH
    if device.startswith("cuda"):
        model.half()
    return model, pinned.revision


def encode(model, texts: list[str], batch_size: int) -> np.ndarray:
    vectors = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=True,
    )
    return vectors.astype(np.float16)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(
    features_dir: Path, encoder_dir: Path, out_dir: Path, device: str, batch_size: int = 256
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "manifest.json").exists():
        raise FileExistsError(f"{out_dir} already holds vectors")
    frame = pd.read_parquet(
        features_dir / FEATURES_FILE, columns=["post_id", "split", *KIND_COLUMNS.values()]
    )
    if set(frame.split) - {"train", "validation"}:
        raise ValueError("features must hold train and validation only")
    frame = frame.sort_values("post_id").reset_index(drop=True)
    model, revision = load_model(encoder_dir, device)
    if revision != policy.ENCODER_REVISION:
        raise ValueError("encoder revision differs from the pinned revision")
    files = {}
    frame[["post_id", "split"]].to_parquet(out_dir / "index.parquet", index=False)
    files["index.parquet"] = sha256_file(out_dir / "index.parquet")
    for kind in KIND_COLUMNS:
        vecs = encode(model, query_texts(frame, kind), batch_size)
        np.save(out_dir / f"{kind}.npy", vecs)
        files[f"{kind}.npy"] = sha256_file(out_dir / f"{kind}.npy")
    for variant in VARIANTS:
        texts = label_texts(variant)
        payload = {
            dim: {"ids": [i for i, _ in rows], "texts": [t for _, t in rows]}
            for dim, rows in texts.items()
        }
        vecs = {dim: encode(model, p["texts"], 64) for dim, p in payload.items()}
        np.savez(out_dir / f"labels_{variant}.npz", **vecs)
        (out_dir / f"labels_{variant}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
        )
        files[f"labels_{variant}.npz"] = sha256_file(out_dir / f"labels_{variant}.npz")
        files[f"labels_{variant}.json"] = sha256_file(out_dir / f"labels_{variant}.json")
    import torch

    manifest = {
        "kind": "frozen_e5_vectors_v1",
        "built_at": datetime.now(UTC).isoformat(),
        "encoder": f"{policy.ENCODER_NAME}@{revision}",
        "max_seq_length": MAX_SEQ_LENGTH,
        "pooling": "mean",
        "normalised": True,
        "dtype": "float16",
        "device": device,
        "torch": torch.__version__,
        "python": platform.python_version(),
        "rows": len(frame),
        "splits": frame.split.value_counts().to_dict(),
        "features_sha256": sha256_file(features_dir / FEATURES_FILE),
        "taxonomy_sha256": TAXONOMY_SHA256,
        "texts": {
            "model_input": "model_input_256 (already 'query: ')",
            "language_input": "'query: ' + language_input",
            "labels": "'passage: ' + label text, variants " + ", ".join(VARIANTS),
        },
        "files": files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    lines = [f"{h}  {n}" for n, h in sorted(files.items())] + [
        f"{sha256_file(out_dir / 'manifest.json')}  manifest.json"
    ]
    (out_dir / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--encoder", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args(argv)
    m = run(args.features, args.encoder, args.out, args.device, args.batch_size)
    print(json.dumps({k: m[k] for k in ("rows", "splits", "encoder", "device")}, indent=1))


if __name__ == "__main__":
    main()
