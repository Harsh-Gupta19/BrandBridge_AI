"""Content clusters and topics (step 17): what a creator's posts are about, from the posts.

For one creator: the newest captions (cleaned the same way as the representation text) are
embedded one by one with the production encoder, grouped by k-means in that space (k grows
with the number of posts, at most ``MAX_CLUSTERS``), and each group becomes one
``creator_content_clusters`` row under the creator's current representation: a label, the
share of posts, the centroid vector and the item count. Labels are deterministic (rule 14):
the taxonomy category whose keywords the group's captions hit most, else the group's top
hashtag, else "topic-N".

``content_topics`` is the creator's own field. It is filled from the cluster labels and the
top hashtags only when the creator left it empty; a topic the creator typed is never
overwritten. The derived list is always kept in ``topic_metadata["clusters"]`` on the
representation so B04 can suggest it.

Evaluation (freeze v2 only): the caption categories the team labelled
(``metrics_json.content_categories``) give, per creator, the set of categories that cover at
least a tenth of their labelled captions; the cluster labels that are taxonomy categories are
compared with that set (precision, recall, F1, averaged over creators).

Services own the transaction: ``build_for_creator`` commits unless asked not to.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import TextEncoder, get_encoder
from app.domain import vocab
from app.models.creator_content_cluster import CreatorContentCluster
from app.repositories.creator_repo import CreatorRepository
from app.repositories.representation_repo import RepresentationRepository
from app.repositories.social_repo import SocialRepository
from app.services.content_analysis import ContentSample, _tally, sample_from_item
from app.services.representation import clean_text

logger = logging.getLogger(__name__)

CLUSTER_VERSION = "clusters-v1"
MIN_POSTS = 8  # fewer posts: one cluster, no k-means
MAX_POSTS = 300  # the newest captions read
MAX_CLUSTERS = 6
POSTS_PER_CLUSTER = 15
MIN_CAPTION_CHARS = 12
MAX_TOPICS = 10
CATEGORY_MIN_HITS = 2  # keyword hits a group needs before a category names it


@dataclass
class ClusterRow:
    label: str
    share: float
    centroid: list[float]
    item_count: int
    hashtags: list[str] = field(default_factory=list)
    kind: str = "category"  # category | hashtag | topic


@dataclass
class ClusterReport:
    creator_id: UUID
    posts: int
    clusters: list[ClusterRow]
    topics: list[str]
    topics_written: bool
    skipped: str | None = None  # why nothing was built


# ---- pure parts ------------------------------------------------------------------------------


def choose_k(posts: int) -> int:
    if posts < MIN_POSTS:
        return 1
    return max(2, min(MAX_CLUSTERS, posts // POSTS_PER_CLUSTER))


def assign_clusters(
    vectors: np.ndarray, k: int, *, seed: int = 7, iterations: int = 25
) -> np.ndarray:
    """Cluster ids for unit vectors: spherical k-means in numpy (cosine similarity, k-means++
    seeding from a fixed seed, a fixed number of sweeps), so the result is deterministic and
    needs no compiled library."""
    n = len(vectors)
    if k <= 1 or n <= k:
        return np.zeros(n, dtype=int)
    x = np.asarray(vectors, dtype=np.float32)
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    rng = np.random.default_rng(seed)
    centres = [x[rng.integers(n)]]
    for _ in range(1, k):  # k-means++: far points are likelier seeds
        sims = np.max(np.stack([x @ c for c in centres]), axis=0)
        weights = np.maximum(1.0 - sims, 1e-6)
        centres.append(x[rng.choice(n, p=weights / weights.sum())])
    centroids = np.stack(centres)
    labels = np.zeros(n, dtype=int)
    for _ in range(iterations):
        new_labels = np.argmax(x @ centroids.T, axis=1)
        if np.array_equal(new_labels, labels) and _:
            break
        labels = new_labels
        for j in range(k):
            members = x[labels == j]
            if len(members):
                mean = members.mean(axis=0)
                centroids[j] = mean / max(float(np.linalg.norm(mean)), 1e-9)
    return labels


def label_group(samples: Sequence[ContentSample], index: int) -> tuple[str, str, list[str]]:
    """(label, kind, top hashtags) for one group: the taxonomy category its captions' keywords
    hit most, else the most used hashtag, else a numbered topic."""
    tally = _tally(samples)
    hashtags = [
        tag.lower().lstrip("#")
        for tag, _ in Counter(
            h.lower().lstrip("#") for s in samples for h in s.hashtags
        ).most_common(5)
        if tag
    ]
    category, hits = (tally.categories.most_common(1) or [(None, 0)])[0]
    if category and hits >= CATEGORY_MIN_HITS:
        canonical = vocab.normalise_category(category) or category
        return canonical, "category", hashtags
    if hashtags:
        return hashtags[0][:80], "hashtag", hashtags
    return f"topic-{index + 1}", "topic", hashtags


def derive_topics(clusters: Sequence[ClusterRow]) -> list[str]:
    """Cluster labels first (largest share first), then their hashtags, deduplicated."""
    topics: list[str] = []
    for row in sorted(clusters, key=lambda r: -r.share):
        for word in [row.label, *row.hashtags]:
            word = word.strip().lower()
            if word and not word.startswith("topic-") and word not in topics:
                topics.append(word)
    return topics[:MAX_TOPICS]


def _unit(vector: np.ndarray) -> list[float]:
    norm = float(np.linalg.norm(vector))
    return [float(x) for x in (vector / norm if norm else vector)]


# ---- the builder ---------------------------------------------------------------------------


class ClusterBuilder:
    def __init__(self, db: Session, encoder: TextEncoder | None = None) -> None:
        self._db = db
        self._encoder = encoder
        self._creators = CreatorRepository(db)
        self._social = SocialRepository(db)
        self._representations = RepresentationRepository(db)

    @property
    def encoder(self) -> TextEncoder:
        if self._encoder is None:
            self._encoder = get_encoder()
        return self._encoder

    def build_for_creator(self, creator_id: UUID, *, commit: bool = True) -> ClusterReport:
        profile = self._creators.get(creator_id)
        representation = self._representations.get_current(creator_id)
        if profile is None or representation is None:
            return ClusterReport(creator_id, 0, [], [], False, skipped="no current representation")
        accounts = self._social.list_connected_accounts(creator_id)
        items = self._social.content_for_analysis(creator_id, [a.id for a in accounts])
        items.sort(key=lambda pair: (pair[0].published_at or datetime.min.replace(tzinfo=UTC)), reverse=True)  # fmt: skip
        samples: list[ContentSample] = []
        texts: list[str] = []
        for item, platform in items[:MAX_POSTS]:
            sample = sample_from_item(
                str(getattr(platform, "value", platform)) if platform else None,
                str(getattr(item.media_type, "value", item.media_type))
                if item.media_type
                else None,
                item.caption,
                None,
                item.metrics_json,
            )
            text = clean_text(sample.text)[:1000]
            if len(text) < MIN_CAPTION_CHARS:
                continue
            samples.append(sample)
            texts.append(text)
        if not texts:
            return ClusterReport(creator_id, 0, [], [], False, skipped="no captions")

        vectors = np.asarray(self.encoder.encode(texts, kind="passage"), dtype=np.float32)
        k = choose_k(len(texts))
        assignment = assign_clusters(vectors, k)
        clusters: list[ClusterRow] = []
        for index in range(int(assignment.max()) + 1):
            members = [i for i, c in enumerate(assignment) if c == index]
            if not members:
                continue
            label, kind, hashtags = label_group([samples[i] for i in members], index)
            clusters.append(
                ClusterRow(
                    label=label,
                    share=round(len(members) / len(texts), 4),
                    centroid=_unit(vectors[members].mean(axis=0)),
                    item_count=len(members),
                    hashtags=hashtags,
                    kind=kind,
                )
            )
        clusters.sort(key=lambda r: -r.share)

        self._representations.replace_clusters(
            representation.id,
            [
                CreatorContentCluster(
                    representation_id=representation.id,
                    label=row.label[:80],
                    share=Decimal(str(row.share)),
                    embedding=row.centroid,
                    item_count=row.item_count,
                )
                for row in clusters
            ],
        )
        topics = derive_topics(clusters)
        representation.topic_metadata = {
            **(representation.topic_metadata or {}),
            "clusters": {
                "version": CLUSTER_VERSION,
                "built_at": datetime.now(UTC).isoformat(),
                "posts": len(texts),
                "labels": [
                    {"label": r.label, "kind": r.kind, "share": r.share, "items": r.item_count}
                    for r in clusters
                ],
                "topics": topics,
            },
        }
        written = False
        if not list(profile.content_topics or []) and topics:
            profile.content_topics = topics
            written = True
        if commit:
            self._db.commit()
        return ClusterReport(creator_id, len(texts), clusters, topics, written)

    def rebuild(
        self, creator_ids: Sequence[UUID] | None = None, *, limit: int | None = None
    ) -> dict[str, Any]:
        ids = list(creator_ids) if creator_ids else [
            p.id for p in self._creators.list_discoverable()
        ]  # fmt: skip
        if limit:
            ids = ids[:limit]
        started = time.perf_counter()
        counts = Counter()
        for i, creator_id in enumerate(ids, start=1):
            try:
                report = self.build_for_creator(creator_id, commit=True)
            except Exception as exc:  # noqa: BLE001 - one creator must not stop the batch
                self._db.rollback()
                logger.warning("clusters %s: failed (%s)", creator_id, exc)
                counts["failed"] += 1
                continue
            counts["skipped" if report.skipped else "built"] += 1
            counts["topics_written"] += int(report.topics_written)
            if i % 50 == 0:
                logger.info("clusters: %d/%d creators, %.0fs", i, len(ids), time.perf_counter() - started)  # fmt: skip
        return {"creators": len(ids), **counts, "seconds": round(time.perf_counter() - started)}


# ---- evaluation against the v2 caption categories ----------------------------------------------


def truth_from_captions(items: Sequence[dict[str, Any]], *, min_share: float = 0.1) -> set[str]:
    """Categories covering at least ``min_share`` of the captions the team labelled."""
    labelled = [m.get("content_categories") for m in items if m and m.get("content_categories")]
    counts: Counter[str] = Counter()
    for cats in labelled:
        for c in cats if isinstance(cats, list) else [cats]:
            canonical = vocab.normalise_category(str(c)) or str(c).lower()
            counts[canonical] += 1
    total = sum(counts.values())
    return {c for c, n in counts.items() if total and n / total >= min_share}


def score_sets(predicted: set[str], truth: set[str]) -> dict[str, float]:
    if not predicted or not truth:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    hit = len(predicted & truth)
    precision, recall = hit / len(predicted), hit / len(truth)
    f1 = 2 * precision * recall / (precision + recall) if hit else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}
