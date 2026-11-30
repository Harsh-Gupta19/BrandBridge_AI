#!/usr/bin/env bash
# P13 smokes (not idle-gated): step g's ingest (200 synthetic product-sheet PDFs) on a fresh clone of
# the original template, with the given flags, then optional checks against the reference.
#   bash hpc/t5/p13/ingest_smoke.sh ref                       baseline path -> dump the reference
#   bash hpc/t5/p13/ingest_smoke.sh run <label> [FLAG=v ...]  ingest + same_chunks (vectors cosine)
#   VEC_EXACT=1 ... run ...                                    + every vector bit-identical
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
BPY=$REPO/backend/.venv/Scripts/python.exe
REF=$(cygpath -m "$REPO/hpc/t5/checks/ref/ingest/same_chunks.parquet")
D=$REPO/hpc/t5/reports/data
psqlc() { docker exec bb-t5-throwaway psql -U postgres -At -v ON_ERROR_STOP=1 -d postgres -c "$1" >/dev/null 2>&1; }
cd "$REPO/backend" || exit 1
mode=$1; shift
label=p13_ref; [[ $mode == run ]] && { label=$1; shift; }
db=bb_t5_base_p13
psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)"
psqlc "CREATE DATABASE $db TEMPLATE bb_t5_throwaway" || { echo "clone failed"; exit 1; }
. /c/bb_t5_runtimes/t5env.sh $db
echo "$(date -u +%FT%TZ) ingest $label $*"
env "$@" "$WPY" -X utf8 ../hpc/t5/baseline/run_ingest.py --label "$label" --limit 200 > "$D/$label.out" 2>&1 \
  || { echo "  ingest FAILED"; psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)"; exit 1; }
if [[ $mode == ref ]]; then
  "$BPY" ../hpc/t5/checks/same_chunks.py dump --out "$REF" > "$D/${label}_dump.out" 2>&1 && echo "  reference dumped"
else
  echo "  same_chunks: $(T5_CHECK_VEC_EXACT=${VEC_EXACT:-0} "$BPY" ../hpc/t5/checks/same_chunks.py compare --ref "$REF" --report "$D/${label}_same_chunks.json" 2>&1 | tail -1)"
  if [[ ${TAMPER:-0} == 1 ]]; then
    echo "  same_chunks --tamper: $("$BPY" ../hpc/t5/checks/same_chunks.py compare --tamper --ref "$REF" --report "$D/${label}_same_chunks_tamper.json" 2>&1 | tail -1)"
  fi
fi
psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)"
echo "$(date -u +%FT%TZ) done $label"
