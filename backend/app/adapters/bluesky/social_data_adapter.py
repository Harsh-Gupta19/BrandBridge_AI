"""Map saved Bluesky public observations into marketplace social tables."""

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance, InitiatedBy, Platform
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.schemas.integration import BrandAccountRead


@dataclass(frozen=True)
class BlueskyImportResult:
    social_account_id: UUID
    snapshot_id: UUID
    content_items_upserted: int
    sync_log_id: UUID


def persist_bluesky_combined(
    db: Session, *, creator_id: UUID, payload: dict[str, Any]
) -> BlueskyImportResult:
    payload = payload.get("normalized") or payload
    profile = payload.get("profile") or {}
    collection = payload.get("collection") or payload.get("metadata") or {}
    did = profile.get("did")
    if payload.get("provider", collection.get("provider", "bluesky")) != "bluesky":
        raise ValueError("Expected a Bluesky payload.")
    if not did or not did.startswith("did:") or len(did) > 128:
        raise ValueError("Bluesky payload requires a valid profile DID.")
    if collection.get("did") and collection["did"] != did:
        raise ValueError("Bluesky payload contains conflicting DIDs.")
    raw_did = ((payload.get("raw_api_data") or {}).get("profile") or {}).get("did")
    if raw_did and raw_did != did:
        raise ValueError("Bluesky payload contains conflicting DIDs.")
    captured_at = _date(collection.get("collected_at")) or datetime.now(UTC)
    posts = _own_posts(payload, did)
    creator = db.scalar(
        sa.select(CreatorProfile).where(CreatorProfile.id == creator_id).with_for_update()
    )
    if creator is None:
        raise ValueError(f"Creator profile not found: {creator_id}")
    account = db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.BLUESKY, SocialAccount.external_account_id == did
        )
    )
    if account and account.creator_id != creator_id:
        raise ValueError("This Bluesky account is already connected to another creator.")
    if account is None:
        account = SocialAccount(
            creator_id=creator_id,
            platform=Platform.BLUESKY,
            external_account_id=did,
            verified_by_oauth=False,
            granted_scopes=[],
            data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
        )
        db.add(account)
    current = not account.last_synced_at or captured_at >= _aware(account.last_synced_at)
    diagnostics = payload.get("collection_diagnostics") or {}
    if current:
        account.handle = profile.get("handle")
        account.profile_url = f"https://bsky.app/profile/{did}"
        account.account_type = None
        account.last_synced_at = captured_at
        account.sync_status = (
            "PARTIAL"
            if any(
                isinstance(block, dict)
                and block.get("status") in {"error", "unavailable", "partial"}
                for block in diagnostics.values()
            )
            else "SUCCESS"
        )
        account.data_provenance = DataProvenance.PUBLIC_OBSERVABLE
        _enrich_creator(creator, profile, posts, captured_at, did)
    db.flush()
    snapshot = _snapshot(account, profile, posts, captured_at, payload)
    db.add(snapshot)
    content_count = _save_posts(db, creator_id, account.id, posts, captured_at) if current else 0
    import_log = IntegrationSyncLog(
        social_account_id=account.id,
        platform=Platform.BLUESKY,
        request_class="BLUESKY_PUBLIC_IMPORT",
        status="SUCCESS",
    )
    db.add(import_log)
    for name, block in diagnostics.items():
        if name not in {"profile", "posts", "followers", "following"} or not isinstance(
            block, dict
        ):
            continue
        error = block.get("error")
        status = str(block.get("status") or ("error" if error else "success")).upper()
        db.add(
            IntegrationSyncLog(
                social_account_id=account.id,
                platform=Platform.BLUESKY,
                request_class=f"BLUESKY_{name.upper()}",
                status=status
                if status in {"SUCCESS", "ERROR", "PARTIAL", "UNAVAILABLE", "SKIPPED"}
                else "UNKNOWN",
                error_category="PROVIDER_ERROR" if error else None,
                error_detail=f"Public {name} collection failed." if error else None,
                latency_ms=block.get("latency_ms"),
            )
        )
    db.commit()
    for row in (account, snapshot, import_log):
        db.refresh(row)
    # Optional local shadow classification runs independently after the provider write.
    from app.services.output02_03_shadow import after_account_sync

    after_account_sync(db, account.id)
    return BlueskyImportResult(account.id, snapshot.id, content_count, import_log.id)


def _own_posts(payload: dict[str, Any], did: str) -> list[dict[str, Any]]:
    posts = {}
    for item in payload.get("posts") or []:
        raw = item.get("raw") or {}
        if (
            (raw.get("reason") or item.get("reason") or {})
            .get("$type", "")
            .endswith("reasonRepost")
        ):
            continue
        post = raw.get("post") or item.get("post") or item
        uri = post.get("uri")
        if not uri:
            continue
        parsed = urlparse(uri)
        owner = (post.get("author") or {}).get("did")
        if owner and owner != parsed.netloc:
            raise ValueError("Bluesky post author does not match its URI.")
        if parsed.netloc != did:
            continue
        if (
            parsed.scheme != "at"
            or not parsed.path.startswith("/app.bsky.feed.post/")
            or not parsed.path.rsplit("/", 1)[-1]
            or len(uri) > 160
        ):
            raise ValueError("Invalid Bluesky post URI.")
        record = post.get("record") or {}
        # Prefer raw counters so absent fields do not become the collector's default zero.
        raw_stats = {
            "like_count": "likeCount",
            "reply_count": "replyCount",
            "repost_count": "repostCount",
            "quote_count": "quoteCount",
        }
        stats = (
            {key: post.get(source) for key, source in raw_stats.items()}
            if raw.get("post")
            or item.get("post")
            or any(source in post for source in raw_stats.values())
            else post.get("statistics") or {}
        )
        posts[uri] = {
            "uri": uri,
            "cid": post.get("cid"),
            "text": record.get("text"),
            "published_at": _date(record.get("createdAt") or record.get("created_at")),
            "langs": record.get("langs") or [],
            "facets": record.get("facets") or [],
            "embed": post.get("embed") or record.get("embed") or {},
            "labels": post.get("labels") or [],
            "statistics": stats,
        }
    return list(posts.values())


def _snapshot(account, profile, posts, captured_at, payload) -> SocialMetricSnapshot:
    likes = [_count(post["statistics"].get("like_count")) for post in posts]
    replies = [_count(post["statistics"].get("reply_count")) for post in posts]
    followers = _count(profile.get("followers_count", profile.get("followersCount")))
    complete = [
        post
        for post in posts
        if all(
            _count(post["statistics"].get(key)) is not None
            for key in ("like_count", "reply_count", "repost_count", "quote_count")
        )
    ]
    interaction_rate = None
    if followers and complete:
        total = sum(
            sum(
                int(post["statistics"][key])
                for key in ("like_count", "reply_count", "repost_count", "quote_count")
            )
            for post in complete
        )
        interaction_rate = Decimal(total) / Decimal(len(complete) * followers)
    dates = [post["published_at"] for post in posts if post["published_at"]]
    diagnostics = payload.get("collection_diagnostics") or {}
    diagnostic_summary = {
        name: {
            key: value
            for key, value in block.items()
            if key
            in {
                "status",
                "pages_collected",
                "posts_collected",
                "items_collected",
                "last_cursor",
                "collection_skipped",
                "latency_ms",
            }
        }
        for name, block in diagnostics.items()
        if isinstance(block, dict)
    }
    return SocialMetricSnapshot(
        social_account_id=account.id,
        captured_at=captured_at,
        followers=followers,
        total_content=_count(profile.get("posts_count", profile.get("postsCount"))),
        total_views=None,
        average_views=None,
        median_views=None,
        sample_size=len(posts),
        sample_window_start=min(dates) if dates else None,
        sample_window_end=max(dates) if dates else None,
        average_likes=_mean(likes),
        average_comments=_mean(replies),
        engagement_rate=(
            interaction_rate.quantize(Decimal("0.0001"))
            if interaction_rate is not None and interaction_rate <= 1
            else None
        ),
        posts_last_30_days=sum(
            captured_at - timedelta(days=30) <= date <= captured_at for date in dates
        ),
        platform_specific={
            "provider": "bluesky",
            "did": account.external_account_id,
            "follows_count": _count(profile.get("follows_count", profile.get("followsCount"))),
            "interaction_rate_by_followers": str(interaction_rate)
            if interaction_rate is not None
            else None,
            "engagement_formula": (
                "mean(likes + replies + reposts + quotes per own post) / followers"
            ),
            "engagement_rate_policy": (
                "Undefined or greater-than-one ratios stay NULL; raw ratio is retained."
            ),
            "collection_diagnostics": diagnostic_summary,
            "post_sample_uris": [post["uri"] for post in posts],
            "post_statistics": {post["uri"]: post["statistics"] for post in posts},
            "languages": sorted({language for post in posts for language in post["langs"]}),
            "labels": profile.get("labels") or [],
            "sample_basis": "own posts only, reposts excluded; bounded feed sample",
        },
        data_provenance=DataProvenance.PUBLIC_OBSERVABLE,
    )


def _save_posts(db, creator_id, account_id, posts, captured_at) -> int:
    for post in posts:
        item = db.scalar(
            sa.select(CreatorContentItem).where(
                CreatorContentItem.creator_id == creator_id,
                CreatorContentItem.social_account_id == account_id,
                CreatorContentItem.external_content_id == post["uri"],
            )
        )
        if item is None:
            item = CreatorContentItem(
                creator_id=creator_id,
                social_account_id=account_id,
                external_content_id=post["uri"],
                organic_or_sponsored="UNKNOWN",
            )
            db.add(item)
        item.caption = post["text"]
        item.published_at = post["published_at"]
        item.media_type = _media_type(post["embed"])
        item.data_provenance = DataProvenance.PUBLIC_OBSERVABLE
        statistics = post["statistics"]
        # Bluesky does not publish view counts; replies are its comments, reposts its shares.
        item.view_count = None
        item.like_count = _count(statistics.get("like_count"))
        item.comment_count = _count(statistics.get("reply_count"))
        item.share_count = _count(statistics.get("repost_count"))
        item.metrics_json = {
            **(item.metrics_json or {}),
            "provider": "bluesky",
            "cid": post["cid"],
            "statistics": post["statistics"],
            "langs": post["langs"],
            "facets": post["facets"],
            "embed": post["embed"],
            "labels": post["labels"],
            "captured_at": captured_at.isoformat(),
            "post_url": (
                f"https://bsky.app/profile/{urlparse(post['uri']).netloc}"
                f"/post/{post['uri'].rsplit('/', 1)[-1]}"
            ),
            "media_type_basis": "embed type; video mapped to SHORT per workbook",
        }
    return len(posts)


def _enrich_creator(creator, profile, posts, captured_at, did) -> None:
    summary = dict(creator.audience_summary or {})
    previous = summary.get("bluesky") or {}
    if previous.get("captured_at") and _date(previous["captured_at"]) > captured_at:
        return
    tags = sorted(
        {
            feature["tag"]
            for post in posts
            for facet in post["facets"]
            for feature in facet.get("features", [])
            if feature.get("tag")
        }
    )
    proposed = {
        "display_name": profile.get("display_name", profile.get("displayName")),
        "bio": profile.get("description"),
        "profile_image_url": profile.get("avatar"),
        "languages": sorted({language for post in posts for language in post["langs"]}),
        "content_topics": tags,
        "content_formats": sorted({_media_type(post["embed"]).value for post in posts}),
    }
    managed = dict(previous.get("profile_fields") or {})
    changed = False
    for field, value in proposed.items():
        current = getattr(creator, field)
        if value and (not current or (field in managed and current == managed[field])):
            if current != value:
                setattr(creator, field, value)
                changed = True
            managed[field] = value
    enrichment = {
        "did": did,
        "captured_at": captured_at.isoformat(),
        "profile_fields": managed,
        "suggested_profile": proposed,
        "provenance": "PUBLIC_OBSERVABLE",
        "audience_demographics_available": False,
    }
    if enrichment != previous:
        summary["bluesky"] = enrichment
        creator.audience_summary = summary
        changed = True
    if changed:
        creator.profile_version = (creator.profile_version or 1) + 1


def _media_type(embed: dict[str, Any]) -> ContentType:
    kind = embed.get("$type", "")
    if "recordWithMedia" in kind:
        return _media_type(embed.get("media") or {})
    if "embed.video" in kind:
        return ContentType.SHORT
    if not kind or "embed.images" in kind:
        return ContentType.POST
    return ContentType.OTHER


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _date(value: str | None) -> datetime | None:
    return _aware(datetime.fromisoformat(value.replace("Z", "+00:00"))) if value else None


def _count(value: Any) -> int | None:
    if value is None:
        return None
    value = int(value)
    if value < 0:
        raise ValueError("Bluesky counters cannot be negative.")
    return value


def _mean(values: list[int | None]) -> Decimal | None:
    known = [value for value in values if value is not None]
    return (Decimal(sum(known)) / Decimal(len(known))).quantize(Decimal("0.01")) if known else None


# ---- Brand accounts (profile only, no posts) -----------------------------------------
# A brand account is read once at connect for its public profile and numbers. Each
# platform keeps its own read and save here, next to its creator pipeline.


def brand_profile_from_bluesky(profile: dict[str, Any]) -> BrandAccountRead:
    """A brand's Bluesky account, from the public ``app.bsky.actor.getProfile`` (no sign-in)."""
    did = profile.get("did")
    if did and (not did.startswith("did:") or len(did) > 128):
        raise ValueError("Bluesky returned an invalid account id.")
    handle = (profile.get("handle") or "").strip().removeprefix("@") or None
    return BrandAccountRead(
        platform=Platform.BLUESKY.value,
        external_account_id=did,
        handle=handle,
        display_name=profile.get("displayName") or handle,
        description=(profile.get("description") or "").strip() or None,
        picture_url=profile.get("avatar"),
        followers=_count(profile.get("followersCount")),
        total_content=_count(profile.get("postsCount")),
        profile_url=f"https://bsky.app/profile/{did or handle}",
        platform_specific={
            "provider": "bluesky",
            # The profile as read, as the platform returned it (AGENTS.md backend rule 5).
            "raw": profile,
            "did": did,
            "follows_count": _count(profile.get("followsCount")),
            "account_created_at": profile.get("createdAt"),
            "labels": [
                label.get("val") for label in profile.get("labels") or [] if label.get("val")
            ],
        },
    )


def persist_brand_bluesky(
    db: Session,
    *,
    brand_id: UUID,
    profile: BrandAccountRead,
    verified_by_oauth: bool,
    data_provenance: DataProvenance,
    token_expires_at: datetime | None = None,
) -> UUID:
    """Save a brand's Bluesky account. Writes social_accounts (profile_kind BRAND),
    a social_metric_snapshots row (its followers, follows and post count)
    and an integration_sync_logs row. No posts are read. Flushes; the caller commits.
    Returns the account id.

    Raises ValueError (message safe to show) when the account belongs to another creator or brand.
    """
    started = time.perf_counter()
    now = datetime.now(UTC)
    account = _find_brand_bluesky_account(db, profile)
    if account is not None and (
        account.profile_kind != InitiatedBy.BRAND or account.profile_id != brand_id
    ):
        raise ValueError(
            "This Bluesky account is already connected to another profile on BrandBridge."
        )
    if account is None:
        account = SocialAccount(
            profile_id=brand_id,
            profile_kind=InitiatedBy.BRAND,
            platform=Platform.BLUESKY,
            granted_scopes=[],
            data_provenance=data_provenance,
        )
        db.add(account)
    account.external_account_id = profile.external_account_id or account.external_account_id
    account.handle = profile.handle or account.handle
    account.profile_url = profile.profile_url or account.profile_url
    account.account_type = profile.account_type or account.account_type
    account.verified_by_oauth = bool(account.verified_by_oauth or verified_by_oauth)
    account.data_provenance = data_provenance
    # Brand accounts keep no tokens: the profile is read once, at connect.
    account.token_ciphertext = None
    account.token_expires_at = (
        _aware(token_expires_at) if verified_by_oauth and token_expires_at else None
    )
    account.sync_status = "SUCCESS"
    account.last_synced_at = now
    db.flush()

    read = profile.external_account_id is not None
    if read:
        db.add(
            SocialMetricSnapshot(
                social_account_id=account.id,
                captured_at=now,
                followers=profile.followers,
                total_content=profile.total_content,
                total_views=profile.total_views,
                platform_specific={
                    # What D02 "What we found" shows; the same keys on every platform.
                    "display_name": profile.display_name,
                    "description": profile.description,
                    "picture_url": profile.picture_url,
                    "website_url": profile.website_url,
                    "country_code": profile.country_code,
                    **profile.platform_specific,
                },
                data_provenance=data_provenance,
            )
        )
    db.add(
        IntegrationSyncLog(
            social_account_id=account.id,
            platform=Platform.BLUESKY,
            request_class="BLUESKY_BRAND_PROFILE",
            status="SUCCESS" if read else "SKIPPED",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    db.flush()
    return account.id


def _find_brand_bluesky_account(db: Session, profile: BrandAccountRead) -> SocialAccount | None:
    """By DID, else by handle (a handle can move between DIDs; the DID is the identity)."""
    if profile.external_account_id:
        found = db.scalar(
            sa.select(SocialAccount).where(
                SocialAccount.platform == Platform.BLUESKY,
                SocialAccount.external_account_id == profile.external_account_id,
            )
        )
        if found is not None:
            return found
    if not profile.handle:
        return None
    return db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.BLUESKY,
            sa.func.lower(SocialAccount.handle) == profile.handle.lower(),
        )
    )
