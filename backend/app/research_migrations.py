"""Run the local research Alembic tree on an explicit connection (never DATABASE_URL)."""

from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
HEAD = "research_0001"


def research_config(connection):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic/research"))
    cfg.set_main_option("version_locations", str(BACKEND / "alembic/versions/research"))
    cfg.attributes["connection"] = connection
    return cfg


def upgrade(connection, target: str = "head") -> None:
    from alembic import command

    command.upgrade(research_config(connection), target)


def downgrade(connection, target: str = "base") -> None:
    from alembic import command

    command.downgrade(research_config(connection), target)


def available(db) -> bool:
    """True when the local research tables exist (never in Supabase)."""
    import sqlalchemy as sa

    return bool(
        db.scalar(sa.text("SELECT to_regclass('research.content_item_embeddings') IS NOT NULL"))
    )
