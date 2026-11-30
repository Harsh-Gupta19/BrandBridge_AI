#!/usr/bin/env bash
# P14 flow B smokes after the fixture fix: base x2 + warm (N events each), same_predictions, and
# the 5-event baseline reference for the idle step (checks/ref/predictions/p14_ref_b.parquet).
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
BPY=$REPO/backend/.venv/Scripts/python.exe
N=${1:-3}
P=$(cygpath -m "$REPO/hpc/t5/checks/ref/predictions")
D=$REPO/hpc/t5/reports/data
cd "$REPO/backend" || exit 1
. /c/bb_t5_runtimes/t5env.sh bb_t5_throwaway
flow() {  # flow <label> <n> [FLAG=v ...]
  local label=$1 n=$2; shift 2
  echo "$(date -u +%FT%TZ) flow creator $label n=$n $*"
  env T5_PREDICTIONS_DUMP=1 "$@" "$BPY" ../hpc/t5/flows/run_flow.py --flow creator --n "$n" --repeats 1 --cold \
    --template bb_t5_throwaway_e5 --label "$label" > "$D/$label.out" 2>&1 || echo "  FAILED $label"
  grep -E '^run |predictions dump' "$D/$label.out" | sed 's/^/  /'
}
cmp() { echo "  $1: $("$BPY" ../hpc/t5/checks/same_predictions.py compare ${4:-} --ref "$P/$2.parquet" --new "$P/$3.parquet" --report "$D/$5.json" | tail -1)"; }
flow p14_smoke_b_base1 "$N"
flow p14_smoke_b_base2 "$N"
flow p14_smoke_b_warm "$N" T5_WORKER_WARM=1
cmp "old vs old" p14_smoke_b_base1 p14_smoke_b_base2 "" p14_same_predictions_old_vs_old
cmp "tamper" p14_smoke_b_base1 p14_smoke_b_base2 --tamper p14_same_predictions_tamper
cmp "warm vs base" p14_smoke_b_base1 p14_smoke_b_warm "" p14_smoke_b_warm_same_predictions
flow p14_ref_b 5
echo "$(date -u +%FT%TZ) all done"
