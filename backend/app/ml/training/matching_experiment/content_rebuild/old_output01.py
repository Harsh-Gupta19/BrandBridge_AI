"""OLD Output01 over the posts export: predictions plus the base-e5 query vectors the clusters read.

It runs the production runtime exactly as the content worker does (`app/services/content_worker.py`):
the same `Output01Adapter.load_ac` runtime, the worker's `CaptureEncoder`, records of
{content_item_id, caption, platform, stored_hashtags}, only Instagram / YouTube posts, batches
of 64 per creator in post-id order, `map_output01` for the stored fields, and a vector kept only
for completed rows, looked up by `prepare_input(...)["model_text_hash"]`. Outputs go to files.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.matching_experiment.config import (
    Output01RunConfig,
    ParityConfig,
    RebuildConfig,
)
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    prediction_row,
    write_predictions,
)
from app.ml.training.matching_experiment.posts_export import PostRow
from app.ml.training.matching_experiment.runs import REPO_ROOT, sha256_file, start_run
from app.ml.training.matching_experiment.timing import require_free_disk, stage

OUTPUT_TYPE = "OUTPUT01"
VECTOR_INDEX_SCHEMA = pa.schema([("row", pa.int64()), ("post_id", pa.string()),
                                 ("input_hash", pa.string()), ("model_text_hash", pa.string())])
MANIFEST_FILE = "manifest.json"
SUMS_FILE = "SHA256SUMS"
ENCODER_EXTRA_FILES = ("encoder_reference.json", "manifest.json")


class RuntimeMismatchError(RuntimeError):
    """The runtime returned rows that do not line up with the batch it was given."""


@dataclass
class Output01Result:
    """Everything one OLD Output01 pass produced, in post order."""

    predictions: list[dict[str, Any]] = field(default_factory=list)
    vector_index: list[dict[str, Any]] = field(default_factory=list)
    vectors: list[np.ndarray] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def stored_hashtags(post: PostRow) -> Any:
    """The exact stored hashtags value of a post (decoded from the export's JSON)."""
    return json.loads(post.stored_hashtags_json)


def split_by_platform(posts: Sequence[PostRow], platforms: Sequence[str]) -> tuple[list[PostRow], int]:
    """(posts Output01 scores, number skipped for platform), as the worker filters them."""
    allowed = set(platforms)
    queue = [p for p in posts if (p.platform or "").lower() in allowed]
    return queue, len(posts) - len(queue)


def creator_batches(posts: Sequence[PostRow], batch_size: int) -> Iterator[list[PostRow]]:
    """Batches of at most `batch_size` posts, never mixing creators, in the given post order."""
    for _, group in groupby(posts, key=lambda p: p.creator_pid):
        items = list(group)
        for start in range(0, len(items), batch_size):
            yield items[start:start + batch_size]


def runtime_record(post: PostRow) -> dict[str, Any]:
    """The record the worker sends to the Output01 runtime for one post."""
    return {"content_item_id": post.post_id, "caption": post.caption,
            "platform": (post.platform or "").lower(), "stored_hashtags": stored_hashtags(post)}


def check_rows(batch: Sequence[PostRow], rows: Sequence[Any]) -> None:
    """Raise RuntimeMismatchError unless the rows match the batch one-to-one, in order."""
    if len(rows) != len(batch):
        raise RuntimeMismatchError("Output01 runtime returned a different number of rows")
    for i, (post, row) in enumerate(zip(batch, rows, strict=True)):
        if row.input_index != i or row.content_item_id != post.post_id:
            raise RuntimeMismatchError("Output01 runtime identity mismatch")


def model_text_hash(post: PostRow, prepare: Callable[[Any, Any], Mapping[str, Any]]) -> str:
    """The key the worker uses to find a post's captured vector."""
    return prepare(post.caption, {"hashtags": stored_hashtags(post)})["model_text_hash"]


def run_output01(posts: Sequence[PostRow], runtime: Any, config: Output01RunConfig, *,
                 map_row: Callable[[Any], Mapping[str, Any]],
                 prepare: Callable[[Any, Any], Mapping[str, Any]],
                 on_batch: Callable[[int], None] | None = None) -> Output01Result:
    """Run the (CaptureEncoder-wrapped) runtime over the posts; return predictions and kept vectors."""
    result = Output01Result()
    queue, skipped = split_by_platform(posts, config.platforms)
    result.counts["posts"] = len(posts)
    result.counts["skipped_platform"] = skipped
    for batch in creator_batches(queue, config.batch_size):
        rows = runtime.predict_batch([runtime_record(p) for p in batch])
        check_rows(batch, rows)
        for post, row in zip(batch, rows, strict=True):
            mapped = map_row(row)
            result.predictions.append(prediction_row(post.post_id, post.input_hash, OUTPUT_TYPE, mapped))
            result.counts[mapped["status"].lower()] += 1
            if row.status == "completed":
                _keep_vector(post, runtime, prepare, config, result)
        if on_batch is not None:
            on_batch(len(batch))
    return result


def _keep_vector(post: PostRow, runtime: Any, prepare: Callable[[Any, Any], Mapping[str, Any]],
                 config: Output01RunConfig, result: Output01Result) -> None:
    key = model_text_hash(post, prepare)
    vector = runtime.encoder.vectors.get(key)
    if vector is None:
        result.counts["vector_not_captured"] += 1
        return
    array = np.asarray(vector, dtype=config.vector_dtype)
    if array.shape != (config.vector_dim,) or not np.isfinite(array).all():
        result.counts["vector_invalid"] += 1
        return
    result.vector_index.append({"row": len(result.vectors), "post_id": post.post_id,
                                "input_hash": post.input_hash, "model_text_hash": key})
    result.vectors.append(array)
    result.counts["vectors"] += 1


def load_runtime(bundle_dir: Path, encoder_dir: Path, config: Output01RunConfig) -> Any:
    """The production Output01 runtime with the worker's CaptureEncoder around its encoder."""
    from app.ml.inference.output01 import Output01Adapter
    from app.services.content_worker import CaptureEncoder

    runtime = Output01Adapter.load_ac(Path(bundle_dir), Path(encoder_dir), device=config.device,
                                      batch_size=config.batch_size)._runtime
    runtime.encoder = CaptureEncoder(runtime.encoder, limit=config.capture_limit)
    return runtime


def write_outputs(result: Output01Result, out_dir: Path, config: Output01RunConfig,
                  extra: Mapping[str, Any]) -> dict[str, Any]:
    """Write predictions, vectors (float32 .npy), the vector index, manifest and SHA256SUMS."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    predictions = out_dir / config.predictions_file
    write_predictions(result.predictions, predictions)
    vectors = out_dir / config.vectors_file
    matrix = (np.stack(result.vectors) if result.vectors
              else np.zeros((0, config.vector_dim))).astype(config.vector_dtype)
    np.save(vectors, matrix, allow_pickle=False)
    index = out_dir / config.vector_index_file
    pq.write_table(pa.Table.from_pylist(result.vector_index, schema=VECTOR_INDEX_SCHEMA), index,
                   compression="zstd")
    files = {p.name: {"sha256": sha256_file(p), "bytes": p.stat().st_size} for p in (predictions, vectors, index)}
    manifest = {"kind": "matching_experiment_old_output01", "counts": dict(sorted(result.counts.items())),
                "vector_shape": list(matrix.shape), "vector_dtype": config.vector_dtype,
                "files": files, **dict(extra)}
    (out_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    sums = {name: f["sha256"] for name, f in files.items()} | {MANIFEST_FILE: sha256_file(out_dir / MANIFEST_FILE)}
    (out_dir / SUMS_FILE).write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())), encoding="utf-8")
    return manifest


def verify_export(posts_dir: Path, file_name: str) -> Path:
    """The export file, after checking every file in the folder against its SHA256SUMS."""
    from app.ml.training.content_understanding.colab import read_sums, verify

    posts_dir = Path(posts_dir)
    verify(posts_dir, read_sums(posts_dir / SUMS_FILE))
    return posts_dir / file_name


def stage_inputs(drive_root: Path, encoder_root: Path, posts_run: str, work: Path) -> dict[str, Path]:
    """Copy the posts export, the OLD bundle and the pinned encoder from Drive to `work`, hash-checked.

    `drive_root/inputs/<posts_run>/` and `drive_root/assets/old_output01/` are checked against their
    SHA256SUMS; the encoder (`encoder_root/<pinned folder>/`) against its encoder_reference.json.
    The encoder's manifest.json is copied as well: the runtime checks its pinned hash on load.
    """
    import shutil

    from app.ml.training.content_understanding.colab import ENCODER_FOLDER, read_sums, verify

    work = Path(work)
    posts = work / "posts"
    shutil.copytree(Path(drive_root) / "inputs" / posts_run, posts, dirs_exist_ok=True)
    verify(posts, read_sums(posts / SUMS_FILE))
    assets = work / "old_output01"
    shutil.copytree(Path(drive_root) / "assets" / "old_output01", assets, dirs_exist_ok=True)
    verify(assets, read_sums(assets / SUMS_FILE))
    source = Path(encoder_root) / ENCODER_FOLDER
    encoder = work / ENCODER_FOLDER
    encoder.mkdir(parents=True, exist_ok=True)
    reference = json.loads((source / "encoder_reference.json").read_text())
    sums = {name: entry["sha256"] for name, entry in reference["files"].items()}
    for name in [*sums, *ENCODER_EXTRA_FILES]:
        shutil.copy2(source / name, encoder / name)
    verify(encoder, sums)
    return {"posts": posts, "bundle": assets / "bundle", "encoder": encoder}


def run_folder(posts_dir: Path, bundle_dir: Path, encoder_dir: Path, runs_root: Path,
               config: RebuildConfig, *, runtime_loader: Callable[..., Any] = load_runtime) -> Path:
    """One complete OLD Output01 run, recorded in a run folder under `runs_root`; returns the folder."""
    from app.core.output01_inputs import prepare_input
    from app.ml.inference.output01_ac_assets import model_version
    from app.ml.training.matching_experiment.posts_export import read_export
    from app.services.content_worker import map_output01

    cfg = config.output01
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    with start_run(runs_root, "old_output01", config, inputs=[posts_file]) as run:
        with stage("load_posts", run.timings) as t:
            posts = read_export(posts_file)
            t.items = len(posts)
        with stage("load_runtime", run.timings):
            runtime = runtime_loader(bundle_dir, encoder_dir, cfg)
        with stage("predict_and_encode", run.timings) as t:
            def count(n: int) -> None:
                t.items += n
            result = run_output01(posts, runtime, cfg, map_row=map_output01, prepare=prepare_input,
                                  on_batch=count)
        require_free_disk(runs_root, config.disk.min_free_gb,
                          needed_bytes=len(result.vectors) * cfg.vector_dim * np.dtype(cfg.vector_dtype).itemsize)
        with stage("write", run.timings, disk_path=runs_root):
            manifest = write_outputs(result, run.folder, cfg, {"model_version": model_version(),
                                                               "device": cfg.device})
        run.metrics = {"counts": manifest["counts"], "vector_shape": manifest["vector_shape"],
                       "model_version": manifest["model_version"]}
        run.outputs = [run.folder / name for name in manifest["files"]]
    return run.folder


def reference_vectors(run_dir: Path, config: Output01RunConfig, post_ids: set[str]) -> dict[str, np.ndarray]:
    """{post_id: vector} of a finished run, for the given posts only (the matrix is memory-mapped)."""
    index = pq.read_table(Path(run_dir) / config.vector_index_file, schema=VECTOR_INDEX_SCHEMA).to_pylist()
    matrix = np.load(Path(run_dir) / config.vectors_file, mmap_mode="r")
    return {r["post_id"]: np.array(matrix[r["row"]]) for r in index if r["post_id"] in post_ids}


def output01_labels(rows: Sequence[Mapping[str, Any]], post_ids: set[str]) -> dict[str, str | None]:
    """{post_id: Output01 label} (None for a failed post) for the given posts."""
    return {r["post_id"]: r["label"] for r in rows if r["output_type"] == OUTPUT_TYPE and r["post_id"] in post_ids}


def parity_run(posts_dir: Path, reference_dir: Path, runs_root: Path, config: RebuildConfig, *,
               runtime_loader: Callable[..., Any] = load_runtime, root: Path = REPO_ROOT) -> Path:
    """M22: rerun OLD Output01 on this machine over the seeded sample and compare with a reference run."""
    import dataclasses

    from app.core.output01_inputs import prepare_input
    from app.ml.training.content_understanding.colab import read_sums, verify
    from app.ml.training.matching_experiment.content_rebuild.prediction_store import read_rows
    from app.ml.training.matching_experiment.posts_export import read_export
    from app.services.content_worker import map_output01

    cfg = dataclasses.replace(config.output01, device=config.parity.device)
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    reference_dir = Path(reference_dir)
    verify(reference_dir, read_sums(reference_dir / SUMS_FILE))
    inputs = [posts_file, *(reference_dir / n for n in (cfg.predictions_file, cfg.vectors_file, cfg.vector_index_file))]
    with start_run(runs_root, "parity_old_output01", config, inputs=inputs) as run:
        with stage("sample", run.timings) as t:
            posts = read_export(posts_file)
            wanted = set(parity_sample([p.post_id for p in posts], config.parity))
            sample = [p for p in posts if p.post_id in wanted]
            del posts
            t.items = len(sample)
        with stage("load_runtime", run.timings):
            runtime = runtime_loader(root / config.parity.bundle_dir, root / config.parity.encoder_dir, cfg)
        with stage("predict_and_encode", run.timings) as t:
            result = run_output01(sample, runtime, cfg, map_row=map_output01, prepare=prepare_input)
            t.items = len(sample)
        with stage("compare", run.timings) as t:
            candidate = dict(zip((r["post_id"] for r in result.vector_index), result.vectors, strict=True))
            report = parity(reference_vectors(reference_dir, cfg, wanted), candidate,
                            output01_labels(read_rows([reference_dir / cfg.predictions_file]), wanted),
                            output01_labels(result.predictions, wanted), config.parity)
            t.items = report["vectors_compared"]
        (run.folder / "parity.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        run.metrics = {k: v for k, v in report.items() if k != "flips"} | {
            "flips": len(report["flips"]), "sample_counts": dict(sorted(result.counts.items()))}
        run.outputs = [run.folder / "parity.json"]
    return run.folder


def parity_sample(post_ids: Sequence[str], config: ParityConfig) -> list[str]:
    """A seeded sample of post ids for the M22 parity check, sorted."""
    ranked = sorted(post_ids, key=lambda pid: hashlib.sha256(f"{config.seed}|{pid}".encode()).hexdigest())
    return sorted(ranked[:config.sample_size])


def parity(reference: Mapping[str, np.ndarray], candidate: Mapping[str, np.ndarray],
           reference_labels: Mapping[str, str | None], candidate_labels: Mapping[str, str | None],
           config: ParityConfig) -> dict[str, Any]:
    """M22 check: per-vector cosine and Output01 label agreement on the shared posts; flips listed."""
    shared = sorted(set(reference) & set(candidate))
    cosines = np.array([float(np.dot(reference[p], candidate[p]) /
                              (np.linalg.norm(reference[p]) * np.linalg.norm(candidate[p])))
                        for p in shared])
    labelled = sorted(set(reference_labels) & set(candidate_labels))
    flips = [{"post_id": p, "reference": reference_labels[p], "candidate": candidate_labels[p]}
             for p in labelled if reference_labels[p] != candidate_labels[p]]
    agreement = 1 - len(flips) / len(labelled) if labelled else None
    min_cosine = float(cosines.min()) if len(cosines) else None
    vectors_pass = bool(len(cosines)) and bool((cosines >= config.min_cosine).all())
    labels_pass = agreement is not None and agreement >= config.min_label_agreement
    return {"vectors_compared": len(shared), "min_cosine": min_cosine,
            "below_min_cosine": int((cosines < config.min_cosine).sum()) if len(cosines) else 0,
            "labels_compared": len(labelled), "label_agreement": agreement, "flips": flips,
            "vectors_pass": vectors_pass, "labels_pass": labels_pass,
            "passed": vectors_pass and labels_pass}
