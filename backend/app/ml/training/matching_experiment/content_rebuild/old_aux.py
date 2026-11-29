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


class VectorLookup:
    """`get(post_id)` over a run's float32 vector matrix (memory-mapped) and its index."""

    def __init__(self, matrix: np.ndarray, rows: Mapping[str, int]) -> None:
        self.matrix = matrix
        self.rows = rows

    @classmethod
    def from_run(cls, run_dir: Path, vectors_file: str, index_file: str) -> VectorLookup:
        """The vectors of an OLD Output01 run folder."""
        import pyarrow.parquet as pq

        index = pq.read_table(Path(run_dir) / index_file, columns=["row", "post_id"]).to_pydict()
        return cls(np.load(Path(run_dir) / vectors_file, mmap_mode="r"),
                   dict(zip(index["post_id"], index["row"], strict=True)))

    def __contains__(self, post_id: object) -> bool:
        return post_id in self.rows

    def get(self, post_id: str) -> np.ndarray | None:
        """The vector of a post, or None."""
        row = self.rows.get(post_id)
        return None if row is None else np.asarray(self.matrix[row])


def run_aux(posts: Sequence[PostRow], output01: Mapping[str, Mapping[str, Any]],
            vectors: Any, runtimes: Mapping[str, Any], config: OldAuxConfig, *,
            prepare: Callable[[Any, Any], Mapping[str, Any]],
            on_creator: Callable[[int], None] | None = None) -> AuxResult:
    """Output02 then Output03, creator by creator (export order: creator, post id); rows and counts.

    Per creator, as the worker: Output02 on the posts its rules allow, then Output03 on all of them.
    Records with vectors exist for one creator at a time only."""
    from app.services.content_worker import map_commercial, map_language

    out = AuxResult()
    for _, group in groupby(posts, key=lambda p: p.creator_pid):
        mine = list(group)
        commercial = run_batches(commercial_queue(mine, output01, vectors, prepare, out.counts),
                                 runtimes["02"], COMMERCIAL, config.batch_size, map_commercial)
        language = run_batches(language_queue(mine), runtimes["03"], LANGUAGE, config.batch_size, map_language)
        out.rows.extend(commercial.rows + language.rows)
        out.counts.update({f"commercial_{k}": v for k, v in commercial.counts.items()})
        out.counts.update({f"language_{k}": v for k, v in language.counts.items()})
        if on_creator is not None:
            on_creator(len(mine))
    return out


def run_folder(posts_dir: Path, output01_dir: Path, runs_root: Path, config: Any, *, limit: int | None = None,
               runtime_loader: Callable[[str, OldAuxConfig], Any] = load_runtime) -> Path:
    """OLD Output02/03 over the export (or its first `limit` posts), recorded in a run folder; returns it."""
    import json

    from app.core.output01_inputs import prepare_input
    from app.ml.training.matching_experiment.content_rebuild.old_output01 import verify_export
    from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
        read_rows,
        write_predictions,
    )
    from app.ml.training.matching_experiment.posts_export import read_export
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import peak_rss_mb, stage

    cfg, o1 = config.old_aux, config.output01
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    output01_dir = Path(output01_dir)
    inputs = [posts_file, *(output01_dir / n for n in (o1.predictions_file, o1.vectors_file, o1.vector_index_file))]
    with start_run(runs_root, "old_aux", config, inputs=inputs) as run:
        with stage("load", run.timings) as t:
            posts = read_export(posts_file)[:limit]
            dependencies = output01_rows(read_rows([output01_dir / o1.predictions_file]))
            vectors = VectorLookup.from_run(output01_dir, o1.vectors_file, o1.vector_index_file)
            t.items = len(posts)
        runtimes = {}
        with stage("load_runtimes", run.timings):
            runtimes = {"02": runtime_loader("02", cfg), "03": runtime_loader("03", cfg)}
        try:
            with stage("predict", run.timings) as t:
                def progress(n: int) -> None:
                    t.items += n
                    (run.folder / "progress.json").write_text(json.dumps(
                        {"posts_finished": t.items, "posts_total": len(posts), "peak_rss_mb": round(peak_rss_mb(), 1)}))
                result = run_aux(posts, dependencies, vectors, runtimes, cfg, prepare=prepare_input,
                                 on_creator=progress)
        finally:
            for runtime in runtimes.values():
                runtime.close()
        target = write_predictions(result.rows, run.folder / cfg.predictions_file)
        files = {target.name: {"sha256": sha256_file(target), "bytes": target.stat().st_size}}
        manifest = {"kind": "matching_experiment_old_aux", "limit": limit, "counts": dict(sorted(result.counts.items())),
                    "model_versions": {k: getattr(r, "version", None) for k, r in runtimes.items()}, "files": files}
        (run.folder / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        sums = {target.name: files[target.name]["sha256"], "manifest.json": sha256_file(run.folder / "manifest.json")}
        (run.folder / "SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
        run.metrics = {"counts": manifest["counts"], "model_versions": manifest["model_versions"],
                       "peak_rss_mb": round(peak_rss_mb(), 1)}
        run.outputs = [target]
    return run.folder
