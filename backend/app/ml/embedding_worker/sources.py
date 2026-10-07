"""Read existing creator IDs and provenance; never fabricate or rewrite source data."""

from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

import sqlalchemy as sa

from app.models import CreatorContentItem, CreatorProfile


def text_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Source:
    key: str
    kind: str
    creator_id: UUID
    content_id: UUID | None
    text: str
    provenance: str

    @property
    def digest(self):
        return text_hash(self.text)


def read_sources(session, *, kinds=("caption", "bio"), include_synthetic=False, limit=None):
    """Snapshot source text before inference; caller closes its read transaction.

    Limits count nonempty eligible sources, not SQL rows. Unclaimed imported
    profiles are included regardless of discovery status.
    """
    sources, counts = [], {}
    for kind in kinds:
        model = CreatorContentItem if kind == "caption" else CreatorProfile
        field = model.caption if kind == "caption" else model.bio
        columns = [model.id, field, model.data_provenance]
        if kind == "caption":
            columns.append(model.creator_id)
        counts[kind] = {"rows": 0, "empty": 0, "synthetic_excluded": 0, "selected": 0}
        for row in session.execute(sa.select(*columns).order_by(model.id)):
            counts[kind]["rows"] += 1
            provenance = str(row[2])
            if provenance == "SYNTHETIC" and not include_synthetic:
                counts[kind]["synthetic_excluded"] += 1
                continue
            if not row[1] or not row[1].strip():
                counts[kind]["empty"] += 1
                continue
            if limit is not None and len(sources) >= limit:
                continue
            creator_id = row[3] if kind == "caption" else row[0]
            sources.append(
                Source(
                    f"{kind}:{row[0]}",
                    kind,
                    creator_id,
                    row[0] if kind == "caption" else None,
                    row[1],
                    provenance,
                )
            )
            counts[kind]["selected"] += 1
    return sources, counts


def current_text(session, source, *, lock=False):
    model = CreatorContentItem if source.kind == "caption" else CreatorProfile
    field = model.caption if source.kind == "caption" else model.bio
    statement = sa.select(field).where(model.id == (source.content_id or source.creator_id))
    if lock:
        statement = statement.with_for_update()
    return session.scalar(statement)
