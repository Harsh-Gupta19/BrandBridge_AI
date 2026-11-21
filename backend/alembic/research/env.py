"""Local research tree (schema `research`): explicit connection only.

Never reads the application DATABASE_URL or .env, so it cannot run against Supabase by
accident. Callers pass `config.attributes["connection"]` (see app/research_migrations.py).
"""

from alembic import context

config = context.config
connection = config.attributes["connection"]
connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS research")
context.configure(
    connection=connection,
    version_table="alembic_version",
    version_table_schema="research",
)
with context.begin_transaction():
    context.run_migrations()
