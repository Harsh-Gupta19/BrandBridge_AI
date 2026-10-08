"""Separate experiment tables; never share annotation-decision storage."""
from datetime import datetime
from uuid import UUID, uuid4
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database.base import Base

JSON=sa.JSON().with_variant(JSONB(),'postgresql')

class Configuration(Base):
 __tablename__='classification_experiment_configs'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 fingerprint:Mapped[str]=mapped_column(sa.String(64),unique=True)
 model_id:Mapped[str]=mapped_column(sa.String(250),index=True)
 model_revision:Mapped[str]=mapped_column(sa.String(64))
 policy_version:Mapped[str]=mapped_column(sa.String(40))
 specification:Mapped[dict]=mapped_column(JSON)
 created_at:Mapped[datetime]=mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())

class Run(Base):
 __tablename__='classification_experiment_runs'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True)
 configuration_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_experiment_configs.id'))
 dataset_id:Mapped[UUID | None]=mapped_column(sa.ForeignKey('classification_datasets.id'),nullable=True,index=True)
 source_export_id:Mapped[str]=mapped_column(sa.String(64),index=True)
 bundle_hash:Mapped[str]=mapped_column(sa.String(64))
 dataset_hash:Mapped[str]=mapped_column(sa.String(64),index=True)
 payload_hash:Mapped[str]=mapped_column(sa.String(64))
 post_count:Mapped[int]=mapped_column(sa.Integer())
 status:Mapped[str]=mapped_column(sa.String(24),default='completed')
 imported_by:Mapped[str]=mapped_column(sa.String(160))
 metadata_json:Mapped[dict]=mapped_column(JSON)
 imported_at:Mapped[datetime]=mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())
 __table_args__=(sa.CheckConstraint("status = 'completed'",name='ck_classification_completed'),)

class Item(Base):
 __tablename__='classification_experiment_items'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 run_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_experiment_runs.id',ondelete='CASCADE'),index=True)
 post_id:Mapped[str]=mapped_column(sa.String(250),index=True)
 caption_hash:Mapped[str]=mapped_column(sa.String(64),index=True)
 caption:Mapped[str]=mapped_column(sa.Text())
 source_snapshot:Mapped[dict]=mapped_column(JSON)
 prediction_metadata:Mapped[dict]=mapped_column(JSON)
 __table_args__=(sa.UniqueConstraint('run_id','post_id',name='uq_classification_run_post'),)

class Score(Base):
 __tablename__='classification_experiment_scores'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 item_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_experiment_items.id',ondelete='CASCADE'),index=True)
 dimension:Mapped[str]=mapped_column(sa.String(60),index=True)
 label:Mapped[str]=mapped_column(sa.String(250),index=True)
 score:Mapped[float]=mapped_column(sa.Float())
 selected:Mapped[bool]=mapped_column(sa.Boolean())
 __table_args__=(sa.UniqueConstraint('item_id','dimension','label',name='uq_classification_item_label'),sa.CheckConstraint('score >= 0 AND score <= 1',name='ck_classification_score_range'))

class Dataset(Base):
 __tablename__='classification_datasets'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 name:Mapped[str]=mapped_column(sa.String(200))
 content_hash:Mapped[str]=mapped_column(sa.String(64),index=True)
 source_kind:Mapped[str]=mapped_column(sa.String(40))
 source_info:Mapped[dict]=mapped_column(JSON)
 label_schema:Mapped[dict]=mapped_column(JSON)
 created_by:Mapped[str]=mapped_column(sa.String(160))
 created_at:Mapped[datetime]=mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())

class DatasetItem(Base):
 __tablename__='classification_dataset_items'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 dataset_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_datasets.id',ondelete='CASCADE'),index=True)
 post_id:Mapped[str]=mapped_column(sa.String(250),index=True)
 caption_hash:Mapped[str]=mapped_column(sa.String(64))
 caption:Mapped[str]=mapped_column(sa.Text())
 ordinal:Mapped[int]=mapped_column(sa.Integer())
 snapshot:Mapped[dict]=mapped_column(JSON)
 __table_args__=(sa.UniqueConstraint('dataset_id','post_id',name='uq_classification_dataset_post'),)

class ReferenceSet(Base):
 __tablename__='classification_reference_sets'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 dataset_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_datasets.id'),index=True)
 version:Mapped[int]=mapped_column(sa.Integer())
 name:Mapped[str]=mapped_column(sa.String(200))
 options:Mapped[dict]=mapped_column(JSON)
 coverage:Mapped[dict]=mapped_column(JSON)
 source_reviews:Mapped[list]=mapped_column(JSON)
 reference_hash:Mapped[str]=mapped_column(sa.String(64))
 created_by:Mapped[str]=mapped_column(sa.String(160))
 created_at:Mapped[datetime]=mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())
 __table_args__=(sa.UniqueConstraint('dataset_id','version',name='uq_classification_reference_version'),)

class ReferenceLabel(Base):
 __tablename__='classification_reference_labels'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 reference_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_reference_sets.id',ondelete='CASCADE'),index=True)
 post_id:Mapped[str]=mapped_column(sa.String(250))
 caption_hash:Mapped[str]=mapped_column(sa.String(64))
 dimension:Mapped[str]=mapped_column(sa.String(60))
 labels:Mapped[list]=mapped_column(JSON)
 provenance:Mapped[list]=mapped_column(JSON)
 __table_args__=(sa.UniqueConstraint('reference_id','post_id','dimension',name='uq_classification_reference_post_dimension'),)

class Comparison(Base):
 __tablename__='classification_comparisons'
 id:Mapped[UUID]=mapped_column(sa.Uuid(),primary_key=True,default=uuid4)
 dataset_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_datasets.id'))
 reference_id:Mapped[UUID]=mapped_column(sa.ForeignKey('classification_reference_sets.id'))
 run_ids:Mapped[list]=mapped_column(JSON)
 specification:Mapped[dict]=mapped_column(JSON)
 results:Mapped[dict]=mapped_column(JSON)
 created_by:Mapped[str]=mapped_column(sa.String(160))
 created_at:Mapped[datetime]=mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())
