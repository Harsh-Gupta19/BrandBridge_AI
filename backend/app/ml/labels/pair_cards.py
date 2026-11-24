"""Blind pair cards for the AI labels of train / validation (protocol ai-label-v1, AI_LABELLING.md).

Pure functions, no database: card ids, repeats, the serving queue, the build checks, the compact
blind view, batch validation, self-agreement and the frozen label document.

* Cards keep the exact pair set v2/v3 field names; pair_set v4-train / v4-val, card_version v4.
* eligibility_hint / failing_rules stay in the card file but are never shown by compact().
* Repeats (a seeded 10 %) are served later under a new card id; the mapping lives in the queue
  file, never in the card file.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROTOCOL = "ai-label-v1"
CARD_VERSION = "v4"
RUBRIC_VERSION = "pair-rubric-v1"
SEED = "pair-cards-v4"
REPEAT_SHARE = 0.10
MIN_REPEAT_GAP = 100  # a repeat comes at least this many cards after its original
PER_CAMPAIGN = 4
MAX_USE = 3
RATIONALE_MAX = 240
LEGACY_DEAL = "BARTER_PLUS_FEE"
SUPPORTED_DEALS = ("PAID", "AFFILIATE", "BARTER", "GIFTING")
HIDDEN = ("eligibility_hint", "failing_rules", "kept_from_v1", "campaign_id", "creator_id")


@dataclass(frozen=True)
class PairSet:
    name: str  # v4-train | v4-val
    split: str  # train | validation
    prefix: str  # t | v
    label_set: str  # pairs-v4-ai-train | pairs-v4-ai-val

    @property
    def stem(self) -> str:  # file names use v4_train / v4_val
        return self.name.replace("-", "_")


SETS = {
    "v4-train": PairSet("v4-train", "train", "t", "pairs-v4-ai-train"),
    "v4-val": PairSet("v4-val", "validation", "v", "pairs-v4-ai-val"),
}


class PairCardError(ValueError):
    pass


def pair_set(name: str) -> PairSet:
    if name not in SETS:
        raise PairCardError(f"unknown pair set {name!r}; use v4-train or v4-val")
    return SETS[name]


# ---- files ---------------------------------------------------------------------------------
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def dump(doc: Any) -> bytes:
    """The one serialisation every file uses (stable bytes, so the SHA-256 is reproducible)."""
    return (json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=False) + "\n").encode()


def update_sha256sums(sums_path: Path, entries: Mapping[str, str]) -> None:
    """Replace or add `<sha>  <file name>` lines; other lines are kept."""
    lines = {}
    if sums_path.exists():
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                sha, _, name = line.partition("  ")
                lines[name.strip()] = sha.strip()
    lines.update(entries)
    sums_path.write_text(
        "".join(f"{sha}  {name}\n" for name, sha in sorted(lines.items())), encoding="utf-8"
    )


# ---- ids, repeats, queue -------------------------------------------------------------------
def _rng(*parts: str) -> random.Random:
    return random.Random(sha256_bytes("|".join(parts).encode()))


def card_id(prefix: str, n: int) -> str:
    return f"{prefix}{n:04d}"


def order_pairs(pairs: Sequence[tuple[str, str]], ps: PairSet, seed: str = SEED) -> list[tuple[str, str]]:
    """A seeded shuffle, so a campaign's four cards are not next to each other (no group order)."""
    ordered = sorted(set(pairs))
    if len(ordered) != len(pairs):
        raise PairCardError("the plan lists the same pair twice")
    _rng(seed, ps.name, "order").shuffle(ordered)
    return ordered


def pick_repeats(ids: Sequence[str], ps: PairSet, seed: str = SEED,
                 share: float = REPEAT_SHARE) -> dict[str, str]:
    """{repeat card id: original card id}; repeat ids continue the numbering."""
    n = math.ceil(len(ids) * share) if ids else 0
    chosen = sorted(_rng(seed, ps.name, "repeats").sample(list(ids), n))
    start = len(ids) + 1
    return {card_id(ps.prefix, start + i): orig for i, orig in enumerate(chosen)}


def build_queue(ids: Sequence[str], repeats: Mapping[str, str], ps: PairSet, seed: str = SEED,
                gap: int = MIN_REPEAT_GAP) -> list[str]:
    """Originals in id order; each repeat inserted at a seeded place at least `gap` cards later."""
    queue = list(ids)
    rng = _rng(seed, ps.name, "queue")
    for rep in sorted(repeats):
        at = queue.index(repeats[rep])
        low = min(at + 1 + gap, len(queue))
        queue.insert(rng.randint(low, len(queue)), rep)
    return queue


# ---- checks --------------------------------------------------------------------------------
def checks(cards: Sequence[Mapping[str, Any]], ps: PairSet, campaign_split: Mapping[str, str | None],
           held_out: Iterable[str], labelled: set[tuple[str, str]],
           per_campaign: int = PER_CAMPAIGN, max_use: int = MAX_USE) -> dict[str, list[str]]:
    """Each check -> the offending ids (an empty list passes)."""
    held = {str(x) for x in held_out}
    per_camp = Counter(c["campaign_id"] for c in cards)
    per_creator = Counter(c["creator_id"] for c in cards)
    out: dict[str, list[str]] = {
        "campaign_not_in_split": sorted(
            {c["campaign_id"] for c in cards if campaign_split.get(c["campaign_id"]) != ps.split}
        ),
        "held_out_creator": sorted({c["creator_id"] for c in cards if c["creator_id"] in held}),
        "not_4_per_campaign": sorted(k for k, n in per_camp.items() if n != per_campaign),
        "creator_used_over_3": sorted(k for k, n in per_creator.items() if n > max_use),
        "already_labelled_pair": sorted(
            c["id"] for c in cards if (c["campaign_id"], c["creator_id"]) in labelled
        ),
        "deal_type_missing_or_legacy": sorted(
            c["id"] for c in cards if c["campaign"].get("compensation") not in SUPPORTED_DEALS
        ),
        "creator_legacy_deal": sorted(
            c["id"] for c in cards if LEGACY_DEAL in (c["creator"].get("preferred_models") or [])
        ),
    }
    return out


def checks_passed(result: Mapping[str, list[str]]) -> bool:
    return not any(result.values())


# ---- blind compact view --------------------------------------------------------------------
def _n(x: Any) -> str:
    if x is None:
        return "-"
    if isinstance(x, float) and not x.is_integer():
        return f"{x:,.2f}"
    return f"{int(x):,}"


def _pct(x: Any) -> str:
    return "-" if x is None else f"{float(x) * 100:.1f}%"


def _list(xs: Any) -> str:
    return ", ".join(str(x) for x in xs) if xs else "-"


def _one_line(text: Any) -> str:
    return " / ".join(p.strip() for p in str(text or "").splitlines() if p.strip()) or "-"


def compact(cid: str, card: Mapping[str, Any]) -> str:
    """The card as the rater sees it: no hidden fields, no ids, no creator name, no account handle
    fields (free text such as bio or topics is shown as stored)."""
    c, k = card["campaign"], card["creator"]
    age = c.get("age") or []
    lines = [
        f"=== {cid}",
        f"CAMPAIGN {c.get('title')!r} · brand {c.get('brand')} · vertical {c.get('vertical')} · "
        f"objective {c.get('objective')} · {c.get('status')}",
        f"  deal {c.get('compensation')} · tier {c.get('tier')} · platforms {_list(c.get('platforms'))}"
        f" · content {_list(c.get('content_types'))} · categories {_list(c.get('creator_categories'))}",
        f"  languages {_list(c.get('languages'))} · geographies {_list(c.get('geographies'))} · "
        f"min followers {_n(c.get('min_followers'))} · max rate ₹{_n(c.get('max_rate_inr'))} · "
        f"budget ₹{_n(c.get('budget'))}",
        f"  audience age {'–'.join(str(a) for a in age) if age else '-'} · gender {c.get('gender')}"
        f" · product {c.get('product') or '-'}",
        f"  constraints: {_list(c.get('constraints'))}",
        f"  brief: {_one_line(c.get('brief'))}",
        f"CREATOR {k.get('headline') or '-'} · categories {_list(k.get('categories'))} · "
        f"languages {_list(k.get('languages'))} · country {k.get('country')} · city {k.get('city') or '-'}"
        f" · reach band {k.get('reach_band')}",
        f"  topics: {_list(k.get('topics'))}",
    ]
    ig, yt = k.get("instagram"), k.get("youtube")
    if ig:
        lines.append(
            f"  instagram {_n(ig.get('followers'))} followers · ER {_pct(ig.get('engagement_rate'))}"
            f" · avg likes {_n(ig.get('avg_likes'))} · {_n(ig.get('posts_30d'))} posts/30d · "
            f"{'real account' if ig.get('real') else 'synthetic account'}"
        )
    if yt:
        lines.append(
            f"  youtube {_n(yt.get('subscribers'))} subscribers · avg views {_n(yt.get('avg_views'))}"
            f" · ER {_pct(yt.get('engagement_rate'))} · {_n(yt.get('uploads_30d'))} uploads/30d · "
            f"{_n(yt.get('video_count'))} videos"
        )
    rates = k.get("rates") or {}
    lines += [
        "  rates: " + (" · ".join(f"{t} ₹{_n(v)}" for t, v in sorted(rates.items())) or "-"),
        f"  accepts: {_list(k.get('accepted_categories'))}",
        f"  excludes: {_list(k.get('excluded_categories'))}",
        f"  min rate ₹{_n(k.get('min_rate_inr'))} · deals {_list(k.get('preferred_models'))} · "
        f"max {_n(k.get('max_campaigns_month'))} campaigns/month",
        f"  bio: {_one_line(k.get('bio'))}",
        f"  values: {_one_line(k.get('values_statement'))}",
    ]
    return "\n".join(lines)


# ---- batches -------------------------------------------------------------------------------
_HANDLE = re.compile(r"(?<![\w.])@\w")
_URL = re.compile(r"https?://|www\.|\b[\w-]+\.(com|in|org|net|io|co)\b", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
BATCH_KEYS = {"card_id", "brand_rating", "creator_rating", "unsure", "rationale"}


def _score_ok(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 3


def validate_batch(items: Any, batch: Sequence[str], rated: set[str]) -> list[str]:
    """Every reason the batch file is refused (empty: accepted). All or nothing."""
    if not isinstance(items, list) or not items:
        return ["the batch file must be a non-empty JSON list"]
    errors, seen, current = [], set(), set(batch)
    for i, it in enumerate(items):
        where = f"item {i}"
        if not isinstance(it, dict):
            errors.append(f"{where}: not an object")
            continue
        cid = it.get("card_id")
        where = f"{cid or where}"
        extra = set(it) - BATCH_KEYS
        if extra:
            errors.append(f"{where}: unknown fields {sorted(extra)}")
        if cid not in current:
            errors.append(f"{where}: not in the current batch")
        elif cid in rated:
            errors.append(f"{where}: already rated")
        if cid in seen:
            errors.append(f"{where}: twice in this file")
        seen.add(cid)
        for side in ("brand_rating", "creator_rating"):
            if not _score_ok(it.get(side)):
                errors.append(f"{where}: {side} must be an integer 0-3")
        if "unsure" in it and not isinstance(it["unsure"], bool):
            errors.append(f"{where}: unsure must be true or false")
        why = it.get("rationale")
        if not isinstance(why, str) or not why.strip():
            errors.append(f"{where}: rationale missing")
        else:
            if len(why) > RATIONALE_MAX:
                errors.append(f"{where}: rationale longer than {RATIONALE_MAX} characters")
            if _EMAIL.search(why):
                errors.append(f"{where}: rationale contains an email address")
            elif _HANDLE.search(why):
                errors.append(f"{where}: rationale contains an @handle")
            if _URL.search(why):
                errors.append(f"{where}: rationale contains a URL")
    return errors


# ---- agreement -----------------------------------------------------------------------------
def _mutual(r: Mapping[str, Any]) -> bool:
    return r["brand_rating"] >= 2 and r["creator_rating"] >= 2


def agreement(ratings: Mapping[str, Mapping[str, Any]], repeats: Mapping[str, str]) -> dict[str, Any]:
    """Self-agreement on the repeats that have both ratings, plus the label distribution."""
    both = [(ratings[o], ratings[r]) for r, o in sorted(repeats.items()) if r in ratings and o in ratings]
    n = len(both)

    def share(hits: int) -> float | None:
        return round(hits / n, 3) if n else None

    out: dict[str, Any] = {"repeats_rated": n, "repeats_total": len(repeats)}
    for side in ("brand_rating", "creator_rating"):
        out[side] = {
            "exact": share(sum(a[side] == b[side] for a, b in both)),
            "within_1": share(sum(abs(a[side] - b[side]) <= 1 for a, b in both)),
        }
    out["mutually_relevant"] = share(sum(_mutual(a) == _mutual(b) for a, b in both))
    within = [out[s]["within_1"] for s in ("brand_rating", "creator_rating")]
    out["within_1_min"] = min(within) if n else None
    out["within_1_below_90"] = bool(n) and min(within) < 0.9
    originals = [r for cid, r in ratings.items() if cid not in repeats]
    out["labels"] = {
        "rated": len(originals),
        "brand_rating": dict(sorted(Counter(r["brand_rating"] for r in originals).items())),
        "creator_rating": dict(sorted(Counter(r["creator_rating"] for r in originals).items())),
        "mutually_relevant": sum(_mutual(r) for r in originals),
        "unsure": sum(bool(r.get("unsure")) for r in originals),
    }
    return out


# ---- freeze --------------------------------------------------------------------------------
RATER_PREFIX = "claude-code:"


def check_rater_id(rater_id: str) -> None:
    if not rater_id.startswith(RATER_PREFIX) or len(rater_id) <= len(RATER_PREFIX):
        raise PairCardError(f"rater id must be {RATER_PREFIX}<model id>")
    if len(rater_id) > 40:
        raise PairCardError("rater id longer than 40 characters (pair_labels.rater_id)")


def frozen_labels(cards: Mapping[str, Mapping[str, Any]], ratings: Mapping[str, Mapping[str, Any]],
                  repeats: Mapping[str, str]) -> list[dict[str, Any]]:
    """One label per pair: the original card's rating; repeats only feed the agreement report."""
    out = []
    for cid in sorted(cards):
        r, c = ratings[cid], cards[cid]
        out.append(
            {
                "card_id": cid,
                "campaign_id": c["campaign_id"],
                "creator_id": c["creator_id"],
                "brand_rating": r["brand_rating"],
                "creator_rating": r["creator_rating"],
                "unsure": bool(r.get("unsure")),
                "rationale": r["rationale"],
                "rated_at": r["rated_at"],
            }
        )
    return out
