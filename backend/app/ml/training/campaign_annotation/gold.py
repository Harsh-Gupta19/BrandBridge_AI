"""The gold brief sample for Matching v2 (RQ1, RQ5; plan spec section 9). Pure.

50 campaigns, seeded, stratified by split and brief style as evenly as the strata allow. Styles from the brief
(no generation style is stored): hinglish and minimal as `pilot.brief_style` reads them; formal = a letter-style
brief (a "Subject:" line or "Dear BrandBridge"); everything else bullets / casual. Campaigns whose annotations the
gold annotator has seen are excluded (blindness rule); the caller passes them in.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.campaign_annotation import pilot as pl
from app.ml.training.campaign_annotation.config import GoldConfig, PilotConfig

LETTER = re.compile(r"^\s*Subject:|\bDear BrandBridge\b", re.I)


def gold_style(brief: str, config: PilotConfig) -> str:
    """formal, bullets_casual, hinglish or minimal."""
    style = pl.brief_style(brief, config)
    if style in ("hinglish", "minimal"):
        return style
    return "formal" if LETTER.search(brief) else "bullets_casual"


def quotas(available: Mapping[str, int], total: int, styles: Sequence[str]) -> dict[str, int]:
    """An even split of `total` over `styles`, capped by what each style has; a shortfall goes to the styles with
    the most campaigns left (ties in `styles` order)."""
    out = {s: 0 for s in styles}
    left = min(total, sum(available.get(s, 0) for s in styles))
    while left:
        open_ = [s for s in styles if out[s] < available.get(s, 0)]
        least = min(out[s] for s in open_)
        pick = max((s for s in open_ if out[s] == least), key=lambda s: (available.get(s, 0) - out[s], -styles.index(s)))
        out[pick] += 1
        left -= 1
    return out


def draw(campaigns: Sequence[Mapping[str, Any]], config: GoldConfig, exclude: set[str]) -> list[Mapping[str, Any]]:
    """The gold sample. `campaigns` items need campaign_id, split and style; candidates are those not excluded."""
    out: list[Mapping[str, Any]] = []
    for split, total in config.size_by_split:
        pool = sorted((c for c in campaigns if c["split"] == split and c["campaign_id"] not in exclude),
                      key=lambda c: pl.order_key(config.seed, c["campaign_id"]))
        counts = {s: sum(c["style"] == s for c in pool) for s in config.styles}
        for style, n in quotas(counts, total, config.styles).items():
            out += [c for c in pool if c["style"] == style][:n]
    return out
