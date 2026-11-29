"""Creator summaries, clusters, centroids and engagement per generation, from the production functions.

Per creator: `signals.resolve_item` on each post's prediction rows (no human labels), then
`summarise_creator` and `plan_clusters`; each cluster's centroid is `content_clusters.centroid` over
the base-e5 query vectors of its posts (a post without a stored vector is encoded by the caller's
fallback, as `ContentClusterService._vectors` re-encodes); engagement is `median_er` /
`cluster_engagement` over `PostCounts`, as `ContentClusterService._engagement` builds them.
Nothing is written to `creator_profiles` or `creator_content_clusters`: results go to files, and
`content_signals` turns them into the `ContentSignals` that `PairScoringService._content_for` would
build from the same summary and cluster rows.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.content.engagement import PostCounts, cluster_engagement, median_er
from app.ml.content.signals import (
    ItemSignals,
    Prediction,
    input_digest,
    plan_clusters,
    resolve_item,
    summarise_creator,
)
from app.ml.training.matching_experiment.config import CreatorContentConfig
from app.ml.training.matching_experiment.runs import sha256_file

TASKS = ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE")
SUMS_FILE = "SHA256SUMS"


@dataclass(frozen=True)
class ClusterRow:
    """One built cluster: the fields `_content_for` reads from a `creator_content_clusters` row."""

    id: uuid.UUID
    creator_pid: str
    label: str
    category_id: str
    subcategory_id: str | None
    share: float
    item_count: int
    embedding: np.ndarray
    encoder_revision: str
    engagement: Mapping[str, Any] | None
    exemplar_item_ids: tuple[str, ...]
    top_tag_ids: tuple[str, ...]
    mean_confidence: float | None


@dataclass
class CreatorContent:
    """Summary and clusters of one creator for one generation."""

    creator_pid: str
    summary: dict[str, Any]
    clusters: list[ClusterRow] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def model_ids(generation: str, config: CreatorContentConfig) -> dict[str, uuid.UUID]:
    """Stable stand-in model ids per task for a generation (recorded in its summaries)."""
    namespace = uuid.uuid5(uuid.NAMESPACE_URL, config.id_namespace)
    return {task: uuid.uuid5(namespace, f"{generation}:{task}") for task in TASKS}


def cluster_id(creator_pid: str, generation: str, label: str, config: CreatorContentConfig) -> uuid.UUID:
    """A stable id for one cluster of one creator in one generation."""
    namespace = uuid.uuid5(uuid.NAMESPACE_URL, config.id_namespace)
    return uuid.uuid5(namespace, f"cluster:{generation}:{creator_pid}:{label}")


def item_signals(post_ids: Sequence[str], predictions: Mapping[str, Sequence[Prediction]]) -> list[ItemSignals]:
    """resolve_item for each post (a post without rows is PENDING, as in production)."""
    return [resolve_item(uuid.UUID(pid), predictions.get(pid, ())) for pid in post_ids]


def summarise(items: Sequence[ItemSignals], models: Mapping[str, uuid.UUID], computed_at: datetime) -> dict[str, Any]:
    """The production creator summary (no human labels)."""
    digest = input_digest(items, list(models.values()), {})
    return summarise_creator(items, computed_at=computed_at, model_versions=models, digest=digest)


def centroids(plans: Sequence[Any], vectors: Any,
              encode_missing: Callable[[Sequence[str]], Mapping[str, np.ndarray]],
              counts: Counter) -> list[np.ndarray]:
    """One centroid per plan from stored vectors; missing ones come from the fallback encoder."""
    from app.services.content_clusters import centroid

    needed = [str(i) for p in plans for i in p.item_ids]
    missing = [pid for pid in needed if vectors.get(pid) is None]
    extra = dict(encode_missing(missing)) if missing else {}
    counts["vectors_reencoded"] += len(missing)

    def vector(pid: str) -> np.ndarray:
        stored = vectors.get(pid)
        return stored if stored is not None else extra[pid]

    return [centroid(np.stack([vector(str(i)) for i in p.item_ids])) for p in plans]


def engagements(plans: Sequence[Any], post_counts: Mapping[str, PostCounts],
                post_ids: Sequence[str], computed_at: datetime) -> dict[str, Any]:
    """label -> cluster engagement against the creator's median over all her posts."""
    everything = median_er([post_counts[pid] for pid in post_ids if pid in post_counts])
    return {p.label: cluster_engagement([post_counts[str(i)] for i in p.item_ids if str(i) in post_counts],
                                        everything, computed_at)
            for p in plans}


def build_creator(creator_pid: str, post_ids: Sequence[str], predictions: Mapping[str, Sequence[Prediction]],
                  vectors: Any, post_counts: Mapping[str, PostCounts], generation: str,
                  config: CreatorContentConfig, *, encoder_revision: str,
                  encode_missing: Callable[[Sequence[str]], Mapping[str, np.ndarray]]) -> CreatorContent:
    """Summary and clusters of one creator for one generation, from the production functions."""
    computed_at = datetime.fromisoformat(config.computed_at)
    items = item_signals(sorted(post_ids), predictions)
    out = CreatorContent(creator_pid, summarise(items, model_ids(generation, config), computed_at))
    plans = plan_clusters(items)
    figures = engagements(plans, post_counts, sorted(post_ids), computed_at)
    for plan, vector in zip(plans, centroids(plans, vectors, encode_missing, out.counts), strict=True):
        out.clusters.append(ClusterRow(
            id=cluster_id(creator_pid, generation, plan.label, config), creator_pid=creator_pid,
            label=plan.label, category_id=plan.category_id, subcategory_id=plan.subcategory_id,
            share=plan.share, item_count=len(plan.item_ids), embedding=vector.astype(np.float32),
            encoder_revision=encoder_revision, engagement=figures.get(plan.label),
            exemplar_item_ids=tuple(str(i) for i in plan.exemplar_item_ids),
            top_tag_ids=tuple(plan.top_tag_ids), mean_confidence=plan.mean_confidence))
    return out


def content_signals(summary: Mapping[str, Any] | None, clusters: Sequence[ClusterRow],
                    active_model_ids: Sequence[str]) -> Any:
    """The ContentSignals `PairScoringService._content_for` builds from this summary and these clusters."""
    from app.services.pair_engine import ClusterSignal, ContentSignals, Vector

    summary = summary or {}
    removed = set(summary.get("removed_categories") or [])
    return ContentSignals(
        category_shares=dict(summary.get("category_shares") or {}),
        sponsored_share=summary.get("sponsored_share"),
        clusters=[ClusterSignal(label=c.label, share=float(c.share),
                                vector=Vector(list(c.embedding), c.encoder_revision or "", id=c.id),
                                category_id=c.category_id, engagement=c.engagement,
                                exemplar_item_ids=tuple(c.exemplar_item_ids or ()), id=c.id)
                  for c in clusters if c.category_id not in removed],
        model_ids=sorted(active_model_ids),
        intent_shares=summary.get("intent_shares"),
        intent_posts=int(summary.get("intent_posts") or 0))


def _cluster_doc(row: ClusterRow, index: int) -> dict[str, Any]:
    return {"row": index, "id": str(row.id), "creator_pid": row.creator_pid, "label": row.label,
            "category_id": row.category_id, "subcategory_id": row.subcategory_id, "share": row.share,
            "item_count": row.item_count, "encoder_revision": row.encoder_revision, "engagement": row.engagement,
            "exemplar_item_ids": list(row.exemplar_item_ids), "top_tag_ids": list(row.top_tag_ids),
            "mean_confidence": row.mean_confidence}


def write_generation(creators: Sequence[CreatorContent], out_dir: Path, config: CreatorContentConfig) -> dict[str, Any]:
    """summaries.jsonl, clusters.jsonl and centroids.npy (float32, row-aligned) plus SHA256SUMS."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ordered = sorted(creators, key=lambda c: c.creator_pid)
    with (out_dir / config.summaries_file).open("w", encoding="utf-8") as fh:
        for c in ordered:
            fh.write(json.dumps({"creator_pid": c.creator_pid, "summary": c.summary}, sort_keys=True) + "\n")
    rows = [row for c in ordered for row in c.clusters]
    with (out_dir / config.clusters_file).open("w", encoding="utf-8") as fh:
        for i, row in enumerate(rows):
            fh.write(json.dumps(_cluster_doc(row, i), sort_keys=True, default=str) + "\n")
    matrix = np.stack([r.embedding for r in rows]).astype(np.float32) if rows else np.zeros((0, 384), np.float32)
    np.save(out_dir / config.centroids_file, matrix, allow_pickle=False)
    names = (config.summaries_file, config.clusters_file, config.centroids_file)
    files = {n: {"sha256": sha256_file(out_dir / n), "bytes": (out_dir / n).stat().st_size} for n in names}
    (out_dir / SUMS_FILE).write_text("".join(f"{files[n]['sha256']}  {n}\n" for n in sorted(names)))
    totals: Counter = Counter()
    for c in ordered:
        totals.update(c.counts)
    return {"creators": len(ordered), "clusters": len(rows),
            "creators_with_clusters": sum(bool(c.clusters) for c in ordered),
            "counts": dict(sorted(totals.items())), "files": files}


def read_generation(out_dir: Path, config: CreatorContentConfig) -> dict[str, tuple[dict[str, Any], list[ClusterRow]]]:
    """{creator_pid: (summary, clusters)} from a written generation folder."""
    out_dir = Path(out_dir)
    summaries = {d["creator_pid"]: d["summary"]
                 for d in map(json.loads, (out_dir / config.summaries_file).read_text().splitlines())}
    matrix = np.load(out_dir / config.centroids_file)
    clusters: dict[str, list[ClusterRow]] = {pid: [] for pid in summaries}
    for d in map(json.loads, (out_dir / config.clusters_file).read_text().splitlines()):
        clusters[d["creator_pid"]].append(ClusterRow(
            id=uuid.UUID(d["id"]), creator_pid=d["creator_pid"], label=d["label"], category_id=d["category_id"],
            subcategory_id=d["subcategory_id"], share=d["share"], item_count=d["item_count"],
            embedding=matrix[d["row"]], encoder_revision=d["encoder_revision"], engagement=d["engagement"],
            exemplar_item_ids=tuple(d["exemplar_item_ids"]), top_tag_ids=tuple(d["top_tag_ids"]),
            mean_confidence=d["mean_confidence"]))
    return {pid: (summaries[pid], clusters[pid]) for pid in summaries}
