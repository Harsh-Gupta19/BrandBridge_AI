"""Frozen classification datasets, reference-label versions and comparison audits."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0014_classification_datasets'
down_revision='0013_classification_experiments'
branch_labels=None
depends_on=None


def upgrade():
 op.create_table('classification_datasets',sa.Column('id',sa.UUID(),primary_key=True),
  sa.Column('name',sa.String(200),nullable=False),sa.Column('content_hash',sa.String(64),nullable=False),
  sa.Column('source_kind',sa.String(40),nullable=False),sa.Column('source_info',JSONB(),nullable=False),
  sa.Column('label_schema',JSONB(),nullable=False),sa.Column('created_by',sa.String(160),nullable=False),
  sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
 op.create_index('ix_classification_datasets_content_hash','classification_datasets',['content_hash'])
 op.create_table('classification_dataset_items',sa.Column('id',sa.UUID(),primary_key=True),
  sa.Column('dataset_id',sa.UUID(),sa.ForeignKey('classification_datasets.id',ondelete='CASCADE'),nullable=False),
  sa.Column('post_id',sa.String(250),nullable=False),sa.Column('caption_hash',sa.String(64),nullable=False),
  sa.Column('caption',sa.Text(),nullable=False),sa.Column('ordinal',sa.Integer(),nullable=False),
  sa.Column('snapshot',JSONB(),nullable=False),sa.UniqueConstraint('dataset_id','post_id',name='uq_classification_dataset_post'))
 for f in ('dataset_id','post_id'):op.create_index('ix_classification_dataset_items_'+f,'classification_dataset_items',[f])
 op.create_table('classification_reference_sets',sa.Column('id',sa.UUID(),primary_key=True),
  sa.Column('dataset_id',sa.UUID(),sa.ForeignKey('classification_datasets.id'),nullable=False),
  sa.Column('version',sa.Integer(),nullable=False),sa.Column('name',sa.String(200),nullable=False),
  sa.Column('options',JSONB(),nullable=False),sa.Column('coverage',JSONB(),nullable=False),sa.Column('source_reviews',JSONB(),nullable=False),
  sa.Column('reference_hash',sa.String(64),nullable=False),sa.Column('created_by',sa.String(160),nullable=False),
  sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
  sa.UniqueConstraint('dataset_id','version',name='uq_classification_reference_version'))
 op.create_index('ix_classification_reference_sets_dataset_id','classification_reference_sets',['dataset_id'])
 op.create_table('classification_reference_labels',sa.Column('id',sa.UUID(),primary_key=True),
  sa.Column('reference_id',sa.UUID(),sa.ForeignKey('classification_reference_sets.id',ondelete='CASCADE'),nullable=False),
  sa.Column('post_id',sa.String(250),nullable=False),sa.Column('caption_hash',sa.String(64),nullable=False),
  sa.Column('dimension',sa.String(60),nullable=False),sa.Column('labels',JSONB(),nullable=False),sa.Column('provenance',JSONB(),nullable=False),
  sa.UniqueConstraint('reference_id','post_id','dimension',name='uq_classification_reference_post_dimension'))
 op.create_index('ix_classification_reference_labels_reference_id','classification_reference_labels',['reference_id'])
 op.create_table('classification_comparisons',sa.Column('id',sa.UUID(),primary_key=True),
  sa.Column('dataset_id',sa.UUID(),sa.ForeignKey('classification_datasets.id'),nullable=False),
  sa.Column('reference_id',sa.UUID(),sa.ForeignKey('classification_reference_sets.id'),nullable=False),
  sa.Column('run_ids',JSONB(),nullable=False),sa.Column('specification',JSONB(),nullable=False),sa.Column('results',JSONB(),nullable=False),
  sa.Column('created_by',sa.String(160),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
 op.add_column('classification_experiment_runs',sa.Column('dataset_id',sa.UUID(),nullable=True))
 op.create_foreign_key('fk_classification_run_dataset','classification_experiment_runs','classification_datasets',['dataset_id'],['id'])
 op.create_index('ix_classification_experiment_runs_dataset_id','classification_experiment_runs',['dataset_id'])


def downgrade():
 op.drop_index('ix_classification_experiment_runs_dataset_id',table_name='classification_experiment_runs')
 op.drop_constraint('fk_classification_run_dataset','classification_experiment_runs',type_='foreignkey')
 op.drop_column('classification_experiment_runs','dataset_id')
 for name in ('classification_comparisons','classification_reference_labels','classification_reference_sets','classification_dataset_items','classification_datasets'):op.drop_table(name)
