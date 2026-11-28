#!/usr/bin/env bash
# Make (or remake) bb_t5_checks: a clone of the throwaway that same_stored.py may write to, so the
# throwaway itself keeps its manifest (49291dad). Runs inside the bb-t5-throwaway container; no
# password or URL is printed. Needs no open connection to bb_t5_throwaway (Postgres TEMPLATE rule).
#
#   bash hpc/t5/checks/make_checks_db.sh [--drop]
set -euo pipefail
CONTAINER=bb-t5-throwaway
SOURCE=bb_t5_throwaway
TARGET=bb_t5_checks
psql() { docker exec "$CONTAINER" psql -U postgres -v ON_ERROR_STOP=1 -At "$@"; }

psql -d postgres -c "DROP DATABASE IF EXISTS $TARGET WITH (FORCE)" >/dev/null
if [[ "${1:-}" == "--drop" ]]; then echo "dropped $TARGET"; exit 0; fi
start=$(date +%s)
psql -d postgres -c "CREATE DATABASE $TARGET TEMPLATE $SOURCE" >/dev/null
echo "created $TARGET from $SOURCE in $(( $(date +%s) - start )) s"
psql -d "$TARGET" -c "SELECT 'alembic ' || version_num FROM alembic_version"
psql -d "$TARGET" -c "SELECT 'match_scores ' || count(*) FROM match_scores"
