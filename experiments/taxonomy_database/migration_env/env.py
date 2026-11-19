"""Explicit connection only; never reads application DATABASE_URL or .env."""

from alembic import context

config = context.config
connection = config.attributes["connection"]
context.configure(
    connection=connection,
    version_table="alembic_version",
    version_table_schema="annotation",
)
with context.begin_transaction():
    context.run_migrations()
