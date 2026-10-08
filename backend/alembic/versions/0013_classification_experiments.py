"""Separate immutable classification configuration/run/source/score storage."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='0013_classification_experiments'
down_revision='0012_annotation_facility'
branch_labels=None
depends_on=None


def upgrade():
 op.create_table('classification_experiment_configs',
  sa.Column('id',sa.UUID(),primary_key=True),sa.Column('fingerprint',sa.String(64),nullable=False,unique=True),
  sa.Column('model_id',sa.String(250),nullable=False),sa.Column('model_revision',sa.String(64),nullable=False),
  sa.Column('policy_version',sa.String(40),nullable=False),sa.Column('specification',JSONB(),nullable=False),
  sa.Column('created_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()))
 op.create_index('ix_classification_experiment_configs_model_id','classification_experiment_configs',['model_id'])
 op.create_table('classification_experiment_runs',
  sa.Column('id',sa.UUID(),primary_key=True),sa.Column('configuration_id',sa.UUID(),sa.ForeignKey('classification_experiment_configs.id'),nullable=False),
  sa.Column('source_export_id',sa.String(64),nullable=False),sa.Column('bundle_hash',sa.String(64),nullable=False),
  sa.Column('dataset_hash',sa.String(64),nullable=False),sa.Column('payload_hash',sa.String(64),nullable=False),
  sa.Column('post_count',sa.Integer(),nullable=False),sa.Column('status',sa.String(24),nullable=False),
  sa.Column('imported_by',sa.String(160),nullable=False),sa.Column('metadata_json',JSONB(),nullable=False),
  sa.Column('imported_at',sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
  sa.CheckConstraint("status = 'completed'",name='ck_classification_completed'))
 for field in ('source_export_id','dataset_hash'):op.create_index('ix_classification_experiment_runs_'+field,'classification_experiment_runs',[field])
 op.create_table('classification_experiment_items',
  sa.Column('id',sa.UUID(),primary_key=True),sa.Column('run_id',sa.UUID(),sa.ForeignKey('classification_experiment_runs.id',ondelete='CASCADE'),nullable=False),
  sa.Column('post_id',sa.String(250),nullable=False),sa.Column('caption_hash',sa.String(64),nullable=False),
  sa.Column('caption',sa.Text(),nullable=False),sa.Column('source_snapshot',JSONB(),nullable=False),
  sa.Column('prediction_metadata',JSONB(),nullable=False),sa.UniqueConstraint('run_id','post_id',name='uq_classification_run_post'))
 for field in ('run_id','post_id','caption_hash'):op.create_index('ix_classification_experiment_items_'+field,'classification_experiment_items',[field])
 op.create_table('classification_experiment_scores',
  sa.Column('id',sa.UUID(),primary_key=True),sa.Column('item_id',sa.UUID(),sa.ForeignKey('classification_experiment_items.id',ondelete='CASCADE'),nullable=False),
  sa.Column('dimension',sa.String(60),nullable=False),sa.Column('label',sa.String(250),nullable=False),
  sa.Column('score',sa.Float(),nullable=False),sa.Column('selected',sa.Boolean(),nullable=False),
  sa.UniqueConstraint('item_id','dimension','label',name='uq_classification_item_label'),
  sa.CheckConstraint('score >= 0 AND score <= 1',name='ck_classification_score_range'))
 for field in ('item_id','dimension','label'):op.create_index('ix_classification_experiment_scores_'+field,'classification_experiment_scores',[field])


def downgrade():
 for name in ('scores','items','runs','configs'):op.drop_table('classification_experiment_'+name)
