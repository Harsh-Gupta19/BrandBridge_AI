#!/usr/bin/env bash
# Whole-system timings on the merged code, idle profile: all flags off x1, all flags on x3.
#   bash hpc/e2e/run_timings.sh [--dry-run]     (run from the repo root, laptop idle)
# Pre-flight: Topic 5's preflight.py (CPU gate 20 %, warning > 5 %, top-5 processes logged),
# up to 3 attempts 120 s apart. Each step: wall, system CPU mean (core-seconds = wall x mean %
# x 4 logical threads), peak RSS of the step's python processes. Stops on the first failure.
set -uo pipefail
DRY=0; [[ ${1:-} == --dry-run ]] && DRY=1
cd "$(dirname "$0")/../.." || exit 2
ROOT=$PWD; W=$(cygpath -m "$ROOT")
for v in $(compgen -e | grep -E '^(T5_|AI_|RAG_|PERF_|HPC_|MATCHING_)'); do unset "$v"; done
BPY=$ROOT/backend/.venv/Scripts/python.exe
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
B=$W/hpc/t5/baseline; OUT=$ROOT/hpc/e2e/timings; OUTW=$W/hpc/e2e/timings
ORIG=bb_e2e_throwaway; E5=bb_e2e_throwaway_e5
mkdir -p "$OUT"; LOG=$OUT/run.log; TSV=$OUT/steps.tsv
log() { echo "$(date +%T) $*" | tee -a "$LOG"; }
db() { . /c/bb_t5_runtimes/t5env.sh "$1" >/dev/null; export T5_TEMPLATE=$ORIG T5_MANIFEST_SHA=e2e-copy-0022 PYTHONIOENCODING=utf-8; }
q() { docker exec bb-t5-throwaway psql -U postgres -v ON_ERROR_STOP=1 -At -d postgres -c "$1"; }
drop() { [[ $1 == bb_t5_base_e2et_* ]] || return 1; q "DROP DATABASE IF EXISTS $1 WITH (FORCE)" >/dev/null; }
clone() { drop "$1" && q "CREATE DATABASE $1 TEMPLATE $2" >/dev/null; }
py() { (cd "$ROOT/backend" && "$BPY" "$@"); }
wpy() { (cd "$ROOT/backend" && "$WPY" -X utf8 "$@"); }

s_dry() { db $ORIG; PIPELINE_TIMERS=1 py "$B/run_generate.py" --label "$1" --campaigns 46; }
s_apply() { clone bb_t5_base_e2et_apply $ORIG && db bb_t5_base_e2et_apply &&
  PIPELINE_TIMERS=1 py "$B/run_generate.py" --label "$1" --campaigns 46 --apply && drop bb_t5_base_e2et_apply; }
s_search() { clone bb_t5_base_e2et_search $ORIG && db bb_t5_base_e2et_search &&
  wpy "$B/run_search.py" --label "$1" && drop bb_t5_base_e2et_search; }
s_ingest() { clone bb_t5_base_e2et_ingest $ORIG && db bb_t5_base_e2et_ingest &&
  wpy "$B/run_ingest.py" --label "$1" --limit 200 && drop bb_t5_base_e2et_ingest; }
s_flow() {  # label e2et_<mode>_r<n>_flow_<flow>
  local f=${1##*_flow_} tpl=$E5; [[ $f == campaign ]] && tpl=$ORIG
  db $ORIG; PIPELINE_TIMERS=1 py "$W/hpc/t5/flows/run_flow.py" --flow "$f" --n 5 --repeats 1 --cold --template "$tpl" --label "$1"
}
step() {  # step <label> <fn>
  local label=$1 fn=$2 rc=0 t0 s
  log "start $label"
  "$BPY" "$W/hpc/e2e/proc_sampler.py" run "$OUTW/$label.proc.json" & local sp=$!
  t0=$(date +%s%N)
  if [[ $DRY == 1 ]]; then sleep 2; else "$fn" "$label" > "$OUT/$label.out" 2>&1 || rc=$?; fi
  s=$(awk -v a="$t0" -v b="$(date +%s%N)" 'BEGIN{printf "%.1f", (b-a)/1e9}')
  touch "$OUT/$label.proc.json.stop"; wait "$sp"
  sed -i -E 's#(postgres(ql)?(\+psycopg)?://)[^@ ]*@#\1***@#g' "$OUT/$label.out" 2>/dev/null
  printf '%s\t%s\t%.1f\n' "$label" "$rc" "$s" >> "$TSV"
  log "done  $label rc=$rc in ${s%.*} s"
  [[ $rc == 0 ]] || { log "STOPPED at $label (see $label.out)"; exit 1; }
}
preflight() {
  local a
  for a in 1 2 3; do
    db $ORIG
    if py "$B/preflight.py" --out "$OUTW/preflight.json" --cpu-seconds 30 --cpu-max 20 \
        --profile-note "e2e idle profile: apps closed, Docker Desktop running" > "$OUT/preflight.out" 2>&1; then
      log "pre-flight ok: $(grep -o 'cpu mean.*' "$OUT/preflight.out")"
      grep -E '^WARNING|top cpu:' "$OUT/preflight.out" | while read -r l; do log "  $l"; done
      return 0
    fi
    log "pre-flight attempt $a failed: $(grep -o 'cpu mean.*' "$OUT/preflight.out")"
    "$BPY" -c "import json; d=json.load(open(r'$OUTW/preflight.json')); print('  failed checks:', [k for k,v in d['checks'].items() if not v])" 2>&1 | tee -a "$LOG"
    grep 'top cpu:' "$OUT/preflight.out" | while read -r l; do log "  $l"; done
    [[ $DRY == 1 ]] && { log "dry run: continuing without a passed pre-flight"; return 0; }
    (( a < 3 )) && sleep 120
  done
  log "STOPPED: pre-flight failed 3 times"; exit 1
}
: > "$TSV"
log "=== e2e timings at $(git rev-parse --short HEAD)$([[ $DRY == 1 ]] && echo ' DRY RUN')"
db $ORIG
for g in direct harness; do (cd backend && "$BPY" ../hpc/e2e/llm_guard.py $g >> "$LOG" 2>&1) || { log "STOPPED: LLM guard ($g)"; exit 3; }; done
preflight
for run in off_r1 on_r1 on_r2 on_r3; do
  for v in $(compgen -e | grep -E '^(T5_|AI_|RAG_|PERF_)'); do unset "$v"; done
  [[ $run == on_* ]] && . hpc/e2e/flags_on.env
  log "--- $run: $(compgen -e | grep -cE '^(T5_|AI_|RAG_|PERF_)') flag variables set"
  step "e2et_${run}_dry" s_dry
  step "e2et_${run}_apply" s_apply
  step "e2et_${run}_search" s_search
  step "e2et_${run}_ingest" s_ingest
  for f in campaign creator brand; do step "e2et_${run}_flow_$f" s_flow; done
done
log "TIMINGS COMPLETE"
