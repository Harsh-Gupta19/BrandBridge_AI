"""NEW content models (bundles v1.1) over the posts export, as the shadow catch-up runs them.

Mirrors `ShadowCatchUp` (`app/services/content_shadow.py`): Instagram / YouTube posts in post-id
order, records of {caption, stored_hashtags}, batches of 64, rows from the production `schema_v2`
mappers (OUTPUT01, then COMMERCIAL_INTENT with the runtime's tau, then LANGUAGE), a failed batch
or post becoming one FAILED OUTPUT01 row. Rows go to files, never to the database.

The run is resumable: posts are cut into fixed parts written atomically to a work folder keyed by
the export and the config; a rerun skips finished parts and the last step merges them.
"""

from __future__ import annotations

import json
import logging
import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.ml.training.matching_experiment.config import NewBundlesConfig, RebuildConfig, config_hash
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    SCHEMA,
    prediction_row,
    write_predictions,
)
from app.ml.training.matching_experiment.posts_export import PostRow, read_export
from app.ml.training.matching_experiment.runs import REPO_ROOT, sha256_file, start_run
from app.ml.training.matching_experiment.timing import peak_rss_mb, require_free_disk, stage

logger = logging.getLogger(__name__)

MANIFEST_FILE = "manifest.json"
SUMS_FILE = "SHA256SUMS"
PROGRESS_FILE = "progress.json"
ERROR_CODE_LENGTH = 80


def queue(posts: Sequence[PostRow], platforms: Sequence[str]) -> list[PostRow]:
    """The posts NEW scores (Instagram / YouTube), in post-id order like the shadow queue."""
    allowed = set(platforms)
    return sorted((p for p in posts if (p.platform or "").lower() in allowed), key=lambda p: p.post_id)


def runtime_post(post: PostRow) -> dict[str, Any]:
    """The record the shadow catch-up sends to the bundle runtime."""
    return {"caption": post.caption, "stored_hashtags": json.loads(post.stored_hashtags_json)}


def result_rows(post: PostRow, result: Any, tau_commercial: float) -> list[dict[str, Any]]:
    """The three stored rows of one post, from the production schema_v2 mappers."""
    from app.ml.inference.content_bundles import schema_v2

    return [prediction_row(post.post_id, post.input_hash, "OUTPUT01", schema_v2.output01(result)),
            prediction_row(post.post_id, post.input_hash, "COMMERCIAL_INTENT",
                           schema_v2.commercial(result, tau_commercial)),
            prediction_row(post.post_id, post.input_hash, "LANGUAGE", schema_v2.language(result, post.caption))]


def failed_row(post: PostRow, error: str) -> dict[str, Any]:
    """The FAILED OUTPUT01 row the shadow catch-up writes for a failed batch or post."""
    from app.ml.inference.content_bundles import schema_v2

    return prediction_row(post.post_id, None, "OUTPUT01",
                          {"status": "FAILED", "decided_by": "MODEL", "error_code": error[:ERROR_CODE_LENGTH],
                           "result": {"schema": schema_v2.SCHEMA_VERSION}})


def predict_posts(posts: Sequence[PostRow], runtime: Any, batch_size: int) -> list[dict[str, Any]]:
    """Rows for `posts`, batch by batch; a failing batch or post gives FAILED rows, the run goes on."""
    tau = runtime.decisions["commercial_intent"]["tau"]
    rows: list[dict[str, Any]] = []
    for start in range(0, len(posts), batch_size):
        batch = posts[start:start + batch_size]
        try:
            results = runtime.predict_batch([runtime_post(p) for p in batch])
        except Exception as error:  # noqa: BLE001 -- the batch fails, the run goes on (as the shadow)
            logger.warning("new bundles: a batch of %d posts failed (%s)", len(batch), type(error).__name__)
            rows.extend(failed_row(p, type(error).__name__) for p in batch)
            continue
        for post, result in zip(batch, results, strict=True):
            try:
                rows.extend(result_rows(post, result, tau))
            except Exception as error:  # noqa: BLE001 -- one post's failure never loses the batch
                rows.append(failed_row(post, type(error).__name__))
    return rows


def split_parts(posts: Sequence[PostRow], part_size: int) -> list[list[PostRow]]:
    """Fixed, ordered parts of the queue (the unit of resumption)."""
    return [list(posts[i:i + part_size]) for i in range(0, len(posts), part_size)]


def part_path(parts_dir: Path, index: int) -> Path:
    """The file of part `index`."""
    return Path(parts_dir) / f"part_{index:05d}.parquet"


def run_parts(parts: Sequence[Sequence[PostRow]], runtime: Any, parts_dir: Path, batch_size: int,
              on_part: Callable[[int, int, bool], None] | None = None) -> Counter:
    """Predict every unfinished part and write it atomically; returns {"done": n, "skipped": n}."""
    Path(parts_dir).mkdir(parents=True, exist_ok=True)
    counts: Counter = Counter()
    for index, part in enumerate(parts):
        target = part_path(parts_dir, index)
        skipped = target.exists()
        if skipped:
            counts["skipped"] += 1
        else:
            temporary = target.with_suffix(".tmp")
            write_predictions(predict_posts(part, runtime, batch_size), temporary)
            os.replace(temporary, target)
            counts["done"] += 1
        if on_part is not None:
            on_part(index, len(part), skipped)
    return counts


def table_counts(table: pa.Table) -> dict[str, Any]:
    """Counts per output type and status, and the number of posts, of a predictions table."""
    grouped = table.group_by(["output_type", "status"]).aggregate([("post_id", "count")]).to_pylist()
    by_type: dict[str, dict[str, int]] = {}
    for g in sorted(grouped, key=lambda g: (g["output_type"], g["status"])):
        by_type.setdefault(g["output_type"], {})[g["status"]] = g["post_id_count"]
    return {"posts": pc.count_distinct(table.column("post_id")).as_py(), "rows": table.num_rows,
            "by_output_type": by_type}


def merge_parts(parts_dir: Path, n_parts: int, out_dir: Path, config: NewBundlesConfig,
                extra: Mapping[str, Any]) -> dict[str, Any]:
    """Concatenate the parts (each sorted, in post-id order) into one predictions file with a manifest
    and SHA256SUMS; the result equals writing all rows at once."""
    paths = [part_path(parts_dir, i) for i in range(n_parts)]
    missing = [p.name for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError(f"{len(missing)} parts are missing")
    table = pa.concat_tables([pq.read_table(p, schema=SCHEMA) for p in paths])
    ids = table.column("post_id").to_pylist()
    if any(a > b for a, b in zip(ids, ids[1:], strict=False)):
        raise ValueError("parts are not in post-id order")
    target = Path(out_dir) / config.predictions_file
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, target, compression="zstd")
    files = {target.name: {"sha256": sha256_file(target), "bytes": target.stat().st_size}}
    manifest = {"kind": "matching_experiment_new_bundles", "counts": table_counts(table), "files": files,
                **dict(extra)}
    (Path(out_dir) / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    sums = {target.name: files[target.name]["sha256"], MANIFEST_FILE: sha256_file(Path(out_dir) / MANIFEST_FILE)}
    (Path(out_dir) / SUMS_FILE).write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
    return manifest


def load_runtime(config: NewBundlesConfig, root: Path = REPO_ROOT) -> Any:
    """The production bundle runtime, hash-checked on load, with the production taxonomy check."""
    from app.core import taxonomy
    from app.ml.inference.content_bundles.runtime import BundleRuntime

    if config.torch_threads is not None:
        import torch

        torch.set_num_threads(config.torch_threads)
    return BundleRuntime.load(root / config.bundles_dir, root / config.encoder_dir, batch_size=config.batch_size,
                              taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))


def reproduction_check(runtime: Any, config: NewBundlesConfig, root: Path = REPO_ROOT) -> dict[str, Any]:
    """The production v1.1 reproduction check (`content_shadow.reproduce`) on this machine."""
    from app.services.content_shadow import reproduce

    return reproduce(runtime, root / config.reference_pack, batch_size=config.batch_size)


def work_dir(root: Path, posts_sha256: str, config: RebuildConfig, limit: int | None) -> Path:
    """The resumable parts folder for this export, the NEW settings and limit (other sections don't matter)."""
    return Path(root) / f"{posts_sha256[:12]}_{config_hash(config.new_bundles)[:8]}_{limit or 'all'}" / "parts"


def _progress(path: Path, parts_total: int, timing: Any, posts_total: int) -> Callable[[int, int, bool], None]:
    seen = {"posts": 0}

    def report(index: int, n_posts: int, skipped: bool) -> None:
        seen["posts"] += n_posts
        if not skipped:
            timing.items += n_posts
        doc = {"parts_finished": index + 1, "parts_total": parts_total, "posts_finished": seen["posts"],
               "posts_total": posts_total, "posts_predicted_this_run": timing.items,
               "peak_rss_mb": round(peak_rss_mb(), 1)}
        path.write_text(json.dumps(doc, sort_keys=True) + "\n")
        logger.info("new bundles: part %d/%d, %d/%d posts, peak RSS %.0f MB", index + 1, parts_total,
                    seen["posts"], posts_total, doc["peak_rss_mb"])

    return report


def run_folder(posts_dir: Path, runs_root: Path, work_root: Path, config: RebuildConfig, *,
               limit: int | None = None, check: bool = False,
               runtime_loader: Callable[[NewBundlesConfig], Any] = load_runtime) -> Path:
    """One NEW run (all posts, or the first `limit` of the queue), recorded in a run folder; returns it."""
    from app.ml.training.matching_experiment.content_rebuild.old_output01 import verify_export

    cfg = config.new_bundles
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    posts_sha = sha256_file(posts_file)
    parts_dir = work_dir(work_root, posts_sha, config, limit)
    with start_run(runs_root, "new_bundles", config, inputs=[posts_file]) as run:
        with stage("load_posts", run.timings) as t:
            todo = queue(read_export(posts_file), cfg.platforms)[:limit]
            t.items = len(todo)
        parts = split_parts(todo, cfg.part_size)
        with stage("load_runtime", run.timings):
            runtime = runtime_loader(cfg)
        if check:
            with stage("reproduction_check", run.timings) as t:
                run.metrics["reproduction"] = reproduction_check(runtime, cfg)
                t.items = run.metrics["reproduction"]["posts"]
            if not run.metrics["reproduction"]["passed"]:
                raise RuntimeError("the v1.1 reproduction check failed on this machine")
        require_free_disk(runs_root, config.disk.min_free_gb)
        with stage("predict", run.timings, disk_path=runs_root) as t:
            progress = _progress(run.folder / PROGRESS_FILE, len(parts), t, len(todo))
            done = run_parts(parts, runtime, parts_dir, cfg.batch_size, on_part=progress)
        with stage("merge", run.timings, disk_path=runs_root) as t:
            manifest = merge_parts(parts_dir, len(parts), run.folder, cfg,
                                   {"bundle_ids": runtime.bundle_ids, "limit": limit,
                                    "parts": len(parts), "posts_export_sha256": posts_sha})
            t.items = manifest["counts"]["posts"]
        run.metrics |= {"counts": manifest["counts"], "parts_done_this_run": done["done"],
                        "parts_skipped": done["skipped"], "bundle_ids": runtime.bundle_ids,
                        "peak_rss_mb": round(peak_rss_mb(), 1)}
        run.outputs = [run.folder / cfg.predictions_file]
    return run.folder
