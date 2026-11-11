-- 00: Supabase stub roles and pgvector, as in the freeze image (brandbridge-freeze:v1 00_roles.sql).
-- Runs inside brandbridge-work as the postgres superuser, against the empty "brandbridge" database.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
END
$$;
CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;
