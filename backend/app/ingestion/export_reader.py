"""Validate research ZIPs without extracting files or requiring a database."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path, PurePosixPath
from uuid import NAMESPACE_URL, uuid5

PROVENANCES = {"PUBLIC_OBSERVABLE", "SYNTHETIC", "CREATOR_PROVIDED", "AUTHORIZED_API"}
UNKNOWN_PROFILE_FIELDS = [
    "location",
    "country_code",
    "city",
    "languages",
    "categories",
    "content_topics",
    "content_formats",
    "audience_summary",
    "travel_willingness",
    "headline",
]


def stable_id(kind: str, key: str) -> str:
    """Return a repeatable internal UUID; never substitute it for a platform ID."""
    return str(uuid5(NAMESPACE_URL, f"brandbridge:ingestion:v1:{kind}:{key}"))


def parse_time(value):
    """Preserve supplied timezone-aware timestamps; do not invent missing times."""
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include its timezone")
    return parsed.isoformat()


def present(value):
    """Treat zero/False as supplied values and empty containers as missing."""
    return value is not None and value != "" and value != [] and value != {}


def read_export(path: Path, provenance: str = "PUBLIC_OBSERVABLE") -> dict:
    """Validate one source-labelled ZIP and return a database-independent import plan.

    Collect per-creator validation errors instead of importing a partial batch.
    Proposed UUIDs are stable across repeats. Keep shared post associations and
    original source evidence. The caller must check errors before committing.
    """
    if provenance not in PROVENANCES:
        raise ValueError("Unsupported source provenance")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    creators, errors, warnings = [], [], []
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 20000 or sum(x.file_size for x in entries) > 1_000_000_000:
            raise ValueError("Archive exceeds import limits")
        names = {x.filename for x in entries}
        candidates = sorted(
            n for n in names if n.endswith("/creator_data.json") and not n.startswith("__MACOSX/")
        )
        if not candidates:
            raise ValueError("No creator_data.json files found")
        seen_accounts = set()
        for name in candidates:
            try:
                if archive.getinfo(name).file_size > 20_000_000:
                    raise ValueError("Creator JSON exceeds 20 MB")
                data = json.loads(archive.read(name))
                extra_name = str(PurePosixPath(name).parent / "scraper_additional_data.json")
                extra = json.loads(archive.read(extra_name)) if extra_name in names else {}
                if extra.get("data_provenance") not in (None, provenance):
                    raise ValueError("Declared provenance differs from requested provenance")
                verified = bool(extra.get("verified_by_oauth", False))
                if provenance == "AUTHORIZED_API" and not verified:
                    raise ValueError("AUTHORIZED_API requires verified_by_oauth source evidence")
                profile = data.get("profile", {}).get("value") or {}
                fallback = PurePosixPath(name).parent.name
                handle = str(profile.get("username") or fallback).strip().lower().lstrip("@")
                if not re.fullmatch(r"[a-z0-9_.]{1,120}", handle):
                    raise ValueError("Invalid Instagram handle")
                # Source namespace prevents synthetic records colliding with real profiles.
                key = f"{provenance.lower()}:instagram:handle:{handle}"
                if key in seen_accounts:
                    raise ValueError("Duplicate creator key in archive")
                seen_accounts.add(key)
                if not profile.get("username"):
                    warnings.append(
                        f"{handle}: username missing; folder name used as provisional handle"
                    )
                fields = extra.get("profile", {}).get("field_evidence", {})
                observed = next(
                    (v.get("observed_at") for v in fields.values() if v.get("observed_at")), None
                )
                observed = parse_time(observed)
                external_id = profile.get("id") or extra.get("stable_account_id")
                missing = [
                    f
                    for f, source in [
                        ("display_name", "name"),
                        ("bio", "biography"),
                        ("profile_image_url", "profile_picture_url"),
                    ]
                    if not present(profile.get(source))
                ]
                missing += UNKNOWN_PROFILE_FIELDS
                if not external_id:
                    missing.append("social_accounts.external_account_id")
                missing += [
                    f"social_metric_snapshots.{target}"
                    for target, source in [
                        ("followers", "followers_count"),
                        ("total_content", "media_count"),
                    ]
                    if not present(profile.get(source))
                ]
                posts, seen_posts = [], set()
                for item in data.get("media", []):
                    media = item.get("media") or {}
                    shortcode = str(media.get("shortcode") or "").strip()
                    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", shortcode):
                        raise ValueError("Post has missing/invalid shortcode")
                    if shortcode in seen_posts:
                        warnings.append(f"{handle}: duplicate shortcode {shortcode} ignored")
                        continue
                    seen_posts.add(shortcode)
                    media_type = (
                        "REEL"
                        if media.get("media_product_type") == "REELS"
                        else {"IMAGE": "POST", "VIDEO": "VIDEO", "CAROUSEL_ALBUM": "CAROUSEL"}.get(
                            media.get("media_type"), "OTHER"
                        )
                    )
                    published = parse_time(media.get("timestamp"))
                    post_key = f"{key}:post:{shortcode}"
                    posts.append(
                        {
                            "id": stable_id("content", post_key),
                            "shortcode": shortcode,
                            "caption": media.get("caption") or None,
                            "media_type": media_type,
                            "published_at": published,
                            "raw": media,
                            "source_evidence": extra.get("media", {}).get(shortcode, {}),
                            "metrics": {k: media.get(k) for k in ("like_count", "comments_count")},
                            "missing_fields": [
                                k
                                for k in ["caption", "timestamp", "id"]
                                if not present(media.get(k))
                            ]
                            + ["transcript"],
                        }
                    )
                creators.append(
                    {
                        "id": stable_id("creator", key),
                        "social_account_id": stable_id("account", key),
                        "import_key": key,
                        "handle": handle,
                        "external_account_id": str(external_id)
                        if external_id is not None
                        else None,
                        "display_name": profile.get("name") or handle,
                        "display_name_is_fallback": not present(profile.get("name")),
                        "bio": profile.get("biography") or None,
                        "profile_image_url": profile.get("profile_picture_url") or None,
                        "profile_url": data.get("profile", {}).get("url"),
                        "observed_at": observed,
                        "provenance": provenance,
                        "verified_by_oauth": verified,
                        "raw_profile": profile,
                        "field_evidence": fields,
                        "profile_source_evidence": extra.get("profile", {}),
                        "source_file": name,
                        "missing_fields": missing,
                        "posts": posts,
                    }
                )
            except (ValueError, TypeError, KeyError, AttributeError, zipfile.BadZipFile) as exc:
                errors.append({"source_file": name, "error": str(exc)})
    posts = [p for c in creators for p in c["posts"]]
    counts = Counter(f for c in creators for f in c["missing_fields"])
    return {
        "schema_version": "1.0",
        "mode": "dry_run",
        "database_written": False,
        "source_name": path.name,
        "source_sha256": digest,
        "provenance": provenance,
        "summary": {
            "creators": len(creators),
            "post_associations": len(posts),
            "unique_posts": len({p["shortcode"] for p in posts}),
            "caption_associations_available": sum(present(p["caption"]) for p in posts),
            "published_at_available": sum(present(p["published_at"]) for p in posts),
        },
        "missing_creator_fields": dict(sorted(counts.items())),
        "errors": errors,
        "warnings": warnings,
        "creators": creators,
        "notes": [
            "UUIDs are deterministic internal IDs, not Instagram IDs.",
            "Shared posts retain one content association per creator.",
            "Empty arrays indicate not supplied; they do not establish absence.",
            "No rates, availability, preferences, classifications or embeddings are invented.",
        ],
    }
