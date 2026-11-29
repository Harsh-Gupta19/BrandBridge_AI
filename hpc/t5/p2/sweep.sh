#!/usr/bin/env bash
# P2 smokes (not idle-gated): encode-only on the fixed 300-document subset.
#   bash hpc/t5/p2/sweep.sh batch            per-document path, then batch sizes 16..256 (P2a)
#   bash hpc/t5/p2/sweep.sh threads <size>   2 vs 4 torch threads at the chosen size (P2c)
# Reads documents from bb_t5_throwaway (nothing is written) and compares every vector with
# bb_t5_throwaway_e5. Output: hpc/t5/reports/data/p2_smoke_*.json.
# The batched path (T5_SEARCH_BATCH, T5_SEARCH_THREADS) was reverted after its gate (same_stored:
# vectors are not bit-identical, see reports/P2_search.md); to repeat these smokes, first
# `git apply hpc/t5/p2/p2a_p2c_batched_encode.patch` (and revert it afterwards).
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
. /c/bb_t5_runtimes/t5env.sh bb_t5_throwaway
cd "$REPO/backend" || exit 1
run() {  # run <label> [env...]
  local label=$1; shift
  echo "$(date -u +%FT%TZ) $label $*"
  env "$@" "$WPY" -X utf8 ../hpc/t5/baseline/run_search.py --label "$label" --subset 300 \
    --encode-only > "../hpc/t5/reports/data/$label.out" 2>&1 || echo "  FAILED $label"
}
case ${1:-} in
  batch)
    run p2_smoke_sweep_perdoc T5_SEARCH_BATCH=0
    for b in 16 32 64 128 256; do
      run "p2_smoke_sweep_b$b" T5_SEARCH_BATCH=1 T5_SEARCH_BATCH_SIZE=$b
    done ;;
  threads)
    for t in 2 4; do
      run "p2_smoke_threads_t$t" T5_SEARCH_BATCH=1 T5_SEARCH_BATCH_SIZE=${2:?size} T5_SEARCH_THREADS=$t
    done ;;
  *) echo "usage: sweep.sh batch | threads <size>"; exit 2 ;;
esac
