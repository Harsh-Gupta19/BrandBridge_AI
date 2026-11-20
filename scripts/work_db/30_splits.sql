-- 30: schema "splits" from the shipped splits, same as the freeze image's 30_splits.sh.
-- Paths point at the files restore_work_db copies into the container (/tmp/bbrestore).
BEGIN;
CREATE SCHEMA splits;
COMMENT ON SCHEMA splits IS 'BrandBridge split v1 (seed brandbridge-split-v2): train on train, tune on validation, test once.';
CREATE TABLE splits.brand_split (
  brand_id uuid PRIMARY KEY REFERENCES public.brand_profiles (id),
  split text NOT NULL CHECK (split IN ('train', 'validation', 'test')));
CREATE TABLE splits.campaign_split (
  campaign_id uuid PRIMARY KEY REFERENCES public.campaigns (id),
  split text NOT NULL CHECK (split IN ('train', 'validation', 'test')));
CREATE TABLE splits.creator_role (
  creator_id uuid PRIMARY KEY REFERENCES public.creator_profiles (id),
  role text NOT NULL CHECK (role IN ('pool', 'test_only')),
  reason text,
  CHECK ((role = 'pool') = (reason IS NULL)));

CREATE TEMP TABLE j AS SELECT pg_read_file('/tmp/bbrestore/splits/splits_v1.json')::jsonb AS d;
INSERT INTO splits.brand_split (brand_id, split)
  SELECT b::uuid, s FROM j, unnest(ARRAY['train', 'validation', 'test']) s, jsonb_array_elements_text(j.d -> s -> 'brand_ids') b;
INSERT INTO splits.creator_role (creator_id, role, reason)
  SELECT x::uuid, 'pool', NULL FROM j, jsonb_array_elements_text(j.d -> 'creators' -> 'pool') x
  UNION ALL
  SELECT (e ->> 'id')::uuid, 'test_only', e ->> 'reason' FROM j, jsonb_array_elements(j.d -> 'creators' -> 'test_only') e;

CREATE TEMP TABLE c_stage (campaign_id uuid, brand_id uuid, vertical text, status text, split text);
\copy c_stage (campaign_id, brand_id, vertical, status) FROM '/tmp/bbrestore/splits/train.csv' WITH (FORMAT csv, HEADER true)
UPDATE c_stage SET split = 'train' WHERE split IS NULL;
\copy c_stage (campaign_id, brand_id, vertical, status) FROM '/tmp/bbrestore/splits/validation.csv' WITH (FORMAT csv, HEADER true)
UPDATE c_stage SET split = 'validation' WHERE split IS NULL;
\copy c_stage (campaign_id, brand_id, vertical, status) FROM '/tmp/bbrestore/splits/test.csv' WITH (FORMAT csv, HEADER true)
UPDATE c_stage SET split = 'test' WHERE split IS NULL;
INSERT INTO splits.campaign_split (campaign_id, split) SELECT campaign_id, split FROM c_stage;

CREATE VIEW splits.train_campaigns AS
  SELECT c.* FROM public.campaigns c JOIN splits.campaign_split s ON s.campaign_id = c.id WHERE s.split = 'train';
CREATE VIEW splits.validation_campaigns AS
  SELECT c.* FROM public.campaigns c JOIN splits.campaign_split s ON s.campaign_id = c.id WHERE s.split = 'validation';
CREATE VIEW splits.test_campaigns AS
  SELECT c.* FROM public.campaigns c JOIN splits.campaign_split s ON s.campaign_id = c.id WHERE s.split = 'test';
CREATE VIEW splits.trainable_creators AS
  SELECT cp.* FROM public.creator_profiles cp JOIN splits.creator_role r ON r.creator_id = cp.id WHERE r.role = 'pool';
COMMIT;
