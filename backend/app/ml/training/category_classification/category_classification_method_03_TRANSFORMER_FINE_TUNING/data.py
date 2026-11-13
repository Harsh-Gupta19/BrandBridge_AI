"""Explicit post alignment and dynamic XLM-R tokenisation, without an E5 prefix."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd
import torch

from app.ml.training.category_classification.config import digest
from app.ml.training.category_classification.text import clean_caption


def validate_labels(labels: list[str]) -> dict[str, int]:
    if len(labels) != 23 or labels != sorted(set(labels)):
        raise ValueError("Expected original 23 unique categories in sorted order")
    return {label: i for i, label in enumerate(labels)}


def validate_frame(data: pd.DataFrame) -> None:
    if data.post_id.duplicated().any() or not data.creator_role.eq("pool").all():
        raise ValueError("Duplicate or protected records are not permitted")
    if not set(data.split) <= {"Train", "Development"}:
        raise ValueError("Protected or unknown split")
    if not data.original_caption.map(clean_caption).equals(data.processed_caption):
        raise ValueError("Caption cleaning/alignment differs")


def encode_batch(
    tokenizer: Any, captions: list[str], max_length: int, device: str
) -> dict[str, torch.Tensor]:
    if any(not isinstance(value, str) or not clean_caption(value) for value in captions):
        raise ValueError("Captions must be nonblank strings")
    encoded = tokenizer(
        [clean_caption(value) for value in captions],
        padding=True,
        truncation=True,
        max_length=max_length,
        add_special_tokens=True,
        return_tensors="pt",
    )
    return {
        key: value.to(device)
        for key, value in encoded.items()
        if key in {"input_ids", "attention_mask"}
    }


def collate(
    data: pd.DataFrame,
    indices: list[int],
    tokenizer: Any,
    labels: list[str],
    max_length: int,
    device: str,
) -> tuple[dict[str, torch.Tensor], torch.Tensor]:
    mapping = validate_labels(labels)
    subset = data.iloc[indices]
    return encode_batch(
        tokenizer, subset.processed_caption.tolist(), max_length, device
    ), torch.tensor([mapping[value] for value in subset.category], dtype=torch.long, device=device)


def token_audit(
    data: pd.DataFrame, tokenizer: Any, max_length: int
) -> tuple[pd.DataFrame, dict[str, Any]]:
    validate_frame(data)
    metadata = (
        data[["post_id", "creator_id", "split", "category", "data_provenance"]]
        .copy()
        .reset_index(drop=True)
    )
    lengths = []
    for start in range(0, len(data), 256):
        result = tokenizer(
            data.iloc[start : start + 256].processed_caption.tolist(),
            truncation=False,
            padding=False,
            add_special_tokens=True,
            return_length=True,
        )
        lengths.extend(result["length"])
    if len(lengths) != len(data):
        raise ValueError("Tokenizer/post alignment failed")
    metadata["token_count"] = lengths
    metadata["truncated"] = metadata.token_count > max_length
    metadata["original_text_hash"] = data.original_caption.reset_index(drop=True).map(digest)
    metadata["cleaned_text_hash"] = data.processed_caption.reset_index(drop=True).map(digest)
    metadata["model_input_hash"] = metadata.cleaned_text_hash
    rows = []
    for fields in [["split"], ["split", "data_provenance"], ["split", "category"]]:
        for key, group in metadata.groupby(fields):
            key = key if isinstance(key, tuple) else (key,)
            rows.append(
                {
                    **dict(zip(fields, key, strict=True)),
                    "grouping": "+".join(fields),
                    "posts": len(group),
                    "median": float(group.token_count.median()),
                    "p90": float(group.token_count.quantile(0.9)),
                    "p95": float(group.token_count.quantile(0.95)),
                    "maximum": int(group.token_count.max()),
                    "truncated_posts": int(group.truncated.sum()),
                    "truncation_rate": float(group.truncated.mean()),
                }
            )
    return metadata, {
        "groups": rows,
        "max_length": max_length,
        "prefix": None,
        "special_tokens": tokenizer.special_tokens_map,
        "special_token_ids": tokenizer.all_special_ids,
        "padding": "dynamic longest in microbatch",
        "tokens_include_specials": True,
        "text_hash_scope": "shared SHA256 digest of JSON-encoded strings",
        "tokenizer_class": type(tokenizer).__name__,
        "tokenizer_init": json.loads(
            json.dumps(
                tokenizer.init_kwargs,
                default=lambda token: {
                    name: getattr(token, name)
                    for name in [
                        "content",
                        "single_word",
                        "lstrip",
                        "rstrip",
                        "normalized",
                        "special",
                    ]
                },
            )
        ),
        "persistent_token_cache": False,
        "metadata_fingerprint": digest(metadata.to_dict("records")),
    }


def epoch_order(posts: int, seed: int, epoch: int) -> list[int]:
    """Reconstructible permutation; zero workers, resume only at optimiser boundaries."""
    return np.random.default_rng(seed + epoch).permutation(posts).tolist()
