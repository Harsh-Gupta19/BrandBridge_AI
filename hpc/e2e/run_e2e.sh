#!/usr/bin/env bash
# End-to-end correctness run on the merged code: "off" dumps the references, "on" compares.
# Throwaway copies only (bb_e2e_throwaway, bb_e2e_throwaway_e5); neither template is written.
#   bash hpc/e2e/run_e2e.sh off|on [step ...]
# Run from the repo root. A failed step is recorded and the run goes on.
set -uo pipefail
MODE=${1:?off or on}; shift; ONLY="$*"
[[ $MODE == off || $MODE == on ]] || { echo "mode must be off or on"; exit 2; }
cd "$(dirname "$0")/../.." || exit 2
ROOT=$PWD; W=$(cygpath -m "$ROOT")
for v in $(compgen -e | grep -E '^(T5_|AI_|RAG_|PERF_|HPC_|MATCHING_)'); do unset "$v"; done
. /c/bb_t5_runtimes/t5env.sh bb_e2e_throwaway >/dev/null
export T5_TEMPLATE=bb_e2e_throwaway T5_MANIFEST_SHA=e2e-copy-0022 PYTHONIOENCODING=utf-8
[[ $MODE == on ]] && . hpc/e2e/flags_on.env
BPY=$ROOT/backend/.venv/Scripts/python.exe
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
CK=$W/hpc/t5/checks; B=$W/hpc/t5/baseline
REF=$W/hpc/e2e/ref; REP=$W/hpc/e2e/reports; LOG=$ROOT/hpc/e2e/logs
TSV=$ROOT/hpc/e2e/checks_${MODE}.tsv
ORIG=bb_e2e_throwaway; E5=bb_e2e_throwaway_e5
mkdir -p "$LOG" "$ROOT/hpc/e2e/ref" "$ROOT/hpc/e2e/reports"

db() { . /c/bb_t5_runtimes/t5env.sh "$1" >/dev/null; export T5_MANIFEST_SHA=e2e-copy-0022; }
q() { docker exec bb-t5-throwaway psql -U postgres -v ON_ERROR_STOP=1 -At -d postgres -c "$1"; }
mine() { [[ $1 == bb_t5_base_e2e_* || $1 == bb_t5_checks_e2e* ]] || { echo "refusing: $1 is not an e2e clone"; return 1; }; }
drop() { mine "$1" && q "DROP DATABASE IF EXISTS $1 WITH (FORCE)" >/dev/null; }
clone() { drop "$1" && q "CREATE DATABASE $1 TEMPLATE $2" >/dev/null; }  # clone <new> <source>
py() { (cd "$ROOT/backend" && "$BPY" "$@"); }
wpy() { (cd "$ROOT/backend" && "$WPY" -X utf8 "$@"); }
step() {  # step <name> <command...>
  local name=$1; shift
  [[ -z $ONLY || " $ONLY " == *" $name "* ]] || return 0
  local t0 rc=0; t0=$(date +%s)
  echo "$(date +%T) start $name"
  "$@" > "$LOG/${MODE}_$name.log" 2>&1 || rc=$?
  sed -i -E 's#(postgres(ql)?(\+psycopg)?://)[^@ ]*@#\1***@#g' "$LOG/${MODE}_$name.log"
  printf '%s\t%s\t%s\n' "$name" "$rc" "$(( $(date +%s) - t0 ))" >> "$TSV"
  echo "$(date +%T) done  $name rc=$rc"
}
check() {  # check <name> <ref-tag> <db> <campaigns> [tol]: off dumps the reference, on compares
  local c=$1 tag=$2 target=$3 n=$4 tol=${5:-}
  db "$target"
  local args=(--campaigns "$n")
  if [[ $MODE == off ]]; then args=(dump --out "$REF/${tag}_$c.parquet" "${args[@]}")
  else args=(compare --ref "$REF/${tag}_$c.parquet" --report "$REP/${tag}_$c.json" "${args[@]}"); fi
  local stable=0; [[ $tag == orig* ]] || stable=1
  T5_CHECK_TOL=$tol T5_CHECK_STABLE_IDS=$stable PIPELINE_TIMERS=0 py "$CK/$c.py" "${args[@]}"
}
gen_dry() { db $ORIG; PIPELINE_TIMERS=1 py "$B/run_generate.py" --label "e2e_${MODE}_dry" --campaigns 46; }
gen_apply() {
  clone bb_t5_base_e2e_apply $ORIG && db bb_t5_base_e2e_apply || return 1
  PIPELINE_TIMERS=1 py "$B/run_generate.py" --label "e2e_${MODE}_apply" --campaigns 46 --apply || return 1
  drop bb_t5_base_e2e_apply
}
stored() {  # stored <ref-tag> <source-db> <clone> <campaigns> [tol]: apply on a fresh clone
  clone "$3" "$2" || return 1
  check same_stored "$1" "$3" "$4" "${5:-}"; local rc=$?
  drop "$3"; return $rc
}
search() {
  clone bb_t5_base_e2e_search_$MODE $ORIG && db bb_t5_base_e2e_search_$MODE || return 1
  wpy "$B/run_search.py" --label "e2e_${MODE}_search"
}
search_cmp() {  # search_cmp same_vectors|same_top10
  db bb_t5_base_e2e_search_on
  local run=py; [[ $1 == same_top10 ]] && run=wpy
  $run "$CK/$1.py" --ref-db bb_t5_base_e2e_search_off --report "$REP/search_$1.json"
}
ingest() {
  clone bb_t5_base_e2e_ingest $ORIG && db bb_t5_base_e2e_ingest || return 1
  wpy "$B/run_ingest.py" --label "e2e_${MODE}_ingest" --limit 200
}
ingest_check() {
  db bb_t5_base_e2e_ingest
  if [[ $MODE == off ]]; then
    PIPELINE_TIMERS=0 py "$CK/same_chunks.py" dump --out "$REF/ingest_same_chunks.parquet" || return 1
  else
    T5_CHECK_VEC_EXACT=0 PIPELINE_TIMERS=0 py "$CK/same_chunks.py" compare \
      --ref "$REF/ingest_same_chunks.parquet" --report "$REP/ingest_same_chunks.json" || return 1
  fi
  drop bb_t5_base_e2e_ingest
}
flow() {  # flow campaign|creator|brand
  local tpl=$E5; [[ $1 == campaign ]] && tpl=$ORIG
  db $ORIG
  PIPELINE_TIMERS=1 T5_PREDICTIONS_DUMP=1 py "$W/hpc/t5/flows/run_flow.py" --flow "$1" --n 5 --repeats 1 --cold \
    --template "$tpl" --label "e2e_${MODE}_$1"
}
predictions() {
  local d=$CK/ref/predictions
  py "$CK/same_predictions.py" compare --ref "$d/e2e_off_creator.parquet" \
    --new "$d/e2e_on_creator.parquet" --report "$REP/same_predictions.json"
}

# stop before anything runs if a real LLM provider could be reached (names only, no values)
for g in direct harness; do (cd "$ROOT/backend" && "$BPY" ../hpc/e2e/llm_guard.py $g) || { echo "LLM guard failed ($g): stopping"; exit 3; }; done
[[ -z $ONLY ]] && : > "$TSV"
echo "mode $MODE; flags: $(compgen -e | grep -E '^(T5_|AI_|RAG_|PERF_)' | grep -vc -E '^T5_(TEMPLATE|MANIFEST_SHA)$') set"

# matching on the original copy (all 46 campaigns)
step gen_dry gen_dry
step gen_apply gen_apply
for c in same_scores same_exclusions same_opportunities; do step "orig_$c" check "$c" orig $ORIG 46; done
step orig_same_stored stored orig $ORIG bb_t5_checks_e2e 46
# matching on the e5 copy (pinned subset)
for c in same_scores same_exclusions same_opportunities; do step "e5_$c" check "$c" e5 $E5 3; done
step e5_same_stored stored e5 $E5 bb_t5_checks_e2e5 3
# search rebuild, then matching on the rebuilt index (tolerance only where batching changed it)
step search search
if [[ $MODE == on ]]; then
  step search_same_vectors search_cmp same_vectors
  step search_same_top10 search_cmp same_top10
fi
SDB=bb_t5_base_e2e_search_$MODE
step rebuilt_same_scores check same_scores rebuilt $SDB 3 1e-5
for c in same_exclusions same_opportunities; do step "rebuilt_$c" check "$c" rebuilt $SDB 3; done
step rebuilt_same_stored stored rebuilt $SDB bb_t5_checks_e2ep2 3 1e-5
# ingest
step ingest ingest
step ingest_same_chunks ingest_check
# flows
for f in campaign creator brand; do step "flow_$f" flow "$f"; done
[[ $MODE == on ]] && step same_predictions predictions
[[ $MODE == on && -z $ONLY ]] && { drop bb_t5_base_e2e_search_on; drop bb_t5_base_e2e_search_off; }
echo "$(date +%T) $MODE finished; failed steps: $(awk -F'\t' '$2!=0{print $1}' "$TSV" | tr '\n' ' ')"
