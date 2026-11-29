#!/usr/bin/env bash
# P2 gate smoke (not idle-gated): full rebuild with the given flags on a fresh clone of the
# original template, then same_vectors and same_top10 (vs bb_t5_throwaway_e5) and the four
# matching checks against hpc/t5/checks/ref/e5 (same_stored on a bb_t5_checks_* clone).
#   bash hpc/t5/p2/gate.sh <label> T5_SEARCH_BATCH=1 ...
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
BPY=$REPO/backend/.venv/Scripts/python.exe
REF=$(cygpath -m "$REPO/hpc/t5/checks/ref/e5")
D=$REPO/hpc/t5/reports/data
label=$1; shift
psqlc() { docker exec bb-t5-throwaway psql -U postgres -At -v ON_ERROR_STOP=1 -d postgres -c "$1"; }
cd "$REPO/backend" || exit 1
db=bb_t5_base_p2gate
psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
psqlc "CREATE DATABASE $db TEMPLATE bb_t5_throwaway" >/dev/null || exit 1
. /c/bb_t5_runtimes/t5env.sh $db
echo "$(date -u +%FT%TZ) rebuild $label $*"
env "$@" "$WPY" -X utf8 ../hpc/t5/baseline/run_search.py --label "${label}_rebuild" > "$D/${label}_rebuild.out" 2>&1 \
  || { echo "  rebuild FAILED"; exit 1; }
echo "$(date -u +%FT%TZ) same_vectors: $("$BPY" ../hpc/t5/checks/same_vectors.py --report "$D/${label}_same_vectors.json" | tail -1)"
echo "$(date -u +%FT%TZ) same_top10: $("$WPY" -X utf8 ../hpc/t5/checks/same_top10.py --report "$D/${label}_same_top10.json" 2>&1 | tail -1)"
for c in same_scores same_exclusions same_opportunities same_stored; do
  if [[ $c == same_stored ]]; then
    psqlc "DROP DATABASE IF EXISTS bb_t5_checks_p2 WITH (FORCE)" >/dev/null
    psqlc "CREATE DATABASE bb_t5_checks_p2 TEMPLATE $db" >/dev/null || exit 1
    . /c/bb_t5_runtimes/t5env.sh bb_t5_checks_p2
  fi
  echo "$(date -u +%FT%TZ) $c: $(T5_CHECK_STABLE_IDS=1 PIPELINE_TIMERS=0 "$BPY" ../hpc/t5/checks/$c.py compare --ref "$REF/$c.parquet" \
    --report "$D/${label}_check_$c.json" 2>&1 | tail -1)"
done
psqlc "DROP DATABASE IF EXISTS bb_t5_checks_p2 WITH (FORCE)" >/dev/null
psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
echo "$(date -u +%FT%TZ) done"
