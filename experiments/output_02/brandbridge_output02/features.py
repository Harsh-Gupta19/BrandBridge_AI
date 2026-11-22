"""Reuse Output01 preparation exactly; scalar features never modify encoder input."""

from __future__ import annotations

import re

import numpy as np

from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare


def prepare_record(row: dict, asset: dict) -> dict:
    pre = prepare(
        row.get("raw_caption", row.get("caption")),
        row.get("hashtags", row.get("stored_hashtags")),
        asset,
    )
    if row.get("model_text") is not None and pre["model_text"] != row["model_text"]:
        raise ValueError("Output01 model_text fingerprint/preprocessing mismatch")
    if "gate_unclear" in row and pre["gate_unclear"] != row["gate_unclear"]:
        raise ValueError("Output01 gate mismatch")
    return pre


def scalar_features(pre: dict, config: dict) -> tuple[np.ndarray, dict]:
    # Body is the exact Output01 normalized caption, with [URL] and @user intact.
    flags = {
        name: bool(re.search(config["patterns"][name], pre["body"], re.IGNORECASE))
        for name in config["features"]["flags"]
    }
    mentions = len(
        re.findall(
            r"(?<![\w@])" + re.escape(config["features"]["mention_token"]) + r"(?!\w)",
            pre["body"],
        )
    )
    counts = [np.log1p(pre[name]) for name in config["features"]["counts"]]
    values = np.array(
        counts + [float(v) for v in flags.values()] + [np.log1p(mentions)],
        dtype=np.float32,
    )
    if values.shape != (13,) or not np.isfinite(values).all():
        raise ValueError("Invalid scalar feature vector")
    return values, flags


def names(config: dict, variant: str) -> list[str]:
    scalar = (
        ["log1p_" + n for n in config["features"]["counts"]]
        + config["features"]["flags"]
        + ["log1p_mention_count"]
    )
    return (
        [f"e5_{i:03}" for i in range(384)] if variant in ("embedding", "full") else []
    ) + (scalar if variant in ("tabular", "full") else [])


def matrix(records: list[dict], variant: str, cache=None) -> np.ndarray:
    if variant not in ("embedding", "tabular", "full"):
        raise ValueError("Unknown ablation")
    if not records:
        return np.empty(
            (0, {"embedding": 384, "tabular": 13, "full": 397}[variant]),
            dtype=np.float32,
        )
    tabular = np.stack([r["_tabular"] for r in records])
    if variant == "tabular":
        return tabular
    if cache is None:
        raise ValueError("Verified embeddings required; zero fallback forbidden")
    if tabular.shape != (len(records), 13):
        raise ValueError("Scalar feature dimension mismatch")
    embedding = np.stack([cache.lookup(r) for r in records])
    if embedding.shape != (len(records), 384):
        raise ValueError("Embedding feature dimension mismatch")
    return (
        embedding
        if variant == "embedding"
        else np.concatenate([embedding, tabular], axis=1)
    )
