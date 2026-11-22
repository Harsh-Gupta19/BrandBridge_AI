"""Exact current input identity, without loading an encoder or copying preprocessing logic."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def asset():
    p = Path(__file__).with_name("output01_preprocessing.json")
    if (
        hashlib.sha256(p.read_bytes()).hexdigest()
        != "067fc6e19c470cb6d6b5ba0707665bc35339507731fcc994617680c8f0683ff3"
    ):
        raise ValueError("Preprocessing asset drift")
    return json.loads(p.read_text())


def prepare_input(caption, metrics_json):
    from app.ml.inference.repository_path import ensure_experiments_importable

    ensure_experiments_importable()
    from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare

    metadata = metrics_json or {}
    # Provider adapters preserve normalized hashtag lists at this existing path.
    stored = metadata.get("hashtags")
    result = prepare(caption, stored, asset())
    # Input revisions retain exact source values: even an edited URL/reach hashtag
    # removed by preprocessing invalidates a previous human review.
    result["model_text_hash"] = hashlib.sha256(result["model_text"].encode()).hexdigest()
    result["input_hash"] = source_input_hash(caption, metrics_json)
    return result


def source_input_hash(caption, metrics_json):
    """Exact JSON source identity remains available for invalid/preprocessing-failed rows."""
    stored = (metrics_json or {}).get("hashtags")
    return hashlib.sha256(
        json.dumps(
            {
                "version": "source_input_revision_v1",
                "caption": caption,
                "stored_hashtags": stored,
                "preprocessing": asset()["version"],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
