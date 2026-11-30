#!/usr/bin/env bash
# Topic 8 Phase 3, E1 (search corpus cache) and E2 (shared encoder + query LRU), compared with E0:
#   A. E1 alone: search ramp (90 s steps), MATCHING_V2 off and on   (attribution of E1)
#   B. E1 + E2: search ramp, off and on                              (adds E2)
#   C. E1 + E2: mixed load r1-r3, off and on                         (headline before/after)
#   D. E1 + E2: 20-minute soak off and on (memory) + yappi CPU profile at 8 users, flag on
#   E. E2 alone: 20-minute soak, flag on                             (memory attribution of E2)
# Same resume / AC-power wait / validity gate / retry behaviour as run_step1.sh.
# Usage (repo root):  caffeinate -dimsu bash hpc/t8/scripts/run_e1e2.sh [A B C D E]
# Progress: hpc/t8/e1e2_progress.log
set -uo pipefail
cd "$(dirname "$0")/../../.."
T8=hpc/t8
PY=$T8/.venv/bin/python
LOG=$T8/e1e2_progress.log
EXP=E0
PHASES=(${@:-A B C D E})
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

for phase in "${PHASES[@]}"; do
  case "$phase" in
    A)
      EXP=E1; export T8_STEP_S=90 T8_WARMUP_S=60
      for v in false true; do
        run "ramp_v2_$v" ramp search 1 "${E1[@]}" --flag "MATCHING_V2_ENABLED=$v"
      done
      unset T8_STEP_S T8_WARMUP_S
      ;;
    B)
      EXP=E1E2; export T8_STEP_S=90 T8_WARMUP_S=60
      for v in false true; do
        run "ramp_v2_$v" ramp search 1 "${E1[@]}" "${E2[@]}" --flag "MATCHING_V2_ENABLED=$v"
      done
      unset T8_STEP_S T8_WARMUP_S
      ;;
    C)
      EXP=E1E2
      for r in 1 2 3; do
        for v in false true; do
          run "v2_$v" mixed "" "$r" "${E1[@]}" "${E2[@]}" --flag "MATCHING_V2_ENABLED=$v"
        done
      done
      ;;
    D)
      EXP=E1E2
      for v in false true; do
        run "soak_v2_$v" soak "" 1 "${E1[@]}" "${E2[@]}" --flag "MATCHING_V2_ENABLED=$v"
      done
      export T8_SOAK_S=240
      run prof_cpu_v2_true soak "" 1 --profile yappi-cpu "${E1[@]}" "${E2[@]}" \
        --flag MATCHING_V2_ENABLED=true
      unset T8_SOAK_S
      ;;
    E)
      EXP=E2
      run soak_v2_true soak "" 1 "${E2[@]}" --flag MATCHING_V2_ENABLED=true
      ;;
    *) say "unknown phase $phase" ;;
  esac
done
python3 $T8/params.py ledger >>"$LOG" 2>&1
say "E1E2 BATCH FINISHED"
