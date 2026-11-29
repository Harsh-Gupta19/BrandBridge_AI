"""ORACLE: gold caption labels as prediction rows (M27), from the train / validation file only.

The dataset is read only through `dataset_io.load_dataset(dir, ("train", "validation"))`, which opens
`dataset_v1_trainval.parquet` (hash-checked) and raises `SealedTestError` for "test"; this module
never names the test file. Only cells whose field state is `labeled` are used, never filled with
model output: a post without a labelled commercial intent gets no COMMERCIAL_INTENT row, and so on.
Rows carry the posts export's `input_hash`, so they join the other generations post by post.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.ml.training.matching_experiment.config import OracleConfig
from app.ml.training.matching_experiment.content_rebuild.prediction_store import prediction_row
from app.ml.training.matching_experiment.runs import REPO_ROOT

LABELED = "labeled"
GOLD = "GOLD"
ALLOWED_SPLITS = frozenset({"train", "validation"})


class SplitError(ValueError):
    """A split other than train / validation was requested or found."""


def _labeled(record: Mapping[str, Any], dim: str) -> bool:
    return record.get(f"{dim}_state") == LABELED


def _ids(value: Any) -> list[str]:
    return [str(v) for v in (list(value) if value is not None else [])]


def _scored(ids: Sequence[str], score: float) -> list[dict[str, Any]]:
    return [{"id": i, "score": score} for i in ids]


def output01_fields(record: Mapping[str, Any], config: OracleConfig) -> dict[str, Any] | None:
    """OUTPUT01 fields from gold (None when the category is not labelled)."""
    if not _labeled(record, "category"):
        return None
    score = config.gold_score
    intent = record["intent"] if _labeled(record, "intent") else None
    return {"status": "COMPLETED", "label": record["category"], "label_score": score,
            "sublabel": record["subcategory"] if _labeled(record, "subcategory") else None,
            "decided_by": GOLD, "rule_name": None,
            "result": {"subject_tags": _scored(_ids(record["subject_tags"]), score)
                       if _labeled(record, "subject_tags") else [],
                       "editorial_formats": _scored(_ids(record["editorial_format"]), score)
                       if _labeled(record, "editorial_format") else [],
                       "intent": {"id": intent, "score": score} if intent else None,
                       "source": GOLD}}


def commercial_fields(record: Mapping[str, Any], config: OracleConfig) -> dict[str, Any] | None:
    """COMMERCIAL_INTENT fields from gold, with the production sponsored mapping at a certain band."""
    from app.ml.inference.content_bundles.schema_v2 import sponsored_candidate

    if not _labeled(record, "commercial_intent"):
        return None
    label = record["commercial_intent"]
    return {"status": "COMPLETED", "label": label, "label_score": config.gold_score, "sublabel": None,
            "decided_by": GOLD, "rule_name": None,
            "result": {"sponsored_candidate": sponsored_candidate(label, config.gold_band),
                       "confidence_band": config.gold_band, "source": GOLD}}


def language_fields(record: Mapping[str, Any], config: OracleConfig) -> dict[str, Any] | None:
    """LANGUAGE fields from gold (no script: the summaries do not read it)."""
    if not _labeled(record, "language"):
        return None
    return {"status": "COMPLETED", "label": record["language"], "label_score": config.gold_score,
            "sublabel": None, "decided_by": GOLD, "rule_name": None, "result": {"source": GOLD}}


def gold_rows(records: Iterable[Mapping[str, Any]], input_hashes: Mapping[str, str],
              config: OracleConfig) -> tuple[list[dict[str, Any]], Counter]:
    """Prediction rows from gold records; posts missing from the export are counted, not used."""
    rows: list[dict[str, Any]] = []
    counts: Counter = Counter()
    builders = (("OUTPUT01", output01_fields), ("COMMERCIAL_INTENT", commercial_fields),
                ("LANGUAGE", language_fields))
    for record in records:
        if record["split"] not in ALLOWED_SPLITS:
            raise SplitError(f"split {record['split']!r} is never used by the oracle")
        post_id = str(record["post_id"])
        if post_id not in input_hashes:
            counts["not_in_export"] += 1
            continue
        counts["posts"] += 1
        for output_type, build in builders:
            fields = build(record, config)
            if fields is None:
                counts[f"{output_type.lower()}_not_labeled"] += 1
            else:
                rows.append(prediction_row(post_id, input_hashes[post_id], output_type, fields))
    return rows, counts


def coverage(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Posts and creators with gold per split."""
    posts: Counter = Counter()
    creators: dict[str, set[str]] = defaultdict(set)
    for record in records:
        posts[record["split"]] += 1
        creators[record["split"]].add(record["creator_pid"])
    return {split: {"posts": posts[split], "creators": len(creators[split])} for split in sorted(posts)}


def load_gold(config: OracleConfig, root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    """Gold records of the train / validation splits (the sealed test file is never opened)."""
    from app.ml.training.content_understanding.dataset_io import load_dataset

    if set(config.splits) - ALLOWED_SPLITS:
        raise SplitError("the oracle reads train / validation only")
    frame = load_dataset(root / config.dataset_dir, tuple(config.splits))
    columns = ["post_id", "creator_pid", "split", "category", "subcategory", "subject_tags",
               "editorial_format", "intent", "commercial_intent", "language",
               *(f"{d}_state" for d in ("category", "subcategory", "subject_tags", "editorial_format",
                                        "intent", "commercial_intent", "language"))]
    return frame[columns].to_dict("records")
