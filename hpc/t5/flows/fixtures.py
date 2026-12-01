"""Synthetic, team-written fixtures for the flow harness. No real people, brands or contacts.

- CAMPAIGN_BRIEFS: 5 briefs for flow A, each run by one existing pinned brand (picked by
  ``pinned_brands``: owners of the pinned live campaigns, ml_split not 'test', smallest
  sha256(id)).
- NEW_BRANDS: 5 fictional brands for flow C, each with a short guideline text that the harness
  renders to a one-page PDF (``guideline_pdf``).
- NEW_CREATORS: 5 fictional creator identities for flow B. Their recorded posts are copied, in
  the harness, from synthetic backlog creators (``synthetic_sources``: data_provenance SYNTHETIC,
  UUIDv5, ml_split not 'test', YouTube posts >= 10, smallest sha256(id)). Nothing is printed.

Contact details use the reserved .invalid domain. Every query here returns ids or aggregate
values only; the harness never prints post text.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

AS_OF_START = 7     # campaign starts as_of + 7 days
AS_OF_END = 64      # and ends as_of + 64 days

CAMPAIGN_BRIEFS: list[dict[str, Any]] = [
    {
        "title": "Monsoon kitchen staples",
        "brief": ("We are launching a small range of cold-pressed cooking oils and want home cooks "
                  "on YouTube to make one everyday regional recipe with them. Show the full "
                  "cooking process, talk honestly about taste and smoke point, and keep it "
                  "family friendly. Hindi or English is fine."),
        "platforms": ["YOUTUBE"], "deliverables": [("YOUTUBE_VIDEO", 1)],
        "objective": "LAUNCH", "categories": ["food_and_cooking"], "languages": ["en", "hi"],
        "budget": (15000, 60000), "max_rate": 40000,
    },
    {
        "title": "Desk setup refresh",
        "brief": ("Our foldable laptop stand and cable organiser kit helps students and remote "
                  "workers tidy a small desk. We want short honest reviews on YouTube Shorts and "
                  "Instagram Reels that show a before and after of a real desk, with clear "
                  "mention of the price band and who it suits."),
        "platforms": ["YOUTUBE", "INSTAGRAM"],
        "deliverables": [("YOUTUBE_SHORT", 1), ("INSTAGRAM_REEL", 1)],
        "objective": "SALES", "categories": ["tech_and_gadgets"], "languages": ["en"],
        "budget": (8000, 30000), "max_rate": 20000,
    },
    {
        "title": "Gentle skincare for humid days",
        "brief": ("A fragrance-free gel moisturiser made for humid weather. We are looking for "
                  "creators who talk about simple skincare routines for oily or combination "
                  "skin. One Instagram Reel and two Stories showing a morning routine; no "
                  "medical claims, and patch testing should be mentioned."),
        "platforms": ["INSTAGRAM"],
        "deliverables": [("INSTAGRAM_REEL", 1), ("INSTAGRAM_STORY", 2)],
        "objective": "AWARENESS", "categories": ["beauty_and_personal_care"], "languages": ["en"],
        "budget": (10000, 45000), "max_rate": 30000,
    },
    {
        "title": "Weekend trek checklist",
        "brief": ("We make light day packs and rain covers for weekend treks near big cities. "
                  "We want a YouTube video that walks through packing for a one day monsoon "
                  "trek, what to carry and what to leave behind, with our pack used on the "
                  "trail. Safety first, no risky stunts."),
        "platforms": ["YOUTUBE"], "deliverables": [("YOUTUBE_VIDEO", 1)],
        "objective": "CONTENT", "categories": ["travel"], "languages": ["en", "hi"],
        "budget": (12000, 50000), "max_rate": 35000,
    },
    {
        "title": "Money basics for first jobs",
        "brief": ("A budgeting app for people starting their first job. We want creators who "
                  "explain money basics in plain language: building an emergency fund, tracking "
                  "spending and avoiding high interest debt. One YouTube video or Short with a "
                  "simple walkthrough of the app; no investment advice or return promises."),
        "platforms": ["YOUTUBE"], "deliverables": [("YOUTUBE_VIDEO", 1)],
        "objective": "AWARENESS", "categories": ["education_and_finance"], "languages": ["en"],
        "budget": (10000, 40000), "max_rate": 25000,
    },
]

NEW_BRANDS: list[dict[str, Any]] = [
    {"name": "Lumen Leaf Tea Works", "industry": "Food and beverage", "city": "Pune",
     "vertical": "food_and_cooking",
     "product": ("Hill garden green tea", "food_and_cooking",
                 "Loose leaf green tea from small hill gardens, sold in recyclable tins."),
     "guideline": ("Lumen Leaf creator guidelines. Show the tea being brewed at the right "
                   "temperature, never boiling water on green leaves. Talk about taste in your own "
                   "words. Do not make health or weight loss claims. Mention that the tins are "
                   "recyclable. Keep the tone calm and unhurried; morning routines suit us well.")},
    {"name": "Kindle Byte Accessories", "industry": "Consumer electronics", "city": "Bengaluru",
     "vertical": "tech_and_gadgets",
     "product": ("Braided fast charging cable", "tech_and_gadgets",
                 "A braided cable with a reinforced neck, tested for daily bending."),
     "guideline": ("Kindle Byte creator guidelines. Demonstrate the product in a real setup, "
                   "not a studio mock up. State charging speed only as printed on the box. "
                   "Compare fairly with other cables and never name a competitor negatively. "
                   "Disclose the partnership clearly at the start of the video.")},
    {"name": "Petal Path Botanicals", "industry": "Personal care", "city": "Jaipur",
     "vertical": "beauty_and_personal_care",
     "product": ("Rose and aloe face mist", "beauty_and_personal_care",
                 "A light face mist with rose water and aloe, free of added fragrance."),
     "guideline": ("Petal Path creator guidelines. Remind viewers to patch test before first "
                   "use. Avoid words such as cure, treat or heal. Show the product on clean skin "
                   "in natural light without beauty filters. Our audience values simple routines "
                   "and honest reviews over glamour.")},
    {"name": "Trailmark Outdoor Gear", "industry": "Sports and outdoors", "city": "Dehradun",
     "vertical": "travel",
     "product": ("Lightweight rain shell", "travel",
                 "A packable rain shell for treks and daily commutes in the monsoon."),
     "guideline": ("Trailmark creator guidelines. Safety comes first: never film risky stunts, "
                   "and follow local rules on trails. Show the jacket in real rain or on a real "
                   "trek. Mention care instructions. Leave no trace on location and say so on "
                   "camera when it fits naturally.")},
    {"name": "Sprout Ledger", "industry": "Financial technology", "city": "Mumbai",
     "vertical": "education_and_finance",
     "product": ("Starter budgeting app", "education_and_finance",
                 "A simple budgeting app for first jobbers with spending categories."),
     "guideline": ("Sprout Ledger creator guidelines. Explain features in plain language. Do not "
                   "give investment advice or promise returns. Use sample data on screen, never a "
                   "real bank statement. Encourage viewers to build an emergency fund first. "
                   "Keep the message friendly and free of jargon.")},
]

NEW_CREATORS: list[dict[str, Any]] = [
    {"display_name": "T5 Creator Amber", "handle": "t5creatoramber", "city": "Nagpur"},
    {"display_name": "T5 Creator Basil", "handle": "t5creatorbasil", "city": "Indore"},
    {"display_name": "T5 Creator Coral", "handle": "t5creatorcoral", "city": "Kochi"},
    {"display_name": "T5 Creator Dune", "handle": "t5creatordune", "city": "Surat"},
    {"display_name": "T5 Creator Ember", "handle": "t5creatorember", "city": "Bhopal"},
]

POSTS_PER_CREATOR = 20


def _sha(value: UUID | str) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()


def pinned_brands(db: Session, campaign_ids: list[str], n: int) -> list[UUID]:
    rows = db.execute(text("""
        SELECT DISTINCT b.id FROM brand_profiles b JOIN campaigns c ON c.brand_profile_id = b.id
        WHERE c.id = ANY(CAST(:ids AS uuid[])) AND COALESCE(b.ml_split, '') <> 'test'"""),
        {"ids": campaign_ids}).scalars().all()
    return sorted(rows, key=_sha)[:n]


def synthetic_sources(db: Session, n: int) -> list[UUID]:
    rows = db.execute(text("""
        SELECT cp.id FROM creator_profiles cp
        JOIN social_accounts sa ON sa.profile_id = cp.id AND sa.platform = 'YOUTUBE'
        JOIN creator_content_items ci ON ci.social_account_id = sa.id
        WHERE cp.data_provenance = 'SYNTHETIC' AND COALESCE(cp.ml_split, '') <> 'test'
          AND substr(cp.id::text, 15, 1) = '5'
        GROUP BY cp.id HAVING count(ci.id) >= 10""")).scalars().all()
    return sorted(rows, key=_sha)[:n]


def recorded_channel(db: Session, source: UUID, channel_id: str, title: str) -> dict[str, Any]:
    """The source creator's latest YouTube posts as a YouTube Data API response (videos list,
    channel), owned by ``channel_id``. Captions are kept exactly: title None + description."""
    posts = db.execute(text("""
        SELECT ci.caption, ci.published_at, ci.media_type, ci.metrics_json, ci.view_count,
               ci.like_count, ci.comment_count
        FROM creator_content_items ci JOIN social_accounts sa ON sa.id = ci.social_account_id
        WHERE sa.profile_id = :id AND sa.platform = 'YOUTUBE' AND ci.caption IS NOT NULL
        ORDER BY ci.published_at DESC NULLS LAST, ci.id LIMIT :n"""),
        {"id": source, "n": POSTS_PER_CREATOR}).all()
    followers = db.execute(text("""
        SELECT s.followers FROM social_metric_snapshots s JOIN social_accounts sa
          ON sa.id = s.social_account_id
        WHERE sa.profile_id = :id AND sa.platform = 'YOUTUBE' AND s.followers IS NOT NULL
        ORDER BY s.captured_at DESC LIMIT 1"""), {"id": source}).scalar() or 5000
    videos = []
    seen: set = set()
    for i, p in enumerate(posts):
        m = p.metrics_json or {}
        seconds = int(m.get("duration_seconds") or (45 if p.media_type == "SHORT" else 600))
        stamp = p.published_at
        # P14: distinct publish times. Tied times would be ordered by the new rows' random ids
        # (search text caption sample, worker batches), so two runs of the same flow would differ.
        while stamp is not None and stamp in seen:
            stamp = stamp - timedelta(seconds=1)
        if stamp is not None:
            seen.add(stamp)
        published = stamp.isoformat().replace("+00:00", "Z") if stamp else None
        videos.append({
            "kind": "youtube#video", "id": f"{channel_id[-10:]}v{i:03d}",
            "snippet": {"channelId": channel_id, "title": None, "description": p.caption,
                        "publishedAt": published, "tags": list(m.get("tags") or []),
                        "categoryId": m.get("category_id"),
                        "defaultLanguage": m.get("default_language"),
                        "defaultAudioLanguage": m.get("default_audio_language")},
            "statistics": {"viewCount": str(p.view_count or m.get("views") or 0),
                           "likeCount": str(p.like_count or m.get("likes") or 0),
                           "commentCount": str(p.comment_count or m.get("comments") or 0)},
            "contentDetails": {"duration": _iso_duration(seconds), "caption": "false"},
        })
    channel = {"kind": "youtube#channel", "id": channel_id,
               "snippet": {"title": title, "description": "Recorded synthetic channel (T5).",
                           "customUrl": f"@{title.lower().replace(' ', '')}"},
               "statistics": {"subscriberCount": str(followers), "videoCount": str(len(videos)),
                              "viewCount": str(sum(int(v["statistics"]["viewCount"])
                                                   for v in videos))},
               "contentDetails": {"relatedPlaylists": {"uploads": "UU" + channel_id[2:]}}}
    return {"channel": channel, "videos": videos, "followers": int(followers)}


def _iso_duration(seconds: int) -> str:
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return "PT" + (f"{h}H" if h else "") + (f"{m}M" if m else "") + f"{s}S"


def source_profile(db: Session, source: UUID) -> dict[str, Any]:
    row = db.execute(text("SELECT categories, languages FROM creator_profiles WHERE id = :id"),
                     {"id": source}).one()
    return {"categories": list(row.categories or [])[:3] or ["lifestyle_and_daily_life"],
            "languages": list(row.languages or [])[:3] or ["en"]}


def campaign_dates(as_of) -> tuple[str, str]:
    return ((as_of + timedelta(days=AS_OF_START)).isoformat(),
            (as_of + timedelta(days=AS_OF_END)).isoformat())


def guideline_pdf(title: str, body: str) -> bytes:
    """A one-page PDF (Helvetica, wrapped text) with a valid xref table."""
    words, lines, line = body.split(), [], ""
    for word in words:
        if len(line) + len(word) + 1 > 88:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = ["BT", "/F1 16 Tf", "72 760 Td", f"({esc(title)}) Tj", "/F1 11 Tf", "0 -28 Td"]
    for ln in lines:
        ops += [f"({esc(ln)}) Tj", "0 -16 Td"]
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
            ).encode()
    return bytes(out)
