#!/usr/bin/env bash
# P2b smoke (not idle-gated): the write path alone. On a fresh clone of the original template per
# mode, rebuild() with an encoder that replays bb_t5_throwaway_e5's vectors (no encoding), so the
# run times only the saves and commits; then same_vectors on that clone (must be bit-identical).
#   bash hpc/t5/p2/write_smoke.sh [perdoc insert copy]
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
BPY=$REPO/backend/.venv/Scripts/python.exe
psqlc() { docker exec bb-t5-throwaway psql -U postgres -At -v ON_ERROR_STOP=1 -d postgres -c "$1"; }
cd "$REPO/backend" || exit 1
for mode in "${@:-perdoc insert copy}"; do
  for m in $mode; do
    db=bb_t5_base_p2w_$m label=p2_smoke_write_$m
    case $m in
      perdoc) flags=(T5_SEARCH_BATCH=0) ;;
      insert) flags=(T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1 T5_SEARCH_WRITE_MODE=insert) ;;
      copy) flags=(T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1 T5_SEARCH_WRITE_MODE=copy) ;;
    esac
    psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
    psqlc "CREATE DATABASE $db TEMPLATE bb_t5_throwaway" >/dev/null || exit 1
    . /c/bb_t5_runtimes/t5env.sh "$db"
    echo "$(date -u +%FT%TZ) $label ${flags[*]}"
    env "${flags[@]}" "$WPY" -X utf8 ../hpc/t5/baseline/run_search.py --label "$label" \
      --replay-from bb_t5_throwaway_e5 > "../hpc/t5/reports/data/$label.out" 2>&1 || echo "  FAILED $label"
    "$BPY" ../hpc/t5/checks/same_vectors.py --report "../hpc/t5/reports/data/${label}_same_vectors.json" \
      | tail -1
    psqlc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
  done
done
