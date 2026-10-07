# ruff: noqa: E501
"""Add fixed annotation tasks, suggestions, reviewer decisions and revision history."""

from alembic import op

revision = "0012_annotation_facility"
down_revision = "0011_text_embeddings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "\nCREATE TABLE annotation_tasks (\n\tid UUID NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\ttask_type VARCHAR(120) NOT NULL, \n\tcreated_by VARCHAR(160) NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tfilters JSONB NOT NULL, \n\tlabel_schema JSONB NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_annotation_task_name CHECK (length(trim(name)) > 0)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_annotation_tasks_task_type ON annotation_tasks (task_type)")
    op.execute(
        "\nCREATE TABLE annotation_task_items (\n\tid UUID NOT NULL, \n\ttask_id UUID NOT NULL, \n\tsource_id UUID NOT NULL, \n\tcreator_id UUID NOT NULL, \n\tcaption TEXT NOT NULL, \n\tcaption_hash VARCHAR(64) NOT NULL, \n\tsnapshot JSONB NOT NULL, \n\tordinal INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_annotation_task_source UNIQUE (task_id, source_id), \n\tFOREIGN KEY(task_id) REFERENCES annotation_tasks (id) ON DELETE CASCADE\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_annotation_task_items_source_id ON annotation_task_items (source_id)"
    )
    op.execute(
        "\nCREATE TABLE annotation_suggestions (\n\tid UUID NOT NULL, \n\titem_id UUID NOT NULL, \n\tbatch_id UUID NOT NULL, \n\tpayload_hash VARCHAR(64) NOT NULL, \n\tpayload JSONB NOT NULL, \n\timported_by VARCHAR(160) NOT NULL, \n\timported_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_annotation_suggestion_hash UNIQUE (item_id, payload_hash), \n\tFOREIGN KEY(item_id) REFERENCES annotation_task_items (id) ON DELETE CASCADE\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE annotation_suggestion_exposures (\n\tid UUID NOT NULL, \n\titem_id UUID NOT NULL, \n\treviewer_key VARCHAR(160) NOT NULL, \n\tsuggestion_id UUID NOT NULL, \n\tseen_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_annotation_exposure UNIQUE (item_id, reviewer_key, suggestion_id), \n\tFOREIGN KEY(item_id) REFERENCES annotation_task_items (id) ON DELETE CASCADE, \n\tFOREIGN KEY(suggestion_id) REFERENCES annotation_suggestions (id)\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE annotation_decisions (\n\tid UUID NOT NULL, \n\titem_id UUID NOT NULL, \n\treviewer_key VARCHAR(160) NOT NULL, \n\treviewer VARCHAR(160) NOT NULL, \n\tstatus VARCHAR(24) NOT NULL, \n\torigin VARCHAR(24) NOT NULL, \n\tpayload JSONB NOT NULL, \n\trevision INTEGER NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_annotation_item_reviewer UNIQUE (item_id, reviewer_key), \n\tCONSTRAINT ck_annotation_status CHECK (status IN ('Saved','Draft','Skipped','Needs another look')), \n\tCONSTRAINT ck_annotation_origin CHECK (origin IN ('human independent','AI-assisted')), \n\tFOREIGN KEY(item_id) REFERENCES annotation_task_items (id) ON DELETE CASCADE\n)\n\n"
    )
    op.execute(
        "\nCREATE TABLE annotation_decision_history (\n\tid UUID NOT NULL, \n\tdecision_id UUID NOT NULL, \n\trevision INTEGER NOT NULL, \n\tpayload JSONB NOT NULL, \n\tsaved_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT uq_annotation_revision UNIQUE (decision_id, revision), \n\tFOREIGN KEY(decision_id) REFERENCES annotation_decisions (id) ON DELETE CASCADE\n)\n\n"
    )


def downgrade():
    op.drop_table("annotation_decision_history")
    op.drop_table("annotation_decisions")
    op.drop_table("annotation_suggestion_exposures")
    op.drop_table("annotation_suggestions")
    op.drop_table("annotation_task_items")
    op.drop_table("annotation_tasks")
