"""Creator content for every generation, and profile accuracy against gold (Phase 2, steps 3, 4 and 6).

Generations (M27): `old` and `new` on all of a creator's posts; `oracle` on the gold-labelled posts
only; `new_on_gold` and `old_on_gold` on exactly the oracle's posts, so profile accuracy compares
identical posts. Each is built with `creator_content.build_creator` (production pure functions) from
prediction files, the OLD base-e5 vectors (plus the stored fallback vectors) and the post facts, and
written to its own folder. Nothing touches the database.
"""

from __future__ import annotations

import gc
import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.training.matching_experiment import profile_accuracy as pa
from app.ml.training.matching_experiment.content_rebuild import creator_content as cc
from app.ml.training.matching_experiment.content_rebuild.prediction_store import (
    predictions_by_post,
    read_rows,
)

VIEWS = {"train": "in_sample", "validation": "clean"}
ACCURACY_FILE = "profile_accuracy.json"


@dataclass(frozen=True)
class Generation:
    """One generation to build: its prediction files and whether it is limited to gold posts."""

    name: str
    prediction_files: tuple[Path, ...]
    gold_posts_only: bool


def creator_posts(posts: Sequence[Any]) -> dict[str, list[str]]:
    """{creator_pid: post ids} from the posts export."""
    out: dict[str, list[str]] = defaultdict(list)
    for post in posts:
        out[post.creator_pid].append(post.post_id)
    return dict(out)


def restrict(per_creator: Mapping[str, Sequence[str]], allowed: set[str]) -> dict[str, list[str]]:
    """Each creator's posts limited to `allowed`; creators left with none are dropped."""
    out = {pid: [p for p in posts if p in allowed] for pid, posts in per_creator.items()}
    return {pid: posts for pid, posts in out.items() if posts}


def generation_metrics(creators: Sequence[cc.CreatorContent], predictions: Mapping[str, Any],
                       per_creator: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """Posts with predictions, creators with summaries / clusters, clusters per creator, fallback encodes."""
    in_scope = [p for posts in per_creator.values() for p in posts]
    with_summary = [c for c in creators if c.summary["posts"]["completed"] > 0]
    with_clusters = [c for c in creators if c.clusters]
    fallback = sum(c.counts["vectors_reencoded"] for c in creators)
    return {"posts_in_scope": len(in_scope), "posts_with_predictions": sum(p in predictions for p in in_scope),
            "creators": len(creators), "creators_with_summary": len(with_summary),
            "creators_with_cluster": len(with_clusters),
            "clusters_per_creator_with_summary": round(sum(len(c.clusters) for c in with_summary) / len(with_summary), 3)
            if with_summary else None,
            "clusters_per_creator_with_cluster": round(sum(len(c.clusters) for c in with_clusters) / len(with_clusters), 3)
            if with_clusters else None,
            "max_clusters": max((len(c.clusters) for c in creators), default=0),
            "fallback_encodes_used": fallback}


def build_generation(generation: Generation, per_creator: Mapping[str, Sequence[str]], vectors: Any,
                     fallback: Mapping[str, np.ndarray], post_counts: Mapping[str, Any], out_dir: Path,
                     config: Any, encoder_revision: str) -> dict[str, Any]:
    """Build and write one generation; returns its metrics and the written files."""
    predictions = predictions_by_post(read_rows(list(generation.prediction_files)))

    def encode_missing(ids: Sequence[str]) -> dict[str, np.ndarray]:
        return {pid: fallback[pid] for pid in ids}

    creators = [cc.build_creator(pid, posts, predictions, vectors, post_counts, generation.name, config,
                                 encoder_revision=encoder_revision, encode_missing=encode_missing)
                for pid, posts in sorted(per_creator.items())]
    written = cc.write_generation(creators, out_dir, config)
    metrics = generation_metrics(creators, predictions, per_creator) | {"files": written["files"]}
    del predictions, creators
    gc.collect()
    return metrics


def summaries(folder: Path, config: Any) -> dict[str, dict[str, Any]]:
    """{creator_pid: summary} of a written generation."""
    return {pid: summary for pid, (summary, _) in cc.read_generation(folder, config).items()}


def accuracy(gold: Mapping[str, Mapping[str, Any]], predicted: Mapping[str, Mapping[str, Any]],
             views: Mapping[str, str], with_views: bool) -> dict[str, Any]:
    """Profile accuracy of one generation against gold, per view (or "all" only)."""
    errors = {pid: pa.profile_errors(g, predicted[pid]) for pid, g in gold.items() if pid in predicted}
    return pa.by_view(errors, views if with_views else {})


def creator_views(gold_records: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """{creator_pid: in_sample | clean} from the gold file's split (content-train vs content-validation)."""
    splits: dict[str, set[str]] = defaultdict(set)
    for record in gold_records:
        splits[record["creator_pid"]].add(record["split"])
    return {pid: VIEWS[next(iter(s))] for pid, s in splits.items() if len(s) == 1}


def profile_report(folders: Mapping[str, Path], views: Mapping[str, str], config: Any,
                   old_views: bool) -> dict[str, Any]:
    """Profile accuracy vs gold: NEW and OLD on the gold posts (primary), and on all posts (secondary)."""
    gold = summaries(folders["oracle"], config)
    out: dict[str, Any] = {"gold_creators": len(gold),
                           "view_counts": dict(sorted(Counter(views.get(pid, "none") for pid in gold).items()))}
    for name in ("new_on_gold", "old_on_gold", "new", "old"):
        out[name] = accuracy(gold, summaries(folders[name], config), views, with_views=old_views or not name.startswith("old"))
    return out


def write_report(report: Mapping[str, Any], out_dir: Path) -> Path:
    """The profile accuracy report as JSON."""
    path = Path(out_dir) / ACCURACY_FILE
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return path


def run_folder(posts_dir: Path, generations: Sequence[Generation], oracle_file: Path, vector_run_dir: Path,
               db_inputs_dir: Path, runs_root: Path, config: Any, *, old_views: bool = False) -> Path:
    """Build every generation and the profile accuracy report in one run folder; returns it."""
    from app.core.content_policy import ENCODER_REVISION
    from app.ml.training.matching_experiment.content_rebuild.old_aux import VectorLookup
    from app.ml.training.matching_experiment.content_rebuild.old_output01 import verify_export
    from app.ml.training.matching_experiment.content_rebuild.oracle import load_gold
    from app.ml.training.matching_experiment.content_rebuild.post_facts import (
        read_fallback,
        read_post_counts,
    )
    from app.ml.training.matching_experiment.posts_export import read_export
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    cfg, o1 = config.creator_content, config.output01
    posts_file = verify_export(posts_dir, config.posts_export.file_name)
    inputs = [posts_file, oracle_file, *(f for g in generations for f in g.prediction_files)]
    with start_run(runs_root, "creator_content", config, inputs=sorted(set(inputs))) as run:
        with stage("load", run.timings):
            per_creator = creator_posts(read_export(posts_file))
            gold_posts = {r["post_id"] for r in read_rows([oracle_file]) if r["output_type"] == "OUTPUT01"}
            vectors = VectorLookup.from_run(vector_run_dir, o1.vectors_file, o1.vector_index_file)
            fallback = read_fallback(db_inputs_dir)
            post_counts = read_post_counts(Path(db_inputs_dir) / "post_facts.parquet")
            views = creator_views(load_gold(config.oracle))
        folders: dict[str, Path] = {}
        for generation in generations:
            require_free_disk(runs_root, config.disk.min_free_gb)
            scope = restrict(per_creator, gold_posts) if generation.gold_posts_only else per_creator
            with stage(f"build_{generation.name}", run.timings) as t:
                folders[generation.name] = run.folder / generation.name
                run.metrics[generation.name] = build_generation(
                    generation, scope, vectors, fallback, post_counts, folders[generation.name], cfg,
                    ENCODER_REVISION)
                t.items = len(scope)
        with stage("profile_accuracy", run.timings):
            report = profile_report(folders, views, cfg, old_views)
            write_report(report, run.folder)
        run.metrics["profile_accuracy"] = report
        run.outputs = [run.folder / ACCURACY_FILE]
    return run.folder
