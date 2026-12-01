"""Cold-profile condition (spec v1.1 section 8). Pure.

The profile's category / subcategory field is `creator_profiles.categories` (taxonomy refs at either level), loaded as
`CreatorFacts.categories` and passed to scoring as `ScoringFacts.creator_categories`. No eligibility rule reads it
(`eligibility_v4.CreatorFacts`: "read by scoring only"), so the eligible pool is the same in both conditions. The
cold copy sets both to empty; posts, content summaries and the profile search vector are unchanged (the vector is
built from the whole profile text, not only from the categories; R02).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any


def cold_inputs(loaded: Any) -> Any:
    """A copy of one campaign's loaded inputs with every creator's profile categories set to missing."""
    inputs = {cid: replace(pi, pair=replace(pi.pair, creator=replace(pi.pair.creator, categories=[])),
                           scoring=replace(pi.scoring, creator_categories=()))
              for cid, pi in loaded.inputs.items()}
    return replace(loaded, inputs=inputs)


def _same(a: Any, b: Any, tol: float = 1e-12) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=0.0, abs_tol=tol) or (math.isnan(a) and math.isnan(b))
    return a == b


def feature_diff(warm: Sequence[Mapping[str, Any]], cold: Sequence[Mapping[str, Any]],
                 columns: Sequence[str]) -> dict[str, Any]:
    """Per column: pairs that differ between the conditions (rows matched on campaign and creator)."""
    by_key = {(r["campaign_id"], r["creator_pid"]): r for r in cold}
    if len(by_key) != len(warm) or any((r["campaign_id"], r["creator_pid"]) not in by_key for r in warm):
        raise ValueError("the warm and cold rows are not the same pairs")
    changed = {c: 0 for c in columns}
    scored = 0
    for r in warm:
        other = by_key[(r["campaign_id"], r["creator_pid"])]
        scored += bool(r["scored"])
        for c in columns:
            if not _same(r[c], other[c]):
                changed[c] += 1
    return {"pairs": len(warm), "scored_pairs": scored,
            "changed": {c: n for c, n in changed.items() if n},
            "unchanged": sorted(c for c, n in changed.items() if not n)}
