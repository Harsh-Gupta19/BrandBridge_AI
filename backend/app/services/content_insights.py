"""B17 Content insights: the signed-in creator's posts as the content models read them.

* ``overview``: header stats (posts read / total, content areas, paid share, fixes) and one
  card per content area, from the stored summary (creator_profiles.content_analysis["output01"])
  and the current post labels.
* ``posts``: one row per post with the current predictions of the **selected** models (those the
  summary was computed from, as GET /creators/{id}/content-analysis reports them). A current
  human label for the same caption revision (input_hash) wins over the prediction.
* ``fix_topic``: the creator fixes one post's topic. Written only through
  ``ContentStorageService.record_label`` (fields CATEGORY / SUBCATEGORY, source CREATOR, the
  post's current caption hash). The summary picks the fix up on its next refresh; until then it
  reports the stale reason ``correction_not_applied``.

Owner only (the posts are the creator's own); off with the backend content-analysis flag (404).
Layer rule: the service owns the transaction; SQL lives in the repositories.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import taxonomy
from app.core.config import Settings, get_settings
from app.core.content_policy import EXCLUDED_CATEGORIES
from app.core.output01_inputs import source_input_hash
from app.ml.content.signals import resolve_item
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.user import User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.repositories.creator_repo import CreatorRepository
from app.schemas.content_insights import (
    ContentAreaCard,
    ContentInsightsOut,
    FilterCounts,
    InsightPostOut,
    InsightPostsPage,
    InsightsFilter,
    PostPaid,
    PostTopic,
    TopicFixIn,
)
from app.services.content_storage import ContentStorageService
from app.services.creator import CreatorNotFoundError
from app.services.creator_content_analysis import CreatorContentAnalysisService

EXCERPT_CHARS = 120
ORGANIC = "organic"
CREATOR_SOURCE = "CREATOR"


class ContentInsightsDisabled(Exception):
    """The backend content-analysis flag is off: the page doesn't exist (404)."""


class ContentItemNotFound(Exception):
    """No such post, or it isn't the signed-in creator's (404 either way)."""


class InvalidTopic(ValueError):
    """The category / subcategory isn't a taxonomy id a creator may pick (422)."""


@dataclass(frozen=True)
class _Row:
    """One post as the table shows it (None for hidden posts)."""

    item: CreatorContentItem
    platform: str | None
    topic: PostTopic
    language: str | None
    paid: PostPaid
    fixed: bool
    intent: str | None = None
    formats: tuple[str, ...] = ()

    @property
    def cant_tell(self) -> bool:
        return self.topic.source == "GATED" or self.topic.category is None

    @property
    def is_paid(self) -> bool:
        return self.paid.value not in (None, ORGANIC)


def _excerpt(caption: str | None) -> str:
    text = " ".join((caption or "").split())
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1].rstrip() + "…"


def _url(item: CreatorContentItem) -> str | None:
    metrics: dict[str, Any] = item.metrics_json or {}
    return next((metrics[k] for k in ("video_url", "permalink", "post_url")
                 if isinstance(metrics.get(k), str)), None)


def _sort_key(row: _Row) -> tuple[float, str]:
    published = row.item.published_at
    stamp = published.timestamp() if published else float("-inf")
    return (-stamp, str(row.item.id))


class ContentInsightsService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.creators = CreatorRepository(db)
        self.repo = ContentIntelligenceRepository(db)
        self.worker = ContentWorkerRepository(db)

    # ---- helpers ----------------------------------------------------------------------------

    def _profile(self, user: User) -> CreatorProfile:
        if not self.settings.content_analysis_enabled:
            raise ContentInsightsDisabled()
        profile = self.creators.get_by_user(user.id)
        if profile is None:
            raise CreatorNotFoundError(str(user.id))
        return profile

    def _model_ids(self, analysis: Any) -> list[UUID]:
        """The selected models: those the summary used; the active ones before any summary."""
        if analysis.models:
            return [m.model_version_id for m in analysis.models]
        return [m.id for m in self.repo.active_models().values()]

    def _rows(self, profile: CreatorProfile, model_ids: list[UUID]) -> tuple[list[_Row], int, int]:
        """Visible rows, plus the counts of failed and not-yet-read posts left out."""
        predictions = self.repo.current_predictions(profile.id, model_ids)
        labels = self.repo.current_labels(profile.id)
        sources = self.repo.current_label_sources(profile.id)
        rule_paid = self.repo.rule_decided_items(profile.id, model_ids, "COMMERCIAL_INTENT")
        rows: list[_Row] = []
        failed = pending = 0
        for item, platform in self.worker.items_with_platform(profile.id):
            by_type = {p.output_type: p for p in predictions.get(item.id, [])}
            out01 = by_type.get("OUTPUT01")
            if out01 is None:
                pending += 1
                continue
            if out01.status == "FAILED":
                failed += 1
                continue
            rows.append(self._row(item, platform, by_type, labels.get(item.id, {}),
                                  sources.get(item.id, {}), item.id in rule_paid))
        return rows, failed, pending

    @staticmethod
    def _row(item: CreatorContentItem, platform: str | None, by_type: dict[str, Any],
             labels: dict[tuple[str, str], Any], sources: dict[tuple[str, str], str],
             rule_decided: bool) -> _Row:
        out01 = by_type["OUTPUT01"]
        key = out01.input_hash or ""
        human_category = labels.get(("CATEGORY", key))
        fixed = sources.get(("CATEGORY", key)) == CREATOR_SOURCE
        if human_category is not None:
            sub = labels.get(("SUBCATEGORY", key))
            # Keep the model's subcategory only while it belongs to the fixed category.
            if sub is None and out01.sublabel and out01.sublabel.startswith(f"{human_category}__"):
                sub = out01.sublabel
            topic = PostTopic(category=human_category, subcategory=sub, score=None,
                              source=CREATOR_SOURCE if fixed else "MODEL")
        elif out01.status == "GATED":
            topic = PostTopic(category=None, subcategory=None, score=None, source="GATED")
        else:
            topic = PostTopic(category=out01.label, subcategory=out01.sublabel,
                              score=out01.score, source="MODEL")

        def resolved(output_type: str, field: str) -> str | None:
            row = by_type.get(output_type)
            if row is None:
                return None
            if row.input_hash and (field, row.input_hash) in labels:
                return labels[(field, row.input_hash)]
            return row.label if row.status == "COMPLETED" else None

        # Intent and editorial formats resolve like everywhere else (a person's fix wins).
        signals = resolve_item(item.id, by_type.values(), labels)
        return _Row(
            item=item,
            platform=platform,
            topic=topic,
            language=resolved("LANGUAGE", "LANGUAGE_GROUP"),
            paid=PostPaid(value=resolved("COMMERCIAL_INTENT", "COMMERCIAL_INTENT"),
                          rule_decided=rule_decided),
            fixed=fixed,
            intent=signals.intent if out01.status == "COMPLETED" else None,
            formats=signals.editorial_formats if out01.status == "COMPLETED" else (),
        )

    @staticmethod
    def _present(row: _Row) -> InsightPostOut:
        return InsightPostOut(
            item_id=row.item.id,
            platform=row.platform,
            caption_excerpt=_excerpt(row.item.caption),
            published_at=row.item.published_at,
            url=_url(row.item),
            topic=row.topic,
            language=row.language,
            paid=row.paid,
            fixed=row.fixed,
            intent=row.intent,
            formats=list(row.formats),
        )

    # ---- reads --------------------------------------------------------------------------------

    def overview(self, user: User) -> ContentInsightsOut:
        profile = self._profile(user)
        analysis = CreatorContentAnalysisService(self.db, self.settings).read(user, profile.id)
        if analysis.status == "disabled":
            raise ContentInsightsDisabled()
        rows, _, _ = self._rows(profile, self._model_ids(analysis))
        out = ContentInsightsOut(
            creator_id=profile.id,
            status=analysis.status,
            stale_reasons=analysis.stale_reasons,
            models=analysis.models,
            usable_for_matching=analysis.usable_for_matching,
            fixes=sum(1 for row in rows if row.fixed),
        )
        summary = analysis.summary
        if summary is None:
            return out
        out.posts_read = summary.posts.completed
        out.posts_total = summary.posts.total
        out.posts_gated = summary.posts.gated
        out.areas_count = len(summary.content_areas)
        if summary.commercial_shares:
            out.paid_shares = {intent: round(share, 4)
                               for intent, share in summary.commercial_shares.items()
                               if intent != ORGANIC and share > 0}
            out.paid_share = round(sum(out.paid_shares.values()), 4)
        exemplars = {
            cluster.category_id: cluster.exemplar_item_ids
            for cluster in self.repo.current_clusters(profile.id)
            if cluster.label_source == "OUTPUT01" and cluster.category_id
        }
        for area in summary.content_areas:
            in_area = sorted((r for r in rows if r.topic.category == area), key=_sort_key)
            subcategories = Counter(r.topic.subcategory for r in in_area if r.topic.subcategory)
            visible = {str(r.item.id) for r in rows}
            examples = [UUID(i) for i in exemplars.get(area, []) if i in visible][:3] or \
                [r.item.id for r in in_area[:3]]
            out.areas.append(ContentAreaCard(
                category=area,
                share=summary.category_shares.get(area, 0.0),
                posts=len(in_area),
                top_subcategories=[sub for sub, _ in subcategories.most_common(3)],
                example_item_ids=examples,
            ))
        return out

    def posts(self, user: User, filter_: InsightsFilter = InsightsFilter.ALL,
              limit: int = 20, offset: int = 0) -> InsightPostsPage:
        profile = self._profile(user)
        analysis = CreatorContentAnalysisService(self.db, self.settings).read(user, profile.id)
        if analysis.status == "disabled":
            raise ContentInsightsDisabled()
        rows, failed, pending = self._rows(profile, self._model_ids(analysis))
        rows.sort(key=_sort_key)
        counts = FilterCounts(all=len(rows), cant_tell=sum(r.cant_tell for r in rows),
                              paid=sum(r.is_paid for r in rows), fixed=sum(r.fixed for r in rows))
        keep = {
            InsightsFilter.ALL: lambda r: True,
            InsightsFilter.CANT_TELL: lambda r: r.cant_tell,
            InsightsFilter.PAID: lambda r: r.is_paid,
            InsightsFilter.FIXED: lambda r: r.fixed,
        }[filter_]
        chosen = [r for r in rows if keep(r)]
        return InsightPostsPage(
            items=[self._present(r) for r in chosen[offset: offset + limit]],
            total=len(chosen),
            counts=counts,
            hidden_failed=failed,
            hidden_pending=pending,
        )

    # ---- the one write ------------------------------------------------------------------------

    def fix_topic(self, user: User, item_id: UUID, body: TopicFixIn) -> InsightPostOut:
        profile = self._profile(user)
        item = self.repo.item(item_id)
        if item is None or item.creator_id != profile.id:
            raise ContentItemNotFound(str(item_id))
        self._check_topic(body)
        analysis = CreatorContentAnalysisService(self.db, self.settings).read(user, profile.id)
        model_ids = self._model_ids(analysis)
        output01 = next((m for m in analysis.models if m.output_type == "OUTPUT01"), None)
        input_hash = source_input_hash(item.caption, item.metrics_json)
        prediction = (self.repo.current_prediction(item.id, "OUTPUT01", output01.model_version_id)
                      if output01 else None)
        storage = ContentStorageService(self.db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))
        common = {
            "content_item_id": item.id,
            "creator_id": profile.id,
            "input_hash": input_hash,
            "source": CREATOR_SOURCE,
            "labelled_by": user.id,
            "prediction_id": prediction.id if prediction is not None else None,
            "taxonomy_version": taxonomy.version(),
        }
        try:
            storage.record_label(field="CATEGORY", value=body.category, **common)
            if body.subcategory:
                storage.record_label(field="SUBCATEGORY", value=body.subcategory, **common)
            else:
                # A new category without a subcategory: an older subcategory fix no longer fits.
                old = self.repo.current_label(item.id, "SUBCATEGORY", input_hash)
                if old is not None:
                    self.repo.retire(old)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        rows, _, _ = self._rows(profile, model_ids)
        row = next((r for r in rows if r.item.id == item.id), None)
        if row is None:  # not read by the model yet: still answer with what was saved
            row = _Row(item=item, platform=None,
                       topic=PostTopic(category=body.category, subcategory=body.subcategory,
                                       score=None, source=CREATOR_SOURCE),
                       language=None, paid=PostPaid(value=None), fixed=True)
        return self._present(row)

    @staticmethod
    def _check_topic(body: TopicFixIn) -> None:
        terms = {(t["kind"], t["term_id"]): t for t in taxonomy.term_rows()}
        category = terms.get(("category", body.category))
        if category is None or not category["selectable"] or body.category in EXCLUDED_CATEGORIES:
            raise InvalidTopic("Pick one of the listed categories.")
        if body.subcategory:
            sub = terms.get(("subcategory", body.subcategory))
            if sub is None or not sub["selectable"] or sub["parent_id"] != body.category:
                raise InvalidTopic("Pick a subcategory of the chosen category.")
