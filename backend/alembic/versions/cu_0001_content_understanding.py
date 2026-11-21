"""Content understanding storage (Output01/02/03): one migration on top of main's head.

Replaces the branch-only revisions 0014_output01_storage … 0019_content_access_hardening
(squashed 21 November 2026). Product tables only; research data (corpus embeddings, review
queue) lives in the separate local `research` tree.

- taxonomy_terms: deployed copy of backend/app/core/taxonomy/brandbridge_taxonomy.json,
  upserted by (taxonomy_version, kind, term_id). Stored labels are term ids.
- content_model_versions: model registry; predictions reference it by UUID.
- content_item_predictions (Output01), content_item_commercial_predictions (Output02),
  content_item_language_predictions (Output03): immutable, unique per
  (content_item_id, model_version_id, input_sha256); input hash is 32 raw bytes.
- content_item_human_labels: append-only human review trail, one polymorphic target.
- creator_content_snapshots: immutable per-creator summaries with typed evidence columns.
- content_processing_jobs: durable post-sync queue.
- views creator_content_evidence_current, content_item_outputs_current.
- RLS on, no policies; privileges revoked from PUBLIC and Supabase browser roles.
"""

import json
from pathlib import Path

from alembic import op

revision = "cu_0001_content_understanding"
down_revision = "0014_search_representations"
branch_labels = None
depends_on = None

TAXONOMY_FILE = Path(__file__).resolve().parents[2] / "app/core/taxonomy/brandbridge_taxonomy.json"
TABLES = (
    "taxonomy_terms",
    "content_model_versions",
    "content_item_predictions",
    "content_item_commercial_predictions",
    "content_item_language_predictions",
    "content_item_human_labels",
    "creator_content_snapshots",
    "content_processing_jobs",
)
VIEWS = ("creator_content_evidence_current", "content_item_outputs_current")
FUNCTIONS = (
    "content_scored_labels_valid(jsonb, integer)",
    "content_term_exists(text, text)",
)
BROWSER_ROLES = ("anon", "authenticated")

FUNCTIONS_SQL = r"""
CREATE FUNCTION content_reject_history_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Content-understanding history is append-only'; END $$;

CREATE FUNCTION content_scored_labels_valid(value jsonb, cap integer) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE element jsonb; identifiers text[] := ARRAY[]::text[];
BEGIN
 IF jsonb_typeof(value) <> 'array' THEN RETURN false; END IF;
 IF cap IS NOT NULL AND jsonb_array_length(value) > cap THEN RETURN false; END IF;
 FOR element IN SELECT * FROM jsonb_array_elements(value) LOOP
  IF jsonb_typeof(element) <> 'object' OR jsonb_typeof(element->'id') IS DISTINCT FROM 'string'
   OR jsonb_typeof(element->'score') IS DISTINCT FROM 'number' THEN RETURN false; END IF;
  IF (element->>'score')::numeric NOT BETWEEN 0 AND 1 OR element->>'id' = ANY(identifiers) THEN
   RETURN false; END IF;
  identifiers := array_append(identifiers, element->>'id');
 END LOOP;
 RETURN true;
END $$;

CREATE FUNCTION content_term_exists(term_kind text, term text) RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
BEGIN
 RETURN term IS NULL OR EXISTS (SELECT 1 FROM taxonomy_terms t WHERE t.kind = term_kind AND t.term_id = term);
END $$;

CREATE FUNCTION content_check_prediction() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE actual_task text; expected_task text; element jsonb;
BEGIN
 SELECT task INTO actual_task FROM content_model_versions WHERE id = NEW.model_version_id;
 expected_task := CASE TG_TABLE_NAME
   WHEN 'content_item_predictions' THEN 'output01_caption'
   WHEN 'content_item_commercial_predictions' THEN 'output02_commercial_intent'
   ELSE 'output03_language' END;
 IF actual_task IS DISTINCT FROM expected_task THEN
   RAISE EXCEPTION 'Prediction model task % does not match %', actual_task, TG_TABLE_NAME;
 END IF;
 IF TG_TABLE_NAME = 'content_item_predictions' THEN
   IF NOT (content_term_exists('category', NEW.category_id)
       AND content_term_exists('subcategory', NEW.subcategory_id)
       AND content_term_exists('intent', NEW.intent_id)) THEN
     RAISE EXCEPTION 'Output01 label is not a taxonomy term';
   END IF;
   FOR element IN SELECT * FROM jsonb_array_elements(NEW.category_top3) LOOP
     IF NOT content_term_exists('category', element->>'id') THEN RAISE EXCEPTION 'Unknown category in top3'; END IF;
   END LOOP;
   FOR element IN SELECT * FROM jsonb_array_elements(NEW.subject_tags) LOOP
     IF NOT content_term_exists('subject_tag', element->>'id') THEN RAISE EXCEPTION 'Unknown subject tag'; END IF;
   END LOOP;
   FOR element IN SELECT * FROM jsonb_array_elements(NEW.editorial_formats) LOOP
     IF NOT content_term_exists('editorial_format', element->>'id') THEN RAISE EXCEPTION 'Unknown editorial format'; END IF;
   END LOOP;
 ELSIF TG_TABLE_NAME = 'content_item_commercial_predictions' THEN
   IF NOT content_term_exists('commercial_intent', NEW.commercial_intent_id) THEN
     RAISE EXCEPTION 'Commercial class is not a taxonomy term';
   END IF;
   IF NEW.dependency_prediction_id IS NOT NULL AND NOT EXISTS (
     SELECT 1 FROM content_item_predictions p JOIN content_model_versions m ON m.id = p.model_version_id
     WHERE p.id = NEW.dependency_prediction_id AND p.content_item_id = NEW.content_item_id
       AND p.input_sha256 = NEW.input_sha256 AND m.task = 'output01_caption') THEN
     RAISE EXCEPTION 'Commercial prediction dependency revision mismatch';
   END IF;
 ELSE
   IF NOT content_term_exists('language', NEW.language_group_id) THEN
     RAISE EXCEPTION 'Language group is not a taxonomy term';
   END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION content_check_human_label() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE previous uuid; target_item uuid; target_hash bytea;
BEGIN
 IF NEW.prediction_table = 'output01' THEN
   SELECT content_item_id, input_sha256 INTO target_item, target_hash FROM content_item_predictions WHERE id = NEW.prediction_id;
 ELSIF NEW.prediction_table = 'output02' THEN
   SELECT content_item_id, input_sha256 INTO target_item, target_hash FROM content_item_commercial_predictions WHERE id = NEW.prediction_id;
 ELSE
   SELECT content_item_id, input_sha256 INTO target_item, target_hash FROM content_item_language_predictions WHERE id = NEW.prediction_id;
 END IF;
 IF target_item IS NULL OR target_item <> NEW.content_item_id OR target_hash IS DISTINCT FROM NEW.input_sha256 THEN
   RAISE EXCEPTION 'Human review revision mismatch';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(NEW.content_item_id::text || ':' || NEW.head || ':' || encode(NEW.input_sha256, 'hex'), 0));
 SELECT h.id INTO previous FROM content_item_human_labels h
  WHERE h.content_item_id = NEW.content_item_id AND h.head = NEW.head AND h.input_sha256 = NEW.input_sha256
    AND NOT EXISTS (SELECT 1 FROM content_item_human_labels n WHERE n.supersedes_id = h.id)
  ORDER BY h.labelled_at DESC, h.id DESC LIMIT 1;
 IF NEW.supersedes_id IS DISTINCT FROM previous THEN
   RAISE EXCEPTION 'Supersedes must link the latest label for the same item, head and input revision';
 END IF;
 RETURN NEW;
END $$;
"""

TABLES_SQL = r"""
CREATE TABLE taxonomy_terms (
  taxonomy_version VARCHAR(16) NOT NULL,
  kind VARCHAR(24) NOT NULL,
  term_id VARCHAR(80) NOT NULL,
  parent_kind VARCHAR(24),
  parent_id VARCHAR(80),
  name VARCHAR(160) NOT NULL,
  definition TEXT,
  iso_codes TEXT[] DEFAULT '{}' NOT NULL,
  selectable BOOLEAN DEFAULT true NOT NULL,
  sort_order SMALLINT NOT NULL,
  PRIMARY KEY (taxonomy_version, kind, term_id),
  CONSTRAINT ck_taxonomy_kind CHECK (kind IN ('category','subcategory','subject_tag','editorial_format','intent','commercial_intent','language')),
  CONSTRAINT ck_taxonomy_parent CHECK ((parent_id IS NULL) = (parent_kind IS NULL)),
  CONSTRAINT ck_taxonomy_iso CHECK (kind = 'language' OR iso_codes = '{}'),
  CONSTRAINT fk_taxonomy_parent FOREIGN KEY (taxonomy_version, parent_kind, parent_id)
    REFERENCES taxonomy_terms (taxonomy_version, kind, term_id)
);
CREATE INDEX ix_taxonomy_kind_term ON taxonomy_terms (kind, term_id);

CREATE TABLE content_model_versions (
  id UUID NOT NULL,
  model_version VARCHAR(512) NOT NULL,
  task VARCHAR(40) NOT NULL,
  status VARCHAR(12) DEFAULT 'candidate' NOT NULL,
  taxonomy_version VARCHAR(32) NOT NULL,
  preprocessing_version VARCHAR(80) NOT NULL,
  output_schema_version VARCHAR(80) NOT NULL,
  encoder_id VARCHAR(160) NOT NULL,
  encoder_revision VARCHAR(64) NOT NULL,
  manifest_sha256 VARCHAR(64) NOT NULL,
  storage_uri TEXT NOT NULL,
  unavailable_label_ids TEXT[] DEFAULT '{}' NOT NULL,
  metrics JSONB DEFAULT '{}' NOT NULL,
  provenance VARCHAR(16) DEFAULT 'AI_DERIVED' NOT NULL,
  approved_by UUID,
  approved_at TIMESTAMP WITH TIME ZONE,
  validation_report_uri TEXT,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  activated_at TIMESTAMP WITH TIME ZONE,
  retired_at TIMESTAMP WITH TIME ZONE,
  PRIMARY KEY (id),
  CONSTRAINT uq_content_model_version UNIQUE (model_version),
  CONSTRAINT ck_cmv_task CHECK (task IN ('output01_caption','output02_commercial_intent','output03_language')),
  CONSTRAINT ck_cmv_status CHECK (status IN ('candidate','active','retired')),
  CONSTRAINT ck_cmv_manifest CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_cmv_provenance CHECK (provenance = 'AI_DERIVED'),
  CONSTRAINT ck_cmv_activation_approved CHECK (status <> 'active' OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL)),
  CONSTRAINT ck_cmv_commercial_review CHECK (NOT (task = 'output02_commercial_intent' AND status = 'active' AND metrics->>'validation_status' = 'not_human_reviewed')),
  FOREIGN KEY (approved_by) REFERENCES users (id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_cmv_active_task ON content_model_versions (task) WHERE status = 'active';

CREATE TABLE content_item_predictions (
  id UUID NOT NULL,
  content_item_id UUID NOT NULL,
  model_version_id UUID NOT NULL,
  input_sha256 BYTEA,
  input_index INTEGER NOT NULL,
  status VARCHAR(10) NOT NULL,
  error_code VARCHAR(80),
  gate_reason VARCHAR(160),
  head_execution_status JSONB NOT NULL,
  category_id VARCHAR(80),
  category_score FLOAT,
  category_top3 JSONB DEFAULT '[]' NOT NULL,
  subcategory_id VARCHAR(160),
  subcategory_score FLOAT,
  subject_tags JSONB DEFAULT '[]' NOT NULL,
  editorial_formats JSONB DEFAULT '[]' NOT NULL,
  intent_id VARCHAR(40),
  intent_score FLOAT,
  truncated BOOLEAN,
  original_token_count INTEGER,
  review_flags JSONB DEFAULT '[]' NOT NULL,
  predicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_cip_revision UNIQUE NULLS NOT DISTINCT (content_item_id, model_version_id, input_sha256),
  CONSTRAINT ck_cip_status CHECK (status IN ('completed','gated','failed')),
  CONSTRAINT ck_cip_hash CHECK (CASE WHEN input_sha256 IS NULL THEN status = 'failed' ELSE length(input_sha256) = 32 END),
  CONSTRAINT ck_cip_counts CHECK (input_index >= 0 AND (original_token_count IS NULL OR original_token_count >= 0)),
  CONSTRAINT ck_cip_scores CHECK (category_score BETWEEN 0 AND 1 AND subcategory_score BETWEEN 0 AND 1 AND intent_score BETWEEN 0 AND 1),
  CONSTRAINT ck_cip_label_lists CHECK (content_scored_labels_valid(category_top3, 3) AND content_scored_labels_valid(subject_tags, NULL) AND content_scored_labels_valid(editorial_formats, 2)),
  CONSTRAINT ck_cip_flags CHECK (jsonb_typeof(review_flags) = 'array' AND jsonb_typeof(head_execution_status) = 'object'),
  CONSTRAINT ck_cip_state CHECK (
    (status = 'completed' AND category_id IS NOT NULL AND category_score IS NOT NULL AND subcategory_id IS NOT NULL AND subcategory_score IS NOT NULL AND intent_id IS NOT NULL AND intent_score IS NOT NULL AND input_sha256 IS NOT NULL AND truncated IS NOT NULL AND original_token_count IS NOT NULL AND error_code IS NULL AND gate_reason IS NULL)
    OR (status = 'gated' AND category_id = 'unclear' AND category_score IS NULL AND gate_reason IS NOT NULL AND error_code IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags = '[]'::jsonb AND editorial_formats = '[]'::jsonb AND category_top3 = '[]'::jsonb)
    OR (status = 'failed' AND error_code IS NOT NULL AND category_id IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags = '[]'::jsonb AND editorial_formats = '[]'::jsonb AND category_top3 = '[]'::jsonb)),
  FOREIGN KEY (content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT,
  FOREIGN KEY (model_version_id) REFERENCES content_model_versions (id) ON DELETE RESTRICT
);
CREATE INDEX ix_cip_item ON content_item_predictions (content_item_id);
CREATE INDEX ix_cip_model_status ON content_item_predictions (model_version_id, status);

CREATE TABLE content_item_commercial_predictions (
  id UUID NOT NULL,
  content_item_id UUID NOT NULL,
  model_version_id UUID NOT NULL,
  input_sha256 BYTEA NOT NULL,
  input_index INTEGER NOT NULL,
  status VARCHAR(10) NOT NULL,
  error_code VARCHAR(80),
  needs_review BOOLEAN NOT NULL,
  score FLOAT,
  commercial_intent_id VARCHAR(32),
  confidence_band VARCHAR(8),
  decided_by VARCHAR(16),
  rule_name VARCHAR(80),
  sponsored_candidate VARCHAR(12),
  dependency_prediction_id UUID,
  evidence JSONB DEFAULT '{}' NOT NULL,
  predicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_ccp_revision UNIQUE (content_item_id, model_version_id, input_sha256),
  CONSTRAINT ck_ccp_status CHECK (status IN ('completed','gated','failed')),
  CONSTRAINT ck_ccp_hash CHECK (length(input_sha256) = 32),
  CONSTRAINT ck_ccp_score CHECK (input_index >= 0 AND (score IS NULL OR score BETWEEN 0 AND 1)),
  CONSTRAINT ck_ccp_class CHECK (commercial_intent_id IS NULL OR commercial_intent_id IN ('brand_sponsored','affiliate_marketplace','self_promotion','organic')),
  CONSTRAINT ck_ccp_band CHECK (confidence_band IS NULL OR confidence_band IN ('high','medium','low')),
  CONSTRAINT ck_ccp_decider CHECK (decided_by IS NULL OR decided_by IN ('RULE','MODEL','GATE_DEFAULT')),
  CONSTRAINT ck_ccp_evidence CHECK (jsonb_typeof(evidence) = 'object'),
  CONSTRAINT ck_ccp_state CHECK (
    (status = 'failed' AND error_code IS NOT NULL AND commercial_intent_id IS NULL AND score IS NULL AND confidence_band IS NULL AND decided_by IS NULL AND sponsored_candidate IS NULL)
    OR (status IN ('completed','gated') AND error_code IS NULL AND commercial_intent_id IS NOT NULL AND confidence_band IS NOT NULL AND decided_by IS NOT NULL AND sponsored_candidate IS NOT NULL)),
  CONSTRAINT ck_ccp_dependency CHECK (status = 'failed' OR dependency_prediction_id IS NOT NULL),
  CONSTRAINT ck_ccp_mapping CHECK (status = 'failed' OR sponsored_candidate = CASE WHEN commercial_intent_id = 'organic' THEN 'ORGANIC' WHEN commercial_intent_id IN ('brand_sponsored','affiliate_marketplace') AND confidence_band = 'high' THEN 'SPONSORED' ELSE 'UNKNOWN' END),
  CONSTRAINT ck_ccp_model_score CHECK (decided_by IS DISTINCT FROM 'MODEL' OR score IS NOT NULL),
  CONSTRAINT ck_ccp_rule_score CHECK (decided_by IS NULL OR decided_by = 'MODEL' OR score IS NULL),
  CONSTRAINT ck_ccp_gate_status CHECK ((status = 'gated') = (decided_by IS NOT DISTINCT FROM 'GATE_DEFAULT')),
  CONSTRAINT ck_ccp_gate_mapping CHECK (status <> 'gated' OR (commercial_intent_id = 'organic' AND confidence_band = 'low' AND needs_review)),
  FOREIGN KEY (content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT,
  FOREIGN KEY (model_version_id) REFERENCES content_model_versions (id) ON DELETE RESTRICT,
  FOREIGN KEY (dependency_prediction_id) REFERENCES content_item_predictions (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ccp_item ON content_item_commercial_predictions (content_item_id);
CREATE INDEX ix_ccp_model_status ON content_item_commercial_predictions (model_version_id, status);

CREATE TABLE content_item_language_predictions (
  id UUID NOT NULL,
  content_item_id UUID NOT NULL,
  model_version_id UUID NOT NULL,
  input_sha256 BYTEA NOT NULL,
  input_index INTEGER NOT NULL,
  status VARCHAR(10) NOT NULL,
  error_code VARCHAR(80),
  needs_review BOOLEAN NOT NULL,
  score FLOAT,
  language_group_id VARCHAR(64),
  script VARCHAR(16),
  iso_codes TEXT[] DEFAULT '{}' NOT NULL,
  label_source VARCHAR(8),
  rule_name VARCHAR(80),
  evidence JSONB DEFAULT '{}' NOT NULL,
  predicted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_clp_revision UNIQUE (content_item_id, model_version_id, input_sha256),
  CONSTRAINT ck_clp_status CHECK (status IN ('completed','gated','failed')),
  CONSTRAINT ck_clp_hash CHECK (length(input_sha256) = 32),
  CONSTRAINT ck_clp_score CHECK (input_index >= 0 AND (score IS NULL OR score BETWEEN 0 AND 1)),
  CONSTRAINT ck_clp_group CHECK (language_group_id IS NULL OR language_group_id IN ('english','hinglish','hindi','other_indian_languages_and_dialects','unclear')),
  CONSTRAINT ck_clp_script CHECK (script IS NULL OR script IN ('Latin','Devanagari','Mixed','Other Indic','None')),
  CONSTRAINT ck_clp_source CHECK (label_source IS NULL OR label_source IN ('RULE','MODEL')),
  CONSTRAINT ck_clp_evidence CHECK (jsonb_typeof(evidence) = 'object'),
  CONSTRAINT ck_clp_state CHECK (
    (status = 'failed' AND error_code IS NOT NULL AND language_group_id IS NULL AND script IS NULL AND label_source IS NULL AND score IS NULL AND iso_codes = '{}')
    OR (status IN ('completed','gated') AND error_code IS NULL AND language_group_id IS NOT NULL AND script IS NOT NULL AND label_source IS NOT NULL)),
  CONSTRAINT ck_clp_rule_score CHECK (label_source IS DISTINCT FROM 'RULE' OR score IS NULL),
  CONSTRAINT ck_clp_gate CHECK (status <> 'gated' OR (language_group_id = 'unclear' AND label_source = 'RULE' AND score IS NULL)),
  FOREIGN KEY (content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT,
  FOREIGN KEY (model_version_id) REFERENCES content_model_versions (id) ON DELETE RESTRICT
);
CREATE INDEX ix_clp_item ON content_item_language_predictions (content_item_id);
CREATE INDEX ix_clp_model_status ON content_item_language_predictions (model_version_id, status);

CREATE TABLE content_item_human_labels (
  id UUID NOT NULL,
  content_item_id UUID NOT NULL,
  prediction_table VARCHAR(10) NOT NULL,
  prediction_id UUID NOT NULL,
  input_sha256 BYTEA NOT NULL,
  head VARCHAR(32) NOT NULL,
  label_value JSONB NOT NULL,
  labelled_by UUID NOT NULL,
  labelled_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  source VARCHAR(24) NOT NULL,
  supersedes_id UUID,
  PRIMARY KEY (id),
  CONSTRAINT uq_chl_supersedes UNIQUE (supersedes_id),
  CONSTRAINT ck_chl_hash CHECK (length(input_sha256) = 32),
  CONSTRAINT ck_chl_head CHECK (head IN ('category','subcategory','subject_tags','editorial_format','intent','commercial_intent','language_group','script')),
  CONSTRAINT ck_chl_source CHECK (source IN ('review_queue','manual')),
  CONSTRAINT ck_chl_target CHECK (
    (prediction_table = 'output01' AND head IN ('category','subcategory','subject_tags','editorial_format','intent'))
    OR (prediction_table = 'output02' AND head = 'commercial_intent')
    OR (prediction_table = 'output03' AND head IN ('language_group','script'))),
  CONSTRAINT ck_chl_value_type CHECK (
    (head IN ('category','subcategory','intent','commercial_intent','language_group','script') AND jsonb_typeof(label_value) = 'string')
    OR (head IN ('subject_tags','editorial_format') AND jsonb_typeof(label_value) = 'array')),
  CONSTRAINT ck_chl_format_cap CHECK (head <> 'editorial_format' OR jsonb_array_length(label_value) <= 2),
  FOREIGN KEY (content_item_id) REFERENCES creator_content_items (id) ON DELETE RESTRICT,
  FOREIGN KEY (labelled_by) REFERENCES users (id) ON DELETE RESTRICT,
  FOREIGN KEY (supersedes_id) REFERENCES content_item_human_labels (id) ON DELETE RESTRICT
);
CREATE INDEX ix_chl_item_head_input ON content_item_human_labels (content_item_id, head, input_sha256, labelled_at);

CREATE TABLE creator_content_snapshots (
  id UUID NOT NULL,
  creator_id UUID NOT NULL,
  contract_hash VARCHAR(64) NOT NULL,
  input_digest VARCHAR(64) NOT NULL,
  policy_version VARCHAR(64) NOT NULL,
  model_version_ids UUID[] NOT NULL,
  summary JSONB DEFAULT '{}' NOT NULL,
  posts_analysed INTEGER NOT NULL,
  evidence_category_ids TEXT[] DEFAULT '{}' NOT NULL,
  evidence_iso_codes TEXT[] DEFAULT '{}' NOT NULL,
  sponsored_share NUMERIC(5, 4),
  sufficient_support BOOLEAN NOT NULL,
  data_provenance VARCHAR(16) DEFAULT 'AI_DERIVED' NOT NULL,
  computed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_ccs_input UNIQUE (creator_id, contract_hash, input_digest),
  CONSTRAINT ck_ccs_hashes CHECK (contract_hash ~ '^[0-9a-f]{64}$' AND input_digest ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_ccs_counts CHECK (posts_analysed >= 0 AND (sponsored_share IS NULL OR sponsored_share BETWEEN 0 AND 1)),
  CONSTRAINT ck_ccs_provenance CHECK (data_provenance = 'AI_DERIVED'),
  FOREIGN KEY (creator_id) REFERENCES creator_profiles (id) ON DELETE RESTRICT
);
CREATE INDEX ix_ccs_latest ON creator_content_snapshots (creator_id, computed_at);

CREATE TABLE content_processing_jobs (
  id UUID NOT NULL,
  account_id UUID NOT NULL,
  requested_generation INTEGER DEFAULT 1 NOT NULL,
  processed_generation INTEGER DEFAULT 0 NOT NULL,
  status VARCHAR(16) DEFAULT 'pending' NOT NULL,
  lease_token UUID,
  lease_until TIMESTAMP WITH TIME ZONE,
  attempts INTEGER DEFAULT 0 NOT NULL,
  error_code VARCHAR(80),
  result JSONB DEFAULT '{}' NOT NULL,
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT uq_content_job_account UNIQUE (account_id),
  CONSTRAINT ck_content_job_status CHECK (status IN ('pending','running','completed','failed')),
  CONSTRAINT ck_content_job_generations CHECK (requested_generation >= processed_generation AND processed_generation >= 0 AND attempts >= 0),
  FOREIGN KEY (account_id) REFERENCES social_accounts (id) ON DELETE RESTRICT
);
CREATE INDEX ix_content_job_pending ON content_processing_jobs (status, updated_at);
"""

TRIGGERS_SQL = r"""
CREATE TRIGGER trg_cip_immutable BEFORE UPDATE OR DELETE ON content_item_predictions FOR EACH ROW EXECUTE FUNCTION content_reject_history_mutation();
CREATE TRIGGER trg_ccp_immutable BEFORE UPDATE OR DELETE ON content_item_commercial_predictions FOR EACH ROW EXECUTE FUNCTION content_reject_history_mutation();
CREATE TRIGGER trg_clp_immutable BEFORE UPDATE OR DELETE ON content_item_language_predictions FOR EACH ROW EXECUTE FUNCTION content_reject_history_mutation();
CREATE TRIGGER trg_chl_immutable BEFORE UPDATE OR DELETE ON content_item_human_labels FOR EACH ROW EXECUTE FUNCTION content_reject_history_mutation();
CREATE TRIGGER trg_ccs_immutable BEFORE UPDATE OR DELETE ON creator_content_snapshots FOR EACH ROW EXECUTE FUNCTION content_reject_history_mutation();
CREATE TRIGGER trg_cip_check BEFORE INSERT ON content_item_predictions FOR EACH ROW EXECUTE FUNCTION content_check_prediction();
CREATE TRIGGER trg_ccp_check BEFORE INSERT ON content_item_commercial_predictions FOR EACH ROW EXECUTE FUNCTION content_check_prediction();
CREATE TRIGGER trg_clp_check BEFORE INSERT ON content_item_language_predictions FOR EACH ROW EXECUTE FUNCTION content_check_prediction();
CREATE TRIGGER trg_chl_check BEFORE INSERT ON content_item_human_labels FOR EACH ROW EXECUTE FUNCTION content_check_human_label();
"""

VIEWS_SQL = r"""
CREATE VIEW creator_content_evidence_current AS
SELECT DISTINCT ON (s.creator_id)
  s.creator_id, s.id AS snapshot_id, s.computed_at, s.policy_version, s.model_version_ids,
  s.posts_analysed, s.evidence_category_ids, s.evidence_iso_codes, s.sponsored_share,
  s.sufficient_support, s.data_provenance
FROM creator_content_snapshots s
ORDER BY s.creator_id, s.computed_at DESC, s.id DESC;

CREATE VIEW content_item_outputs_current AS
SELECT i.id AS content_item_id, i.creator_id,
  o1.id AS output01_prediction_id, o1.model_version_id AS output01_model_version_id,
  o1.status AS output01_status, o1.category_id, o1.subcategory_id, o1.intent_id,
  o2.id AS output02_prediction_id, o2.model_version_id AS output02_model_version_id,
  o2.status AS output02_status, o2.commercial_intent_id, o2.confidence_band, o2.sponsored_candidate,
  o3.id AS output03_prediction_id, o3.model_version_id AS output03_model_version_id,
  o3.status AS output03_status, o3.language_group_id, o3.script, o3.iso_codes
FROM creator_content_items i
LEFT JOIN LATERAL (SELECT * FROM content_item_predictions p WHERE p.content_item_id = i.id
                   ORDER BY p.predicted_at DESC, p.id DESC LIMIT 1) o1 ON true
LEFT JOIN LATERAL (SELECT * FROM content_item_commercial_predictions p WHERE p.content_item_id = i.id
                   ORDER BY p.predicted_at DESC, p.id DESC LIMIT 1) o2 ON true
LEFT JOIN LATERAL (SELECT * FROM content_item_language_predictions p WHERE p.content_item_id = i.id
                   ORDER BY p.predicted_at DESC, p.id DESC LIMIT 1) o3 ON true
WHERE o1.id IS NOT NULL OR o2.id IS NOT NULL OR o3.id IS NOT NULL;
"""


def _literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "ARRAY[" + ",".join(_literal(v) for v in value) + "]::text[]" if value else "'{}'::text[]"
    return "'" + str(value).replace("'", "''") + "'"


def seed_taxonomy_sql(path=TAXONOMY_FILE):
    """Idempotent upsert of every term in the taxonomy file (parents first)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    version = data["taxonomy_version"]
    counter = {}
    ordered = []
    for term in data["terms"]:
        counter[term["kind"]] = counter.get(term["kind"], -1) + 1
        ordered.append((term, counter[term["kind"]]))
    rows = []
    for term, sort_order in sorted(ordered, key=lambda pair: pair[0].get("parent_id") is not None):
        kind = term["kind"]
        rules = term.get("rules") or {}
        parent = term.get("parent_id")
        rows.append(
            "("
            + ",".join(
                _literal(v)
                for v in (
                    version,
                    kind,
                    term["id"],
                    "category" if parent else None,
                    parent,
                    term["name"],
                    term.get("definition") or None,
                    list(rules.get("iso_codes", [])) if kind == "language" else [],
                    bool(rules.get("selectable", True)),
                    sort_order,
                )
            )
            + ")"
        )
    return (
        "INSERT INTO taxonomy_terms (taxonomy_version, kind, term_id, parent_kind, parent_id, name, "
        "definition, iso_codes, selectable, sort_order) VALUES\n"
        + ",\n".join(rows)
        + "\nON CONFLICT (taxonomy_version, kind, term_id) DO UPDATE SET "
        "parent_kind = EXCLUDED.parent_kind, parent_id = EXCLUDED.parent_id, name = EXCLUDED.name, "
        "definition = EXCLUDED.definition, iso_codes = EXCLUDED.iso_codes, "
        "selectable = EXCLUDED.selectable, sort_order = EXCLUDED.sort_order"
    )


def harden_sql():
    names = ", ".join(TABLES + VIEWS)
    statements = [f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in TABLES]
    statements.append(f"REVOKE ALL ON TABLE {names} FROM PUBLIC")
    statements.append(f"REVOKE EXECUTE ON FUNCTION {', '.join(FUNCTIONS)} FROM PUBLIC")
    roles = ", ".join(f"'{r}'" for r in BROWSER_ROLES)
    statements.append(
        "DO $$ DECLARE browser_role text; BEGIN "
        f"FOREACH browser_role IN ARRAY ARRAY[{roles}] LOOP "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = browser_role) THEN "
        f"EXECUTE format('REVOKE ALL ON TABLE {names} FROM %I', browser_role); "
        f"EXECUTE format('REVOKE EXECUTE ON FUNCTION {', '.join(FUNCTIONS)} FROM %I', browser_role); "
        "END IF; END LOOP; END $$"
    )
    return statements


def upgrade() -> None:
    op.execute(FUNCTIONS_SQL)
    op.execute(TABLES_SQL)
    op.execute(TRIGGERS_SQL)
    op.execute(VIEWS_SQL)
    op.execute(seed_taxonomy_sql())
    for statement in harden_sql():
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM content_item_predictions) "
        "OR EXISTS (SELECT 1 FROM content_item_commercial_predictions) "
        "OR EXISTS (SELECT 1 FROM content_item_language_predictions) "
        "OR EXISTS (SELECT 1 FROM content_item_human_labels) "
        "OR EXISTS (SELECT 1 FROM creator_content_snapshots) "
        "OR EXISTS (SELECT 1 FROM content_processing_jobs) THEN "
        "RAISE EXCEPTION 'Refusing to discard content-understanding history'; END IF; END $$"
    )
    for view in reversed(VIEWS):
        op.execute(f"DROP VIEW {view}")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
    for function in (
        "content_check_human_label()",
        "content_check_prediction()",
        "content_term_exists(text, text)",
        "content_scored_labels_valid(jsonb, integer)",
        "content_reject_history_mutation()",
    ):
        op.execute(f"DROP FUNCTION {function}")
