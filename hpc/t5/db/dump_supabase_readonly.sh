#!/usr/bin/env bash
# READ-ONLY pg_dump of the Supabase public schema for the T5 throwaway (never written to).
#
#   hpc/t5/db/dump_supabase_readonly.sh [--out-dir /c/bb_dumps] [--name supabase_public_20261128.dump]
#
# Connection: DATABASE_URL in the root .env (Supabase session pooler, port 5432), turned into a
# libpq env file (PG*) by _supabase_env.py and passed with docker --env-file, so it never appears
# in a command line, in this script's output or in an error message (stderr is redacted).
# Read-only twice: PGOPTIONS=-c default_transaction_read_only=on, checked before the dump, and
# pg_dump's own READ ONLY snapshot transaction. --fallback-no-pgoptions (approved 2026-11-28: the
# Supabase session pooler ignores the startup option, the session showed read_only off) drops
# PGOPTIONS only; the pre-check then runs SET TRANSACTION READ ONLY and requires it to take effect,
# and the pg_dump binary must carry its "REPEATABLE READ, READ ONLY" snapshot statement. Flags as
# the freeze dumps:
# -Fc --no-owner --no-privileges --schema=public. pg_dump 17 (pgvector/pgvector:pg17); stops if
# the server major version is newer. Prints only path, size MB, SHA-256 and the object count.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY="$ROOT/backend/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
HELPER="$ROOT/hpc/t5/db/_supabase_env.py"
IMAGE=pgvector/pgvector:pg17
PG_DUMP=/usr/lib/postgresql/17/bin/pg_dump
OUT_DIR=/c/bb_dumps
NAME=supabase_public_20261128.dump
FALLBACK=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --fallback-no-pgoptions) FALLBACK=1; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
dk() { MSYS_NO_PATHCONV=1 docker "$@"; }
native() { if command -v cygpath > /dev/null; then cygpath -w "$1"; else printf %s "$1"; fi; }
redact() { "$PY" -I "$HELPER" redact; }

case "$(cd "$(dirname "$OUT_DIR")" 2>/dev/null && pwd)/$(basename "$OUT_DIR")" in
  "$ROOT"|"$ROOT"/*) echo "Refusing an output folder inside the repo" >&2; exit 2 ;;
esac
mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/$NAME"
[ ! -e "$OUT" ] || { echo "$OUT already exists; not overwriting" >&2; exit 1; }

WORK="$(mktemp -d)"; chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT
ENVF="$WORK/pg.env"
if [ "$FALLBACK" -eq 1 ]; then
  echo "FALLBACK: PGOPTIONS dropped; read-only via SET TRANSACTION READ ONLY check + pg_dump snapshot"
  "$PY" -I "$HELPER" envfile "$(native "$ENVF")" --no-pgoptions
  SQL_PRE=(-c "BEGIN" -c "SET TRANSACTION READ ONLY")
  SQL_POST=(-c "ROLLBACK")
else
  "$PY" -I "$HELPER" envfile "$(native "$ENVF")"
  SQL_PRE=(); SQL_POST=()
fi

# 1. Server version and read-only check (one read-only session).
if ! check="$(dk run --rm --env-file "$(native "$ENVF")" "$IMAGE" psql -X -q -At -F ' ' \
      -v ON_ERROR_STOP=1 "${SQL_PRE[@]}" -c \
      "SELECT current_setting('server_version_num'), current_setting('transaction_read_only')" \
      "${SQL_POST[@]}" 2> "$WORK/err")"; then
  echo "Connection check failed:" >&2; redact < "$WORK/err" >&2; exit 1
fi
read -r server_num read_only <<<"$check"
[ "$read_only" = on ] || { echo "Session is not read-only (got '$read_only'); stopping" >&2; exit 1; }
server_major=$((server_num / 10000))
echo "Server: PostgreSQL major $server_major, session read-only: $read_only"
[ "$server_major" -le 17 ] || { echo "Server is newer than pg_dump 17; stopping" >&2; exit 1; }
snap="$(dk run --rm --network none "$IMAGE" bash -c "grep -a -c 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY' $PG_DUMP")"
[ "$snap" -ge 1 ] || { echo "pg_dump binary lacks its READ ONLY snapshot statement; stopping" >&2; exit 1; }
echo "pg_dump: $(dk run --rm --network none "$IMAGE" "$PG_DUMP" --version), READ ONLY snapshot: yes"

# 2. Dump (read-only).
if ! dk run --rm --env-file "$(native "$ENVF")" -v "$(native "$OUT_DIR"):/out" "$IMAGE" \
      "$PG_DUMP" -Fc --no-owner --no-privileges --schema=public -f "/out/$NAME" 2> "$WORK/err"; then
  echo "pg_dump failed:" >&2; redact < "$WORK/err" >&2; rm -f "$OUT"; exit 1
fi
[ -s "$WORK/err" ] && { echo "pg_dump warnings:"; redact < "$WORK/err"; }

# 3. Summary (pg_restore -l offline: no network, file mounted read-only).
sha="$(sha256sum "$OUT" | cut -d' ' -f1)"
printf '%s  %s\n' "$sha" "$NAME" > "$OUT.sha256"
objects="$(dk run --rm --network none -v "$(native "$OUT_DIR"):/d:ro" "$IMAGE" \
  bash -c "pg_restore -l /d/$NAME | grep -vc '^;'")"
size_mb="$(awk -v b="$(stat -c %s "$OUT")" 'BEGIN{printf "%.1f", b/1048576}')"
echo "File:    $(native "$OUT")"
echo "Size:    $size_mb MB"
echo "SHA-256: $sha"
echo "Objects: $objects (pg_restore -l)"
