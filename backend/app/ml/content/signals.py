"""Turn stored Output01/02/03 rows into the signals summaries, clusters and matching read.

Pure functions (Build Manual section 3.1): plain data in, plain data out.

* resolve_item()      one post's final labels; a person's correction wins, but only for the same
                      caption revision (input_hash) the model saw.
* summarise_creator() the creator summary kept in creator_profiles.content_analysis["output01"],
                      with an input digest so a reader can tell when it is stale.
* plan_clusters()     the creator's content areas: one per Output01 category that passes
                      app.core.content_policy.
Nothing here writes to creator_content_items (repository rule 5).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from app.core import content_policy as policy

SUMMARY_VERSION = "output01-summary-v2"
# Intent labels that say nothing about the post (left out of intent_shares).
UNCLEAR_INTENTS = frozenset({"unclear"})
EXEMPLARS = 3


@dataclass(frozen=True)
class Prediction:
    """A current content_item_predictions row of one model, as plain data."""

    id: UUID | None
    output_type: str
    status: str
    label: str | None
    score: float | None
    sublabel: str | None = None
    result: Mapping[str, Any] = field(default_factory=dict)
    model_version_id: UUID | None = None
    taxonomy_version: str | None = None
    input_hash: str | None = None


@dataclass(frozen=True)
class ItemSignals:
    item_id: UUID
    status: str  # COMPLETED / GATED / FAILED / PENDING (no Output01 row for this model)
    input_hash: str | None = None
    category: str | None = None
    subcategory: str | None = None
    confidence: float | None = None
    subject_tags: tuple[str, ...] = ()
    editorial_formats: tuple[str, ...] = ()
    intent: str | None = None
    language_group: str | None = None
    script: str | None = None
    commercial_intent: str | None = None
    sponsored_candidate: str | None = None
    sources: Mapping[str, str] = field(default_factory=dict)
    prediction_id: UUID | None = None


def _ids(value: Any) -> tuple[str, ...]:
    """[{"id": .., "score": ..}], ["id", ..] or "id" -> ("id", ..), order kept, no repeats."""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Iterable) and not isinstance(value, Mapping):
        out = []
        for entry in value:
            if isinstance(entry, Mapping):
                entry = entry.get("id")
            if entry:
                out.append(str(entry))
        return tuple(dict.fromkeys(out))
    if isinstance(value, Mapping) and value.get("id"):
        return (str(value["id"]),)
    return ()


def resolve_item(
    item_id: UUID,
    predictions: Iterable[Prediction],
    human_labels: Mapping[tuple[str, str], Any] | None = None,
) -> ItemSignals:
    """Final labels for one post. ``human_labels`` maps (field, input_hash) -> value."""
    by_type = {p.output_type: p for p in predictions}
    out01 = by_type.get("OUTPUT01")
    lang = by_type.get("LANGUAGE")
    commercial = by_type.get("COMMERCIAL_INTENT")
    labels = human_labels or {}
    sources: dict[str, str] = {}

    def pick(name: str, row: Prediction | None, model_value: Any) -> Any:
        if row is not None and row.input_hash and (name, row.input_hash) in labels:
            sources[name.lower()] = "HUMAN"
            return labels[(name, row.input_hash)]
        if model_value not in (None, (), []):
            sources[name.lower()] = "MODEL"
        return model_value

    done = out01 is not None and out01.status == "COMPLETED"
    result = dict(out01.result) if out01 else {}
    category = pick("CATEGORY", out01, out01.label if done else None)
    status = out01.status if out01 else "PENDING"
    if category and category not in policy.EXCLUDED_CATEGORIES and status == "GATED":
        status = "COMPLETED"  # a person labelled a caption the model gated
    lang_done = lang is not None and lang.status == "COMPLETED"
    com_done = commercial is not None and commercial.status == "COMPLETED"
    return ItemSignals(
        item_id=item_id,
        status=status,
        input_hash=out01.input_hash if out01 else None,
        category=category,
        subcategory=pick("SUBCATEGORY", out01, out01.sublabel if done else None),
        confidence=1.0 if sources.get("category") == "HUMAN" else (
            out01.score if done else None),
        subject_tags=_ids(pick("SUBJECT_TAGS", out01, result.get("subject_tags") if done else ())),
        editorial_formats=_ids(pick("EDITORIAL_FORMAT", out01,
                                    result.get("editorial_formats") if done else ())),
        intent=(_ids(pick("INTENT", out01, result.get("intent") if done else None)) or (None,))[0],
        language_group=pick("LANGUAGE_GROUP", lang, lang.label if lang_done else None),
        script=pick("SCRIPT", lang, lang.sublabel if lang_done else None),
        commercial_intent=pick("COMMERCIAL_INTENT", commercial,
                               commercial.label if com_done else None),
        sponsored_candidate=(commercial.result.get("sponsored_candidate")
                             if com_done else None),
        sources=sources,
        prediction_id=out01.id if out01 else None,
    )


def input_digest(items: Sequence[ItemSignals], model_version_ids: Sequence[UUID | None],
                 labels: Mapping[UUID, Mapping[tuple[str, str], Any]]) -> str:
    """Changes when posts, caption revisions, labels, models or the policy change."""
    label_rows = sorted(
        [str(item), f, h, json.dumps(v, sort_keys=True, default=str)]
        for item, by_key in labels.items() for (f, h), v in by_key.items()
    )
    payload = [
        policy.POLICY_VERSION, SUMMARY_VERSION, sorted(str(m) for m in model_version_ids if m),
        label_rows, sorted([str(i.item_id), i.input_hash or "", i.status] for i in items),
    ]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def _shares(counter: Counter, total: int, limit: int | None = None) -> dict[str, float]:
    if not total:
        return {}
    return {k: round(v / total, 4) for k, v in counter.most_common(limit)}


def summarise_creator(
    items: Sequence[ItemSignals],
    *,
    computed_at: datetime,
    model_versions: Mapping[str, UUID | None],
    digest: str,
) -> dict[str, Any]:
    """The summary stored at creator_profiles.content_analysis["output01"]."""
    status = Counter(item.status for item in items)
    done = [i for i in items if i.status == "COMPLETED" and i.category
            and i.category not in policy.EXCLUDED_CATEGORIES]
    n = len(done)
    tags = Counter(t for i in done for t in i.subject_tags)
    formats = Counter(f for i in done for f in i.editorial_formats)
    commercial = [i for i in items if i.commercial_intent]
    categories = Counter(i.category for i in done)
    intents = [i.intent for i in items
               if i.status == "COMPLETED" and i.intent and i.intent not in UNCLEAR_INTENTS]
    areas = [c for c, k in categories.most_common(policy.MAX_AREAS)
             if n and k / n >= policy.MIN_SHARE and k >= policy.MIN_POSTS]
    return {
        "version": SUMMARY_VERSION,
        "policy_version": policy.POLICY_VERSION,
        "model_versions": {k: str(v) if v else None for k, v in model_versions.items()},
        "input_digest": digest,
        "computed_at": computed_at.isoformat(),
        "posts": {
            "total": len(items), "completed": n, "gated": status["GATED"],
            "failed": status["FAILED"], "pending": status["PENDING"],
        },
        "category_shares": _shares(categories, n),
        "content_areas": areas,
        "subcategory_shares": _shares(Counter(i.subcategory for i in done if i.subcategory),
                                      n, 8),
        "top_subject_tags": [{"id": t, "share": round(c / n, 4)}
                             for t, c in tags.most_common(10)],
        # Editorial formats of the analysed posts: the share of posts that carry each one (a post
        # can have several, so the shares do not add up to 1).
        "format_shares": {f: round(c / n, 4) for f, c in formats.most_common(8)},
        "language_shares": _shares(Counter(i.language_group for i in items
                                           if i.language_group), len(items)),
        "commercial_shares": _shares(Counter(i.commercial_intent for i in commercial),
                                     len(commercial)),
        "sponsored_share": (round(sum(i.sponsored_candidate == "SPONSORED" for i in commercial)
                                  / len(commercial), 4) if commercial else None),
        # Output01 intent of the analysed posts, "unclear" left out and the rest renormalised.
        "intent_shares": _shares(Counter(intents), len(intents)),
        "intent_posts": len(intents),
        "human_corrected": sum("HUMAN" in i.sources.values() for i in items),
        "sufficient_support": n >= policy.MIN_COMPLETED_POSTS,
    }


@dataclass(frozen=True)
class ClusterPlan:
    label: str  # the Output01 category id
    category_id: str
    subcategory_id: str | None
    share: float
    item_ids: tuple[UUID, ...]
    exemplar_item_ids: tuple[UUID, ...]
    top_tag_ids: tuple[str, ...]
    mean_confidence: float | None


def plan_clusters(items: Sequence[ItemSignals]) -> list[ClusterPlan]:
    """A creator's content areas (same rule as the summary's content_areas)."""
    done = [i for i in items if i.status == "COMPLETED" and i.category
            and i.category not in policy.EXCLUDED_CATEGORIES]
    if len(done) < policy.MIN_COMPLETED_POSTS:
        return []
    groups: dict[str, list[ItemSignals]] = {}
    for item in done:
        groups.setdefault(item.category, []).append(item)
    ranked = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    plans = []
    for category, members in ranked[:policy.MAX_AREAS]:
        share = len(members) / len(done)
        if share < policy.MIN_SHARE or len(members) < policy.MIN_POSTS:
            continue
        by_conf = sorted(members, key=lambda i: (-(i.confidence or 0.0), str(i.item_id)))
        confidences = [i.confidence for i in members if i.confidence is not None]
        sub = Counter(i.subcategory for i in members if i.subcategory).most_common(1)
        plans.append(ClusterPlan(
            label=category, category_id=category,
            subcategory_id=sub[0][0] if sub else None,
            share=round(share, 4),
            item_ids=tuple(i.item_id for i in sorted(members, key=lambda i: str(i.item_id))),
            exemplar_item_ids=tuple(i.item_id for i in by_conf[:EXEMPLARS]),
            top_tag_ids=tuple(t for t, _ in Counter(
                t for i in members for t in i.subject_tags).most_common(5)),
            mean_confidence=(round(sum(confidences) / len(confidences), 4)
                             if confidences else None),
        ))
    return plans
