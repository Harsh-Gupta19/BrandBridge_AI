"""Deal models: remove the legacy BARTER_PLUS_FEE and give every campaign a supported deal type.

Supported deal models are exactly CollaborationType: PAID, AFFILIATE, BARTER, GIFTING.
``BARTER_PLUS_FEE`` ("product + a fee") came from the synthetic commercial-data generator, which
added it at random by creator size; it is not supported and is never stored again. Rule set
``deal-model-remap-v1`` (pure functions, no database):

Creators (``creator_preferences.preferred_models`` containing BARTER_PLUS_FEE). PAID is kept (it
covers the fee); BARTER_PLUS_FEE becomes one model, from the creator's own posts, first match wins:

* AFFILIATE: >= 3 posts and >= 2 % of posts with a discount / promo code or an affiliate link;
* GIFTING:   >= 2 gifted / PR-package posts, or reach < 10,000 with no sponsored post;
* BARTER:    everyone else (product for agreed content).

Campaigns (``campaign_requirements.collaboration_model``, 0018, filled only where NULL):

* a supported deal type in the campaign pipeline's sources -> kept;
* BARTER_PLUS_FEE in the sources -> AFFILIATE (commission, promo code, or a code / per-sale /
  tracked-link brief), else GIFTING (gifting words), else BARTER;
* no source (deal type unknown) -> from the brief and budget: AFFILIATE (commission, per-sale or
  tracked-link words), else GIFTING (gifting words), else BARTER (barter / no-fee words), else -
  with no budget and no rate - a seeded synthetic GIFTING (35 %) or BARTER (65 %), else
  PAID (a budget or a rate is stated; switch off with ``unknown_may_be_paid=False`` -> BARTER).

Opt-in ``deal-model-remap-v1-supabase-parity`` (``supabase_parity=True`` in ``assign_creator``):
The Supabase bulk remap assigned AFFILIATE vs BARTER by md5(creator_id) fraction >= 0.495 (inferred; any cut-off between 0.49481 and 0.49596 fits) and never assigned GIFTING. Do not re-run the remap against production.
The default is still the v1 evidence rule above, with or without a ``creator_id``.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any
from uuid import UUID

RULES_VERSION = "deal-model-remap-v1"
SUPABASE_PARITY_VERSION = "deal-model-remap-v1-supabase-parity"
# Inferred: any cut-off in (0.49481, 0.49596] reproduces all 820 live Supabase values.
SUPABASE_AFFILIATE_FROM = 0.495
SUPPORTED = ("PAID", "BARTER", "AFFILIATE", "GIFTING")
LEGACY = "BARTER_PLUS_FEE"


@dataclass(frozen=True)
class Thresholds:
    affiliate_posts: int = 3
    affiliate_share: float = 0.02
    gifting_posts: int = 2
    nano_reach: int = 10_000
    unknown_may_be_paid: bool = True
    gifting_share_no_budget: float = 0.35  # synthetic GIFTING share for unpaid, unknown campaigns
    seed: str = "deal-model-remap-v1"


_I = re.IGNORECASE
# Posts
AFFILIATE_POST = re.compile(
    r"use (my )?code|coupon code|discount code|promo code|\d+\s?% off|amzn\.to|amzn\.in/d/|fkrt\.it"
    r"|fktr\.in|myntr\.it|ajiio\.in|wishlink|bitli\.in|\baffiliate\b|\bcommission\b"
    r"|link in (my )?bio to (shop|buy|order)",
    _I,
)
CODE = re.compile(r"\b(?i:code)\s*[:\-]?\s*[A-Z0-9]{4,}\b")  # the code itself is upper-case
GIFTING_POST = re.compile(
    r"#gifted|gifted by|\bgifted\b|pr package|#prpackage|pr haul|#pr\b|sent (me|us) (this|these)"
    r"|thank(s| you).{0,30} for sending",
    _I,
)
SPONSORED_POST = re.compile(r"#ad\b|#sponsored|paid partnership", _I)
# Briefs
AFFILIATE_BRIEF = re.compile(
    r"commission|per (sale|order)|(each|every) (sale|order)|\bearn \d+ ?%|track(ed|ing) links?"
    r"|\butm\b|unique (link|code)",
    _I,
)
GIFTING_BRIEF = re.compile(
    r"\bgift(ed|ing)?\b|pr (kit|package|box)|no (posting )?obligation|posting is optional"
    r"|optional post",
    _I,
)
BARTER_BRIEF = re.compile(
    r"\bbarter\b|no fee|without (a )?fee|\bunpaid\b|product[- ]only|in exchange for (the )?product"
    r"|product in exchange",
    _I,
)


# ---------------------------------------------------------------- creators
@dataclass
class CreatorEvidence:
    posts: int = 0
    affiliate_posts: int = 0
    gifting_posts: int = 0
    sponsored_posts: int = 0
    reach: int = 0

    def add_post(self, caption: str | None, sponsored_flag: bool, brand_entity: str | None) -> None:
        text = caption or ""
        self.posts += 1
        if AFFILIATE_POST.search(text) or CODE.search(text):
            self.affiliate_posts += 1
        if GIFTING_POST.search(text):
            self.gifting_posts += 1
        if sponsored_flag or brand_entity or SPONSORED_POST.search(text):
            self.sponsored_posts += 1


def rules_version(supabase_parity: bool = False) -> str:
    return SUPABASE_PARITY_VERSION if supabase_parity else RULES_VERSION


def hash_bucket(creator_id: str | UUID) -> float:
    """The creator's place in [0, 1): first 8 hex digits of md5(creator id) over 2**32."""
    return int(hashlib.md5(str(creator_id).lower().encode()).hexdigest()[:8], 16) / 2**32


def assign_creator(ev: CreatorEvidence, t: Thresholds | None = None,
                   creator_id: str | UUID | None = None, *,
                   supabase_parity: bool = False) -> tuple[str, str]:
    """The v1 evidence rules. ``creator_id`` is used only with ``supabase_parity=True``, which
    reproduces the Supabase bulk remap instead. The Supabase bulk remap assigned AFFILIATE vs BARTER by md5(creator_id) fraction >= 0.495 (inferred; any cut-off between 0.49481 and 0.49596 fits) and never assigned GIFTING. Do not re-run the remap against production."""
    t = t or Thresholds()
    if supabase_parity:
        if creator_id is None:
            raise ValueError("supabase_parity needs the creator_id")
        bucket = hash_bucket(creator_id)
        if bucket >= SUPABASE_AFFILIATE_FROM:
            return "AFFILIATE", f"id hash {bucket:.4f} >= {SUPABASE_AFFILIATE_FROM} (Supabase parity)"
        return "BARTER", f"id hash {bucket:.4f} < {SUPABASE_AFFILIATE_FROM} (Supabase parity)"
    share = ev.affiliate_posts / ev.posts if ev.posts else 0.0
    if ev.affiliate_posts >= t.affiliate_posts and share >= t.affiliate_share:
        return "AFFILIATE", f"{ev.affiliate_posts} code/affiliate posts ({share:.1%})"
    if ev.gifting_posts >= t.gifting_posts:
        return "GIFTING", f"{ev.gifting_posts} gifted/PR posts"
    if ev.reach < t.nano_reach and ev.sponsored_posts == 0:
        return "GIFTING", f"reach {ev.reach} < {t.nano_reach} and no sponsored post"
    return "BARTER", "default: product for agreed content"


def remap_models(models: Sequence[str], assigned: str) -> list[str]:
    """Drop BARTER_PLUS_FEE, add the assigned model, keep PAID (add it if missing)."""
    keep = {m for m in models if m in SUPPORTED} | {assigned, "PAID"}
    return [m for m in SUPPORTED if m in keep]


# ---------------------------------------------------------------- campaigns
@dataclass
class CampaignFacts:
    source_deal: str | None = None  # compensation_type from the campaign pipeline sources
    commission_pct: float | None = None
    promo_code: bool = False
    brief: str | None = None
    budget_min: float | None = None
    budget_max: float | None = None
    max_rate_inr: float | None = None
    campaign_id: str = ""


def _draw(seed: str, key: str) -> float:
    """A deterministic number in [0, 1) for this key (seeded synthetic choice)."""
    return int(hashlib.sha256(f"{seed}|{key}".encode()).hexdigest()[:12], 16) / 16**12


def infer_campaign(f: CampaignFacts, t: Thresholds | None = None) -> tuple[str, str]:
    """The deal type from the brief and budget only (for campaigns with no source)."""
    t = t or Thresholds()
    b = f.brief or ""
    if AFFILIATE_BRIEF.search(b):
        return "AFFILIATE", "brief: commission / per-sale / tracked links"
    if GIFTING_BRIEF.search(b):
        return "GIFTING", "brief: gifting"
    if BARTER_BRIEF.search(b):
        return "BARTER", "brief: barter / no fee"
    if f.budget_min is None and f.budget_max is None and f.max_rate_inr is None:
        if _draw(t.seed, f.campaign_id) < t.gifting_share_no_budget:
            return "GIFTING", "no budget and no rate: synthetic GIFTING (seeded)"
        return "BARTER", "no budget and no rate: synthetic BARTER (seeded)"
    if t.unknown_may_be_paid:
        return "PAID", "a budget or a rate is stated"
    return "BARTER", "budget stated, PAID not allowed for unknown deals"


def assign_campaign(f: CampaignFacts, t: Thresholds | None = None) -> tuple[str, str, str]:
    """(model, origin, reason); origin is 'source', 'remap' or 'inferred'."""
    t = t or Thresholds()
    if f.source_deal in SUPPORTED:
        return f.source_deal, "source", "campaign pipeline deal type"
    if f.source_deal == LEGACY:
        b = f.brief or ""
        if f.commission_pct or f.promo_code or AFFILIATE_BRIEF.search(b) or CODE.search(b):
            return "AFFILIATE", "remap", "BARTER_PLUS_FEE with commission / promo code"
        if GIFTING_BRIEF.search(b):
            return "GIFTING", "remap", "BARTER_PLUS_FEE with gifting brief"
        return "BARTER", "remap", "BARTER_PLUS_FEE: product for agreed content"
    model, reason = infer_campaign(f, t)
    return model, "inferred", reason


# ---------------------------------------------------------------- reports
def creator_sensitivity(
    evidence: Iterable[CreatorEvidence], base: Thresholds | None = None
) -> dict[str, dict[str, int]]:
    base = base or Thresholds()
    evidence = list(evidence)
    variants = {
        "base": base,
        "affiliate_posts-1": replace(base, affiliate_posts=max(1, base.affiliate_posts - 1)),
        "affiliate_posts+1": replace(base, affiliate_posts=base.affiliate_posts + 1),
        "affiliate_share 1%": replace(base, affiliate_share=0.01),
        "affiliate_share 3%": replace(base, affiliate_share=0.03),
        "gifting_posts-1": replace(base, gifting_posts=max(1, base.gifting_posts - 1)),
        "gifting_posts+1": replace(base, gifting_posts=base.gifting_posts + 1),
        "nano 5k": replace(base, nano_reach=5_000),
        "nano 20k": replace(base, nano_reach=20_000),
    }
    return {
        name: dict(Counter(assign_creator(ev, t)[0] for ev in evidence))
        for name, t in variants.items()
    }


def inference_agreement(
    known: Iterable[CampaignFacts], t: Thresholds | None = None
) -> dict[str, Any]:
    """How often the brief-only inference agrees with a known supported deal type."""
    t = t or Thresholds()
    table: Counter = Counter()
    for f in known:
        if f.source_deal in SUPPORTED:
            table[(f.source_deal, infer_campaign(f, t)[0])] += 1
    total = sum(table.values())
    agree = sum(n for (a, b), n in table.items() if a == b)
    return {
        "campaigns": total,
        "agree": agree,
        "agreement": round(agree / total, 3) if total else None,
        "known_vs_inferred": {f"{a}->{b}": n for (a, b), n in sorted(table.items())},
    }


def thresholds_dict(t: Thresholds) -> dict[str, Any]:
    return asdict(t)


def source_index(doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """campaign_id -> _meta, from reference/campaign_deal_sources.json (or a pipeline file)."""
    items = doc["campaigns"] if isinstance(doc, Mapping) else doc
    return {str(x["campaign"]["id"]): (x.get("_meta") or {}) for x in items if "campaign" in x}
