"""Matching v3 P7 (spec v1.1 section 10, R07): the one-time test evaluation. Pure.

- Confirmatory: CF2 (selected, R06) vs B0, both conditions, both judges, the R06 metrics and paired bootstrap
  (`p45`). Replicated = rules 1 and 2 on test for Judge A (spec section 10); Judge B's rules 1 and 2 are supporting.
- Descriptive (R07): HY vs B0; CF2−NP vs B0 and vs CF2; CF1 vs B0. CF2−NP = CF2 with the CA of every creator
  without posts (no CA component present, CA = 0.5 by rule) set to the minimum CA among the creators with posts in
  the campaign's eligible pool: Sb = CF2's Sb + 0.75 x (minimum - 0.5); Sc and the creator gate unchanged; ranked as
  the harness ranks (gate pass first, then Sr high first), ties in CF2's order (`p45.gold_order`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.ml.training.matching_v3.arms import CF2_BRAND
from app.ml.training.matching_v3.content_alignment import COMPONENTS
from app.ml.training.matching_v3.p45 import gold_order

CONFIRMATORY = "CF2"
DESCRIPTIVE = ("HY", "CF2-NP", "CF1")
ARMS = ("B0", "CF2", "HY", "CF1", "CF2-NP")
VERDICT_RULES = ("rule1", "rule2")


def no_posts(row: Mapping[str, Any]) -> bool:
    """A pair whose creator has no CA component present (CA = 0.5 by the pre-registered rule)."""
    return all(row.get(f"c_{k}") is None for k in COMPONENTS)


def np_ca(ca_rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """{campaign: {creator: CF2−NP CA}} for the creators without posts: the campaign's minimum CA among its eligible
    pool's creators with posts. A campaign with no creator with posts keeps 0.5 (none replaced)."""
    by: dict[str, list[Mapping[str, Any]]] = {}
    for r in ca_rows:
        by.setdefault(r["campaign_id"], []).append(r)
    out: dict[str, dict[str, float]] = {}
    for cid, rows in by.items():
        with_posts = [float(r["ca"]) for r in rows if not no_posts(r)]
        if not with_posts:
            out[cid] = {}
            continue
        low = min(with_posts)
        out[cid] = {r["creator_pid"]: low for r in rows if no_posts(r)}
    return out


def np_order(rows: Sequence[Mapping[str, Any]], ca: Mapping[str, float], replaced: Mapping[str, float]) -> list[str]:
    """CF2−NP order of one campaign from CF2's rows (creator_pid, sb, sc, gate_pass) in CF2 rank order."""
    return gold_order(rows, ca, replaced, CF2_BRAND["CA"])


def verdict(rules: Mapping[str, Any]) -> bool:
    """Rules 1 and 2 of one judge (normal condition)."""
    return all(rules[r] for r in VERDICT_RULES)
