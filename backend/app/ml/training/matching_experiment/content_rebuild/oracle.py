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


def post_coverage(records: Sequence[Mapping[str, Any]], posts_per_creator: Mapping[str, int]) -> dict[str, Any]:
    """Per split: creators with gold, their gold posts and all their posts; creators without gold."""
    gold_per_creator: dict[str, Counter] = defaultdict(Counter)
    for record in records:
        gold_per_creator[record["split"]][record["creator_pid"]] += 1
    out: dict[str, Any] = {}
    for split, counts in sorted(gold_per_creator.items()):
        total = sum(posts_per_creator.get(pid, 0) for pid in counts)
        out[split] = {"creators": len(counts), "gold_posts": sum(counts.values()), "all_posts_of_these_creators": total,
                      "gold_share_of_their_posts": round(sum(counts.values()) / total, 4) if total else None}
    with_gold = {pid for counts in gold_per_creator.values() for pid in counts}
    out["export_creators_without_gold"] = len(set(posts_per_creator) - with_gold)
    return out


def run_folder(posts_dir: Path, runs_root: Path, config: Any, root: Path = REPO_ROOT) -> Path:
    """ORACLE rows for every gold-labelled export post, recorded in a run folder; returns it."""
    import json

    from app.ml.training.content_understanding.dataset_io import TRAINVAL_FILE
    from app.ml.training.matching_experiment.content_rebuild.old_output01 import verify_export
    from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
        write_predictions,
    )
    from app.ml.training.matching_experiment.posts_export import read_export
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import stage

    cfg = config.oracle
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    trainval = root / cfg.dataset_dir / TRAINVAL_FILE
    with start_run(runs_root, "oracle", config, inputs=[posts_file, trainval]) as run:
        with stage("load", run.timings) as t:
            posts = read_export(posts_file)
            hashes = {p.post_id: p.input_hash for p in posts}
            per_creator = Counter(p.creator_pid for p in posts)
            records = load_gold(cfg, root)
            t.items = len(records)
        with stage("map", run.timings) as t:
            rows, counts = gold_rows(records, hashes, cfg)
            t.items = len(rows)
        target = write_predictions(rows, run.folder / cfg.predictions_file)
        coverage_doc = post_coverage(records, per_creator)
        files = {target.name: {"sha256": sha256_file(target), "bytes": target.stat().st_size}}
        manifest = {"kind": "matching_experiment_oracle", "splits": list(cfg.splits), "counts": dict(sorted(counts.items())),
                    "rows_by_output_type": dict(sorted(Counter(r["output_type"] for r in rows).items())),
                    "coverage": coverage_doc, "files": files}
        (run.folder / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        sums = {target.name: files[target.name]["sha256"], "manifest.json": sha256_file(run.folder / "manifest.json")}
        (run.folder / "SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
        run.metrics = {k: manifest[k] for k in ("counts", "rows_by_output_type", "coverage", "files")}
        run.outputs = [target]
    return run.folder
