-- 40: record which freeze this work database came from.
CREATE TABLE IF NOT EXISTS public.work_meta (
  image_id text NOT NULL,
  splits_sha text NOT NULL,
  restored_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.work_meta (image_id, splits_sha, restored_at) VALUES (
  'sha256:c20b9339f557522786e3fe735616aed143f5655e50e82fc957c2bebbef0ed109',
  '6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8',
  now()
);
