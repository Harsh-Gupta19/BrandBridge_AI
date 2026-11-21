"""SQL for Phase4 snapshots and jobs; no commits or model inference."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.models.content_analysis import ContentProcessingJob, CreatorContentSnapshot
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.output01_storage import (
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentModelVersion,
)
from app.models.output02_03_storage import CommercialIntentPrediction, LanguagePredictionRecord
from app.models.social_account import SocialAccount
from app.models.user import User


class ContentAnalysisRepository:
    def __init__(self, db):
        self.db = db

    def profile(self, creator_id):
        return self.db.get(CreatorProfile, creator_id)

    def creators(self):
        return list(self.db.scalars(sa.select(CreatorProfile.id).order_by(CreatorProfile.id)))

    def accounts_for_item(self, item_id):
        creator = (
            sa.select(CreatorContentItem.creator_id)
            .where(CreatorContentItem.id == item_id)
            .scalar_subquery()
        )
        return list(
            self.db.scalars(
                sa.select(SocialAccount.id).where(
                    SocialAccount.profile_id == creator, SocialAccount.profile_kind == "CREATOR"
                )
            )
        )

    def account(self, account_id):
        return self.db.get(SocialAccount, account_id)

    def identity_rows(self):
        return list(
            self.db.execute(
                sa.select(
                    CreatorProfile.id,
                    CreatorProfile.user_id,
                    User.is_active,
                    SocialAccount.platform,
                    SocialAccount.external_account_id,
                    SocialAccount.verified_by_oauth,
                )
                .join(User, User.id == CreatorProfile.user_id)
                .outerjoin(
                    SocialAccount,
                    sa.and_(
                        SocialAccount.profile_id == CreatorProfile.id,
                        SocialAccount.profile_kind == "CREATOR",
                    ),
                )
            )
        )

    def item_metadata(self, creator_id):
        return list(
            self.db.execute(
                sa.select(
                    CreatorContentItem.id,
                    CreatorContentItem.creator_id,
                    CreatorContentItem.metrics_json["output01_shadow_role"].astext.label("role"),
                ).where(CreatorContentItem.creator_id == creator_id)
            )
        )

    def items(self, creator_id, ids):
        return list(
            self.db.scalars(
                sa.select(CreatorContentItem)
                .where(CreatorContentItem.creator_id == creator_id, CreatorContentItem.id.in_(ids))
                .order_by(CreatorContentItem.id)
            )
        )

    def model_id(self, version):
        return self.db.scalar(
            sa.select(ContentModelVersion.id).where(ContentModelVersion.model_version == version)
        )

    def model_versions(self, ids):
        rows = self.db.execute(
            sa.select(ContentModelVersion.id, ContentModelVersion.model_version).where(
                ContentModelVersion.id.in_(ids)
            )
        )
        return dict(rows.all())

    def predictions(self, ids, versions):
        result = {}
        for output, table in [
            ("01", ContentItemPrediction),
            ("02", CommercialIntentPrediction),
            ("03", LanguagePredictionRecord),
        ]:
            result[output] = {
                (r.content_item_id, r.input_hash): r
                for r in self.db.scalars(
                    sa.select(table).where(
                        table.content_item_id.in_(ids),
                        table.model_version_id == self.model_id(versions[output]),
                    )
                )
            }
        return result

    def reviews(self, ids):
        h = sa.orm.aliased(ContentItemHumanLabel)
        return list(
            self.db.scalars(
                sa.select(ContentItemHumanLabel).where(
                    ContentItemHumanLabel.content_item_id.in_(ids),
                    ~sa.exists(sa.select(h.id).where(h.supersedes_id == ContentItemHumanLabel.id)),
                )
            )
        )

    def latest(self, creator_id, contract):
        return self.db.scalar(
            sa.select(CreatorContentSnapshot)
            .where(
                CreatorContentSnapshot.creator_id == creator_id,
                CreatorContentSnapshot.contract_hash == contract,
            )
            .order_by(CreatorContentSnapshot.computed_at.desc(), CreatorContentSnapshot.id.desc())
            .limit(1)
        )

    def matching_snapshot(self, creator_id, contract, input_digest):
        return self.db.scalar(
            sa.select(CreatorContentSnapshot).where(
                CreatorContentSnapshot.creator_id == creator_id,
                CreatorContentSnapshot.contract_hash == contract,
                CreatorContentSnapshot.input_digest == input_digest,
            )
        )

    def lock_creator(self, creator_id):
        self.db.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": "creator-aggregate:" + str(creator_id)},
        )

    def save_snapshot(self, values):
        identity = self.db.scalar(
            insert(CreatorContentSnapshot)
            .values(id=uuid4(), **values)
            .on_conflict_do_nothing(index_elements=["creator_id", "contract_hash", "input_digest"])
            .returning(CreatorContentSnapshot.id)
        )
        return identity

    def enqueue(self, account_id):
        table = ContentProcessingJob
        stmt = insert(table).values(id=uuid4(), account_id=account_id)
        self.db.execute(
            stmt.on_conflict_do_update(
                index_elements=["account_id"],
                set_={
                    "requested_generation": table.requested_generation + 1,
                    "status": sa.case((table.status == "running", "running"), else_="pending"),
                    "error_code": None,
                    "attempts": sa.case((table.status == "running", table.attempts), else_=0),
                    "updated_at": sa.func.now(),
                },
            )
        )

    def claim(self, lease_seconds=900):
        table = ContentProcessingJob
        now = datetime.now(UTC)
        self.db.execute(
            sa.update(table)
            .where(
                table.status == "running",
                table.lease_until < now,
                table.attempts >= 3,
            )
            .values(
                status="failed",
                lease_until=None,
                lease_token=None,
                error_code="lease_expired_retry_limit",
            )
        )
        row = self.db.scalar(
            sa.select(table)
            .where(
                table.requested_generation > table.processed_generation,
                table.attempts < 3,
                sa.or_(
                    table.status == "pending",
                    sa.and_(table.status == "running", table.lease_until < now),
                ),
            )
            .order_by(table.updated_at)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
            .limit(1)
        )
        if row is None:
            return None
        row.status = "running"
        row.attempts += 1
        row.lease_token = uuid4()
        row.lease_until = now + timedelta(seconds=lease_seconds)
        self.db.flush()
        return row

    def heartbeat(self, identity, token, seconds=900):
        return self.db.execute(
            sa.update(ContentProcessingJob)
            .where(
                ContentProcessingJob.id == identity,
                ContentProcessingJob.lease_token == token,
                ContentProcessingJob.status == "running",
            )
            .values(lease_until=datetime.now(UTC) + timedelta(seconds=seconds))
        ).rowcount

    def finish(self, identity, token, generation, result, error=None):
        table = ContentProcessingJob
        values = {
            "lease_token": None,
            "lease_until": None,
            "result": result,
            "updated_at": sa.func.now(),
            "error_code": error,
        }
        if error:
            values["status"] = sa.case((table.attempts < 3, "pending"), else_="failed")
        else:
            values.update(
                processed_generation=generation,
                status=sa.case(
                    (table.requested_generation > generation, "pending"), else_="completed"
                ),
                attempts=0,
            )
        return self.db.execute(
            sa.update(table)
            .where(table.id == identity, table.lease_token == token)
            .values(**values)
        ).rowcount
