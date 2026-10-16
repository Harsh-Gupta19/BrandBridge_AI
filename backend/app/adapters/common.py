"""Shared by the platform adapters (app/adapters/<platform>/social_data_adapter.py).

Brand accounts: each platform adapter reads its own platform's profile into a
``BrandAccountProfile`` (``brand_profile_from_<platform>``) and saves it with
``persist_brand_<platform>``, which calls ``save_brand_account`` here. Brand accounts are read
for their profile only (name, about, picture, website, country, followers): no posts, no content
items, no matching (V6 "Brand presence"). The adapters stay the only code that writes the social
tables (AGENTS backend rule 5).
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.enums import DataProvenance, InitiatedBy, Platform
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot

_ACCOUNT_NAMES = {
    Platform.YOUTUBE: "YouTube channel",
    Platform.INSTAGRAM: "Instagram account",
    Platform.BLUESKY: "Bluesky account",
}


@dataclass(frozen=True)
class BrandAccountProfile:
    """One brand account's public profile, the same shape for every platform."""

    platform: str
    external_account_id: str | None
    handle: str | None
    display_name: str | None = None
    description: str | None = None
    website_url: str | None = None
    picture_url: str | None = None
    country_code: str | None = None
    followers: int | None = None
    total_content: int | None = None
    profile_url: str | None = None
    account_type: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """What a brand connection keeps on social_connections.payload until it is saved."""
        return {"brand_profile": asdict(self)}

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> BrandAccountProfile | None:
        data = (payload or {}).get("brand_profile")
        return cls(**data) if isinstance(data, dict) else None

    def prefill_values(self) -> dict[str, str | None]:
        """The brand_profiles fields this account can fill in (D02)."""
        return {
            "brand_name": self.display_name,
            "logo_uri": self.picture_url,
            "description": self.description,
            "website_url": self.website_url,
            "country_code": self.country_code,
        }


class BrandAccountConflictError(ValueError):
    """The account already belongs to another creator or brand."""


def int_or_none(value: Any) -> int | None:
    try:
        return None if value is None or isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


def clean_handle(handle: str | None) -> str | None:
    value = (handle or "").strip().removeprefix("@").strip()
    return value or None


def _find_account(db: Session, platform: Platform, external_id: str | None, handle: str | None):
    if external_id:
        found = db.scalar(
            sa.select(SocialAccount).where(
                SocialAccount.platform == platform,
                SocialAccount.external_account_id == external_id,
            )
        )
        if found is not None:
            return found
    if handle:
        return db.scalar(
            sa.select(SocialAccount).where(
                SocialAccount.platform == platform,
                sa.func.lower(SocialAccount.handle) == handle.lower(),
            )
        )
    return None


def save_brand_account(
    db: Session,
    *,
    brand_id: UUID,
    profile: BrandAccountProfile,
    request_class: str,
    verified_by_oauth: bool,
    data_provenance: DataProvenance,
    token_expires_at: datetime | None = None,
) -> UUID:
    """Save (or refresh) a brand's account: social_accounts, a follower snapshot when the
    numbers were read, and a sync log. Flushes; the caller commits. Returns the account id."""
    started = time.perf_counter()
    platform = Platform(profile.platform)
    account = _find_account(db, platform, profile.external_account_id, profile.handle)
    if account is not None and (
        account.profile_kind != InitiatedBy.BRAND or account.profile_id != brand_id
    ):
        raise BrandAccountConflictError(
            f"This {_ACCOUNT_NAMES[platform]} is already connected to another profile on "
            "BrandBridge."
        )

    now = datetime.now(UTC)
    if account is None:
        account = SocialAccount(
            profile_id=brand_id,
            profile_kind=InitiatedBy.BRAND,
            platform=platform,
            granted_scopes=[],
            data_provenance=data_provenance,
        )
        db.add(account)
    account.external_account_id = profile.external_account_id or account.external_account_id
    account.handle = profile.handle or account.handle
    account.profile_url = profile.profile_url or account.profile_url
    account.account_type = profile.account_type or account.account_type
    account.verified_by_oauth = verified_by_oauth or account.verified_by_oauth
    account.data_provenance = data_provenance
    # Brand accounts keep no tokens: their profile is read once at connect.
    account.token_ciphertext = None
    account.token_expires_at = token_expires_at if verified_by_oauth else None
    account.sync_status = "SUCCESS"
    account.last_synced_at = now
    db.flush()

    read_something = profile.external_account_id is not None
    if read_something:
        db.add(
            SocialMetricSnapshot(
                social_account_id=account.id,
                captured_at=now,
                followers=profile.followers,
                total_content=profile.total_content,
                platform_specific={
                    "display_name": profile.display_name,
                    "description": profile.description,
                    "picture_url": profile.picture_url,
                    "website_url": profile.website_url,
                    "country_code": profile.country_code,
                },
                data_provenance=data_provenance,
            )
        )
    db.add(
        IntegrationSyncLog(
            social_account_id=account.id,
            platform=platform,
            request_class=request_class,
            status="SUCCESS" if read_something else "SKIPPED",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    db.flush()
    return account.id
