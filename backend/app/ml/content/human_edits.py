"""A creator's own edits to their model summary, applied on top of it (deterministic).

The model summary (creator_profiles.content_analysis["output01"]) stays exactly as the models
wrote it; the creator's edits live next to it (content_analysis["human_edits"]) and every reader
(the profile screens, content insights, matching) sees the two combined by ``apply_edits``:

* A removed category leaves category_shares and content_areas; the other shares are scaled back
  up so they still total 100 %. Its post clusters are left out of matching.
* An added category the models did not find gets ADDED_SHARE (5 %) of the graph and becomes a
  content area; the model's categories are scaled into the rest, keeping their proportions
  (Food 95 / Travel 5 + Education -> Food 90.25 / Travel 4.75 / Education 5). An added category
  the models did find keeps its measured share and becomes a content area.
Topics are not edited here: the creator edits them in "Topics you actually cover"
(creator_profiles.content_topics), which the model's topics fill (profile_autofill.py).

New posts change only the model summary; the edits are applied again on every read, so the
shares always rebalance to 100 % with the newest counts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

EDITS_KEY = "human_edits"
ADDED_SHARE = 0.05
MAX_ADDED_CATEGORIES = 5  # at most 25 % of the graph comes from creator-added categories
EDIT_FIELDS = ("added_categories", "removed_categories")


def edits_of(content_analysis: Mapping[str, Any] | None) -> dict[str, list[str]]:
    raw = (content_analysis or {}).get(EDITS_KEY) or {}
    return {f: [str(v) for v in raw.get(f) or []] for f in EDIT_FIELDS}


def has_edits(edits: Mapping[str, list[str]]) -> bool:
    return any(edits.get(f) for f in EDIT_FIELDS)


def apply_edits(summary: Mapping[str, Any] | None,
                edits: Mapping[str, list[str]] | None) -> dict[str, Any] | None:
    """The summary as the creator sees it: a new dict, the stored one is never changed."""
    if not summary:
        return None if summary is None else dict(summary)
    out = dict(summary)
    edits = edits or {}
    removed = set(edits.get("removed_categories") or [])
    model_shares = {c: float(s) for c, s in (summary.get("category_shares") or {}).items()
                    if c not in removed}
    added = [c for c in dict.fromkeys(edits.get("added_categories") or [])
             if c not in removed][:MAX_ADDED_CATEGORIES]
    new = [c for c in added if c not in model_shares]

    total = sum(model_shares.values())
    if new and total > 0:
        scale = (1.0 - ADDED_SHARE * len(new)) / total
        shares = {c: s * scale for c, s in model_shares.items()}
        shares.update({c: ADDED_SHARE for c in new})
    elif new:  # nothing measured (or everything removed): the added ones share the graph
        shares = {c: 1.0 / len(new) for c in new}
    elif removed and total > 0:
        shares = {c: s / total for c, s in model_shares.items()}
    else:
        shares = model_shares
    out["category_shares"] = {c: round(s, 4)
                              for c, s in sorted(shares.items(), key=lambda kv: -kv[1])}
    areas = [a for a in summary.get("content_areas") or [] if a not in removed]
    out["content_areas"] = areas + [c for c in added if c not in areas]
    out["category_sources"] = {c: ("creator" if c in new else "model")
                               for c in out["category_shares"]}

    out["removed_categories"] = sorted(removed)
    out["human_edited"] = has_edits(edits)
    return out


def effective_summary(content_analysis: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """content_analysis["output01"] with the creator's edits applied (None when no summary)."""
    analysis = content_analysis or {}
    return apply_edits(analysis.get("output01"), edits_of(analysis))
