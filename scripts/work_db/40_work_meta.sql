-- 40: record which freeze this work database came from.
CREATE TABLE IF NOT EXISTS public.work_meta (
  image_id text NOT NULL,
  splits_sha text NOT NULL,
  restored_at timestamptz NOT NULL DEFAULT now()
);
-- image_id and splits_sha are psql variables that scripts/restore_work_db.sh sets from the
-- freeze image actually used (v1 or v2) and the shipped splits_v1.json.
INSERT INTO public.work_meta (image_id, splits_sha, restored_at) VALUES (
  :'image_id',
  :'splits_sha',
  now()
);
