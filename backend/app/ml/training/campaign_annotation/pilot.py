"""The pilot: brief styles, a stratified deterministic sample, and summary statistics. Pure."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.campaign_annotation.config import DIMENSIONS, PilotConfig
from app.ml.training.campaign_annotation.validate import DEAL_TYPE, INFERRED, NOT_STATED

STYLES = ("hinglish", "minimal", "bullets", "formal")
HINDI_WORDS = frozenset({
    "hai", "hain", "mein", "aur", "nahi", "nahin", "karo", "karein", "karna", "chahiye", "wala", "wali",
    "wale", "apna", "apne", "yeh", "bhi", "toh", "kya", "sirf", "humara", "hamara", "aapka", "aap", "liye",
    "saath", "accha", "acha", "bahut", "zyada", "jaise", "dikhao", "batao", "banao", "kijiye", "humein",
})
BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.)])\s+", re.M)
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
WORD = re.compile(r"[a-z]+")


def brief_style(text: str, config: PilotConfig) -> str:
    """One style per brief, in this order: hinglish (Devanagari, or enough Hindi function words in Latin
    script), minimal (few words), bullets (several bullet or numbered lines), else formal."""
    words = WORD.findall(text.lower())
    if DEVANAGARI.search(text) or len(HINDI_WORDS & set(words)) >= config.hinglish_words:
        return "hinglish"
    if len(text.split()) < config.minimal_words:
        return "minimal"
    if len(BULLET.findall(text)) >= config.bullet_lines:
        return "bullets"
    return "formal"


def order_key(seed: str, campaign_id: str) -> str:
    """A seeded, deterministic position for a campaign."""
    return hashlib.sha256(f"{seed}|{campaign_id}".encode()).hexdigest()


def pick_diverse(pool: Sequence[Mapping[str, Any]], n: int, chosen: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Up to `n` from `pool` (already in seeded order), each time the one that adds an uncovered category
    first, then the least-covered objective."""
    picked: list[Mapping[str, Any]] = []
    left = [c for c in pool if c not in chosen]
    for _ in range(n):
        if not left:
            break
        cats = Counter(c["category"] for c in [*chosen, *picked])
        objs = Counter(c["objective"] for c in [*chosen, *picked])
        best = min(left, key=lambda c: (cats[c["category"]], objs[c["objective"]]))
        picked.append(best)
        left.remove(best)
    return picked


def pilot_sample(campaigns: Sequence[Mapping[str, Any]], config: PilotConfig) -> list[Mapping[str, Any]]:
    """The pilot campaigns: each style's minimum first, then the rest for category / objective cover.
    `campaigns` items need `campaign_id`, `style`, `category` and `objective`."""
    ordered = sorted(campaigns, key=lambda c: order_key(config.seed, c["campaign_id"]))
    chosen: list[Mapping[str, Any]] = []
    for style, minimum in config.style_minimums:
        chosen += pick_diverse([c for c in ordered if c["style"] == style], minimum, chosen)
    chosen += pick_diverse(ordered, config.size - len(chosen), chosen)
    return chosen


def batches(campaign_ids: Sequence[str], first: Sequence[str], size: int, seed: str) -> list[list[str]]:
    """Batch 0 = `first` (the pilot, in its order); the rest in seeded order, cut into batches of about `size`
    (the remainder spread so no batch is much smaller)."""
    rest = sorted((c for c in campaign_ids if c not in set(first)), key=lambda c: order_key(seed, c))
    count = max(1, round(len(rest) / size)) if rest else 0
    cuts = [round(i * len(rest) / count) for i in range(count + 1)] if count else [0]
    return [list(first), *(rest[a:b] for a, b in zip(cuts, cuts[1:], strict=False))]


def unmapped_aggregate(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Unmapped terms by dimension: how often each (case-folded) phrase occurs and what it was mapped to."""
    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in records:
        for item in r.get("unmapped_terms", []):
            entry = out[item["dimension"]].setdefault(item["term"].strip().lower(), {"count": 0, "mapped_to": Counter()})
            entry["count"] += 1
            entry["mapped_to"][item["mapped_to"] or "none"] += 1
    return {d: {term: {"count": e["count"], "mapped_to": dict(e["mapped_to"].most_common())}
                for term, e in sorted(terms.items(), key=lambda kv: (-kv[1]["count"], kv[0]))}
            for d, terms in sorted(out.items())}


def summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per dimension: fill rate, value counts, mean confidence and the share of inferred evidence; plus
    outside_declared subcategories, conflicts, deal-type inferences and unmapped terms."""
    out: dict[str, Any] = {"campaigns": len(records)}
    for dimension in DIMENSIONS:
        values = [v for r in records if r[dimension] != NOT_STATED for v in r[dimension]]
        filled = sum(r[dimension] != NOT_STATED for r in records)
        confidences = [v["confidence"] for v in values]
        inferred = sum(v["evidence"].startswith(INFERRED) or v["evidence"] == DEAL_TYPE for v in values)
        out[dimension] = {
            "filled": filled, "fill_rate": round(filled / len(records), 3) if records else None,
            "values": len(values), "distribution": dict(Counter(v["id"] for v in values).most_common()),
            "mean_confidence": round(math.fsum(confidences) / len(confidences), 3) if confidences else None,
            "inferred_share": round(inferred / len(values), 3) if values else None}
    subcategories = [v for r in records if r["subcategories"] != NOT_STATED for v in r["subcategories"]]
    out["outside_declared"] = {"values": sum("outside_declared" in v.get("flags", []) for v in subcategories),
                               "campaigns": sum(any("outside_declared" in v.get("flags", []) for v in r["subcategories"])
                                                for r in records if r["subcategories"] != NOT_STATED)}
    out["commercial_from_deal_type_only"] = sum(
        r["commercial_intent"] != NOT_STATED and all(v["evidence"] == DEAL_TYPE for v in r["commercial_intent"])
        for r in records)
    out["conflicts"] = {"campaigns": sum(bool(r.get("conflicts")) for r in records),
                        "lines": sum(len(r.get("conflicts", [])) for r in records)}
    out["unmapped_terms"] = {"campaigns": sum(bool(r.get("unmapped_terms")) for r in records),
                             "items": sum(len(r.get("unmapped_terms", [])) for r in records),
                             "by_dimension": unmapped_aggregate(records)}
    return out


def strata(campaigns: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Counts by style, category and objective."""
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for key in ("style", "category", "objective"):
        out[key] = dict(Counter(c[key] for c in campaigns).most_common())
    return dict(out)
