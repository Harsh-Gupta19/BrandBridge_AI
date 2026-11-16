#!/usr/bin/env bash
# Restore the frozen dump (brandbridge_freeze_v2.dump by default; v1 via FREEZE_CONTAINER=freeze DUMP_NAME=... DUMP_SHA256=...) into the local, writable work database
# brandbridge-work (infra/docker/docker-compose.work.yml, 127.0.0.1:5436). Model development only:
# this never touches Supabase or the read-only freeze container.
#
#   scripts/restore_work_db.sh [--dump PATH] [--reset]
#
# WORK_POSTGRES_PASSWORD is read from the root .env by docker compose; it is never printed.
# --reset drops and recreates the "brandbridge" database inside brandbridge-work first.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$ROOT/infra/docker/docker-compose.work.yml")
CONTAINER=brandbridge-work
FREEZE_CONTAINER="${FREEZE_CONTAINER:-freeze_v2}"
DUMP_NAME="${DUMP_NAME:-brandbridge_freeze_v2.dump}"
DUMP_SHA256="${DUMP_SHA256:-080d82a2bbf38e674e22bba899fa9e66811097ef4d6c7b32b94e0e51b7f51cb2}"
BB_DATA="${BB_DATA:-$HOME/brandbridge_data_v2}"
DUMP=""
RESET=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dump) DUMP="$2"; shift 2 ;;
    --reset) RESET=1; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

[ -f "$ENV_FILE" ] || { echo "No .env at $ENV_FILE" >&2; exit 1; }
grep -Eq '^WORK_POSTGRES_PASSWORD=.+' "$ENV_FILE" \
  || { echo "Set WORK_POSTGRES_PASSWORD in $ENV_FILE first." >&2; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 1. Find the frozen dump (never the raw dump under raw/).
if [ -z "$DUMP" ]; then
  for candidate in "$BB_DATA/$DUMP_NAME" \
                   "$HOME/Downloads/brandbridge_image_v1/$DUMP_NAME" \
                   "$HOME/Downloads/brandbridge_freeze/$DUMP_NAME"; do
    if [ -f "$candidate" ]; then DUMP="$candidate"; break; fi
  done
fi
if [ -z "$DUMP" ]; then
  echo "No local $DUMP_NAME; copying it out of the $FREEZE_CONTAINER container."
  docker cp "$FREEZE_CONTAINER:/opt/brandbridge/data/$DUMP_NAME" "$TMP/$DUMP_NAME"
  DUMP="$TMP/$DUMP_NAME"
fi
case "$DUMP" in
  */raw/*|*brandbridge_raw_*) echo "Refusing the raw dump $DUMP: use $DUMP_NAME." >&2; exit 1 ;;
esac
actual="$(sha256sum "$DUMP" | cut -d' ' -f1)"
[ "$actual" = "$DUMP_SHA256" ] \
  || { echo "sha256 of $DUMP is $actual, expected $DUMP_SHA256" >&2; exit 1; }
echo "Dump: $DUMP (sha256 ok)"

# Splits and clamp files come from the same freeze data folder as the Parquet export.
DATA_DIR="$BB_DATA"
# v2 ships clamp_t1.sql (empty: nothing lies after T1); v1 shipped clamp_t0.sql.
CLAMP="${CLAMP:-parquet/clamp_t1.sql}"
[ -f "$DATA_DIR/$CLAMP" ] || CLAMP=parquet/clamp_t0.sql
for f in "$CLAMP" splits/splits_v1.json splits/train.csv splits/validation.csv splits/test.csv; do
  [ -f "$DATA_DIR/$f" ] || { echo "Missing $DATA_DIR/$f (set BB_DATA)" >&2; exit 1; }
done

# 2. Start brandbridge-work and wait until it accepts connections.
"${COMPOSE[@]}" up -d
for _ in $(seq 1 60); do
  if docker exec "$CONTAINER" pg_isready -q -U postgres -d brandbridge; then break; fi
  sleep 2
done
docker exec "$CONTAINER" pg_isready -q -U postgres -d brandbridge \
  || { echo "$CONTAINER did not become ready" >&2; exit 1; }

psql_admin() { docker exec -i "$CONTAINER" psql -X -q -v ON_ERROR_STOP=1 -U postgres "$@"; }

already="$(psql_admin -d brandbridge -At -c "SELECT to_regclass('public.alembic_version') IS NOT NULL")"
if [ "$already" = "t" ]; then
  if [ "$RESET" -ne 1 ]; then
    echo "brandbridge-work already holds a restore. Re-run with --reset to recreate it." >&2
    exit 1
  fi
  echo "Resetting the brandbridge database inside $CONTAINER."
  psql_admin -d postgres -c "DROP DATABASE brandbridge WITH (FORCE)"
  psql_admin -d postgres -c "CREATE DATABASE brandbridge"
fi

# 3. Copy the dump, SQL and split files into the container.
docker exec "$CONTAINER" rm -rf /tmp/bbrestore
docker exec "$CONTAINER" mkdir -p /tmp/bbrestore/parquet /tmp/bbrestore/splits
docker cp "$DUMP" "$CONTAINER:/tmp/bbrestore/$DUMP_NAME"
docker cp "$DATA_DIR/$CLAMP" "$CONTAINER:/tmp/bbrestore/parquet/clamp.sql"
for f in splits_v1.json train.csv validation.csv test.csv; do
  docker cp "$DATA_DIR/splits/$f" "$CONTAINER:/tmp/bbrestore/splits/$f"
done
docker cp "$ROOT/scripts/work_db/." "$CONTAINER:/tmp/bbrestore/sql/"

# 4. Roles + pgvector, restore (skipping the dump's own CREATE SCHEMA public), clamp, splits, work_meta.
psql_admin -d brandbridge -f /tmp/bbrestore/sql/00_prepare.sql
docker exec "$CONTAINER" bash -c "pg_restore -l /tmp/bbrestore/$DUMP_NAME | grep -v ' SCHEMA - public ' > /tmp/bbrestore/restore.list"
docker exec "$CONTAINER" pg_restore -U postgres -d brandbridge --no-owner --no-privileges \
  --exit-on-error -L /tmp/bbrestore/restore.list "/tmp/bbrestore/$DUMP_NAME"
psql_admin -d brandbridge -f /tmp/bbrestore/parquet/clamp.sql
psql_admin -d brandbridge -f /tmp/bbrestore/sql/30_splits.sql
IMAGE_ID="$(docker inspect --format '{{.Image}}' "$FREEZE_CONTAINER" 2>/dev/null || echo unknown)"
SPLITS_SHA="$(sha256sum "$DATA_DIR/splits/splits_v1.json" | cut -d' ' -f1)"
psql_admin -d brandbridge -v image_id="$IMAGE_ID" -v splits_sha="$SPLITS_SHA" \
  -f /tmp/bbrestore/sql/40_work_meta.sql
psql_admin -d brandbridge -c "ANALYZE"

# 5. Verify against the freeze.
report="$(psql_admin -d brandbridge -f /tmp/bbrestore/sql/90_verify.sql)"
docker exec "$CONTAINER" rm -rf /tmp/bbrestore
echo "$report"
if echo "$report" | grep -q '^FAIL'; then
  echo "Work database does NOT match the freeze." >&2
  exit 1
fi
echo "Work database restored and verified."
