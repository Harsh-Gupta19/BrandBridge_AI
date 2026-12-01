#!/usr/bin/env bash
# Topic 8 Step 1 (E0 baseline), everything that needs no sudo, in order:
#   A. profiling at 8 users (soak shape, 4 min): yappi CPU (flag on/off), yappi wall (on),
#      pg_stat_statements + auto_explain (on/off)
#   B. mixed load repeats r2, r3 with MATCHING_V2 off and on (r1 ran earlier)
#   C. single-route ramps (90 s per step, 60 s warm-up): search, opportunities, refresh, auth
#      with the flag off and on; exclusions, generate with it on
#   D. 20-minute soak at 8 users, flag off and on
#
# Safe to stop and restart: a run that already has a VALID result is skipped (resume).
# Before each run it waits for AC power (macOS sleeps on battery even under caffeinate, and a
# run that spans a sleep is invalid). After each run, scripts/check_run.py validates it; an
# invalid run is moved to runs/_invalid/ with its reason and retried (2 attempts in total).
# Valid runs are analysed into results.csv; parameters.json is written by run.py.
#
# Usage (repo root):  caffeinate -dimsu bash hpc/t8/scripts/run_step1.sh [A B C D]
# Progress: hpc/t8/step1_progress.log.  Stop: kill the bash process (the current run cleans up).
set -uo pipefail
cd "$(dirname "$0")/../../.."
T8=hpc/t8
PY=$T8/.venv/bin/python
LOG=$T8/step1_progress.log
PHASES=(${@:-A B C D})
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

# Name pattern of a run: <stamp>_E0_<variant>_<shape>[_<tags>]_r<repeat>
pattern() {  # variant shape tags repeat
  local p="_E0_$1_$2"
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
  local args=(--experiment E0 --variant "$variant" --shape "$shape" --repeat "$repeat" "$@")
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

for phase in "${PHASES[@]}"; do
  case "$phase" in
    A)
      export T8_SOAK_S=240
      run prof_cpu_v2_true  soak "" 1 --profile yappi-cpu  --flag MATCHING_V2_ENABLED=true
      run prof_cpu_v2_false soak "" 1 --profile yappi-cpu  --flag MATCHING_V2_ENABLED=false
      run prof_wall_v2_true soak "" 1 --profile yappi-wall --flag MATCHING_V2_ENABLED=true
      run sql_v2_true  soak "" 1 --pg-stats --flag MATCHING_V2_ENABLED=true
      run sql_v2_false soak "" 1 --pg-stats --flag MATCHING_V2_ENABLED=false
      unset T8_SOAK_S
      ;;
    B)
      for r in 2 3; do
        for v in false true; do
          run "v2_$v" mixed "" "$r" --flag "MATCHING_V2_ENABLED=$v"
        done
      done
      ;;
    C)
      export T8_STEP_S=90 T8_WARMUP_S=60
      for tag in search opportunities refresh auth; do
        for v in false true; do
          run "ramp_v2_$v" ramp "$tag" 1 --flag "MATCHING_V2_ENABLED=$v"
        done
      done
      for tag in exclusions generate; do
        run ramp_v2_true ramp "$tag" 1 --flag MATCHING_V2_ENABLED=true
      done
      unset T8_STEP_S T8_WARMUP_S
      ;;
    D)
      for v in false true; do
        run "soak_v2_$v" soak "" 1 --flag "MATCHING_V2_ENABLED=$v"
      done
      ;;
    *) say "unknown phase $phase" ;;
  esac
done
python3 $T8/params.py ledger >>"$LOG" 2>&1
say "STEP 1 BATCH FINISHED"
