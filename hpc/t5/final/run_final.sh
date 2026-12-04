#!/usr/bin/env bash
# Topic 5 final run: a fresh clone of this repository at one commit, every passing flag on, the
# final sequence of run_baseline.sh (--final), resumable.
#
#   T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/final/run_final.sh [--sha SHA] [--cpu-max 20]
#       [--quick] [--dry-run]
#   bash hpc/t5/final/run_final.sh --collect [--sha SHA] [--quick]
#
# 1. Clone: C:\bb_t5_final\<sha12>, detached at SHA (default: this folder's HEAD), core.autocrlf
#    off. An existing clone is reused only if it is at SHA with no tracked change (resume).
# 2. Local assets the clone cannot get from git, linked or copied, never edited:
#    backend/.venv, hpc/t5/.venv and .local/models (the pinned model bundle, E5 fd1525a9, read by
#    the harness) as junctions to this folder's; the check references
#    (hpc/t5/checks/ref/**.parquet, git-ignored) copied. No .env is copied (Rule A).
# 3. Run: run_baseline.sh from the clone with --final SHA, tag "final" (--quick: "final_quick"),
#    --cpu-max 20 (the idle gate of the baseline and every after-run), the flags below, and
#    T5_ORDER_HINT (slowest campaigns first, as in after_m2). Outputs stay in the clone:
#    hpc/t5/reports/data/<tag>_*, profiles/. A rerun skips the steps already done
#    (<tag>_done/<step>.done).
# 4. --collect: copy the clone's outputs into this folder (reports/data/<tag>_*, the *_after
#    profiles, the run's span files, the flow B prediction dumps), without overwriting anything
#    that is not the tag's own.
# --quick: the smoke (3 campaigns, 1 repeat, 1 event per flow, 10 PDFs, a 60-document encode-only
# search subset, CPU gate off); proves the sequence runs end to end, no timings reported.
set -uo pipefail
SRC=$(cd "$(dirname "$0")/../../.." && pwd)
SHA="" CPU=20 QUICK=0 DRY=0 COLLECT=0
while [[ $# -gt 0 ]]; do
  case $1 in
    --sha) SHA=$2; shift 2 ;;
    --cpu-max) CPU=$2; shift 2 ;;
    --quick) QUICK=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --collect) COLLECT=1; shift ;;
    *) echo "unknown argument $1"; exit 2 ;;
  esac
done
SHA=$(git -C "$SRC" rev-parse --verify "${SHA:-HEAD}^{commit}") || { echo "unknown commit"; exit 2; }
ROOT=/c/bb_t5_final DIR=/c/bb_t5_final/${SHA:0:12}
TAG=final; [[ $QUICK == 1 ]] && TAG=final_quick
FLAGS="T5_BRIEF_ONCE=1 T5_FACTS_ONCE=1 T5_KEYWORD_ONCE=1 T5_EVIDENCE_LAZY=1 T5_INPUTS_ONCE=1"
FLAGS+=" T5_RULES_VEC=1 T5_WORKERS=3 T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1"
FLAGS+=" T5_INGEST_LINEAR_CHUNK=1 T5_INGEST_BATCH=1 T5_INGEST_BULKWRITE=1 T5_WORKER_WARM=1"
REFS=(hpc/t5/checks/ref/same_scores.parquet hpc/t5/checks/ref/same_exclusions.parquet
      hpc/t5/checks/ref/same_opportunities.parquet hpc/t5/checks/ref/same_stored.parquet
      hpc/t5/checks/ref/e5/same_scores.parquet hpc/t5/checks/ref/e5/same_exclusions.parquet
      hpc/t5/checks/ref/e5/same_opportunities.parquet hpc/t5/checks/ref/e5/same_stored.parquet
      hpc/t5/checks/ref/e5/same_stored_tol.parquet hpc/t5/checks/ref/ingest/same_chunks.parquet
      hpc/t5/checks/ref/predictions/p14_ref_b.parquet)
say() { echo "$(date -u +%FT%TZ) [final] $*"; }
winp() { cygpath -w "$1"; }

if [[ $COLLECT == 1 ]]; then
  [[ -d $DIR/.git ]] || { say "no clone at $DIR"; exit 2; }
  n=0
  copy() {  # copy <relative path>: clone -> this folder
    mkdir -p "$SRC/$(dirname "$1")" && cp -f "$DIR/$1" "$SRC/$1" && n=$((n + 1))
  }
  # every file the run created in the clone (untracked, not ignored: data, flow results and
  # their spans, profiles), plus the ignored outputs named below
  while IFS= read -r f; do copy "${f#"$DIR"/}"; done < <({
    git -C "$DIR" ls-files --others --exclude-standard | sed "s|^|$DIR/|"
    find "$DIR/hpc/t5/reports/data" -maxdepth 1 -type f -name "${TAG}_*"
    find "$DIR/profiles/pyspy" "$DIR/profiles/pyinstrument" "$DIR/profiles/cprofile" -maxdepth 1 \
      -type f -name '*_after.*' 2>/dev/null
    find "$DIR/profiles/spans" -maxdepth 1 -type f -name "${TAG//_/-}-*" 2>/dev/null
    find "$DIR/hpc/t5/checks/ref/predictions" -maxdepth 1 -type f -name "${TAG}_*" 2>/dev/null
  } | sort -u)
  say "collected $n files from $DIR into $SRC (tag $TAG); nothing committed"
  exit 0
fi

: "${T5ENV:?set T5ENV to the file that exports DATABASE_URL for a database name}"
say "final run of ${SHA:0:12} in $DIR (tag $TAG$([[ $QUICK == 1 ]] && echo ', QUICK smoke: no timings'))"
say "expected: ~47 min idle (allow 40-60 min); --quick ~15-20 min"
if [[ -d $DIR/.git ]]; then
  head=$(git -C "$DIR" rev-parse HEAD)
  [[ $head == "$SHA" ]] || { say "STOPPED: $DIR is at ${head:0:12}, not ${SHA:0:12}"; exit 1; }
  [[ -z $(git -C "$DIR" status --porcelain --untracked-files=no) ]] || { say "STOPPED: $DIR has tracked changes"; exit 1; }
  say "reusing the clone (resume)"
else
  mkdir -p "$ROOT"
  git clone --quiet --no-checkout --no-hardlinks "$SRC" "$DIR" || { say "STOPPED: clone failed"; exit 1; }
  git -C "$DIR" config core.autocrlf false
  git -C "$DIR" checkout --quiet --detach "$SHA" || { say "STOPPED: checkout failed"; exit 1; }
  say "cloned and checked out ${SHA:0:12}"
fi
for v in backend/.venv hpc/t5/.venv .local/models; do
  [[ -e $DIR/$v ]] && continue
  mkdir -p "$DIR/$(dirname "$v")"
  [[ -d $SRC/$v ]] || { say "STOPPED: no $v in $SRC"; exit 1; }
  powershell -NoProfile -Command "New-Item -ItemType Junction -Path '$(winp "$DIR/$v")' -Target '$(winp "$SRC/$v")' | Out-Null"     || { say "STOPPED: could not link $v"; exit 1; }
  say "linked $v"
done
for f in "${REFS[@]}"; do
  [[ -f $SRC/$f ]] || { say "STOPPED: missing reference $f"; exit 1; }
  mkdir -p "$DIR/$(dirname "$f")"
  cmp -s "$SRC/$f" "$DIR/$f" || cp -f "$SRC/$f" "$DIR/$f" || { say "STOPPED: could not copy $f"; exit 1; }
done
say "${#REFS[@]} check references in place"
export T5_ORDER_HINT
T5_ORDER_HINT=$(cygpath -m "$DIR/hpc/t5/m2/lpt_after_m1c.json")
args=(--tag "$TAG" --cpu-max "$CPU" --final "$SHA" --env "$FLAGS")
[[ $QUICK == 1 ]] && args+=(--quick)
[[ $DRY == 1 ]] && args+=(--dry-run)
say "flags: $FLAGS T5_ORDER_HINT=lpt_after_m1c.json"
bash "$DIR/hpc/t5/baseline/run_baseline.sh" "${args[@]}"
rc=$?
say "run_baseline.sh exited $rc; outputs in $DIR (collect with --collect$([[ $QUICK == 1 ]] && echo ' --quick'))"
exit $rc
