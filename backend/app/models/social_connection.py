"""Database mapping for social_connections."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.models.enums import Platform


class SocialConnection(TimestampMixin, Base):
    """One attempt to connect a social account, from "Connect" to the data being saved.

    The row is the shared state between the API that starts a connection, the OAuth callback
    (which may arrive on another host, e.g. the ngrok tunnel) and the background worker that
    reads the account. Because it lives in the database, none of them needs process memory.

    Lifecycle: AUTHORIZING -> READING_PROFILE -> READING_POSTS -> DONE (or FAILED/CANCELLED).
    At DONE ``payload`` holds the collected platform data. Saving the creator profile with this
    connection's id runs the platform adapter, which writes social_accounts,
    social_metric_snapshots and creator_content_items; then ``payload`` is cleared and
    ``social_account_id`` points at the saved account.
    """

    __tablename__ = "social_connections"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    creator_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Who is connecting: CREATOR (creator_id) or BRAND (brand_id). A brand connection reads the
    # account's profile and followers only, never its posts.
    profile_kind: Mapped[str] = mapped_column(
        sa.String(8), nullable=False, server_default=sa.text("'CREATOR'"), default="CREATOR"
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    platform: Mapped[Platform] = mapped_column(
        sa.Enum(Platform, native_enum=False, length=16, validate_strings=True), nullable=False
    )
    # OAUTH or PUBLIC_LOOKUP (ConnectionMode in app/schemas/integration.py).
    mode: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    # ConnectionStage in app/schemas/integration.py.
    stage: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    handle: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    # YouTube channel id, Instagram user id or Bluesky DID, once known.
    external_account_id: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)

    # OAuth bookkeeping. The state is single-use; secrets are AES-GCM encrypted.
    oauth_state: Mapped[str | None] = mapped_column(sa.String(128), nullable=True, unique=True)
    pkce_verifier_ciphertext: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    credentials_ciphertext: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )

    # Progress shown in the connect dialog.
    progress: Mapped[int] = mapped_column(
        sa.SmallInteger(), nullable=False, server_default=sa.text("0"), default=0
    )
    progress_message: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    posts_read: Mapped[int] = mapped_column(
        sa.Integer(), nullable=False, server_default=sa.text("0"), default=0
    )
    posts_total: Mapped[int] = mapped_column(
        sa.Integer(), nullable=False, server_default=sa.text("0"), default=0
    )
    error: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)

    # A small summary for the dialog (handle, name, followers); never tokens.
    preview: Mapped[dict[str, Any]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'{}'"), default=dict
    )
    # The collected platform data, waiting to be saved to the creator profile.
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB(), nullable=True)

    social_account_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("social_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    imported_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    __table_args__ = (sa.Index("ix_social_connection_user", "user_id", "created_at"),)
