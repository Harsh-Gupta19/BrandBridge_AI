"""Database writes for ingestion; caller owns the transaction."""

from collections import Counter
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance, Platform
from app.models.ingestion_batch import IngestionBatch
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot


class IngestionRepository:
    """Match source keys and write imported rows within the service transaction."""

    def __init__(self, db: Session):
        self.db = db

    def previous(self, report):
        """Find a committed batch by exact archive hash and declared provenance."""
        return self.db.scalar(
            sa.select(IngestionBatch).where(
                IngestionBatch.source_sha256 == report["source_sha256"],
                IngestionBatch.provenance == report["provenance"],
            )
        )

    def import_creators(self, report):
        """Create/update unclaimed records and return action counts without committing.

        Resolve database IDs back into the report. Preserve prior values when
        the incoming source is missing them. Reject claimed or conflicting
        identities so the service can roll back the entire batch.
        """
        counts = Counter()
        for c in report["creators"]:
            creator = self.db.scalar(
                sa.select(CreatorProfile).where(CreatorProfile.import_key == c["import_key"])
            )
            if creator is None:
                conflicts = self.db.scalars(
                    sa.select(SocialAccount).where(
                        SocialAccount.platform == Platform.INSTAGRAM,
                        sa.func.lower(SocialAccount.handle) == c["handle"],
                        (
                            SocialAccount.data_provenance == DataProvenance.SYNTHETIC
                            if c["provenance"] == "SYNTHETIC"
                            else SocialAccount.data_provenance != DataProvenance.SYNTHETIC
                        ),
                    )
                ).all()
                if conflicts:
                    raise ValueError(
                        f"{c['handle']}: existing account needs manual identity reconciliation"
                    )
                creator = CreatorProfile(
                    id=UUID(c["id"]),
                    user_id=None,
                    import_key=c["import_key"],
                    display_name=c["display_name"],
                    bio=c["bio"],
                    travel_willingness=None,
                    profile_image_url=self.image_url(c),
                    data_provenance=DataProvenance(c["provenance"]),
                    is_discoverable=False,
                    categories=[],
                    languages=[],
                    content_topics=[],
                    content_formats=[],
                    audience_summary={},
                )
                self.db.add(creator)
                counts["creators_created"] += 1
            else:
                if creator.user_id is not None or creator.data_provenance.value != c["provenance"]:
                    raise ValueError(
                        f"{c['handle']}: claimed profile or provenance conflict; import refused"
                    )
                if not c["display_name_is_fallback"]:
                    creator.display_name = c["display_name"]
                if c["bio"] is not None:
                    creator.bio = c["bio"]
                if self.image_url(c) is not None:
                    creator.profile_image_url = self.image_url(c)
                counts["creators_updated"] += 1
            c["id"] = str(creator.id)
            creator.import_metadata = {
                "source_file": c["source_file"],
                "batch_sha256": report["source_sha256"],
                "raw_profile": c["raw_profile"],
                "field_evidence": c["field_evidence"],
                "profile_source_evidence": c.get("profile_source_evidence", {}),
                "missing_source_fields": c["missing_fields"],
                "display_name_is_fallback": c["display_name_is_fallback"],
                "observed_at": c["observed_at"],
            }
            self.db.flush()
            account = self.db.scalar(
                sa.select(SocialAccount).where(SocialAccount.provisional_key == c["import_key"])
            )
            if account is None:
                account = SocialAccount(
                    id=UUID(c["social_account_id"]),
                    creator_id=creator.id,
                    platform=Platform.INSTAGRAM,
                    provisional_key=c["import_key"],
                    external_account_id=c["external_account_id"],
                    handle=c["handle"],
                    profile_url=c["profile_url"],
                    verified_by_oauth=c["verified_by_oauth"],
                    data_provenance=DataProvenance(c["provenance"]),
                )
                self.db.add(account)
                counts["accounts_created"] += 1
            elif (
                account.creator_id != creator.id or account.data_provenance.value != c["provenance"]
            ):
                raise ValueError(f"{c['handle']}: account identity/provenance conflict")
            else:
                counts["accounts_reused"] += 1
                if c["external_account_id"]:
                    if account.external_account_id not in (None, c["external_account_id"]):
                        raise ValueError(f"{c['handle']}: external account ID changed")
                    account.external_account_id = c["external_account_id"]
            c["social_account_id"] = str(account.id)
            self.db.flush()
            if c["observed_at"]:
                captured = datetime.fromisoformat(c["observed_at"])
                snap = self.db.scalar(
                    sa.select(SocialMetricSnapshot).where(
                        SocialMetricSnapshot.social_account_id == account.id,
                        SocialMetricSnapshot.captured_at == captured,
                    )
                )
                if snap is None:
                    self.db.add(
                        SocialMetricSnapshot(
                            social_account_id=account.id,
                            captured_at=captured,
                            followers=c["raw_profile"].get("followers_count"),
                            total_content=c["raw_profile"].get("media_count"),
                            data_provenance=DataProvenance(c["provenance"]),
                            platform_specific={
                                "follows_count": c["raw_profile"].get("follows_count"),
                                "batch_sha256": report["source_sha256"],
                                "count_precision": c.get("profile_source_evidence", {}).get(
                                    "count_precision", {}
                                ),
                            },
                        )
                    )
                    counts["snapshots_created"] += 1
            for p in c["posts"]:
                key = f"{c['import_key']}:post:{p['shortcode']}"
                post = self.db.scalar(
                    sa.select(CreatorContentItem).where(CreatorContentItem.import_key == key)
                )
                if post is None:
                    post = CreatorContentItem(
                        id=UUID(p["id"]),
                        creator_id=creator.id,
                        social_account_id=account.id,
                        import_key=key,
                        external_content_id=p["shortcode"],
                        data_provenance=DataProvenance(c["provenance"]),
                    )
                    self.db.add(post)
                    counts["posts_created"] += 1
                elif post.creator_id != creator.id or post.data_provenance.value != c["provenance"]:
                    raise ValueError(
                        f"{c['handle']}/{p['shortcode']}: post ownership/provenance conflict"
                    )
                else:
                    counts["posts_updated"] += 1
                p["id"] = str(post.id)
                if p["caption"] is not None:
                    post.caption = p["caption"]
                if p["published_at"] is not None:
                    post.published_at = datetime.fromisoformat(p["published_at"])
                post.media_type = ContentType(p["media_type"])
                post.metrics_json = {
                    **(post.metrics_json or {}),
                    **{k: v for k, v in p["metrics"].items() if v is not None},
                }
                post.source_metadata = {
                    "raw_media": p["raw"],
                    "source_file": c["source_file"],
                    "batch_sha256": report["source_sha256"],
                    "external_id_kind": "instagram_shortcode",
                    "observed_at": next(
                        (
                            v.get("observed_at")
                            for v in p.get("source_evidence", {}).get("field_evidence", {}).values()
                            if v.get("observed_at")
                        ),
                        None,
                    ),
                    "source_evidence": p.get("source_evidence", {}),
                    "missing_source_fields": p["missing_fields"],
                }
            self.db.flush()
            c["missing_database_fields"] = [
                field
                for field in [
                    "bio",
                    "profile_image_url",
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
                    "user_id",
                ]
                if getattr(creator, field) is None or getattr(creator, field) in ("", [], {})
            ]
        return dict(counts)

    @staticmethod
    def image_url(creator):
        """Keep the complete original URL; migration 0010 removes the length limit."""
        value = creator["profile_image_url"]
        return value
