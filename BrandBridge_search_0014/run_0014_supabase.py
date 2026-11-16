"""Apply Mayank's 0014_search_representations to Supabase with his guarded SQL files (local helper, not committed).

Run from the repository root, after the patch is applied:
    backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py preflight --env .env.search.supabase
    backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py upgrade   --env .env.search.supabase --confirm
    backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py verify    --env .env.search.supabase
    backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py rollback  --env .env.search.supabase --confirm

Settings file keys: DATABASE_URL (server-side writer, SSL; never printed), EXPECTED_DATABASE_HOST (must equal
the URL host), optional EXPECTED_DATABASE_USER (recommended with the shared pooler).
"""
import argparse
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

SQL = Path("docs/search/sql")
BEFORE, AFTER = "0013_brand_vertical", "0014_search_representations"


def settings(env_file, allow_local):
    if not Path(env_file).is_file():
        raise SystemExit(f"Settings file not found: {env_file}")
    v = {k: x for k, x in dotenv_values(env_file).items() if x}
    if "DATABASE_URL" not in v:
        raise SystemExit("DATABASE_URL is missing from the settings file.")
    url = make_url(v["DATABASE_URL"])
    if not v.get("EXPECTED_DATABASE_HOST") or url.host != v["EXPECTED_DATABASE_HOST"]:
        raise SystemExit("EXPECTED_DATABASE_HOST is missing or does not match DATABASE_URL.")
    if v.get("EXPECTED_DATABASE_USER") and url.username != v["EXPECTED_DATABASE_USER"]:
        raise SystemExit("EXPECTED_DATABASE_USER does not match DATABASE_URL.")
    if not allow_local and url.host in (None, "", "localhost", "127.0.0.1"):
        raise SystemExit("This helper targets Supabase; --allow-local is only for a local test database.")
    print(f"Target host: {url.host} | database: {url.database}")
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def run_file(dsn, name, show):
    with psycopg.connect(dsn, autocommit=True) as conn:  # the file has its own BEGIN/COMMIT and guards
        cur, n = conn.execute((SQL / name).read_text(encoding="utf-8")), 0
        while True:
            if show and cur.description:
                n += 1
                print(f"\n-- {name} result {n}: " + " | ".join(c.name for c in cur.description))
                rows = cur.fetchall()
                for r in rows:
                    print("   " + " | ".join("" if x is None else str(x) for x in r))
                if not rows:
                    print("   (no rows)")
            if not cur.nextset():
                break


def one(dsn, sql):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql).fetchone()


def preflight(dsn):
    rev = one(dsn, "SELECT version_num FROM public.alembic_version")[0]
    vec = one(dsn, "SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    t = one(dsn, "SELECT to_regclass('public.brand_representations') IS NOT NULL, "
                 "to_regclass('public.campaign_representations') IS NOT NULL")
    cols = one(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND "
                    "table_name = 'creator_representations' AND column_name IN "
                    "('source_hash','encoder_revision','recipe_version','embedding_role')")[0]
    creators = one(dsn, "SELECT count(*), count(*) FILTER (WHERE is_current) FROM public.creator_representations")
    print(f"alembic revision                 : {rev}")
    print(f"pgvector                         : {vec[0] if vec else 'NOT INSTALLED'}")
    print(f"brand_representations            : {'exists' if t[0] else 'missing'}")
    print(f"campaign_representations         : {'exists' if t[1] else 'missing'}")
    print(f"creator_representations 0014 cols: {cols} of 4")
    print(f"creator_representations rows     : {creators[0]} ({creators[1]} current) - kept, marked 'legacy'")
    if rev == BEFORE and not any(t) and cols == 0:
        print("\nREADY: upgrade --confirm will apply 0014_search_representations")
    elif rev == AFTER and all(t) and cols == 4:
        print("\nAlready at 0014_search_representations: run verify.")
    else:
        print("\nSTOP: unexpected state; investigate before changing anything.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["preflight", "upgrade", "verify", "rollback"])
    ap.add_argument("--env", required=True)
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--allow-local", action="store_true")
    a = ap.parse_args()
    dsn = settings(a.env, a.allow_local)
    if a.command in ("upgrade", "rollback") and not a.confirm:
        raise SystemExit(f"{a.command} changes the database: add --confirm.")
    if a.command == "preflight":
        preflight(dsn)
    elif a.command == "verify":
        run_file(dsn, "0014_verify.sql", show=True)
    else:
        run_file(dsn, "0014_upgrade.sql" if a.command == "upgrade" else "0014_rollback.sql", show=False)
        print(f"{a.command} done; revision now {one(dsn, 'SELECT version_num FROM public.alembic_version')[0]}")


if __name__ == "__main__":
    main()
