"""Small text features shared by the A parts and the rules (ported unchanged)."""

from __future__ import annotations

import regex

SCRIPTS = {
    "devanagari": r"\p{Devanagari}",
    "latin": r"\p{Latin}",
    "other_indic": r"[\p{Bengali}\p{Gurmukhi}\p{Gujarati}\p{Oriya}\p{Tamil}\p{Telugu}\p{Kannada}\p{Malayalam}]",
}
_SCRIPT_RE = {k: regex.compile(v) for k, v in SCRIPTS.items()}
_LETTER = regex.compile(r"\p{L}")
_WORD = regex.compile(r"[a-z]{2,}")

# A's structured columns (category / commercial intent), in the trained order.
STRUCTURED = [
    "n_hashtags", "n_hashtags_disclosure", "n_hashtags_generic", "n_hashtags_content",
    "mention_count", "n_links", "n_links_marketplace", "n_links_affiliate", "n_links_social",
    "n_links_video", "n_links_payment_booking", "n_links_course_shop", "n_links_news_blog",
    "n_links_shortener", "n_links_other", "affiliate_flag", "disclosure_present",
    "coupon_present", "body_tokens", "chars_body", "script_devanagari", "script_latin",
    "script_other_indic",
]


def script_shares(text: str) -> tuple[float, float, float]:
    """Shares of letters in Devanagari, Latin and the other Indic scripts."""
    letters = len(_LETTER.findall(text)) or 1
    return tuple(len(_SCRIPT_RE[k].findall(text)) / letters for k in SCRIPTS)


def romanised_hindi_ratio(text: str, lexicon) -> float:
    toks = _WORD.findall((text or "").lower())
    return sum(t in lexicon for t in toks) / len(toks) if toks else 0.0
