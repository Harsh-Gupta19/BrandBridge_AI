#!/usr/bin/env bash
# Topic 8 Phase 3, E4 process model, on top of E1 + E2 + E5 (MATCHING_V2 on, 3 repeats each):
#   A. uvicorn workers 2 and 4 (1 worker = the E5 mixed runs): strong scaling, Karp-Flatt
#   B. 1 worker, PERF_THREADPOOL_LIMIT=15 (= DB pool 5 + 10): threads vs connections
#   C. 1 worker, 40 threads on the same code as A and B (the E5 runs predate the merge of
#      main in dc6bde3), so every E4 comparison changes one thing only
#   D. E4c, PERF_RELEASE_AUTH_CONNECTION=true (the sign-in check returns its connection before
#      the endpoint waits for a thread): with 15 threads (vs B) and with 40 threads (vs C)
# Same resume / AC-power wait / validity gate / retry behaviour as run_step1.sh.
# Usage (repo root):  caffeinate -dimsu bash hpc/t8/scripts/run_e4.sh [A B]
# Progress: hpc/t8/e4_progress.log
set -uo pipefail
cd "$(dirname "$0")/../../.."
T8=hpc/t8
PY=$T8/.venv/bin/python
LOG=$T8/e4_progress.log
EXP=E0
PHASES=(${@:-A B})
CHILD=""

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG"; }

stop_all() {
  say "batch stopped by signal"
  [[ -n "$CHILD" ]] && kill -INT "$CHILD" 2>/dev/null && wait "$CHILD" 2>/dev/null
  exit 130
}
trap stop_all INT TERM

wait_ac() {
  local told=0
  until pmset -g batt | grep -q "AC Power"; do
    ((told)) || say "waiting for AC power (plug the charger in; the batch resumes by itself)"
    told=1
    sleep 30
  done
  ((told)) && say "AC power back"
  return 0
}

# Name pattern of a run: <stamp>_<EXP>_<variant>_<shape>[_<tags>]_r<repeat>
pattern() {  # variant shape tags repeat
  local p="_${EXP}_$1_$2"
  [[ -n "$3" ]] && p+="_${3//,/+}"
  echo "${p}_r$4"
}

have_valid() {
  local d
  for d in $T8/runs/*"$1"; do
    [[ -d "$d" ]] && python3 $T8/scripts/check_run.py "$d" >/dev/null && return 0
  done
  return 1
}

# run <variant> <shape> <tags> <repeat> [extra run.py args...]
run() {
  local variant=$1 shape=$2 tags=$3 repeat=$4
  shift 4
  local pat
  pat=$(pattern "$variant" "$shape" "$tags" "$repeat")
  if have_valid "$pat"; then
    say "SKIP  $pat (valid result exists)"
    return 0
  fi
  local args=(--experiment "$EXP" --variant "$variant" --shape "$shape" --repeat "$repeat" "$@")
  [[ -n "$tags" ]] && args+=(--tags "$tags")
  local attempt
  for attempt in 1 2; do
    wait_ac
    say "START $pat (attempt $attempt)"
    "$PY" $T8/run.py "${args[@]}" >>"$LOG" 2>&1 &
    CHILD=$!
    wait "$CHILD"
    CHILD=""
    local dir
    dir=$(ls -td $T8/runs/*"$pat" 2>/dev/null | head -1)
    if [[ -z "$dir" ]]; then
      say "FAILED $pat: no run folder"
      continue
    fi
    local verdict
    verdict=$(python3 $T8/scripts/check_run.py "$dir")
    if [[ $? -eq 0 ]]; then
      (cd $T8 && .venv/bin/python analyze.py "runs/$(basename "$dir")" >>"../../$LOG" 2>&1)
      say "DONE  $(basename "$dir") - $verdict"
      return 0
    fi
    say "$verdict -> moved to runs/_invalid"
    echo "$(basename "$dir"),\"${verdict#* }\",$(date -u +%FT%TZ)" >>$T8/runs/_invalid/REASONS.csv
    mv "$dir" $T8/runs/_invalid/
  done
  say "GIVING UP $pat after 2 attempts"
}

mkdir -p $T8/runs/_invalid
[[ -f $T8/runs/_invalid/REASONS.csv ]] || echo "run_id,reason,moved_at" >$T8/runs/_invalid/REASONS.csv
say "batch start: phases ${PHASES[*]}"
E1=(--flag PERF_SEARCH_CORPUS_CACHE=true)
E2=(--flag PERF_SHARED_ENCODER=true)
E5=(--flag PERF_OPPORTUNITIES_BATCH=true)
BASE=("${E1[@]}" "${E2[@]}" "${E5[@]}" --flag MATCHING_V2_ENABLED=true)

for phase in "${PHASES[@]}"; do
  case "$phase" in
    A)  # one change per variant: the number of worker processes
      EXP=E4
      for r in 1 2 3; do
        for w in 2 4; do
          run "w${w}_v2_true" mixed "" "$r" --workers "$w" "${BASE[@]}"
        done
      done
      ;;
    B)  # one change: threads per process capped at the DB pool size
      EXP=E4
      for r in 1 2 3; do
        run "t15_v2_true" mixed "" "$r" "${BASE[@]}" --flag PERF_THREADPOOL_LIMIT=15
      done
      ;;
    C)  # control: 1 worker, AnyIO default threads, same code as A and B
      EXP=E4
      for r in 1 2 3; do
        run "w1_v2_true" mixed "" "$r" "${BASE[@]}"
      done
      ;;
    D)  # one change each: release the sign-in connection (vs B with 15 threads, vs C with 40)
      EXP=E4
      REL=(--flag PERF_RELEASE_AUTH_CONNECTION=true)
      for r in 1 2 3; do
        run "c15_v2_true" mixed "" "$r" "${BASE[@]}" --flag PERF_THREADPOOL_LIMIT=15 "${REL[@]}"
        run "c40_v2_true" mixed "" "$r" "${BASE[@]}" "${REL[@]}"
      done
      ;;
    *) say "unknown phase $phase" ;;
  esac
done
python3 $T8/params.py ledger >>"$LOG" 2>&1
say "E4 BATCH FINISHED"
