"""OLD Output02 (commercial intent) and Output03 (language), with the content worker's dependency rules.

Mirrors `ContentIntelligenceWorker._commercial` / `_language` / `_auxiliary_batches`
(`app/services/content_worker.py`):

* Output02 runs only on posts whose Output01 row exists and is not FAILED; a COMPLETED Output01
  row hands over its 384-d query vector and the model-text hash, a GATED one sends no vector.
* Output03 runs on every post (no platform filter).
* Records are {content_item_id, caption, stored_hashtags} (+ input_index), in per-creator batches
  of 64 in post-id order; rows go through the worker's `map_commercial` / `map_language`.

The vectors come from the OLD Output01 run's files (the worker's same-run hand-off), so nothing is
re-encoded. Rows go to files, never to the database.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.training.matching_experiment.config import OldAuxConfig
from app.ml.training.matching_experiment.content_rebuild.prediction_store import prediction_row
from app.ml.training.matching_experiment.posts_export import PostRow
from app.ml.training.matching_experiment.runs import REPO_ROOT

COMMERCIAL, LANGUAGE = "COMMERCIAL_INTENT", "LANGUAGE"
AUXILIARY = {COMMERCIAL: "02", LANGUAGE: "03"}


class RuntimeMismatchError(RuntimeError):
    """An auxiliary runtime returned rows that do not line up with its batch."""


@dataclass(frozen=True)
class Ready:
    """One post queued for an auxiliary model."""

    post: PostRow
    record: dict[str, Any]


@dataclass
class AuxResult:
    """Rows and counts of one auxiliary pass."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def base_record(post: PostRow) -> dict[str, Any]:
    """The record fields every auxiliary model gets, as the worker builds them."""
    import json

    return {"content_item_id": post.post_id, "caption": post.caption,
            "stored_hashtags": json.loads(post.stored_hashtags_json)}


def commercial_queue(posts: Sequence[PostRow], output01: Mapping[str, Mapping[str, Any]],
                     vectors: Mapping[str, np.ndarray], prepare: Callable[[Any, Any], Mapping[str, Any]],
                     counts: Counter) -> list[Ready]:
    """Posts Output02 may score, with the Output01 vector for completed ones (the worker's rules)."""
    ready: list[Ready] = []
    for post in posts:
        dependency = output01.get(post.post_id)
        if dependency is None or dependency["input_hash"] != post.input_hash or dependency["status"] == "FAILED":
            counts["missing_output01"] += 1
            continue
        record = base_record(post)
        if dependency["status"] == "COMPLETED":
            vector = vectors.get(post.post_id)
            if vector is None:
                counts["missing_vector"] += 1
                continue
            record.update(embedding=[float(v) for v in vector],
                          embedding_model_text_hash=prepare(post.caption, {"hashtags": record["stored_hashtags"]})[
                              "model_text_hash"])
            counts["vector_from_run"] += 1
        ready.append(Ready(post, record))
    return ready


def language_queue(posts: Sequence[PostRow]) -> list[Ready]:
    """Every post goes to Output03 (no platform filter in the worker)."""
    return [Ready(post, base_record(post)) for post in posts]


def creator_batches(ready: Sequence[Ready], batch_size: int) -> Iterator[list[Ready]]:
    """Batches of at most `batch_size`, never mixing creators, in the given order."""
    for _, group in groupby(ready, key=lambda r: r.post.creator_pid):
        items = list(group)
        for start in range(0, len(items), batch_size):
            yield items[start:start + batch_size]


def run_batches(ready: Sequence[Ready], runtime: Any, output_type: str, batch_size: int,
                mapper: Callable[[Any], Mapping[str, Any]]) -> AuxResult:
    """Send per-creator batches to the runtime and map each row with the worker's mapper."""
    result = AuxResult()
    for batch in creator_batches(ready, batch_size):
        records = [dict(item.record, input_index=i) for i, item in enumerate(batch)]
        rows = runtime.predict_batch(records)
        if len(rows) != len(batch):
            raise RuntimeMismatchError(f"Output{AUXILIARY[output_type]} row count mismatch")
        for i, (item, row) in enumerate(zip(batch, rows, strict=True)):
            if row.input_index != i or row.content_item_id != item.post.post_id:
                raise RuntimeMismatchError(f"Output{AUXILIARY[output_type]} identity mismatch")
            fields = mapper(row)
            result.rows.append(prediction_row(item.post.post_id, item.post.input_hash, output_type, fields))
            result.counts[fields["status"].lower()] += 1
    return result


def output01_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """{post_id: OUTPUT01 row} of a predictions file."""
    return {r["post_id"]: r for r in rows if r["output_type"] == "OUTPUT01"}


def load_runtime(output: str, config: OldAuxConfig, root: Path = REPO_ROOT) -> Any:
    """The pinned Output02 / Output03 subprocess runtime, with explicit bundle and interpreter."""
    from app.ml.inference.output02_03 import AuxiliaryRuntime

    bundle, python = ((config.output02_bundle_dir, config.output02_python) if output == "02"
                      else (config.output03_bundle_dir, config.output03_python))
    return AuxiliaryRuntime(output, root / bundle, root / python)


def run_aux(posts: Sequence[PostRow], output01: Mapping[str, Mapping[str, Any]],
            vectors: Mapping[str, np.ndarray], runtimes: Mapping[str, Any], config: OldAuxConfig, *,
            prepare: Callable[[Any, Any], Mapping[str, Any]]) -> AuxResult:
    """Output02 then Output03 over the posts (export order: creator, post id); rows and counts."""
    from app.services.content_worker import map_commercial, map_language

    counts: Counter = Counter()
    commercial = run_batches(commercial_queue(posts, output01, vectors, prepare, counts),
                             runtimes["02"], COMMERCIAL, config.batch_size, map_commercial)
    language = run_batches(language_queue(posts), runtimes["03"], LANGUAGE, config.batch_size, map_language)
    out = AuxResult(rows=commercial.rows + language.rows, counts=counts)
    out.counts.update({f"commercial_{k}": v for k, v in commercial.counts.items()})
    out.counts.update({f"language_{k}": v for k, v in language.counts.items()})
    return out
