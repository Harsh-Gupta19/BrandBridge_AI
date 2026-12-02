"""Matching v3 P8: which dimensions matter in CF2 (descriptive, validation only). Pure.

- Drop-one: CF2's brand side Sb = 0.75 CA + 0.15 category_fit + 0.10 RQ. Dropping a CA component recomputes CA over
  the remaining present components (weights renormalised, as CA itself and CF1−NC do); dropping category_fit or RQ
  renormalises the remaining Sb weights to sum 1 (so Sb stays on CF2's scale). Sc and the creator gate are CF2's;
  the order is the harness order (gate pass first, Sr high first, ties in CF2's order).
- Variance share: within one campaign's eligible pool, term i's share of Var(Sb) = Cov(term_i, Sb) / Var(Sb), where
  the terms add up to Sb (shares sum to 1; a negative share means the term moves against the rest). CA is split into
  its components' contributions 0.75 * w_k * c_k / W (W = the weights of the present components), plus "no
  evidence" (0.75 * 0.5 when no component is present).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_v3.arms import CF2_BRAND
from app.ml.training.matching_v3.content_alignment import COMPONENTS, WEIGHTS, combine
from app.ml.training.matching_v3.p45 import harmonic

SB_TERMS = ("CA", "category_fit", "RQ")
VARIANTS = tuple(f"-{k}" for k in COMPONENTS) + ("-category_fit", "-RQ")


def sb_parts(row: Mapping[str, Any], drop: str | None = None) -> dict[str, float]:
    """{CA, category_fit, RQ} of one pair (row: c_<component>, category_fit, rq), CA without `drop` if a component."""
    parts = {k: row[f"c_{k}"] for k in COMPONENTS}
    keys = tuple(k for k in COMPONENTS if k != drop)
    return {"CA": combine(parts, keys), "category_fit": float(row["category_fit"]), "RQ": float(row["rq"])}


def variant_sb(row: Mapping[str, Any], variant: str | None) -> float:
    """CF2's Sb, or the drop-one variant's (`-sub`, ..., `-category_fit`, `-RQ`)."""
    name = None if variant is None else variant[1:]
    parts = sb_parts(row, name if name in COMPONENTS else None)
    weights = {k: w for k, w in CF2_BRAND.items() if k != name}
    total = math.fsum(weights.values())
    return math.fsum(w * parts[k] for k, w in weights.items()) / total


def order(rows: Sequence[Mapping[str, Any]], variant: str | None) -> list[str]:
    """One campaign's order under CF2 or a variant; rows in CF2 rank order (creator_pid, sc, gate_pass, ...)."""
    keyed = [(not r["gate_pass"], -harmonic(variant_sb(r, variant), r["sc"]), i, r["creator_pid"])
             for i, r in enumerate(rows)]
    return [pid for *_, pid in sorted(keyed)]


def cf2_terms(row: Mapping[str, Any]) -> dict[str, float]:
    """The additive terms of CF2's Sb for one pair (CA split by component)."""
    present = [k for k in COMPONENTS if row[f"c_{k}"] is not None]
    w_ca = CF2_BRAND["CA"]
    out = {k: 0.0 for k in COMPONENTS} | {"no_evidence": 0.0}
    if present:
        total = math.fsum(WEIGHTS[k] for k in present)
        for k in present:
            out[k] = w_ca * WEIGHTS[k] * float(row[f"c_{k}"]) / total
    else:
        out["no_evidence"] = w_ca * 0.5
    out["category_fit"] = CF2_BRAND["category_fit"] * float(row["category_fit"])
    out["RQ"] = CF2_BRAND["RQ"] * float(row["rq"])
    return out


def variance_shares(terms: Sequence[Mapping[str, float]]) -> dict[str, float] | None:
    """Cov(term, total) / Var(total) within one campaign; None when Sb does not vary (or < 2 pairs)."""
    n = len(terms)
    if n < 2:
        return None
    names = list(terms[0])
    total = [math.fsum(t.values()) for t in terms]
    mt = math.fsum(total) / n
    var = math.fsum((x - mt) ** 2 for x in total) / n
    if var <= 1e-15:
        return None
    out = {}
    for k in names:
        xs = [t[k] for t in terms]
        m = math.fsum(xs) / n
        out[k] = math.fsum((x - m) * (y - mt) for x, y in zip(xs, total, strict=True)) / n / var
    return out


def b0_terms(row: Mapping[str, Any], weights: Mapping[str, float]) -> dict[str, float]:
    """B0's brand-side terms w * feature for one pair (row: <feature>__value)."""
    return {f: w * float(row[f"{f}__value"]) for f, w in weights.items()}


def mean_shares(per_campaign: Sequence[Mapping[str, float] | None]) -> dict[str, float]:
    """Mean share per term over the campaigns where Sb varies."""
    rows = [s for s in per_campaign if s is not None]
    return {k: round(math.fsum(s[k] for s in rows) / len(rows), 4) for k in rows[0]} if rows else {}
