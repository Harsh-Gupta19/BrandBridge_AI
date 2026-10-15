"""Transactional database task selection, source snapshots and per-reviewer decisions."""

import copy
import hashlib
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa
from app.models import CreatorContentItem, CreatorProfile, SocialAccount

from .labels import SCHEMA, blank, caption_hash, check_payload, payload_hash
from .models import Decision, Exposure, Item, Revision, Suggestion, Task

HISTORY = (
    "All",
    "Not previously selected",
    "Previously selected",
    "Selected but not completed",
    "Previously completed",
)


def person(value):
    value = value.strip()
    if not value or len(value) > 160:
        raise ValueError("Reviewer/operator name must contain 1 to 160 characters")
    return value, value.casefold()


def task_type(value):
    value = " ".join(value.strip().casefold().split())
    if not value or len(value) > 120:
        raise ValueError("Task type must contain 1 to 120 characters")
    return value


def lock_key(session, value):
    if session.bind.dialect.name == "postgresql":
        key = int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big", signed=True)
        session.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def source_query(filters):
    statement = (
        sa.select(CreatorContentItem, CreatorProfile, SocialAccount)
        .join(CreatorProfile, CreatorProfile.id == CreatorContentItem.creator_id)
        .outerjoin(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
    )
    text = filters.get("creator", "").strip()
    if text:
        statement = statement.where(
            sa.or_(
                CreatorProfile.display_name.ilike(f"%{text}%"),
                SocialAccount.handle.ilike(f"%{text}%"),
            )
        )
    if filters.get("caption_contains"):
        statement = statement.where(
            CreatorContentItem.caption.ilike(f"%{filters['caption_contains']}%")
        )
    if filters.get("nonempty", True):
        statement = statement.where(
            sa.func.length(sa.func.trim(sa.func.coalesce(CreatorContentItem.caption, ""))) > 0
        )
    for key, field in (
        ("platform", SocialAccount.platform),
        ("media_type", CreatorContentItem.media_type),
        ("provenance", CreatorContentItem.data_provenance),
        ("country", CreatorProfile.country_code),
    ):
        if filters.get(key):
            statement = statement.where(field == filters[key].upper())
    if filters.get("city"):
        statement = statement.where(CreatorProfile.city.ilike(f"%{filters['city']}%"))
    if filters.get("date_from"):
        statement = statement.where(
            CreatorContentItem.published_at
            >= datetime.fromisoformat(filters["date_from"]).replace(tzinfo=UTC)
        )
    if filters.get("date_to"):
        from datetime import timedelta

        statement = statement.where(
            CreatorContentItem.published_at
            < datetime.fromisoformat(filters["date_to"]).replace(tzinfo=UTC) + timedelta(days=1)
        )
    kind = task_type(filters.get("task_type", "caption classification"))
    selected = sa.exists(
        sa.select(Item.id)
        .join(Task, Task.id == Item.task_id)
        .where(Item.source_id == CreatorContentItem.id, Task.task_type == kind)
    )
    completed = sa.exists(
        sa.select(Decision.id)
        .join(Item, Item.id == Decision.item_id)
        .join(Task, Task.id == Item.task_id)
        .where(
            Item.source_id == CreatorContentItem.id,
            Task.task_type == kind,
            Decision.status == "Saved",
        )
    )
    history = filters.get("history", "All")
    if history not in HISTORY:
        raise ValueError("Unknown selection history filter")
    if history == "Not previously selected":
        statement = statement.where(~selected)
    elif history == "Previously selected":
        statement = statement.where(selected)
    elif history == "Selected but not completed":
        statement = statement.where(selected, ~completed)
    elif history == "Previously completed":
        statement = statement.where(completed)
    return statement


def snapshot(post, creator, account):
    metadata = post.source_metadata or {}
    raw = metadata.get("raw_media") or {}
    return dict(
        post_id=str(post.id),
        creator_id=str(creator.id),
        handle=account.handle or creator.display_name if account else creator.display_name,
        display_name=creator.display_name,
        caption=post.caption or "",
        caption_hash=caption_hash(post.caption or ""),
        url=metadata.get("url")
        or metadata.get("post_url")
        or raw.get("url")
        or raw.get("post_url")
        or "",
        format=str(post.media_type or ""),
        platform=str(account.platform) if account else "",
        external_content_id=post.external_content_id,
        provenance=str(post.data_provenance),
        published_at=post.published_at.isoformat() if post.published_at else None,
        captured_at=metadata.get("captured_at") or metadata.get("observed_at"),
        caption_status="snapshot",
    )


class Service:
    def __init__(self, factory):
        self.factory = factory

    def history(self, session, source_id, kind):
        rows = session.execute(
            sa.select(Item, Task)
            .join(Task)
            .where(Item.source_id == source_id, Task.task_type == kind)
            .order_by(Task.created_at, Task.id)
        ).all()
        result = []
        for item, task in rows:
            decisions = session.scalars(
                sa.select(Decision).where(Decision.item_id == item.id)
            ).all()
            result.append(
                dict(
                    task_id=str(task.id),
                    task_name=task.name,
                    selected_at=str(task.created_at),
                    reviews=[dict(reviewer=d.reviewer, status=d.status) for d in decisions],
                )
            )
        return result

    def preview(self, filters, limit=500):
        """Read filtered source posts and their selection history without changing the database."""
        if not 1 <= limit <= 10000:
            raise ValueError("Preview limit must be 1 to 10000")
        kind = task_type(filters.get("task_type", "caption classification"))
        with self.factory() as session:
            query = source_query(filters)
            total = session.scalar(sa.select(sa.func.count()).select_from(query.subquery()))
            rows = session.execute(query.order_by(CreatorContentItem.id).limit(limit)).all()
            return dict(
                total=total,
                posts=[
                    snapshot(*row) | {"history": self.history(session, row[0].id, kind)}
                    for row in rows
                ],
            )

    def create_task(self, name, creator, filters, selected):
        """Freeze an explicitly selected dataset after rechecking eligibility and caption hashes."""
        creator, _ = person(creator)
        if not name.strip() or len(name.strip()) > 200 or not selected:
            raise ValueError("Task needs a name and at least one selected post")
        ids = [UUID(row["post_id"]) for row in selected]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate source selection")
        kind = task_type(filters.get("task_type", "caption classification"))
        with self.factory.begin() as session:
            lock_key(session, "annotation-task-type:" + kind)
            rows = session.execute(
                source_query(filters)
                .where(CreatorContentItem.id.in_(ids))
                .with_for_update(of=CreatorContentItem)
            ).all()
            by_id = {row[0].id: row for row in rows}
            if set(by_id) != set(ids):
                raise ValueError("Selection eligibility/history changed; refresh the preview")
            task = Task(
                name=name.strip(),
                task_type=kind,
                created_by=creator,
                filters=copy.deepcopy(filters),
                label_schema=copy.deepcopy(SCHEMA),
            )
            session.add(task)
            session.flush()
            for index, selected_row in enumerate(selected):
                current = snapshot(*by_id[UUID(selected_row["post_id"])])
                if current["caption_hash"] != selected_row["caption_hash"]:
                    raise ValueError(
                        "A caption changed since preview; refresh before creating a task"
                    )
                session.add(
                    Item(
                        task_id=task.id,
                        source_id=UUID(current["post_id"]),
                        creator_id=UUID(current["creator_id"]),
                        caption=current["caption"],
                        caption_hash=current["caption_hash"],
                        snapshot=current,
                        ordinal=index,
                    )
                )
            return str(task.id)

    def tasks(self):
        with self.factory() as session:
            tasks = session.scalars(sa.select(Task).order_by(Task.created_at.desc(), Task.id)).all()
            return [
                dict(
                    id=str(t.id),
                    name=t.name,
                    task_type=t.task_type,
                    created_by=t.created_by,
                    selected=session.scalar(
                        sa.select(sa.func.count()).select_from(Item).where(Item.task_id == t.id)
                    ),
                )
                for t in tasks
            ]

    def task_export(self, task_id):
        """Export immutable task captions and the exact labeling contract for external AI."""
        with self.factory() as session:
            task = session.get(Task, UUID(task_id))
            if task is None:
                raise ValueError("Task not found")
            items = session.scalars(
                sa.select(Item).where(Item.task_id == task.id).order_by(Item.ordinal)
            ).all()
            return dict(
                format="brandbridge-annotation-task-v1",
                task_id=str(task.id),
                name=task.name,
                task_type=task.task_type,
                label_schema=task.label_schema,
                posts=[
                    item.snapshot | {"item_id": str(item.id), "caption_sha256": item.caption_hash}
                    for item in items
                ],
                label_guide=(Path(__file__).parent / "LABEL_GUIDE.txt").read_text(encoding="utf-8"),
                instructions=(
                    "Return task_id and reviews. Each review needs post_id, caption_sha256, "
                    "labels, evidence and notes when available. Partial suggestions are allowed: "
                    "leave unanswered label dimensions as [] or omit them; do not guess. "
                    "Empty means not answered; Unable to determine means assessed but insufficient "
                    "evidence. No explicit disclosure observed means the caption was checked. "
                    "Assessability may be omitted or empty if not assessed. "
                    "Use only the supplied vocabulary and collected caption. Positive topic, "
                    "subject, purpose and disclosed relationship labels need exact evidence, keyed "
                    "as Dimension|Label with a list of {start, end, excerpt} objects. "
                    "Offsets count "
                    "Python Unicode characters from zero, with end exclusive. "
                    "Status is optional; the importer assigns Needs another look. "
                    "AI output is not a confirmed human decision."
                ),
            )

    def import_suggestions(self, task_id, document, operator):
        """Validate the entire AI batch before inserting anything; never create human decisions."""
        operator, _ = person(operator)
        if document.get("task_id") != str(task_id):
            raise ValueError("AI JSON must carry the matching exported task_id")
        reviews = document.get("reviews")
        if not isinstance(reviews, list) or not reviews:
            raise ValueError("AI JSON requires a nonempty reviews list")
        with self.factory.begin() as session:
            task = session.get(Task, UUID(task_id))
            if task is None:
                raise ValueError("Task not found")
            if task.label_schema != SCHEMA:
                raise ValueError(
                    "This task uses a different label schema; use its matching app version"
                )
            lock_key(session, "annotation-import:" + str(task_id))
            items = session.scalars(sa.select(Item).where(Item.task_id == task.id)).all()
            by_post = {str(item.source_id): item for item in items}
            seen, prepared = set(), []
            for review in reviews:
                pid = review["post_id"]
                if pid in seen or pid not in by_post:
                    raise ValueError("Duplicate or unknown suggestion post")
                seen.add(pid)
                item = by_post[pid]
                if review.get("caption_sha256") != item.caption_hash:
                    raise ValueError("Suggestion caption hash mismatch")
                review = check_payload(item.caption, review, suggestion=True)
                prepared.append((item, review))
            count, batch = 0, uuid4()
            for item, review in prepared:
                digest = payload_hash(review)
                existing = session.scalar(
                    sa.select(Suggestion).where(
                        Suggestion.item_id == item.id, Suggestion.payload_hash == digest
                    )
                )
                if existing is None:
                    session.add(
                        Suggestion(
                            item_id=item.id,
                            batch_id=batch,
                            payload_hash=digest,
                            payload=copy.deepcopy(review),
                            imported_by=operator,
                            imported_at=datetime.now(UTC),
                        )
                    )
                    count += 1
            return dict(imported=count, submitted=len(reviews), task_posts=len(items))

    def _item(self, session, task_id, post_id):
        item = session.scalar(
            sa.select(Item).where(Item.task_id == UUID(task_id), Item.source_id == UUID(post_id))
        )
        if item is None:
            raise ValueError("Post is outside this task")
        return item

    def _latest(self, session, item_id):
        return session.scalar(
            sa.select(Suggestion)
            .where(Suggestion.item_id == item_id)
            .order_by(Suggestion.imported_at.desc(), Suggestion.id.desc())
            .limit(1)
        )

    def suggestion(self, task_id, post_id):
        with self.factory() as session:
            item = self._item(session, task_id, post_id)
            suggestion = self._latest(session, item.id)
            return (
                check_payload(item.caption, suggestion.payload, suggestion=True)
                | {"suggestion_id": str(suggestion.id)}
                if suggestion
                else None
            )

    def exposed(self, session, item, key):
        # Preserve exposure across rounds containing the same original caption.
        return bool(
            session.scalar(
                sa.select(Exposure.id)
                .join(Item, Item.id == Exposure.item_id)
                .where(
                    Item.source_id == item.source_id,
                    Item.caption_hash == item.caption_hash,
                    Exposure.reviewer_key == key,
                )
                .limit(1)
            )
        )

    def mark_exposed(self, task_id, post_id, reviewer):
        """Record suggestion visibility separately from confirmation and label saving."""
        _, key = person(reviewer)
        with self.factory.begin() as session:
            item = self._item(session, task_id, post_id)
            lock_key(session, f"annotation-review:{item.id}:{key}")
            suggestion = self._latest(session, item.id)
            if suggestion is None:
                raise ValueError("No AI suggestion exists for this post")
            exists = session.scalar(
                sa.select(Exposure).where(
                    Exposure.item_id == item.id,
                    Exposure.reviewer_key == key,
                    Exposure.suggestion_id == suggestion.id,
                )
            )
            if exists is None:
                session.add(
                    Exposure(item_id=item.id, reviewer_key=key, suggestion_id=suggestion.id)
                )

    def was_exposed(self, task_id, post_id, reviewer):
        """Check known AI exposure for this reviewer, source post and frozen caption."""
        _, key = person(reviewer)
        with self.factory() as session:
            return self.exposed(session, self._item(session, task_id, post_id), key)

    def review(self, task_id, post_id, reviewer):
        _, key = person(reviewer)
        with self.factory() as session:
            item = self._item(session, task_id, post_id)
            decision = session.scalar(
                sa.select(Decision).where(Decision.item_id == item.id, Decision.reviewer_key == key)
            )
            return (
                copy.deepcopy(decision.payload) | {"revision": decision.revision}
                if decision
                else blank()
            )

    def save(self, task_id, post_id, reviewer, payload, expected_revision):
        """Save one reviewer decision with optimistic revision protection and append its history."""
        reviewer, key = person(reviewer)
        with self.factory.begin() as session:
            item = self._item(session, task_id, post_id)
            lock_key(session, f"annotation-review:{item.id}:{key}")
            task = session.get(Task, item.task_id)
            if task.label_schema != SCHEMA:
                raise ValueError(
                    "This task uses a different label schema; use its matching app version"
                )
            value = check_payload(item.caption, payload)
            decision = session.scalar(
                sa.select(Decision)
                .where(Decision.item_id == item.id, Decision.reviewer_key == key)
                .with_for_update()
            )
            actual = decision.revision if decision else 0
            if actual != expected_revision:
                raise ValueError("Another window updated this review. Reload before saving.")
            origin = "AI-assisted" if self.exposed(session, item, key) else "human independent"
            suggestion_id = value.get("suggestion_id")
            if suggestion_id:
                suggestion = session.get(Suggestion, UUID(suggestion_id))
                if suggestion is None or suggestion.item_id != item.id:
                    raise ValueError("Suggestion does not belong to this task post")
                exposure = session.scalar(
                    sa.select(Exposure).where(
                        Exposure.item_id == item.id,
                        Exposure.reviewer_key == key,
                        Exposure.suggestion_id == suggestion.id,
                    )
                )
                if exposure is None:
                    raise ValueError("Suggestion not recorded as viewed by this reviewer")
            now = datetime.now(UTC)
            value.update(
                reviewer=reviewer,
                post_id=str(item.source_id),
                caption_sha256=item.caption_hash,
                annotation_origin=origin,
                revision=actual + 1,
                updated_at=now.isoformat(),
                schema_version=SCHEMA["version"],
                source_scope="caption_only",
                human_confirmed=value["status"] == "Saved",
            )
            if decision is None:
                decision = Decision(item_id=item.id, reviewer_key=key)
                session.add(decision)
            decision.reviewer, decision.status, decision.origin = reviewer, value["status"], origin
            decision.payload, decision.revision, decision.updated_at = value, actual + 1, now
            session.flush()
            session.add(
                Revision(
                    decision_id=decision.id,
                    revision=actual + 1,
                    payload=copy.deepcopy(value),
                    saved_at=now,
                )
            )
            return value

    def export_reviews(self, task_id):
        """Export all reviewers and histories while keeping suggestions separate."""
        result = self.task_export(task_id)
        with self.factory() as session:
            ids = sa.select(Item.id).where(Item.task_id == UUID(task_id))
            decisions = session.scalars(sa.select(Decision).where(Decision.item_id.in_(ids))).all()
            result["reviews"] = [copy.deepcopy(d.payload) for d in decisions]
            result["suggestions"] = [
                copy.deepcopy(s.payload) | {"suggestion_id": str(s.id)}
                for s in session.scalars(sa.select(Suggestion).where(Suggestion.item_id.in_(ids)))
            ]
            result["history"] = [
                copy.deepcopy(h.payload)
                for h in session.scalars(
                    sa.select(Revision).where(Revision.decision_id.in_([d.id for d in decisions]))
                )
            ]
            result["exposures"] = [
                dict(
                    item_id=str(e.item_id),
                    reviewer_key=e.reviewer_key,
                    suggestion_id=str(e.suggestion_id),
                    seen_at=str(e.seen_at),
                )
                for e in session.scalars(sa.select(Exposure).where(Exposure.item_id.in_(ids)))
            ]
        return result
