"""Build a creator's content clusters (creator_content_clusters) from Output01 categories.

One cluster per Output01 category that passes app.core.content_policy (share, posts, at most
MAX_AREAS). The centroid is the normalised mean of the member posts' E5 vectors from the pinned
encoder, in the chosen role:
  role="passage"  posts encoded with "passage:" (campaign side compared as "query:")
  role="query"    the worker's stored Output01 "query:" vectors, re-encoded only if missing
The role is decided once by the pair-label check and recorded on every cluster row; vectors of
the other role are never mixed in. Rebuilds are skipped when nothing changed (source_hash).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.embeddings.search_encoder import SearchEncoder
from app.core import content_policy as policy
from app.ml.content.engagement import PostCounts, cluster_engagement, median_er, same_figures
from app.ml.content.signals import ClusterPlan, ItemSignals, plan_clusters
from app.models.creator_content_cluster import CreatorContentCluster
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.social_repo import SocialRepository
from app.schemas.search import SearchDocument, SearchKind
from app.services.content_signals import ContentSignalsService

RECIPE = "cluster-output01-centroid-v1"
POST_TEXT_CHARS = 400
ROLES = ("passage", "query")


def post_text(item) -> str:
    metrics = item.metrics_json or {}
    title = metrics.get("title") if isinstance(metrics.get("title"), str) else ""
    return " ".join(filter(None, [title, (item.caption or "")]))[:POST_TEXT_CHARS]


def cluster_source_hash(plans: Sequence[ClusterPlan], signals: dict[UUID, ItemSignals],
                        encoder: SearchEncoder, role: str) -> str:
    payload = [encoder.name, encoder.revision, role, RECIPE, policy.POLICY_VERSION, [
        [p.label, p.subcategory_id, [[str(i), signals[i].input_hash] for i in p.item_ids]]
        for p in plans
    ]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def centroid(vectors: np.ndarray) -> np.ndarray:
    mean = vectors.mean(axis=0)
    norm = float(np.linalg.norm(mean))
    if mean.shape != (384,) or not np.isfinite(mean).all() or norm == 0:
        raise ValueError("Cluster centroid is not a finite 384-dimensional vector.")
    return (mean / norm).astype(np.float32)


class ContentClusterService:
    def __init__(self, db: Session, encoder: SearchEncoder, *, role: str = "passage",
                 model_ids: Sequence[UUID] | None = None) -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if encoder.revision != policy.ENCODER_REVISION:
            raise ValueError("Encoder revision differs from the pinned project encoder.")
        self.db = db
        self.encoder = encoder
        self.role = role
        self.repo = ContentIntelligenceRepository(db)
        self.signals = ContentSignalsService(db, model_ids=model_ids)

    def rebuild(self, creator_id: UUID) -> dict[str, int | str]:
        pairs, _, models = self.signals.signals(creator_id)
        items = {item.id: item for item, _ in pairs}
        signals = {s.item_id: s for _, s in pairs}
        plans = plan_clusters(list(signals.values()))
        source_hash = cluster_source_hash(plans, signals, self.encoder, self.role)
        current = [c for c in self.repo.current_clusters(creator_id)
                   if c.label_source == "OUTPUT01"]
        engagement = self._engagement(plans, items)
        if current and all(c.source_hash == source_hash for c in current):
            # Same posts in the same areas: only the engagement figures can have moved.
            updated = 0
            for row in current:
                figures = engagement.get(row.label)
                if not same_figures(row.engagement, figures):
                    row.engagement = figures
                    updated += 1
            report: dict[str, int | str] = {"status": "unchanged", "clusters": len(current)}
            if updated:
                self.db.commit()
                report["engagement_updated"] = updated
            return report
        if not current and not plans:
            return {"status": "too_few_posts", "clusters": 0}
        vectors = self._vectors([i for p in plans for i in p.item_ids], items)
        output01 = models.get("OUTPUT01")
        representation_id = self.repo.current_representation_id(creator_id)
        rows = [
            CreatorContentCluster(
                creator_id=creator_id, representation_id=representation_id,
                label=p.label, category_id=p.category_id, subcategory_id=p.subcategory_id,
                taxonomy_version=output01.taxonomy_version if output01 else None,
                label_source="OUTPUT01", model_version_id=output01.id if output01 else None,
                share=Decimal(str(p.share)), item_count=len(p.item_ids),
                embedding=centroid(np.stack([vectors[i] for i in p.item_ids])).tolist(),
                embedding_role=self.role, encoder_name=self.encoder.name,
                encoder_revision=self.encoder.revision, recipe_version=RECIPE,
                source_hash=source_hash,
                mean_confidence=(Decimal(str(p.mean_confidence))
                                 if p.mean_confidence is not None else None),
                top_tag_ids=list(p.top_tag_ids),
                exemplar_item_ids=[str(i) for i in p.exemplar_item_ids], is_current=True,
                engagement=engagement.get(p.label),
            )
            for p in plans
        ]
        try:
            self.repo.lock_creator(creator_id)
            self.repo.swap_clusters(creator_id, rows)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {"status": "rebuilt" if rows else "cleared", "clusters": len(rows)}

    def _engagement(self, plans: Sequence, items: dict) -> dict[str, dict | None]:
        """label -> engagement of the area's posts against her own median (design §6.5).
        Membership is the plan's; nothing here changes which post is in which area."""
        account_ids = list({i.social_account_id for i in items.values() if i.social_account_id})
        social = SocialRepository(self.db)
        snapshots = social.latest_snapshots(account_ids)
        platforms = {}
        for account_id in account_ids:
            account = social.get_account(account_id)
            if account is not None:
                platforms[account_id] = str(getattr(account.platform, "value", account.platform))

        def counts(item) -> PostCounts:
            snapshot = snapshots.get(item.social_account_id)
            return PostCounts(platforms.get(item.social_account_id), item.view_count,
                              item.like_count, item.comment_count, item.share_count,
                              snapshot.followers if snapshot else None)

        everything = median_er([counts(i) for i in items.values()])
        now = datetime.now(UTC)
        return {p.label: cluster_engagement([counts(items[i]) for i in p.item_ids], everything, now)
                for p in plans}

    def _vectors(self, item_ids: list[UUID], items: dict) -> dict[UUID, np.ndarray]:
        vectors = self.repo.stored_vectors(item_ids, role=self.role,
                                           encoder_name=self.encoder.name,
                                           encoder_revision=self.encoder.revision)
        missing = [i for i in dict.fromkeys(item_ids) if i not in vectors]
        if missing:
            texts = {i: post_text(items[i]) for i in missing}
            self.db.rollback()  # encode outside the write transaction, as SearchIndexService does
            if self.role == "passage":
                docs = [SearchDocument(kind=SearchKind.CREATOR, id=i, title="", text=texts[i])
                        for i in missing]
                for doc, vec in zip(docs, self.encoder.documents(docs), strict=True):
                    vectors[doc.id] = np.asarray(vec, dtype=np.float32)
            else:
                for i in missing:
                    vectors[i] = np.asarray(self.encoder.query(texts[i]), dtype=np.float32)
        return vectors
