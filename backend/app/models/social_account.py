"""Database mapping for social_accounts."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column, synonym

from app.database.base import Base
from app.models.enums import DataProvenance, InitiatedBy, Platform


class SocialAccount(Base):
    __tablename__ = "social_accounts"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    # Whose account this is: creator_profiles.id or brand_profiles.id, told apart by
    # profile_kind. There is no foreign key: triggers (migration 0011) check the owner exists
    # and delete a profile's accounts with it.
    profile_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    profile_kind: Mapped[InitiatedBy] = mapped_column(
        sa.Enum(InitiatedBy, native_enum=False, length=8, validate_strings=True),
        nullable=False,
        server_default=sa.text("'CREATOR'"),
        default=InitiatedBy.CREATOR,
    )
    # Creator code reads and writes creator_id; it is the same column (profile_id). New code
    # should use profile_id with profile_kind.
    creator_id = synonym("profile_id")
    platform: Mapped[Platform] = mapped_column(
        sa.Enum(Platform, native_enum=False, length=16, validate_strings=True), nullable=False
    )
    # NULL only for a brand's Instagram added by handle (no sign-in, so no account ID).
    external_account_id: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)
    handle: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    profile_url: Mapped[str | None] = mapped_column(sa.String(500), nullable=True)
    account_type: Mapped[str | None] = mapped_column(sa.String(24), nullable=True)
    verified_by_oauth: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("false")
    )
    token_ciphertext: Mapped[bytes | None] = mapped_column(sa.LargeBinary(), nullable=True)
    granted_scopes: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    token_expires_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )
    sync_status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'NEVER'")
    )
    data_provenance: Mapped[DataProvenance] = mapped_column(
        sa.Enum(DataProvenance, native_enum=False, length=24, validate_strings=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.UniqueConstraint("platform", "external_account_id", name="uq_social_platform_account"),
        sa.Index("ix_social_profile", "profile_kind", "profile_id"),
        # Handles can repeat for accounts with a platform id (renames, per-app ids); the handle is
        # the identity, and unique, only for an account saved without an id (migration 0011).
        sa.Index("ix_social_handle", "platform", sa.text("lower(handle)")),
        sa.Index(
            "uq_social_handle_only",
            "platform",
            sa.text("lower(handle)"),
            unique=True,
            postgresql_where=sa.text("external_account_id IS NULL"),
            sqlite_where=sa.text("external_account_id IS NULL"),
        ),
        sa.CheckConstraint(
            "external_account_id IS NOT NULL OR profile_kind = 'BRAND'",
            name="ck_social_external_id",
        ),
    )
