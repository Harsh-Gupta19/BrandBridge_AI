#!/usr/bin/env bash
# Topic 5 "idle" profile: the baseline and every later after-run, one unattended command.
#
#   T5ENV=<file exporting DATABASE_URL for database "$1"> bash hpc/t5/baseline/run_baseline.sh \
#       [--tag baseline] [--cpu-max PCT] [--steps LIST] [--env "T5_X=1 T5_Y=1"]
#       [--final SHA [--quick]]
#       [--dry-run [--dry-fail STEP] [--dry-preflight-fails N]
#                                  [--dry-head-change STEP]]
#
# Order: pre-flight (gate: branch Manjusha-Data-pipeline-workflow, no other job, only
# bb-t5-throwaway in docker, git clean, base frozen at 9ec2b6d; lists every git worktree and
# warns, without failing, about another worktree with uncommitted changes or a python process
# working inside it (hpc/t5/WORKING_RULES.md); CPU mean <= --cpu-max % over
# 30 s (default 10; the idle profile on this laptop uses 20, and every after-run must use the
# same gate as the baseline); the top 5 processes (name and %) are always logged, a WARNING (not
# a stop) when the mean is above 5 %, and the mean is recorded in <tag>_run_env.json; on
# failure wait 2 min and retry, at most 5 retries; records HEAD) ->
# a_dry_r1..3 -> b_apply -> c_pyspy, c_pyinstrument, c_cprofile -> d_search, d_e5_manifest ->
# e_<flow>_r<1..3> (campaign, creator, brand) -> f_importtime -> g_ingest -> m2 -> p2 ->
# check_<4 checks>.
# e_same_predictions (P14): each flow B run's worker outputs (dumped before its clone is dropped)
# vs the baseline-path reference checks/ref/predictions/p14_ref_b.parquet (exact, vectors too).
# g (ingest, P13): g_ingest and g_ingest_r2 = 200 synthetic product-sheet PDFs on a fresh clone each
# with the --env flags (T5_INGEST_*); g_same_chunks = r2's stored documents, chunks and vectors vs
# the baseline-path reference (checks/ref/ingest; vectors bit-identical unless T5_INGEST_BATCH=1).
# m2 (T5_WORKERS, parallel campaigns): m2_p<p>_r<r> = generate-all dry run with p = 1..4 workers,
# 3 repeats each (repeat-major, so drift spreads over every p), slowest campaigns first
# (hpc/t5/m2/lpt_after_m1c.json), with per-process CPU and RSS (--proc-sample); m2_apply =
# --apply once at the p with the lowest median dry-run wall; m2_check_<4 checks> at p = 4.
# p2 (batched search rebuild): p2_rebuild_r1..2 = full rebuild on a fresh clone of the original
# template (as d_search) with the --env flags; p2_same_vectors and p2_same_top10 on r2's index vs
# bb_t5_throwaway_e5; p2_check_<4 checks> = matching on r2's index vs the references taken on
# bb_t5_throwaway_e5 (hpc/t5/checks/ref/e5; search vectors feed content_fit).
# The --env flags reach the rebuilds; with T5_SEARCH_BATCH=1 same_stored and same_scores run in tolerance mode
# (T5_CHECK_TOL=1e-5 vs ref/e5/same_stored_tol.parquet): batched vectors are not bit-identical.
# --steps: comma list of groups to run (default all): a, b, c, d, e, e_campaign, e_creator,
# e_brand, f, g, m2, p2, checks; a step outside the list is logged as "not selected" and not marked
# done.
# --env: space-separated T5_NAME=value flags (only T5_* names) exported to every step and recorded
# in <tag>_run_env.json with the steps and the gate, for the reports and results.csv flags.
# Every step: skipped if <tag>_done/<step>.done exists; before and after it runs, the branch must
# still be Manjusha-Data-pipeline-workflow and HEAD the one recorded at pre-flight, else
# "<TAG> STOPPED at <step>: branch/HEAD changed"; refuses if another heavy job runs; checks
# the database with hpc/t5/db/guard.py; samples system CPU once per second; writes its output to
# hpc/t5/reports/data/<tag>_<step>.out (connection strings masked), a timed line to <tag>_run.log
# and a row to <tag>_steps.tsv (start, end, seconds, status, CPU mean/max). Ends with
# "<TAG> COMPLETE" or "<TAG> STOPPED at <step>: <reason>". Never prints a URL, password, row or
# email. --dry-run: control flow only (stub commands, no database, no timing), in a temp folder.
# --final SHA (used by hpc/t5/final/run_final.sh, from a fresh clone at SHA): HEAD must be SHA
# (detached, no branch), the frozen-base check is off, and the final sequence runs instead:
# a_dry_r1..3 -> b_apply -> c_pyspy, c_pyinstrument, c_cprofile (serial, outputs copied to
# <step>_after.*) -> p2_rebuild_r1 (kept) -> p2_same_vectors, p2_same_top10, p2_check_<4>
# (tolerance only here, when T5_SEARCH_BATCH=1) -> g_ingest (kept) -> g_same_chunks ->
# e_<flow>_r<1..3> -> e_same_predictions -> check_<4> (exact, original template) ->
# e5_check_<4> (exact, e5 template) -> h_after_pgss.
# --quick (smoke only, no timings): CPU gate off, 3 campaigns, 1 repeat, 1 event per flow,
# 10 PDFs, a 60-document encode-only search subset; the workload-dependent comparisons
# (p2 vectors/top10/checks, same_chunks, same_predictions) are skipped; the exact checks run.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
TAG=baseline DRY=0 DRY_FAIL="" DRY_PF_FAILS=0 DRY_HEAD_CHANGE="" CPU_LIMIT=10 STEPS_SEL="" ENV_FLAGS=""
FINAL_SHA="" QUICK=0
while [[ $# -gt 0 ]]; do
  case $1 in
    --tag) TAG=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --dry-fail) DRY_FAIL=$2; shift 2 ;;
    --dry-preflight-fails) DRY_PF_FAILS=$2; shift 2 ;;
    --dry-head-change) DRY_HEAD_CHANGE=$2; shift 2 ;;
    --cpu-max) CPU_LIMIT=$2; shift 2 ;;
    --steps) STEPS_SEL=$2; shift 2 ;;
    --env) ENV_FLAGS=$2; shift 2 ;;
    --final) FINAL_SHA=$2; shift 2 ;;
    --quick) QUICK=1; shift ;;
    *) echo "unknown argument $1"; exit 2 ;;
  esac
done
WORD=$([[ $TAG == baseline ]] && echo BASELINE || echo "${TAG^^}")
FROZEN_BASE=9ec2b6d                              # see reports/sync_main_pr64.md
BRANCH=Manjusha-Data-pipeline-workflow
HEAD0=""                                         # HEAD recorded at pre-flight
CPU_SECONDS=30 RETRIES=5 RETRY_WAIT=120
[[ -n $FINAL_SHA ]] && BRANCH=""                  # final: a detached fresh clone at FINAL_SHA
[[ $QUICK == 1 && -z $FINAL_SHA ]] && { echo "--quick needs --final"; exit 2; }
# Workload sizes (--quick: smoke only, nothing timed is reported)
GEN_N=46 PROF_N=10 FLOW_N=5 INGEST_N=200 REPEATS=3
if [[ $QUICK == 1 ]]; then GEN_N=3 PROF_N=2 FLOW_N=1 INGEST_N=10 REPEATS=1 CPU_LIMIT=100 CPU_SECONDS=5 RETRIES=0; fi
PROFILE_NOTE="VS Code closed, Docker Desktop running"
BPY=$REPO/backend/.venv/Scripts/python.exe       # API environment (generate-all, flows, checks)
TPY=$REPO/hpc/t5/.venv/Scripts/python.exe        # T5 tools (helpers, sampler, figures)
SPY=$REPO/hpc/t5/.venv/Scripts/py-spy.exe
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe   # worker environment (E5, Output01)
B=$REPO/hpc/t5/baseline
DATA=$REPO/hpc/t5/reports/data
# Windows Python cannot open /c/... paths written inside a -c string (Git Bash only converts
# standalone arguments): use these C:/... forms there.
winpath() { cygpath -m "$1" 2>/dev/null || echo "$1"; }
REPO_W=$(winpath "$REPO")
if [[ $DRY == 1 ]]; then
  DATA=${T5_DRY_DIR:-$(mktemp -d)/t5_dryrun}; mkdir -p "$DATA"; RETRY_WAIT=2; CPU_SECONDS=2
else
  : "${T5ENV:?set T5ENV to the file that exports DATABASE_URL for a database name}"
fi
DATA_W=$(winpath "$DATA")
DONE=$DATA/${TAG}_done LOG=$DATA/${TAG}_run.log STEPS=$DATA/${TAG}_steps.tsv
mkdir -p "$DONE" "$REPO/profiles/pyspy" "$REPO/profiles/cprofile"
[[ -f $STEPS ]] || printf 'step\tstart_utc\tend_utc\tseconds\tstatus\tcpu_mean_pct\tcpu_max_pct\tcpu_samples\n' > "$STEPS"
export PIPELINE_TIMERS=1 PYTHONIOENCODING=utf-8
cd "$REPO/backend"                                # every app command runs from backend/
CURRENT=start

log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
stop() { log "$WORD STOPPED at $1: $2"; exit 1; }
cur_head() {  # --dry-head-change STEP pretends HEAD moved when that step is checked
  if [[ $DRY == 1 && -n $DRY_HEAD_CHANGE && $CURRENT == "$DRY_HEAD_CHANGE" ]]; then echo 0000000000000000000000000000000000000000; return; fi
  git -C "$REPO" rev-parse HEAD
}
check_head() {  # check_head <step>: same branch, same HEAD as at pre-flight
  local b h; b=$(git -C "$REPO" branch --show-current); h=$(cur_head)
  if [[ $b != "$BRANCH" || $h != "$HEAD0" ]]; then
    log "  branch now '${b}' at ${h:0:7}; expected '$BRANCH' at ${HEAD0:0:7}"
    stop "$1" "branch/HEAD changed"
  fi
}
db() {  # point DATABASE_URL at database $1 and check it with the guard (nothing printed)
  [[ $DRY == 1 ]] && return 0
  . "$T5ENV" "$1"
  "$BPY" "$REPO/hpc/t5/db/guard.py" >/dev/null 2>&1 || stop "$CURRENT" "guard refused database $1"
}
psqlc() { docker exec bb-t5-throwaway psql -U postgres -At -v ON_ERROR_STOP=1 -d postgres -c "$1"; }
other_jobs() {
  [[ $DRY == 1 ]] && return 0
  "$BPY" -c "import sys; sys.path.insert(0, r'$REPO_W/hpc/t5/flows'); import harness as H; print(';'.join(H.other_jobs()))"
}
mask() { sed -i -E 's#(postgres(ql)?(\+[a-z0-9]+)?://)[^@/ ]+@#\1***@#g' "$1" 2>/dev/null || true; }
clone() {  # clone <name> [template]: bb_t5_base_* only
  [[ $1 == bb_t5_base_* ]] || stop "$CURRENT" "refusing to clone into $1"
  psqlc "DROP DATABASE IF EXISTS $1 WITH (FORCE)" >/dev/null &&
    psqlc "CREATE DATABASE $1 TEMPLATE ${2:-bb_t5_throwaway}" >/dev/null || return 1
  log "  clone $1 from ${2:-bb_t5_throwaway}"
}
drop() { [[ $1 == bb_t5_base_* ]] && psqlc "DROP DATABASE IF EXISTS $1" >/dev/null && log "  dropped $1"; }
pgss() { "$TPY" "$B/pgss.py" "$@" >> "$LOG" 2>&1 || log "  pg_stat_statements unavailable ($1): span SQL counters only"; }

selected() {  # selected <step>: is it in --steps (groups: a, c, e_campaign, checks, ...)?
  [[ -z $STEPS_SEL ]] && return 0
  local tok
  for tok in ${STEPS_SEL//,/ }; do
    [[ $tok == checks ]] && tok=check
    [[ $1 == "$tok" || $1 == "${tok}"_* ]] && return 0
  done
  return 1
}
step() {  # step <name> <function>: skip if done; gate; sample CPU; run; record; stop on failure
  local name=$1 fn=$2
  CURRENT=$name
  if ! selected "$name"; then log "skip  $name (not selected)"; return 0; fi
  if [[ -f $DONE/$name.done ]]; then log "skip  $name (done earlier)"; return 0; fi
  check_head "$name"
  local jobs; jobs=$(other_jobs) || stop "$name" "could not list processes"
  [[ -z $jobs ]] || stop "$name" "another job is running: $jobs"
  local cpu=$DATA/${TAG}_${name}.cpu out=$DATA/${TAG}_${name}.out
  rm -f "$cpu" "$cpu.stop"
  "$TPY" "$B/cpu_sampler.py" run "$cpu" & local sampler=$!
  local t0 start; t0=$(date +%s); start=$(date -u +%FT%TZ)
  log "start $name"
  local rc=0
  if [[ $DRY == 1 ]]; then
    { echo "dry run: $fn"; sleep 1; [[ $name != "$DRY_FAIL" ]]; } > "$out" 2>&1 || rc=$?
  else
    "$fn" "${TAG}_${name}" > "$out" 2>&1 || rc=$?
  fi
  touch "$cpu.stop"; sleep 1.2; kill "$sampler" 2>/dev/null; wait "$sampler" 2>/dev/null
  check_head "$name"                             # nothing switched branches during the step
  mask "$out"
  local secs=$(( $(date +%s) - t0 )) stats; stats=$("$TPY" "$B/cpu_sampler.py" stats "$cpu")
  read -r cmean cmax cn <<< "$stats"
  local status=ok; [[ $rc == 0 ]] || status="exit $rc"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$name" "$start" "$(date -u +%FT%TZ)" "$secs" \
    "$status" "$cmean" "$cmax" "$cn" >> "$STEPS"
  log "done  $name: $status in ${secs} s; cpu mean ${cmean} % max ${cmax} % (${cn} samples)"
  [[ $rc == 0 ]] || stop "$name" "$status; see $(basename "$out")"
  touch "$DONE/$name.done"
}

# ---------------------------------------------------------------- step bodies (arg 1: label)
s_a() { db bb_t5_throwaway; pgss reset; "$BPY" "$B/run_generate.py" --label "$1" --campaigns "$GEN_N" && pgss dump --label "$1"; }
s_b() {
  clone bb_t5_base_apply || return 1
  "$TPY" "$B/dbstats.py" snap --db bb_t5_base_apply --out "$DATA/$1_db_before.json" || return 1
  db bb_t5_base_apply; pgss reset
  "$BPY" "$B/run_generate.py" --label "$1" --campaigns "$GEN_N" --apply || return 1
  pgss dump --label "$1"
  "$TPY" "$B/dbstats.py" snap --db bb_t5_base_apply --out "$DATA/$1_db_after.json" || return 1
  "$TPY" "$B/dbstats.py" diff "$DATA/$1_db_before.json" "$DATA/$1_db_after.json" --label "$1" || return 1
  drop bb_t5_base_apply
}
after_copy() {  # after_copy <src> <dst>: final mode keeps the after-profile as <step>_after.<ext>
  [[ -n $FINAL_SHA ]] || return 0
  [[ -f $1 ]] || { echo "after-profile missing: $(basename "$1")"; return 1; }
  cp -f "$1" "$2" && echo "after-profile: $(basename "$2")"
}
run_id_of() { "$BPY" -c "import json; print(json.load(open(r'$DATA_W/$1.json'))['run_id'])"; }
# The profiles run serially (T5_WORKERS=1) with every other flag, comparable to the baseline's.
s_c_pyspy() {
  db bb_t5_throwaway; pgss reset
  T5_WORKERS=1 "$SPY" record --idle --subprocesses --rate 250 -o "$REPO/profiles/pyspy/$1.svg" \
    -- "$BPY" "$B/run_generate.py" --label "$1" --campaigns "$PROF_N" || return 1
  after_copy "$REPO/profiles/pyspy/$1.svg" "$REPO/profiles/pyspy/${1#"${TAG}"_}_after.svg"
}
s_c_pyinstrument() {
  db bb_t5_throwaway; pgss reset
  T5_WORKERS=1 PIPELINE_PROFILE=match.score "$BPY" "$B/run_generate.py" --label "$1" --campaigns "$PROF_N" || return 1
  [[ -n $FINAL_SHA ]] || return 0
  local f=$REPO/profiles/pyinstrument/$1.html   # run_generate.py names the page after the label
  after_copy "$f" "$REPO/profiles/pyinstrument/${1#"${TAG}"_}_after.html"
}
s_c_cprofile() {
  db bb_t5_throwaway; pgss reset
  T5_WORKERS=1 "$BPY" -m cProfile -o "$REPO/profiles/cprofile/$1.prof" "$B/run_generate.py" --label "$1" --campaigns 1 || return 1
  local rid; rid=$(run_id_of "$1") || return 1
  "$TPY" "$B/cprof.py" "$REPO/profiles/cprofile/$1.prof" --spans "$REPO/profiles/spans/$rid.jsonl" --label "$1_summary" || return 1
  after_copy "$REPO/profiles/cprofile/$1.prof" "$REPO/profiles/cprofile/${1#"${TAG}"_}_after.prof"
}
s_d_search() {
  clone bb_t5_base_search || return 1
  db bb_t5_base_search; pgss reset
  "$WPY" -X utf8 "$B/run_search.py" --label "$1" || return 1
  pgss dump --label "$1"
  psqlc "DROP DATABASE IF EXISTS bb_t5_throwaway_e5" >/dev/null || return 1
  psqlc "ALTER DATABASE bb_t5_base_search RENAME TO bb_t5_throwaway_e5" >/dev/null || return 1
  log "  bb_t5_base_search renamed to bb_t5_throwaway_e5 (second template)"
}
s_d_manifest() {
  db bb_t5_throwaway_e5
  "$BPY" "$REPO/hpc/t5/db/manifest.py" --out "/c/bb_dumps/$1_full.json" --public-out "$DATA/$1.json" \
    --source "bb_t5_throwaway + search rebuild E5 fd1525a9 (idle profile, step d)"
}
s_e() {  # label: <tag>_e_<flow>_r<n>
  local flow=${1#"${TAG}"_e_}; flow=${flow%_r*}
  local tpl=bb_t5_throwaway_e5; [[ $flow == campaign ]] && tpl=bb_t5_throwaway
  db bb_t5_throwaway; pgss reset
  T5_PREDICTIONS_DUMP=1 "$BPY" "$REPO/hpc/t5/flows/run_flow.py" --flow "$flow" --n "$FLOW_N" --repeats 1 --cold     --template "$tpl" --label "$1" && pgss dump --label "$1"
}
PRED_DIR=$REPO/hpc/t5/checks/ref/predictions   # flow B worker outputs per run (local parquet)
s_e_predictions() {  # label <tag>_e_same_predictions: each flow B run vs the baseline-path ref
  local r rc=0
  for r in 1 2 3; do
    [[ -f $PRED_DIR/${TAG}_e_creator_r$r.parquet ]] || continue
    "$BPY" "$REPO/hpc/t5/checks/same_predictions.py" compare --ref "$(winpath "$PRED_DIR/p14_ref_b.parquet")"       --new "$(winpath "$PRED_DIR/${TAG}_e_creator_r$r.parquet")" --report "$DATA/${1}_r$r.json" || rc=1
  done
  return $rc
}
s_f() {
  DATABASE_URL="postgresql+psycopg://t5:dead@127.0.0.1:1/bb_t5_dead" \
    "$WPY" -X importtime "$B/import_probe.py" 2> "$DATA/$1.txt" || return 1
  "$TPY" "$B/import_probe.py" --parse "$DATA/$1.txt" > "$DATA/$1.json"
}
s_g() {  # labels <tag>_g_ingest (r1) and <tag>_g_ingest_r2: 200 PDFs on a fresh clone each
  clone bb_t5_base_ingest || return 1
  db bb_t5_base_ingest; pgss reset
  "$WPY" -X utf8 "$B/run_ingest.py" --label "$1" --limit "$INGEST_N" || return 1
  pgss dump --label "$1"
  # r2's clone is kept for g_same_chunks (final mode: the only run is kept)
  [[ $1 == *_r2 || ( -n $FINAL_SHA && $QUICK == 0 ) ]] || drop bb_t5_base_ingest
}
INGEST_REF=$REPO/hpc/t5/checks/ref/ingest/same_chunks.parquet  # baseline-path ingest (local)
s_g_chunks() {  # label <tag>_g_same_chunks: r2's documents, chunks and chunk vectors vs INGEST_REF
  db bb_t5_base_ingest
  local exact=1; [[ ${T5_INGEST_BATCH:-0} == 1 ]] && exact=0   # batched vectors: cosine only
  echo "same_chunks, vectors bit-identical required: $exact"
  T5_CHECK_VEC_EXACT=$exact "$BPY" "$REPO/hpc/t5/checks/same_chunks.py" compare     --ref "$(winpath "$INGEST_REF")" --report "$DATA/$1.json" || return 1
  drop bb_t5_base_ingest
}
M2_HINT=$REPO/hpc/t5/m2/lpt_after_m1c.json
s_m2() {  # label: <tag>_m2_p<p>_r<r>
  local p=${1##*_m2_p}; p=${p%%_r*}
  db bb_t5_throwaway; pgss reset
  T5_WORKERS=$p T5_ORDER_HINT=$(winpath "$M2_HINT")     "$BPY" "$B/run_generate.py" --label "$1" --campaigns 46 --proc-sample && pgss dump --label "$1"
}
m2_best_p() {  # the p with the lowest median wall over this tag's m2 dry runs
  "$BPY" -c "import glob, json, re, statistics, sys
walls = {}
for f in glob.glob(sys.argv[1] + '_m2_p*_r*.json'):
    m = re.search(r'_m2_p(\d+)_r\d+\.json$', f)
    if m: walls.setdefault(int(m.group(1)), []).append(json.load(open(f))['wall_s'])
print(min(walls, key=lambda p: statistics.median(walls[p])) if walls else 4)" "$DATA_W/${TAG}"
}
s_m2_apply() {  # label: <tag>_m2_apply (at the best p of the dry runs)
  local p; p=$(m2_best_p) || return 1
  echo "m2_apply at T5_WORKERS=$p (lowest median dry-run wall)"
  clone bb_t5_base_apply || return 1
  "$TPY" "$B/dbstats.py" snap --db bb_t5_base_apply --out "$DATA/$1_db_before.json" || return 1
  db bb_t5_base_apply; pgss reset
  T5_WORKERS=$p T5_ORDER_HINT=$(winpath "$M2_HINT")     "$BPY" "$B/run_generate.py" --label "$1" --campaigns 46 --apply --proc-sample || return 1
  pgss dump --label "$1"
  "$TPY" "$B/dbstats.py" snap --db bb_t5_base_apply --out "$DATA/$1_db_after.json" || return 1
  "$TPY" "$B/dbstats.py" diff "$DATA/$1_db_before.json" "$DATA/$1_db_after.json" --label "$1" || return 1
  drop bb_t5_base_apply
}
s_m2_check() {  # label: <tag>_m2_check_<name>: a check with 4 workers
  local c=${1#"${TAG}"_m2_check_}
  if [[ $c == same_scores ]]; then bash "$REPO/hpc/t5/checks/make_checks_db.sh" || return 1; fi
  if [[ $c == same_stored ]]; then db bb_t5_checks; else db bb_t5_throwaway; fi
  T5_WORKERS=4 T5_ORDER_HINT=$(winpath "$M2_HINT") PIPELINE_TIMERS=0     "$BPY" "$REPO/hpc/t5/checks/$c.py" compare --report "$DATA/$1.json"
}
s_check() {  # label: <tag>_check_<name>
  local c=${1#"${TAG}"_check_}
  if [[ $c == same_scores ]]; then bash "$REPO/hpc/t5/checks/make_checks_db.sh" || return 1; fi
  if [[ $c == same_stored ]]; then db bb_t5_checks; else db bb_t5_throwaway; fi
  PIPELINE_TIMERS=0 "$BPY" "$REPO/hpc/t5/checks/$c.py" compare --report "$DATA/$1.json"
}
P2_REF=$REPO/hpc/t5/checks/ref/e5   # matching references taken on bb_t5_throwaway_e5 (flags off)
s_p2_rebuild() {  # label: <tag>_p2_rebuild_r<r>: full rebuild on a fresh clone of the original
  local r=${1##*_r} keep=bb_t5_base_p2
  local name=bb_t5_base_p2_r$r; [[ $r == 2 ]] && name=$keep   # r2's index is checked below
  [[ -n $FINAL_SHA && $QUICK == 0 ]] && name=$keep               # final: the only rebuild is checked
  clone "$name" || return 1
  db "$name"; pgss reset
  if [[ $QUICK == 1 ]]; then   # smoke: a fixed 60-document subset, encode only (no writes)
    "$WPY" -X utf8 "$B/run_search.py" --label "$1" --subset 60 --encode-only || return 1
    drop "$name"; return 0
  fi
  "$WPY" -X utf8 "$B/run_search.py" --label "$1" || return 1
  pgss dump --label "$1"
  [[ $name == "$keep" ]] || drop "$name"
}
s_p2_vectors() { db bb_t5_base_p2; "$BPY" "$REPO/hpc/t5/checks/same_vectors.py" --report "$DATA/$1.json"; }
s_p2_top10() { db bb_t5_base_p2; "$WPY" -X utf8 "$REPO/hpc/t5/checks/same_top10.py" --report "$DATA/$1.json"; }
s_p2_check() {  # label: <tag>_p2_check_<name>: matching on the rebuilt index vs the e5 references
  local c=${1#"${TAG}"_p2_check_}
  if [[ $c == same_stored ]]; then
    psqlc "DROP DATABASE IF EXISTS bb_t5_checks_p2 WITH (FORCE)" >/dev/null &&
      psqlc "CREATE DATABASE bb_t5_checks_p2 TEMPLATE bb_t5_base_p2" >/dev/null || return 1
    db bb_t5_checks_p2
  else
    db bb_t5_base_p2
  fi
  local ref=$P2_REF/$c.parquet tol=""
  if [[ ${T5_SEARCH_BATCH:-0} == 1 && ( $c == same_stored || $c == same_scores ) ]]; then
    tol=1e-5   # batched vectors: tolerance gate for the rebuilt index only (P2_search.md 5)
    [[ $c == same_stored ]] && ref=$P2_REF/same_stored_tol.parquet
    echo "$c in tolerance mode (T5_CHECK_TOL=$tol): T5_SEARCH_BATCH=1"
  fi
  T5_CHECK_TOL=$tol T5_CHECK_STABLE_IDS=1 PIPELINE_TIMERS=0 "$BPY" "$REPO/hpc/t5/checks/$c.py" compare \
    --ref "$(winpath "$ref")" --report "$DATA/$1.json" || return 1
  if [[ $c == same_stored ]]; then
    psqlc "DROP DATABASE IF EXISTS bb_t5_checks_p2" >/dev/null && drop bb_t5_base_p2
  fi
}

E5_REF=$REPO/hpc/t5/checks/ref/e5   # references taken on bb_t5_throwaway_e5 (flags off, exact)
s_e5_check() {  # label: <tag>_e5_check_<name>: exact, on the e5 template (never tolerance)
  local c=${1#"${TAG}"_e5_check_}
  if [[ $c == same_stored ]]; then   # writes: on a clone, the name the reference was taken on
    psqlc "DROP DATABASE IF EXISTS bb_t5_checks_e5 WITH (FORCE)" >/dev/null &&
      psqlc "CREATE DATABASE bb_t5_checks_e5 TEMPLATE bb_t5_throwaway_e5" >/dev/null || return 1
    db bb_t5_checks_e5
  else
    db bb_t5_throwaway_e5
  fi
  echo "$c exact on the e5 template (T5_CHECK_TOL unset)"
  # the e5 references were dumped with representation row ids masked (as p2_check compares them);
  # every value is still compared exactly
  T5_CHECK_TOL="" T5_CHECK_STABLE_IDS=1 PIPELINE_TIMERS=0 "$BPY" "$REPO/hpc/t5/checks/$c.py" compare \
    --ref "$(winpath "$E5_REF/$c.parquet")" --report "$DATA/$1.json" || return 1
  [[ $c == same_stored ]] && psqlc "DROP DATABASE IF EXISTS bb_t5_checks_e5" >/dev/null
  return 0
}
s_h_pgss() {  # label: <tag>_h_after_pgss: pg_stat_statements of the timed runs as *_pgss_after.json
  local f b n=0
  for f in "$DATA/${TAG}"_a_dry_r1_pgss.json "$DATA/${TAG}"_b_apply_pgss.json \
           "$DATA/${TAG}"_p2_rebuild_r1_pgss.json "$DATA/${TAG}"_g_ingest_pgss.json; do
    [[ -f $f ]] || { echo "no $(basename "$f") (pg_stat_statements unavailable or step skipped)"; continue; }
    b=$(basename "$f" _pgss.json); b=${b#"${TAG}"_}
    cp -f "$f" "$DATA/${TAG}_${b}_pgss_after.json" && echo "after-profile: ${TAG}_${b}_pgss_after.json"
    n=$((n + 1))
  done
  echo "$n pg_stat_statements dumps kept"
}
quick_skip() {  # quick_skip <step>: workload-dependent comparisons need the full workload
  [[ $QUICK == 1 ]] || return 1
  log "skip  $1 (--quick: needs the full workload; the same check code ran in the after-runs)"
}
expected_duration() {  # from the idle after-runs' steps.tsv (after_m1c, m2, p2a, ingest, worker)
  log "expected duration, idle (from the after-runs' steps.tsv):"
  log "  pre-flight ~1 min | generate-all x3 at p=3 ~3 min | apply ~1.5 min | 3 profiles ~2 min"
  log "  search rebuild ~17.5 min + vectors, top10, 4 tolerance checks ~2 min | ingest ~3 min + same_chunks"
  log "  flows A/B/C x3 ~12.5 min + same_predictions | 8 exact checks ~4 min"
  log "  TOTAL ~47 min (allow 40-60 min); --quick ~15-20 min, no timings"
}

# ---------------------------------------------------------------- pre-flight with retries
worktree_check() {  # warn only: other worktrees must be idle during an idle run
  local line
  while IFS= read -r line; do
    log "  $line"
  done < <("$TPY" "$B/worktrees.py" "$REPO_W" 2>&1 || echo "worktree check failed (ignored)")
}
preflight() {
  CURRENT=preflight
  local attempt why b
  b=$(git -C "$REPO" branch --show-current)
  [[ $b == "$BRANCH" ]] || stop preflight "branch is '${b}', not ${BRANCH:-detached} (branch/HEAD changed)"
  HEAD0=$(git -C "$REPO" rev-parse HEAD)
  if [[ -n $FINAL_SHA ]]; then
    [[ $HEAD0 == ${FINAL_SHA}* ]] || stop preflight "HEAD is ${HEAD0:0:12}, not the final SHA $FINAL_SHA"
    [[ -z $(git -C "$REPO" status --porcelain --untracked-files=no) ]] || stop preflight "the final clone has changes"
    log "pre-flight: final clone at ${HEAD0:0:12} (detached; frozen-base check off)"
  else
    log "pre-flight: branch $BRANCH at ${HEAD0:0:7}"
  fi
  worktree_check
  for attempt in $(seq 1 $(( RETRIES + 1 ))); do
    log "pre-flight attempt $attempt of $(( RETRIES + 1 ))"
    if [[ $DRY == 1 ]]; then
      if (( attempt <= DRY_PF_FAILS )); then
        why="cpu_mean_within_gate (dry) | cpu mean (dry) % max (dry) % gate <=${CPU_LIMIT}%"
        "$BPY" "$B/preflight.py" --top-only > "$DATA/${TAG}_preflight_top.out" 2>&1 \
          && sed 's/^/  /' "$DATA/${TAG}_preflight_top.out" | while read -r line; do log "$line"; done
      else log "pre-flight ok (dry): idle profile gate <=${CPU_LIMIT}%"; return 0; fi
    else
      local base; base=$(git -C "$REPO" merge-base HEAD origin/main 2>/dev/null)
      if [[ -z $FINAL_SHA && $base != ${FROZEN_BASE}* ]]; then stop preflight "base is ${base:0:7}, not the frozen $FROZEN_BASE (no rebase until the final run)"; fi
      db bb_t5_throwaway
      if "$BPY" "$B/preflight.py" --out "$DATA/${TAG}_preflight.json" --cpu-seconds $CPU_SECONDS \
          --cpu-max "$CPU_LIMIT" --profile-note "$PROFILE_NOTE" \
          > "$DATA/${TAG}_preflight.out" 2>&1; then
        log "pre-flight ok: $(grep -o 'cpu mean.*' "$DATA/${TAG}_preflight.out")"
        log "$("$BPY" -c "import json; print(json.load(open(r'$DATA_W/${TAG}_preflight.json'))['profile']['description'])")"
        grep '^  top cpu:' "$DATA/${TAG}_preflight.out" | while read -r line; do log "  $line"; done
        grep '^WARNING' "$DATA/${TAG}_preflight.out" | while read -r line; do log "$line (gate stays ${CPU_LIMIT}%)"; done
        record_preflight
        return 0
      fi
      why=$("$BPY" -c "import json; d=json.load(open(r'$DATA_W/${TAG}_preflight.json')); print(', '.join(k for k, v in d['checks'].items() if not v), '| cpu mean', d['cpu_load']['mean_pct'], '% max', d['cpu_load']['max_pct'], '% gate <=', d['profile']['cpu_gate_pct'], '%')" 2>/dev/null || echo "see ${TAG}_preflight.out")
      grep '^  top cpu:' "$DATA/${TAG}_preflight.out" | while read -r line; do log "  $line"; done
    fi
    log "pre-flight failed: $why"
    if (( attempt <= RETRIES )); then log "waiting ${RETRY_WAIT} s before retrying"; sleep "$RETRY_WAIT"; fi
  done
  stop preflight "failed $(( RETRIES + 1 )) times; last: $why"
}
record_preflight() {  # the pre-flight's background CPU into <tag>_run_env.json (run summary)
  "$BPY" -c "import json, sys
env, pf = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
env['preflight'] = {'cpu_mean_pct': pf['cpu_load']['mean_pct'], 'cpu_max_pct': pf['cpu_load']['max_pct'],
                    'warning': pf['profile'].get('warning'), 'top_processes': pf.get('top_processes', [])}
json.dump(env, open(sys.argv[1], 'w'), indent=1)" "$DATA_W/${TAG}_run_env.json" "$DATA_W/${TAG}_preflight.json"     || log "  could not record the pre-flight in ${TAG}_run_env.json"
}
preflight_done() {  # HEAD must not have moved during the pre-flight attempts either
  check_head preflight
}

# ---------------------------------------------------------------- run
for kv in $ENV_FLAGS; do  # only T5_* flags, NAME=value
  [[ $kv =~ ^T5_[A-Z0-9_]+=[A-Za-z0-9_.-]*$ ]] || { echo "refusing --env entry '$kv' (T5_NAME=value only)"; exit 2; }
  export "${kv?}"
done
log "=== $WORD run (idle profile, CPU gate <=${CPU_LIMIT}%), tag $TAG, HEAD $(git -C "$REPO" rev-parse --short HEAD)$([[ $DRY == 1 ]] && echo ', DRY RUN')"
log "steps: ${STEPS_SEL:-all}; env flags: ${ENV_FLAGS:-none}"
"$BPY" -c "import json, sys; json.dump({'tag': sys.argv[1], 'steps': sys.argv[2] or 'all', 'env': sys.argv[3].split(), 'cpu_gate_pct': float(sys.argv[4]), 'profile': 'idle'}, open(sys.argv[5], 'w'), indent=1)" \
  "$TAG" "$STEPS_SEL" "$ENV_FLAGS" "$CPU_LIMIT" "$DATA_W/${TAG}_run_env.json" || { echo "could not write ${TAG}_run_env.json"; exit 2; }
if [[ $TAG != baseline && $QUICK == 0 && -f $DATA/baseline_preflight.json ]]; then  # same gate as the baseline
  base_gate=$("$BPY" -c "import json; print(json.load(open(r'$DATA_W/baseline_preflight.json')).get('profile', {}).get('cpu_gate_pct', ''))")
  if [[ -n $base_gate ]] && ! "$BPY" -c "import sys; sys.exit(float('$base_gate') != float('$CPU_LIMIT'))"; then
    stop preflight "--cpu-max $CPU_LIMIT differs from the baseline gate $base_gate (after-runs use the baseline's idle profile)"
  fi
fi
preflight
preflight_done
if [[ -n $FINAL_SHA ]]; then
  expected_duration
  for r in $(seq 1 $REPEATS); do step "a_dry_r$r" s_a; done
  step b_apply s_b
  step c_pyspy s_c_pyspy
  step c_pyinstrument s_c_pyinstrument
  step c_cprofile s_c_cprofile
  step p2_rebuild_r1 s_p2_rebuild
  quick_skip p2_same_vectors || step p2_same_vectors s_p2_vectors
  quick_skip p2_same_top10 || step p2_same_top10 s_p2_top10
  for c in same_scores same_exclusions same_opportunities same_stored; do
    quick_skip "p2_check_$c" || step "p2_check_$c" s_p2_check
  done
  step g_ingest s_g
  quick_skip g_same_chunks || step g_same_chunks s_g_chunks
  for r in $(seq 1 $REPEATS); do for f in campaign creator brand; do step "e_${f}_r$r" s_e; done; done
  quick_skip e_same_predictions || step e_same_predictions s_e_predictions
  for c in same_scores same_exclusions same_opportunities same_stored; do step "check_$c" s_check; done
  for c in same_scores same_exclusions same_opportunities same_stored; do step "e5_check_$c" s_e5_check; done
  step h_after_pgss s_h_pgss
  log "$WORD COMPLETE (final mode at ${HEAD0:0:12}$([[ $QUICK == 1 ]] && echo ', QUICK smoke: no timings'))"
  [[ $DRY == 1 ]] && echo "dry-run files: $DATA"
  exit 0
fi
for r in 1 2 3; do step "a_dry_r$r" s_a; done
step b_apply s_b
step c_pyspy s_c_pyspy
step c_pyinstrument s_c_pyinstrument
step c_cprofile s_c_cprofile
step d_search s_d_search
step d_e5_manifest s_d_manifest
for r in 1 2 3; do for f in campaign creator brand; do step "e_${f}_r$r" s_e; done; done
step e_same_predictions s_e_predictions
step f_importtime s_f
step g_ingest s_g
step g_ingest_r2 s_g
step g_same_chunks s_g_chunks
for r in 1 2 3; do for p in 1 2 3 4; do step "m2_p${p}_r$r" s_m2; done; done
step m2_apply s_m2_apply
for c in same_scores same_exclusions same_opportunities same_stored; do step "m2_check_$c" s_m2_check; done
for r in 1 2; do step "p2_rebuild_r$r" s_p2_rebuild; done
step p2_same_vectors s_p2_vectors
step p2_same_top10 s_p2_top10
for c in same_scores same_exclusions same_opportunities same_stored; do step "p2_check_$c" s_p2_check; done
for c in same_scores same_exclusions same_opportunities same_stored; do step "check_$c" s_check; done
pf_mean=$([[ $DRY == 1 ]] && echo dry || "$BPY" -c "import json; print(json.load(open(r'$DATA_W/${TAG}_run_env.json')).get('preflight', {}).get('cpu_mean_pct', '?'))" 2>/dev/null)
log "$WORD COMPLETE (pre-flight background CPU mean ${pf_mean} %)"
[[ $DRY == 1 ]] && echo "dry-run files: $DATA"
exit 0
