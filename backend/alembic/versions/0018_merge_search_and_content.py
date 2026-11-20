"""Join search representations and content-understanding migration histories.

Both parents are already published revisions. This merge performs no DDL or
DML; upgrading an existing installation applies only its missing parent branch.
"""

revision = "0018_merge_search_and_content"
down_revision = ("0017_creator_output_aggregates", "0014_search_representations")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
