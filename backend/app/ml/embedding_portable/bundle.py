"""Strict, database-independent source and result validation."""

import hashlib
import json
import re
from pathlib import Path
from uuid import UUID

import numpy as np

FORMAT = "brandbridge-portable-v1"


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def seal(value):
    return digest(canonical(value))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def source_record(source):
    return dict(
        key=source.key,
        kind=source.kind,
        creator_id=str(source.creator_id),
        content_id=str(source.content_id) if source.content_id else None,
        text=source.text,
        provenance=source.provenance,
        digest=source.digest,
    )


def validate_source(row):
    UUID(row["creator_id"])
    if row["kind"] not in ("caption", "bio"):
        raise ValueError("Unknown source kind")
    identifier = row["content_id"] if row["kind"] == "caption" else row["creator_id"]
    UUID(identifier)
    if row["kind"] == "bio" and row["content_id"] is not None:
        raise ValueError("Biography cannot have a content ID")
    if row["key"] != f"{row['kind']}:{identifier}":
        raise ValueError("Source key/ID mismatch")
    if not isinstance(row["text"], str) or not row["text"].strip():
        raise ValueError("Empty source")
    if digest(row["text"]) != row["digest"]:
        raise ValueError("Source hash mismatch")
    if row["provenance"] not in ("SYNTHETIC", "PUBLIC_OBSERVABLE", "AUTHORIZED_API"):
        raise ValueError("Unsupported provenance")


def load_bundle(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError("Unknown bundle format")
    if seal(data["sources"]) != data["bundle_hash"]:
        raise ValueError("Bundle hash mismatch")
    keys = set()
    for row in data["sources"]:
        validate_source(row)
        if row["key"] in keys:
            raise ValueError("Duplicate source key")
        keys.add(row["key"])
    return data


def validate_settings(settings):
    from app.ml.embedding_models.registry import MODELS

    spec = MODELS[settings["model_key"]].spec
    dimensions = settings["dimensions"]
    if type(dimensions) is not int or not 32 <= dimensions <= spec.native_dimensions:
        raise ValueError("Invalid dimensions")
    if not spec.supports_reduction and dimensions != spec.native_dimensions:
        raise ValueError("This model requires native dimensions")
    if not re.fullmatch(r"[0-9a-f]{40}", settings["revision"]):
        raise ValueError("An immutable model revision is required")
    expected = dict(
        model_id=spec.model_id,
        native_dimensions=spec.native_dimensions,
        normalized=True,
        document_prefix=spec.document_prefix,
        query_prefix=spec.query_prefix,
        chunk_overlap=0,
        processing_version="original-substrings-v1",
        query_format="Instruct: {instruction}\nQuery:{query}" if spec.key == "qwen" else "prefix",
        reduction="first-dimensions-renormalized"
        if dimensions != spec.native_dimensions
        else "none",
    )
    for key, value in expected.items():
        if settings.get(key) != value:
            raise ValueError(f"Unsupported configuration field: {key}")
    budget = settings["chunk_tokens"]
    if type(budget) is not int or not 16 <= budget <= settings["model_limit"] <= spec.max_tokens:
        raise ValueError("Invalid token budget")
    if not settings.get("packages") or not settings.get("dtype"):
        raise ValueError("Missing runtime metadata")


def validate_result(source, record, settings):
    if record.get("source_hash") != source["digest"]:
        raise ValueError("Result source hash mismatch")
    chunks = record["chunks"]
    if not chunks:
        raise ValueError("No chunks")
    position = 0
    required = {
        "chunk_index",
        "chunk_text",
        "embedded_text",
        "start_offset",
        "end_offset",
        "token_count",
        "forced_split",
    }
    for index, chunk in enumerate(chunks):
        if set(chunk) != required:
            raise ValueError("Unknown or missing chunk fields")
        start, end = chunk["start_offset"], chunk["end_offset"]
        if (
            type(start) is not int
            or type(end) is not int
            or not position <= start < end <= len(source["text"])
        ):
            raise ValueError("Invalid chunk offsets")
        if source["text"][position:start].strip():
            raise ValueError("Uncovered source text")
        if chunk["chunk_index"] != index or source["text"][start:end] != chunk["chunk_text"]:
            raise ValueError("Chunk text/index mismatch")
        if chunk["embedded_text"] != settings["document_prefix"] + chunk["chunk_text"]:
            raise ValueError("Incorrect model input prefix")
        if (
            type(chunk["token_count"]) is not int
            or not 0 < chunk["token_count"] <= settings["chunk_tokens"]
        ):
            raise ValueError("Invalid chunk token count")
        if type(chunk["forced_split"]) is not bool:
            raise ValueError("Invalid split flag")
        position = end
    if source["text"][position:].strip():
        raise ValueError("Uncovered source text")
    vectors = np.asarray(record["vectors"], dtype=np.float32)
    if vectors.shape != (len(chunks), settings["dimensions"]) or not np.isfinite(vectors).all():
        raise ValueError("Invalid vector shape or nonfinite values")
    if not np.allclose(np.linalg.norm(vectors.astype(np.float64), axis=1), 1, atol=1e-4):
        raise ValueError("Vectors must be unit normalized")
    return chunks, vectors
