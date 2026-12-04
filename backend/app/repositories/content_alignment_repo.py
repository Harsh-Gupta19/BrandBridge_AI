"""Reads for HY content alignment: per-post predictions of the active models and best_post.

Only SQL here; the formula is app/services/content_alignment.py. best_post runs in PostgreSQL
(pgvector cosine distance, one query per campaign pool); other databases (unit tests) compute the
same value in Python from the stored vectors.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

import numpy as np
from sqlalchemy import bindparam, select, text, true
from sqlalchemy.orm import Session

from app.core import content_policy
from app.models.campaign_requirement import CampaignRequirement
from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.models.model_version import ModelVersion
from app.services import content_alignment as ca

CHUNK = 500

BEST_POST_SQL = text("""
WITH posts AS (
    SELECT DISTINCT ON (e.content_item_id)
           e.creator_id, e.embedding <=> CAST(:requirement AS vector) AS distance
    FROM content_item_embeddings e
    JOIN model_versions m ON m.id = e.model_version_id
    JOIN content_item_predictions p
      ON p.content_item_id = e.content_item_id AND p.model_version_id = :output01
     AND p.output_type = 'OUTPUT01' AND p.status = 'COMPLETED' AND p.is_current
    WHERE e.creator_id IN :creators AND e.is_current AND e.embedding_role = 'query'
      AND m.encoder_name = :encoder_name AND m.encoder_revision = :encoder_revision
    ORDER BY e.content_item_id, e.created_at DESC
), ranked AS (
    SELECT creator_id, distance,
           row_number() OVER (PARTITION BY creator_id ORDER BY distance) AS rn,
           count(*) OVER (PARTITION BY creator_id) AS n
    FROM posts
)
SELECT creator_id, avg(1 - distance) AS best_post
FROM ranked WHERE rn <= 3 AND n >= 3
GROUP BY creator_id
""").bindparams(bindparam("creators", expanding=True))


class ContentAlignmentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def requirements(self, campaign_id: UUID) -> CampaignRequirement | None:
        return self.db.get(CampaignRequirement, campaign_id)

    def post_values(self, creator_ids: Sequence[UUID], output01_id: UUID,
                    commercial_id: UUID) -> dict[UUID, list[ca.PostValues]]:
        """creator -> one PostValues per post with a current row of either model."""
        rows: dict[tuple[UUID, UUID], dict[str, dict]] = defaultdict(dict)
        ids = list(creator_ids)
        for start in range(0, len(ids), CHUNK):
            stmt = select(ContentItemPrediction).where(
                ContentItemPrediction.creator_id.in_(ids[start:start + CHUNK]),
                ContentItemPrediction.is_current == true(),
                ContentItemPrediction.model_version_id.in_([output01_id, commercial_id]),
                ContentItemPrediction.output_type.in_(["OUTPUT01", "COMMERCIAL_INTENT"]))
            for r in self.db.scalars(stmt):
                rows[(r.creator_id, r.content_item_id)][r.output_type] = {
                    "status": r.status, "label": r.label,
                    "label_score": None if r.label_score is None else float(r.label_score),
                    "sublabel": r.sublabel, "result": r.result or {}}
        out: dict[UUID, list[ca.PostValues]] = defaultdict(list)
        for (creator_id, _), by_type in sorted(rows.items(), key=lambda kv: (str(kv[0][0]),
                                                                              str(kv[0][1]))):
            out[creator_id].append(ca.post_values(by_type.get("OUTPUT01"),
                                                  by_type.get("COMMERCIAL_INTENT")))
        return dict(out)

    def best_post_raw(self, creator_ids: Sequence[UUID], requirement: Sequence[float] | None,
                      output01_id: UUID) -> dict[UUID, float | None]:
        """creator -> mean of the 3 highest cosines between the requirement vector and the query
        vectors (pinned encoder) of her posts with a COMPLETED Output01 row of the active model;
        None with fewer than 3 such posts or without a requirement vector."""
        ids = list(creator_ids)
        out: dict[UUID, float | None] = {i: None for i in ids}
        if requirement is None or not ids:
            return out
        if self.db.get_bind().dialect.name == "postgresql":
            vector = "[" + ",".join(repr(float(x)) for x in requirement) + "]"
            for start in range(0, len(ids), CHUNK):
                result = self.db.execute(BEST_POST_SQL, {
                    "requirement": vector, "output01": output01_id,
                    "creators": ids[start:start + CHUNK],
                    "encoder_name": content_policy.ENCODER_NAME,
                    "encoder_revision": content_policy.ENCODER_REVISION})
                out.update({row.creator_id: float(row.best_post) for row in result})
            return out
        return self._best_post_python(ids, np.asarray(requirement, dtype=np.float64), output01_id, out)

    def _best_post_python(self, ids: list[UUID], requirement: np.ndarray, output01_id: UUID,
                          out: dict[UUID, float | None]) -> dict[UUID, float | None]:
        completed = select(ContentItemPrediction.content_item_id).where(
            ContentItemPrediction.model_version_id == output01_id,
            ContentItemPrediction.output_type == "OUTPUT01",
            ContentItemPrediction.status == "COMPLETED",
            ContentItemPrediction.is_current == true())
        stmt = (select(ContentItemEmbedding.creator_id, ContentItemEmbedding.content_item_id,
                       ContentItemEmbedding.embedding)
                .join(ModelVersion, ModelVersion.id == ContentItemEmbedding.model_version_id)
                .where(ContentItemEmbedding.creator_id.in_(ids),
                       ContentItemEmbedding.is_current == true(),
                       ContentItemEmbedding.embedding_role == "query",
                       ContentItemEmbedding.content_item_id.in_(completed),
                       ModelVersion.encoder_name == content_policy.ENCODER_NAME,
                       ModelVersion.encoder_revision == content_policy.ENCODER_REVISION))
        vectors: dict[UUID, dict[UUID, np.ndarray]] = defaultdict(dict)
        for creator_id, item_id, embedding in self.db.execute(stmt):
            vectors[creator_id].setdefault(item_id, np.asarray(embedding, dtype=np.float64))
        for creator_id, by_item in vectors.items():
            out[creator_id] = ca.best_post_raw(np.vstack(list(by_item.values())), requirement)
        return out
