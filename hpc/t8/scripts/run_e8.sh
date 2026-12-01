#!/usr/bin/env bash
# Topic 8 Phase 3, E8 (E03 recovery suggestions: one score_campaign call per campaign instead of
# one per relaxable rule, PERF_EXCL_ONCE), on top of everything kept so far (E1, E2, E5, E4c):
#   A. Exclusions-only ramp with the suggestion cache off (every request pays the cold path):
#      E8 off vs on, r1-r3 interleaved
#   B. Everything kept + E8: mixed load r1-r3 (vs the E4 c40 runs, same everything but E8)
#   C. Final baseline on the same code: every Topic 8 change off, mixed load r1-r3
# Same resume / AC-power wait / validity gate / retry behaviour as run_step1.sh.
# Usage (repo root):  caffeinate -dimsu bash hpc/t8/scripts/run_e8.sh [A B C]
# Progress: hpc/t8/e8_progress.log
set -uo pipefail
cd "$(dirname "$0")/../../.."
T8=hpc/t8
PY=$T8/.venv/bin/python
LOG=$T8/e8_progress.log
EXP=E0
PHASES=(${@:-A B C})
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
REL=(--flag PERF_RELEASE_AUTH_CONNECTION=true)
E8=(--flag PERF_EXCL_ONCE=true)
KEPT=("${E1[@]}" "${E2[@]}" "${E5[@]}" "${REL[@]}" --flag MATCHING_V2_ENABLED=true)

for phase in "${PHASES[@]}"; do
  case "$phase" in
    A)  # one change: one scoring call per campaign; the cache off so every request computes
      EXP=E8
      NOCACHE=(--flag MATCHING_SUGGESTIONS_CACHE_SECONDS=0)
      for r in 1 2 3; do
        run "x0_v2_true" ramp exclusions "$r" "${KEPT[@]}" "${NOCACHE[@]}"
        run "x1_v2_true" ramp exclusions "$r" "${KEPT[@]}" "${NOCACHE[@]}" "${E8[@]}"
      done
      ;;
    B)  # everything kept + E8, mixed load (control: E4 c40_v2_true)
      EXP=E8
      for r in 1 2 3; do
        run "all_v2_true" mixed "" "$r" "${KEPT[@]}" "${E8[@]}"
      done
      ;;
    C)  # final baseline on the same code: no Topic 8 change on
      EXP=E8
      for r in 1 2 3; do
        run "none_v2_true" mixed "" "$r" --flag MATCHING_V2_ENABLED=true
      done
      ;;
    *) say "unknown phase $phase" ;;
  esac
done
python3 $T8/params.py ledger >>"$LOG" 2>&1
say "E8 BATCH FINISHED"
