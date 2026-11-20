"""Hide the content-understanding tables from Supabase's browser roles.

Supabase publishes every ``public`` table through its REST API and grants the browser roles
``anon`` and ``authenticated`` access to new tables by default. FastAPI reads and writes these
tables over its own server-side connection (the table owner, which bypasses RLS), so browsers
never need them. Like ``0014_search_representations`` does for the search tables, this enables
row-level security with no policies and revokes direct privileges from ``PUBLIC`` and, when
those roles exist (Supabase only), from ``anon`` and ``authenticated``. On plain PostgreSQL
the role-specific part is skipped. No table, column or row changes.

Downgrade disables row-level security again. It does not re-grant anything (to PUBLIC or the browser
roles): re-exposing model outputs and review data is never an automatic rollback step.
"""

from alembic import op

revision = "0019_content_access_hardening"
down_revision = "0018_merge_search_and_content"
branch_labels = None
depends_on = None

TABLES = (
    "ml_model_versions",
    "content_item_predictions",
    "content_item_embeddings",
    "content_item_human_labels",
    "content_item_review_queue",
    "creator_content_analysis",
    "content_item_commercial_intent_predictions",
    "content_item_language_predictions",
    "creator_output_snapshots",
    "content_processing_jobs",
)
# Plain (non-trigger) function; Supabase would expose it through /rpc.
FUNCTIONS = ("output01_scored_labels_valid(jsonb, integer)",)
BROWSER_ROLES = ("anon", "authenticated")


def upgrade() -> None:
    tables = ", ".join(TABLES)
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON TABLE {tables} FROM PUBLIC")
    functions = ", ".join(FUNCTIONS)
    # PostgreSQL grants EXECUTE to PUBLIC by default; the owner (the backend) keeps it.
    op.execute(f"REVOKE EXECUTE ON FUNCTION {functions} FROM PUBLIC")
    roles = ", ".join(f"'{role}'" for role in BROWSER_ROLES)
    op.execute(
        f"""
DO $$
DECLARE browser_role text;
BEGIN
    FOREACH browser_role IN ARRAY ARRAY[{roles}] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = browser_role) THEN
            EXECUTE format('REVOKE ALL ON TABLE {tables} FROM %I', browser_role);
            EXECUTE format('REVOKE EXECUTE ON FUNCTION {functions} FROM %I', browser_role);
        END IF;
    END LOOP;
END $$
"""
    )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
