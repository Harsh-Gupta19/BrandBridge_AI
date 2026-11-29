"""Fill the creator's "What you create about" (categories) and "Topics you actually cover"
(content_topics) from what their posts show (deterministic; no model is loaded here).

Sources, in order:
1. the model summary with the creator's own graph edits applied (human_edits.effective_summary):
   categories the creator added on the graph first, then the model's content areas; topics are
   the model's top subject tags, as lower-case display names;
2. otherwise (no model summary yet) the older caption analysis: suggested_categories /
   suggested_topics.

Rules (the creator always wins):
* What the creator picked or typed is never removed or reordered. Topics that are only
  hashtags of their own posts (what the platform adapters pre-filled on connect), or written
  as a hashtag ("#travelvlog"), are not the creator's words: the model's topics replace them.
* Only values this fill added before (kept at content_analysis["autofill"]) are replaced when the
  models change their mind; a category narrowed to a subcategory counts as the creator's own.
* A value this fill added and the creator then deleted is remembered as dismissed and is not
  put back.
* At most MAX_CATEGORIES categories (the picker's cap); topics up to MAX_TOPICS.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

from app.ml.content.human_edits import edits_of, effective_summary

AUTOFILL_KEY = "autofill"
MAX_CATEGORIES = 4
MAX_TOPICS = 30


def topic_key(value: str) -> str:
    """"#Travel Vlog " and "travel vlog" are the same topic."""
    return value.strip().lstrip("#").strip().lower()


def _base(category: str) -> str:
    return category.split("__", 1)[0]


def suggested(content_analysis: Mapping[str, Any] | None, topic_names: Mapping[str, str],
              category_id: Callable[[str], str | None] = lambda v: v,
              ) -> tuple[str, list[str], list[str]]:
    """(source, categories, topics) the posts suggest; source is models, legacy or none.
    ``category_id`` turns an older analysis word (food) into its taxonomy id, or None."""
    analysis = content_analysis or {}
    summary = effective_summary(analysis)
    if summary and (summary.get("content_areas") or summary.get("top_subject_tags")):
        added = edits_of(analysis)["added_categories"]
        areas = [c for c in summary.get("content_areas") or [] if c not in added]
        categories = [c for c in added if c in summary.get("content_areas", [])] + areas
        topics = [topic_names.get(t["id"], t["id"].replace("_", " ")).lower()
                  for t in summary.get("top_subject_tags") or [] if t.get("id")]
        return "models", categories, topics
    if analysis.get("status") == "READY" and (analysis.get("suggested_categories")
                                              or analysis.get("suggested_topics")):
        ids = [category_id(str(c)) for c in analysis.get("suggested_categories") or []]
        return ("legacy", [c for c in dict.fromkeys(ids) if c],
                [str(t).lower() for t in analysis.get("suggested_topics") or []])
    return "none", [], []


def _merge(current: Sequence[str], previous: Mapping[str, Any], suggestions: Sequence[str],
           *, key: str, cap: int, norm, forced: Sequence[str] = (),
           replaceable: Collection[str] = (), same: Callable[[str], str | None] = lambda v: v,
           ) -> tuple[list[str], list[str], list[str]]:
    """(values, auto-added now, dismissed) for one field. ``forced`` values (added by the
    creator on the graph) are never treated as dismissed."""
    before = {norm(v) for v in previous.get(key) or []}
    dismissed = {norm(v) for v in previous.get(f"dismissed_{key}") or []}
    present = {norm(v) for v in current}
    dismissed |= {v for v in before if v not in present}  # the creator deleted it
    dismissed -= {norm(v) for v in forced}
    # the creator's own values: anything this fill did not add (a narrowed category included)
    # and that isn't just a pre-filled hashtag of their posts
    swap = {norm(v) for v in replaceable}
    manual = [v for v in current if norm(v) not in before and norm(v) not in swap
              and not (key == "topics" and v.strip().startswith("#"))]  # a written-out hashtag
    # an older category word (beauty) counts as the category it means (beauty_and_personal_care)
    taken = {norm(v) if key == "topics" else _base(same(v) or v) for v in manual}
    auto: list[str] = []
    for value in suggestions:
        n = norm(value)
        if n in dismissed or n in taken or n in {norm(a) for a in auto}:
            continue
        auto.append(value)
    # what is already showing keeps its place; new suggestions go after it
    auto.sort(key=lambda v: norm(v) not in present)
    room = max(0, cap - len(manual))
    auto = auto[:room]
    return list(manual) + auto, [norm(v) for v in auto], sorted(dismissed)


def autofill(categories: Sequence[str], topics: Sequence[str],
             content_analysis: Mapping[str, Any] | None, topic_names: Mapping[str, str],
             category_id: Callable[[str], str | None] = lambda v: v,
             post_hashtags: Collection[str] = (),
             ) -> tuple[list[str], list[str], dict[str, Any]]:
    """The new (categories, content_topics) and the record to keep at
    content_analysis["autofill"]. With nothing suggested the fields are left as they are.
    ``post_hashtags``: the hashtags of the creator's posts (topics equal to one are replaced)."""
    previous = (content_analysis or {}).get(AUTOFILL_KEY) or {}
    source, cat_suggestions, topic_suggestions = suggested(content_analysis, topic_names,
                                                           category_id)
    if source == "none":
        return list(categories), list(topics), dict(previous)
    new_categories, auto_c, dismissed_c = _merge(
        categories, previous, cat_suggestions, key="categories", cap=MAX_CATEGORIES,
        norm=lambda v: v, forced=edits_of(content_analysis)["added_categories"],
        same=category_id)
    new_topics, auto_t, dismissed_t = _merge(
        topics, previous, topic_suggestions, key="topics", cap=MAX_TOPICS,
        norm=topic_key, replaceable=post_hashtags)
    record = {"source": source, "categories": auto_c, "topics": auto_t,
              "dismissed_categories": dismissed_c, "dismissed_topics": dismissed_t}
    return new_categories, new_topics, record
