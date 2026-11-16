"""The nightly sync (step 18): refresh everything that is derived from the source rows.

Steps, in dependency order, each in its own transaction and each logged as one
``ai_execution_logs`` row (workflow NIGHTLY_SYNC, ``subject_type`` = the step, ``model`` = a
compact count summary, ``correlation_id`` = the run id), so a failed step never hides the rest:

    posts            re-read connected accounts from the platforms (opt-in: needs network and
                     tokens; Bluesky by public handle, YouTube with the stored token; Instagram
                     is left to the connect flow until its long-lived token refresh is wired)
    representations  creator vectors for creators whose text changed (unchanged ones are skipped)
    campaign_vectors product and published-campaign vectors, same skip rule
    clusters         content clusters and topics for creators with posts newer than their clusters
    scores           Direction A: the stored ranking of every published campaign with a vector
    feeds            Direction B: the stored feed of every discoverable creator (opt-in: slow)

No step calls an LLM. The external platforms are never a hard dependency (rule 18): the
``posts`` step is off unless asked for, and a platform error is one log row, not a crash.
Run it with ``scripts/nightly_sync.py`` (once, or looping at a fixed hour) from the ML image.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import TextEncoder, get_encoder
from app.models.ai_execution_log import AIExecutionLog
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import CampaignStatus, InitiatedBy, Platform
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount

logger = logging.getLogger(__name__)

WORKFLOW = "NIGHTLY_SYNC"
STEPS: tuple[str, ...] = (
    "posts",
    "representations",
    "campaign_vectors",
    "clusters",
    "scores",
    "feeds",
)
DEFAULT_STEPS: tuple[str, ...] = ("representations", "campaign_vectors", "clusters", "scores")
DISCONNECTED = "DISCONNECTED"


@dataclass
class StepResult:
    name: str
    status: str  # SUCCESS | FAILED | SKIPPED
    counts: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0
    error: str | None = None


def summarise(counts: dict[str, Any], limit: int = 80) -> str:
    """'built=12 skipped=3 failed=0': what fits in the log row's model column."""
    text = " ".join(f"{k}={v}" for k, v in counts.items() if not isinstance(v, dict | list))
    return text[:limit]


def is_stale(newest_post_at: datetime | None, built_at: datetime | None) -> bool:
    """Clusters are stale when they were never built or a post is newer than the build."""
    if built_at is None:
        return True
    if newest_post_at is None:
        return False
    if newest_post_at.tzinfo is None:
        newest_post_at = newest_post_at.replace(tzinfo=UTC)
    if built_at.tzinfo is None:
        built_at = built_at.replace(tzinfo=UTC)
    return newest_post_at > built_at


Runner = Callable[[], dict[str, Any]]


class NightlyJob:
    """``runners`` override a step's function (tests inject fakes; production uses the
    services). Each runner returns the counts it wants logged."""

    def __init__(
        self,
        db: Session,
        *,
        encoder: TextEncoder | None = None,
        runners: dict[str, Runner] | None = None,
        limit: int | None = None,
    ) -> None:
        self._db = db
        self._encoder = encoder
        self._limit = limit
        self._runners: dict[str, Runner] = {
            "posts": self.refresh_posts,
            "representations": self.rebuild_representations,
            "campaign_vectors": self.rebuild_campaign_vectors,
            "clusters": self.rebuild_clusters,
            "scores": self.rebuild_scores,
            "feeds": self.rebuild_feeds,
            **(runners or {}),
        }

    @property
    def encoder(self) -> TextEncoder:
        if self._encoder is None:
            self._encoder = get_encoder()
        return self._encoder

    # ---- the run ---------------------------------------------------------------------

    def run(self, steps: Sequence[str] | None = None) -> dict[str, Any]:
        wanted = [s for s in (steps or DEFAULT_STEPS) if s in STEPS]
        run_id = uuid.uuid4().hex
        started = datetime.now(UTC)
        results: list[StepResult] = []
        for name in STEPS:  # always in dependency order, whatever order was asked
            if name not in wanted:
                continue
            results.append(self._run_step(name, run_id))
        summary = {
            "run_id": run_id,
            "started_at": started.isoformat(),
            "seconds": round((datetime.now(UTC) - started).total_seconds(), 1),
            "steps": {
                r.name: {"status": r.status, "seconds": round(r.seconds, 1), **r.counts, **({"error": r.error} if r.error else {})}
                for r in results
            },
        }  # fmt: skip
        logger.info("nightly %s: %s", run_id, json.dumps(summary["steps"]))
        return summary

    def _run_step(self, name: str, run_id: str) -> StepResult:
        t0 = time.perf_counter()
        try:
            counts = self._runners[name]()
            result = StepResult(name, "SUCCESS", counts or {}, time.perf_counter() - t0)
        except Exception as exc:  # noqa: BLE001 - one step must not stop the night
            self._db.rollback()
            logger.exception("nightly step %s failed", name)
            result = StepResult(name, "FAILED", {}, time.perf_counter() - t0, error=str(exc)[:200])
        self._db.add(
            AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type=name[:24],
                actor_user_id=None,
                provider=None,
                model=summarise(result.counts) or None,
                prompt_version=None,
                state_version="nightly-v1",
                latency_ms=int(result.seconds * 1000),
                status=result.status[:16],
                error_category=(result.error or "")[:40] or None,
                correlation_id=run_id,
            )
        )
        self._db.commit()
        return result

    # ---- steps -----------------------------------------------------------------------

    def refresh_posts(self) -> dict[str, Any]:
        """Re-read each connected creator account from its platform through the adapter that
        wrote it. Every account gets an integration_sync_logs row (NIGHTLY_REFRESH)."""
        stmt = select(SocialAccount).where(
            SocialAccount.profile_kind == InitiatedBy.CREATOR,
            SocialAccount.sync_status != DISCONNECTED,
            SocialAccount.platform.in_([Platform.BLUESKY, Platform.YOUTUBE]),
        )
        accounts = list(self._db.execute(stmt).scalars())
        if self._limit:
            accounts = accounts[: self._limit]
        counts: dict[str, int] = {"accounts": len(accounts), "refreshed": 0, "failed": 0, "skipped": 0}  # fmt: skip
        for account in accounts:
            t0 = time.perf_counter()
            try:
                status = self._refresh_account(account)
            except Exception as exc:  # noqa: BLE001 - a platform error is one log row
                self._db.rollback()
                status, error = "FAILED", str(exc)[:200]
                counts["failed"] += 1
            else:
                error = None
                counts["refreshed" if status == "SUCCESS" else "skipped"] += 1
            self._db.add(
                IntegrationSyncLog(
                    social_account_id=account.id,
                    platform=account.platform,
                    request_class="NIGHTLY_REFRESH",
                    status=status,
                    error_category=(error or "")[:40] or None,
                    error_detail=error,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            self._db.commit()
        return counts

    def _refresh_account(self, account: SocialAccount) -> str:
        platform = Platform(getattr(account.platform, "value", account.platform))
        if platform == Platform.BLUESKY:
            from app.adapters.bluesky.social_data_adapter import persist_bluesky_combined
            from app.integrations.social_oauth.bluesky import collect_bluesky_data

            if not account.handle:
                return "SKIPPED"
            payload = collect_bluesky_data(account.handle)
            persist_bluesky_combined(self._db, creator_id=account.profile_id, payload=payload)
            return "SUCCESS"
        if platform == Platform.YOUTUBE:
            if not account.token_ciphertext or not account.external_account_id:
                return "SKIPPED"
            from google.oauth2.credentials import Credentials

            from app.adapters.youtube.social_data_adapter import persist_youtube_combined
            from app.integrations.social_oauth.token_crypto import decrypt_token
            from app.integrations.social_oauth.youtube import (
                collect_youtube_analytics_for_videos,
                collect_youtube_data,
                save_youtube_combined,
            )

            raw = decrypt_token(account.token_ciphertext.decode("utf-8"))
            credentials = Credentials.from_authorized_user_info(json.loads(raw or "{}"))
            data_api = collect_youtube_data(credentials, account.external_account_id)
            videos = [v for v in data_api.get("videos", []) if isinstance(v, dict)]
            analytics = collect_youtube_analytics_for_videos(
                credentials, [v["id"] for v in videos if v.get("id")]
            )
            path = save_youtube_combined(
                account.external_account_id,
                handle=account.handle,
                authorized_channel={},
                data_api=data_api,
                analytics=analytics,
                transcripts={},
                credentials=credentials,
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            persist_youtube_combined(
                self._db,
                creator_id=account.profile_id,
                payload=payload,
                verified_by_oauth=True,
                token_expires_at=account.token_expires_at,
            )
            return "SUCCESS"
        return "SKIPPED"

    def rebuild_representations(self) -> dict[str, Any]:
        from app.services.representation import RepresentationService

        report = RepresentationService(self._db, self.encoder).rebuild()
        return {
            "built": len(report.built),
            "unchanged": len(getattr(report, "unchanged", [])),
            "skipped": len(getattr(report, "skipped", [])),
            "version": report.version,
        }

    def rebuild_campaign_vectors(self) -> dict[str, Any]:
        from app.services.campaign_representation import RepresentationBuilder

        builder = RepresentationBuilder(self._db, self.encoder)
        products = builder.rebuild_products()
        campaigns = builder.rebuild_campaigns()
        return {
            "products_built": len(products.built),
            "products_unchanged": len(products.unchanged),
            "campaigns_built": len(campaigns.built),
            "campaigns_unchanged": len(campaigns.unchanged),
        }

    def stale_cluster_creators(self) -> list[UUID]:
        """Discoverable creators whose newest post is newer than their clusters, or who have
        a current representation but no clusters yet."""
        newest = (
            select(
                CreatorContentItem.creator_id,
                func.max(CreatorContentItem.published_at).label("newest"),
            )
            .group_by(CreatorContentItem.creator_id)
            .subquery()
        )
        stmt = (
            select(CreatorProfile.id, CreatorRepresentation.topic_metadata, newest.c.newest)
            .join(
                CreatorRepresentation,
                (CreatorRepresentation.creator_id == CreatorProfile.id)
                & CreatorRepresentation.is_current.is_(True),
            )
            .outerjoin(newest, newest.c.creator_id == CreatorProfile.id)
            .where(CreatorProfile.is_discoverable.is_(True))
        )
        stale: list[UUID] = []
        for creator_id, metadata, newest_at in self._db.execute(stmt):
            built = ((metadata or {}).get("clusters") or {}).get("built_at")
            built_at = datetime.fromisoformat(built) if built else None
            if isinstance(newest_at, str):
                newest_at = datetime.fromisoformat(newest_at)
            if is_stale(newest_at, built_at):
                stale.append(creator_id)
        return stale[: self._limit] if self._limit else stale

    def rebuild_clusters(self) -> dict[str, Any]:
        from app.services.content_clusters import ClusterBuilder

        stale = self.stale_cluster_creators()
        if not stale:
            return {"stale": 0, "built": 0}
        summary = ClusterBuilder(self._db, self.encoder).rebuild(stale)
        return {"stale": len(stale), **{k: v for k, v in summary.items() if k != "creators"}}

    def rebuild_scores(self) -> dict[str, Any]:
        from app.models.campaign import Campaign
        from app.models.campaign_representation import QUERY_ROLE, CampaignRepresentation
        from app.services.discovery import DiscoveryError, DiscoveryService

        stmt = (
            select(Campaign.id)
            .join(
                CampaignRepresentation,
                (CampaignRepresentation.campaign_id == Campaign.id)
                & CampaignRepresentation.is_current.is_(True)
                & (CampaignRepresentation.embedding_role == QUERY_ROLE),
            )
            .where(Campaign.status == CampaignStatus.PUBLISHED)
            .order_by(Campaign.published_at.desc().nulls_last())
        )
        ids = [row[0] for row in self._db.execute(stmt)]
        if self._limit:
            ids = ids[: self._limit]
        counts = {"campaigns": len(ids), "scored": 0, "failed": 0}
        service = DiscoveryService(self._db)
        for campaign_id in ids:
            try:
                service.generate_for_campaign(campaign_id)
                counts["scored"] += 1
            except (DiscoveryError, Exception) as exc:  # noqa: BLE001
                self._db.rollback()
                logger.warning("nightly scores %s: %s", campaign_id, exc)
                counts["failed"] += 1
        return counts

    def rebuild_feeds(self) -> dict[str, Any]:
        from app.services.discovery import DiscoveryService

        stmt = (
            select(CreatorProfile.id)
            .join(
                CreatorRepresentation,
                (CreatorRepresentation.creator_id == CreatorProfile.id)
                & CreatorRepresentation.is_current.is_(True),
            )
            .where(CreatorProfile.is_discoverable.is_(True))
        )
        ids = [row[0] for row in self._db.execute(stmt)]
        if self._limit:
            ids = ids[: self._limit]
        counts = {"creators": len(ids), "refreshed": 0, "failed": 0}
        service = DiscoveryService(self._db)
        for creator_id in ids:
            try:
                service.refresh_for_creator(creator_id)
                counts["refreshed"] += 1
            except Exception as exc:  # noqa: BLE001
                self._db.rollback()
                logger.warning("nightly feed %s: %s", creator_id, exc)
                counts["failed"] += 1
        return counts
