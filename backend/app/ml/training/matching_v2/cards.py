"""Content-aware pair cards (plan spec section 8, circularity guard). Pure.

Campaign card = the raw brief (the stored brief when there is no raw brief) + the confirmed logistics, as the v1 card
shows them (`app.repositories.pair_card_repo.PairCardRepository.campaigns`). Creator card = the v1 card's profile
fields (`PairCardRepository.creators`) + the creator's 6 most recent captions chosen by date only, each with its
platform and format word. Every field is read through a whitelist, so a model output, a derived field, a score or an
arm that reaches the facts can never reach a card. No ids, names or handles are shown.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

RECENT_POSTS = 6
CAPTION_MAX = 280
CAMPAIGN_KEYS = ("title", "brand", "vertical", "objective", "compensation", "tier", "platforms", "content_types",
                 "creator_categories", "languages", "geographies", "min_followers", "max_rate_inr", "budget", "age",
                 "gender", "product", "constraints", "raw_brief", "brief")
CREATOR_KEYS = ("headline", "categories", "languages", "topics", "country", "city", "reach_band", "instagram",
                "youtube", "rates", "accepted_categories", "excluded_categories", "min_rate_inr", "preferred_models",
                "max_campaigns_month", "bio", "values_statement")
INSTAGRAM_KEYS = ("followers", "engagement_rate", "avg_likes", "posts_30d")
YOUTUBE_KEYS = ("subscribers", "avg_views", "engagement_rate", "uploads_30d", "video_count")
POST_KEYS = ("caption", "platform", "format", "published_at", "post_id")


def pick(facts: Mapping[str, Any] | None, keys: Sequence[str]) -> dict[str, Any]:
    """Only the whitelisted keys of a facts dict."""
    return {k: facts[k] for k in keys if facts and k in facts}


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


def _one_line(text: Any, limit: int | None = None) -> str:
    out = " / ".join(p.strip() for p in str(text or "").splitlines() if p.strip()) or "-"
    if limit and len(out) > limit:
        out = out[: limit - 1].rstrip() + "…"
    return out


def recent_posts(posts: Sequence[Mapping[str, Any]], n: int = RECENT_POSTS) -> list[dict[str, Any]]:
    """The n most recent posts by date only (newest first; ties by post id); posts without a date or caption come
    last / are skipped."""
    usable = [pick(p, POST_KEYS) for p in posts if str(p.get("caption") or "").strip()]
    dated = [p for p in usable if isinstance(p.get("published_at"), datetime)]
    undated = sorted((p for p in usable if not isinstance(p.get("published_at"), datetime)),
                     key=lambda p: str(p.get("post_id")))
    dated.sort(key=lambda p: (p["published_at"], str(p.get("post_id"))), reverse=True)
    return (dated + undated)[:n]


def campaign_card(facts: Mapping[str, Any]) -> str:
    c = pick(facts, CAMPAIGN_KEYS)
    age = c.get("age") or []
    brief = c.get("raw_brief") or c.get("brief")
    return "\n".join([
        f"{c.get('title') or '-'} · brand {c.get('brand') or '-'} · vertical {c.get('vertical') or '-'} · "
        f"objective {c.get('objective') or '-'}",
        f"deal {c.get('compensation') or '-'} · tier {c.get('tier') or '-'} · platforms {_list(c.get('platforms'))} · "
        f"content {_list(c.get('content_types'))}",
        f"categories {_list(c.get('creator_categories'))} · languages {_list(c.get('languages'))} · "
        f"geographies {_list(c.get('geographies'))}",
        f"min followers {_n(c.get('min_followers'))} · max rate ₹{_n(c.get('max_rate_inr'))} · "
        f"budget ₹{_n(c.get('budget'))}",
        f"audience age {'–'.join(str(a) for a in age) if age else '-'} · gender {c.get('gender') or '-'} · "
        f"product {c.get('product') or '-'}",
        f"constraints: {_list(c.get('constraints'))}",
        "",
        "Brief:",
        str(brief or "-").strip(),
    ])


def creator_card(facts: Mapping[str, Any], posts: Sequence[Mapping[str, Any]]) -> str:
    k = pick(facts, CREATOR_KEYS)
    lines = [
        f"{k.get('headline') or '-'}",
        f"categories {_list(k.get('categories'))} · languages {_list(k.get('languages'))} · "
        f"country {k.get('country') or '-'} · city {k.get('city') or '-'} · reach band {k.get('reach_band') or '-'}",
        f"topics: {_list(k.get('topics'))}",
    ]
    ig, yt = pick(k.get("instagram"), INSTAGRAM_KEYS), pick(k.get("youtube"), YOUTUBE_KEYS)
    if ig:
        lines.append(f"instagram {_n(ig.get('followers'))} followers · ER {_pct(ig.get('engagement_rate'))} · "
                     f"avg likes {_n(ig.get('avg_likes'))} · {_n(ig.get('posts_30d'))} posts/30d")
    if yt:
        lines.append(f"youtube {_n(yt.get('subscribers'))} subscribers · avg views {_n(yt.get('avg_views'))} · "
                     f"ER {_pct(yt.get('engagement_rate'))} · {_n(yt.get('uploads_30d'))} uploads/30d · "
                     f"{_n(yt.get('video_count'))} videos")
    rates = k.get("rates") or {}
    lines += [
        "rates: " + (" · ".join(f"{t} ₹{_n(v)}" for t, v in sorted(rates.items())) or "-"),
        f"accepts: {_list(k.get('accepted_categories'))}",
        f"excludes: {_list(k.get('excluded_categories'))}",
        f"min rate ₹{_n(k.get('min_rate_inr'))} · deals {_list(k.get('preferred_models'))} · "
        f"max {_n(k.get('max_campaigns_month'))} campaigns/month",
        f"bio: {_one_line(k.get('bio'))}",
        f"values: {_one_line(k.get('values_statement'))}",
        "",
        f"{RECENT_POSTS} most recent posts:",
    ]
    recent = recent_posts(posts)
    for p in recent:
        lines.append(f"- [{str(p.get('platform') or '-').lower()} {str(p.get('format') or 'post').lower()}] "
                     f"{_one_line(p.get('caption'), CAPTION_MAX)}")
    if not recent:
        lines.append("- none")
    return "\n".join(lines)


POSTS_HEADER = f"\n\n{RECENT_POSTS} most recent posts:"


def without_posts(c: Mapping[str, str]) -> dict[str, str]:
    """A v1-style card for the RQ2 control (N11): the same card with the creator's recent-posts section removed."""
    creator = c["creator"]
    at = creator.find(POSTS_HEADER)
    if at < 0:
        raise ValueError("the card has no recent-posts section")
    return {"campaign": c["campaign"], "creator": creator[:at]}


def card(campaign: Mapping[str, Any], creator: Mapping[str, Any], posts: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The pair card as the judge and the rater see it: {campaign, creator} texts."""
    return {"campaign": campaign_card(campaign), "creator": creator_card(creator, posts)}


def judge_text(card_id: str, c: Mapping[str, str]) -> str:
    """One card in the judge's batch file."""
    return f"=== {card_id}\nCAMPAIGN\n{c['campaign']}\n\nCREATOR\n{c['creator']}\n"
