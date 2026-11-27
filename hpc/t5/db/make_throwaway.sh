#!/usr/bin/env bash
# Topic 5 throwaway database bb_t5_throwaway, in its own container on 127.0.0.1:56450.
# SOURCE: Supabase public schema, read-only dump 2026-11-28 (C:\bb_dumps\supabase_public_20261128.dump,
# made by hpc/t5/db/dump_supabase_readonly.sh; sha256 pinned below). It holds REAL user data:
# the dump stays outside the repo, nothing here prints rows or emails, delete dump + container
# after 6 Dec (docker rm -f -v bb-t5-throwaway). It is NOT the LOCAL COPY
# (127.0.0.1:55440/brandbridge). This script never connects to Supabase, the LOCAL COPY or Azure.
#
#   hpc/t5/db/make_throwaway.sh --stage restore --dump PATH [--port 56450] [--reset]
#   hpc/t5/db/make_throwaway.sh --stage ranker  --approved-by EMAIL [--port 56450]
#
# restore: start container bb-t5-throwaway (pgvector/pgvector:pg17), create bb_t5_throwaway,
#          stub roles anon / authenticated / service_role + CREATE EXTENSION vector SCHEMA public
#          (scripts/work_db/00_prepare.sql; the dump types columns as public.vector(384) and has
#          no extensions schema), pg_restore (--no-owner --no-privileges --exit-on-error),
#          check alembic_version, alembic upgrade head, ANALYZE.
#          Skipped from the dump: only the "SCHEMA - public" entry (public already exists in a
#          new database). The dump has no policies, no auth./storage./extensions. objects and no
#          role grants; its 5 "ENABLE ROW LEVEL SECURITY" entries restore as they are.
# ranker:  match_ranker register + activate scoring-v2 (you type "register weights" and
#          "activate weights": run it in YOUR terminal), match_ranker show, data manifest
#          (hpc/t5/reports/data/P0_manifest.json).
#
# The throwaway password is random, kept in <repo>/.env.t5 (gitignored by .env.*), never printed.
set -Eeuo pipefail
# Never exit silently: name the line and command that failed (no URL or password is in them).
trap 'rc=$?; echo "FAILED (exit $rc) at line $LINENO: $BASH_COMMAND" >&2' ERR
step() { echo "[$(date +%H:%M:%S)] $*"; }
# Git Bash: keep container paths such as /tmp/... as they are when calling docker.exe.
dk() { MSYS_NO_PATHCONV=1 docker "$@"; }
native() { if command -v cygpath > /dev/null; then cygpath -w "$1"; else printf %s "$1"; fi; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BACKEND="$ROOT/backend"
PY="$BACKEND/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$BACKEND/.venv/bin/python"
ENV_T5="$ROOT/.env.t5"
CONTAINER=bb-t5-throwaway
IMAGE=pgvector/pgvector:pg17
DB=bb_t5_throwaway
PORT=56450   # outside the Windows reserved TCP ranges (55428-55527 holds 55450)
SOURCE_LABEL="Supabase public schema, read-only dump 2026-11-28"
SOURCE_SHA256=d20946318f054937358b6a803d429e8dadeb0ef885c3a65a2348da7488661399
SOURCE_ALEMBIC=0019_active_role   # read from the dump with pg_restore; head is the same revision
SCORING="app/core/matching/config/scoring-v2.yaml"
STAGE=""; DUMP=""; APPROVER=""; RESET=0

while [ $# -gt 0 ]; do
  case "$1" in
    --stage) STAGE="$2"; shift 2 ;;
    --dump) DUMP="$2"; shift 2 ;;
    --approved-by) APPROVER="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --reset) RESET=1; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$STAGE" in restore|ranker) ;; *) echo "--stage restore|ranker is required" >&2; exit 2 ;; esac
[ "$PORT" != 55440 ] || { echo "Port 55440 is the LOCAL COPY server; pick another" >&2; exit 2; }

# Throwaway credentials (local only).
if [ ! -f "$ENV_T5" ]; then
  umask 077
  printf 'T5_POSTGRES_PASSWORD=%s\n' "$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')" > "$ENV_T5"
fi
T5_PW="$(sed -n 's/^T5_POSTGRES_PASSWORD=//p' "$ENV_T5")"
export DATABASE_URL="postgresql+psycopg://postgres:${T5_PW}@127.0.0.1:${PORT}/${DB}"
"$PY" "$ROOT/hpc/t5/db/guard.py"   # exits 3 if the target is not safe
psql_admin() { dk exec -i "$CONTAINER" psql -X -q -v ON_ERROR_STOP=1 -U postgres "$@"; }

restore() {
  [ -n "$DUMP" ] && [ -f "$DUMP" ] || { echo "--dump PATH is required and must exist" >&2; exit 2; }
  case "$(cd "$(dirname "$DUMP")" && pwd)" in
    "$ROOT"|"$ROOT"/*) echo "Refusing a dump inside the repo: keep it in C:\\bb_dumps" >&2; exit 1 ;;
  esac
  actual="$(sha256sum "$DUMP" | cut -d' ' -f1)"
  [ "$actual" = "$SOURCE_SHA256" ] \
    || { echo "sha256 of the dump is $actual, expected $SOURCE_SHA256 ($SOURCE_LABEL)" >&2; exit 1; }
  echo "Source: $SOURCE_LABEL  sha256 ok"

  if ! dk ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    dk run -d --name "$CONTAINER" -e POSTGRES_PASSWORD="$T5_PW" \
      -p "127.0.0.1:${PORT}:5432" "$IMAGE" > /dev/null
  fi
  bound="$(dk inspect --format '{{range $p, $b := .HostConfig.PortBindings}}{{range $b}}{{.HostPort}}{{end}}{{end}}' "$CONTAINER")"
  [ "$bound" = "$PORT" ] || { echo "$CONTAINER is bound to port $bound, not $PORT;" \
    "remove it first (docker rm -v $CONTAINER) if it holds nothing you need" >&2; exit 1; }
  dk start "$CONTAINER" > /dev/null
  for _ in $(seq 1 60); do dk exec "$CONTAINER" pg_isready -q -U postgres && break; sleep 2; done
  dk exec "$CONTAINER" pg_isready -q -U postgres || { echo "$CONTAINER not ready" >&2; exit 1; }

  exists="$(psql_admin -d postgres -At -c "SELECT 1 FROM pg_database WHERE datname='$DB'")"
  if [ "$exists" = 1 ]; then
    [ "$RESET" -eq 1 ] || { echo "$DB exists; re-run with --reset to recreate it" >&2; exit 1; }
    psql_admin -d postgres -c "DROP DATABASE $DB WITH (FORCE)"
  fi
  step "create database $DB"
  psql_admin -d postgres -c "CREATE DATABASE $DB"
  # Files go in with docker cp and run with psql -f (no stdin redirect into docker.exe, which
  # stopped the first run silently in a mintty terminal).
  step "copy prepare SQL and dump into the container"
  dk exec "$CONTAINER" rm -rf /tmp/t5restore
  dk exec "$CONTAINER" mkdir -p /tmp/t5restore
  dk cp "$(native "$ROOT/scripts/work_db/00_prepare.sql")" "$CONTAINER:/tmp/t5restore/00_prepare.sql"
  dk cp "$(native "$DUMP")" "$CONTAINER:/tmp/t5restore/source.dump"
  # Supabase stub roles + pgvector in public, as scripts/work_db/00_prepare.sql (no EXTENSION in the dump).
  step "stub roles anon/authenticated/service_role + CREATE EXTENSION vector SCHEMA public"
  dk exec "$CONTAINER" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d "$DB" \
    -f /tmp/t5restore/00_prepare.sql
  step "pg_restore (skipping only the 'SCHEMA - public' entry)"
  dk exec "$CONTAINER" bash -c "pg_restore -l /tmp/t5restore/source.dump \
    | grep -v ' SCHEMA - public ' > /tmp/t5restore/list"
  dk exec "$CONTAINER" pg_restore -U postgres -d "$DB" --no-owner --no-privileges \
    --exit-on-error -L /tmp/t5restore/list /tmp/t5restore/source.dump
  dk exec "$CONTAINER" rm -rf /tmp/t5restore

  got="$(psql_admin -d "$DB" -At -c "SELECT version_num FROM alembic_version")"
  [ "$got" = "$SOURCE_ALEMBIC" ] \
    || { echo "alembic_version after restore is '$got', expected $SOURCE_ALEMBIC" >&2; exit 1; }
  step "restored at $got; alembic upgrade head"
  (cd "$BACKEND" && "$PY" -m alembic upgrade head && "$PY" -m alembic current)
  step "ANALYZE"
  psql_admin -d "$DB" -c "ANALYZE"
  echo "Restore stage done: 127.0.0.1:${PORT}/${DB} from $SOURCE_LABEL"
}

ranker() {
  [ -n "$APPROVER" ] || { echo "--approved-by EMAIL (a user in the throwaway) is required" >&2; exit 2; }
  # Check the approver exists before anything is registered (prints yes/no only, never the email).
  found="$(T5_APPROVER="$APPROVER" "$PY" -c 'import os, sqlalchemy as sa
e = sa.create_engine(os.environ["DATABASE_URL"])
with e.connect() as c:
    n = c.execute(sa.text("SELECT count(*) FROM users WHERE email = :m"),
                  {"m": os.environ["T5_APPROVER"]}).scalar_one()
print("yes" if n == 1 else "no")')"
  [ "$found" = yes ] || { echo "Approver not found in the throwaway (exact email match); nothing registered" >&2; exit 1; }
  step "approver found"
  SHA12="$(sha256sum "$BACKEND/$SCORING" | cut -c1-12)"
  MV="scoring-v2@${SHA12}"
  cd "$BACKEND"
  if ! "$PY" -m scripts.match_ranker show | grep -q "\"$MV\""; then
    "$PY" -m scripts.match_ranker register --file "$SCORING" \
      --note "T5 throwaway bb_t5_throwaway, source $SOURCE_LABEL" --apply
  fi
  "$PY" -m scripts.match_ranker activate --model-version "$MV" --approved-by "$APPROVER" --apply \
    || echo "(activate refused or already active; see show below)"
  "$PY" -m scripts.match_ranker show
  "$PY" "$ROOT/hpc/t5/db/manifest.py" --source "$SOURCE_LABEL" --source-sha "$SOURCE_SHA256" \
    --out "$(native /c/bb_dumps/P0_manifest_full.json)" \
    --public-out "$ROOT/hpc/t5/reports/data/P0_manifest.json"
  echo "Throwaway ready: 127.0.0.1:${PORT}/${DB} (source $SOURCE_LABEL, expected model $MV)"
}

"$STAGE"
