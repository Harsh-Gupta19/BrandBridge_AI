#!/usr/bin/env bash
# P14 smokes (not idle-gated): flow B (new creator) and flow C (new brand) on the e5 template,
# search/ingest flags off; the baseline path twice (same_predictions old vs old) and the warm
# worker (T5_WORKER_WARM=1), then same_predictions on the worker outputs.
#   bash hpc/t5/p14/flows_smoke.sh [N]
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
BPY=$REPO/backend/.venv/Scripts/python.exe
N=${1:-3}
P=$(cygpath -m "$REPO/hpc/t5/checks/ref/predictions")
D=$REPO/hpc/t5/reports/data
cd "$REPO/backend" || exit 1
. /c/bb_t5_runtimes/t5env.sh bb_t5_throwaway
flow() {  # flow <flow> <label> [FLAG=v ...]
  local f=$1 label=$2; shift 2
  echo "$(date -u +%FT%TZ) flow $f $label $*"
  env T5_PREDICTIONS_DUMP=1 "$@" "$BPY" ../hpc/t5/flows/run_flow.py --flow "$f" --n "$N" --repeats 1 --cold \
    --template bb_t5_throwaway_e5 --label "$label" > "$D/$label.out" 2>&1 || echo "  FAILED $label"
  grep -E '^run |predictions dump' "$D/$label.out" | sed 's/^/  /'
}
flow creator p14_smoke_b_base1
flow creator p14_smoke_b_base2
flow creator p14_smoke_b_warm T5_WORKER_WARM=1
echo "  old vs old: $("$BPY" ../hpc/t5/checks/same_predictions.py compare --ref "$P/p14_smoke_b_base1.parquet" --new "$P/p14_smoke_b_base2.parquet" --report "$D/p14_same_predictions_old_vs_old.json" | tail -1)"
echo "  tamper:     $("$BPY" ../hpc/t5/checks/same_predictions.py compare --tamper --ref "$P/p14_smoke_b_base1.parquet" --new "$P/p14_smoke_b_base2.parquet" --report "$D/p14_same_predictions_tamper.json" | tail -1)"
echo "  warm vs base: $("$BPY" ../hpc/t5/checks/same_predictions.py compare --ref "$P/p14_smoke_b_base1.parquet" --new "$P/p14_smoke_b_warm.parquet" --report "$D/p14_smoke_b_warm_same_predictions.json" | tail -1)"
flow brand p14_smoke_c_base
flow brand p14_smoke_c_warm T5_WORKER_WARM=1
echo "$(date -u +%FT%TZ) all done"
