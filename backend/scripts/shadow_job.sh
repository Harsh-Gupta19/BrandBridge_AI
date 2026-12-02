#!/usr/bin/env bash
# Content models v1.1 in shadow mode as a scheduled job (Azure Container Apps Job, every 10 minutes;
# a second schedule runs the edited-caption pass once a night). Same image as the content worker.
# The image carries no model: a run that has work downloads the v1.1 release from Azure Blob.
#
#   1. pending    python -m scripts.content_shadow pending   -> 0 / 1 (database only, no model);
#                 0 -> exit 0 at once, nothing downloaded. Skipped for the revisions pass
#                 (SHADOW_PASS=revisions), which has to read every scored post.
#   2. download   python -m scripts.fetch_models $SHADOW_RELEASE into $MODEL_CACHE_DIR (managed
#                 identity in Azure, or BRANDBRIDGE_MODELS_SAS locally): every file is checked
#                 against the release's SHA256SUMS, any mismatch / missing / extra file fails the run.
#   3. env        CONTENT_SHADOW_BUNDLES_DIR = <release>/bundles, CONTENT_SHADOW_ENCODER_DIR =
#                 <release>/encoder, CONTENT_SHADOW_ENABLED=true (this job exists to score).
#   4. catch-up   python -m scripts.content_shadow catch-up [--skip-revisions]. One pass, no --watch:
#                 the schedule is the loop. A run that finds another catch-up holding the lock
#                 (the laptop, or the nightly pass) is not a failure: it logs "busy" and exits 0.
#
# Settings (environment): DATABASE_URL (never printed), SHADOW_RELEASE, SHADOW_PASS = new (default:
# posts with no v1.1 row yet) or revisions (posts whose caption changed since they were scored),
# BRANDBRIDGE_MODELS_ACCOUNT / _CONTAINER (/ _SAS), optional MODEL_CACHE_DIR
# (default /tmp/models), WORKER_PYTHON, and the exclusions the job passes on to the catch-up:
# CONTENT_SHADOW_EXCLUDED_EMAILS, CONTENT_SHADOW_EXCLUDED_SPLITS.
# DB_RETRIES (default 3) / DB_RETRY_WAIT_SECONDS (default 20): the two database steps (pending,
# catch-up) are run again, only when the error says the pooler is full or unreachable
# (EMAXCONNSESSION, "could not connect", ...), never for a logic error. DB_APPLICATION_NAME
# defaults to bb-shadow. This job stays on the session pooler (port 5432): it takes advisory locks.
# Every stage logs one JSON line: {"stage", "status", "seconds", ...}; never a secret or a caption.
set -euo pipefail

cd "$(dirname "$0")/.."  # backend/
PYTHON="${WORKER_PYTHON:-python}"
export MODEL_CACHE_DIR="${MODEL_CACHE_DIR:-/tmp/models}"
export DB_APPLICATION_NAME="${DB_APPLICATION_NAME:-bb-shadow}"
DB_RETRIES="${DB_RETRIES:-3}"
DB_RETRY_WAIT_SECONDS="${DB_RETRY_WAIT_SECONDS:-20}"
# Keep in step with CONNECTION_ERROR_PATTERN in app/database/job_engine.py.
CONNECTION_ERROR_RE='EMAXCONNSESSION|max clients reached|too many clients|could not connect|connection refused|connection timeout expired|server closed the connection unexpectedly|terminating connection|timeout expired'
JOB_STARTED=$(date +%s%N)

now() { date +%s%N; }
seconds() { awk -v a="$1" -v b="$(now)" 'BEGIN { printf "%.3f", (b - a) / 1e9 }'; }
# log <stage> <status> <started_ns> [extra JSON members, already formatted]
log() {
  printf '{"stage":"%s","status":"%s","seconds":%s%s}\n' "$1" "$2" "$(seconds "$3")" "${4:+,$4}"
}
fail() {  # fail <stage> <started_ns> <reason>: one line, then a non-zero exit (the run fails)
  log "$1" "error" "$2" "\"reason\":\"$3\""
  exit 1
}

# db_retry <command...>: runs the command; its stdout is passed on, its stderr is shown. When it
# fails and its stderr names a connection error, wait and run it again (at most DB_RETRIES more
# times). Any other failure, or the last one, returns the command's own exit code.
db_retry() {
  local attempt=0 err out code
  err=$(mktemp)
  while :; do
    set +e
    out=$("$@" 2>"$err")
    code=$?
    set -e
    cat "$err" >&2
    if [[ "$code" -eq 0 ]] || (( attempt >= DB_RETRIES )) || ! grep -Eiq "$CONNECTION_ERROR_RE" "$err"; then
      rm -f "$err"
      printf '%s\n' "$out"
      return "$code"
    fi
    attempt=$((attempt + 1))
    printf '{"stage":"db_retry","status":"waiting","attempt":%s,"of":%s}\n' "$attempt" "$DB_RETRIES" >&2
    sleep "$DB_RETRY_WAIT_SECONDS"
  done
}

# ---- 0. which pass ------------------------------------------------------------------------------
t=$(now)
case "${SHADOW_PASS:-new}" in
  new) SHADOW_ARGS="--skip-revisions" ;;
  revisions) SHADOW_ARGS="" ;;
  *) fail pass "$t" "SHADOW_PASS_must_be_new_or_revisions" ;;
esac

# ---- 1. pending --------------------------------------------------------------------------------
# The new-posts pass asks first. The revisions pass does not: it looks at posts that already have a
# row, so "nothing unscored" says nothing about it.
if [[ "${SHADOW_PASS:-new}" == new ]]; then
  t=$(now)
  if ! pending=$(db_retry "$PYTHON" -m scripts.content_shadow pending); then
    fail pending "$t" "pending_check_failed"
  fi
  pending=$(printf '%s' "$pending" | tail -n 1 | tr -d '[:space:]')
  [[ "$pending" =~ ^[01]$ ]] || fail pending "$t" "not_0_or_1"
  log pending ok "$t" "\"pending\":$pending"
  if [[ "$pending" -eq 0 ]]; then
    log job done "$JOB_STARTED" "\"outcome\":\"nothing_to_score\""
    exit 0
  fi
fi

# ---- 2. download -------------------------------------------------------------------------------
# fetch_models prints its own line: {"stage":"download","status","auth","cache","files","bytes",
# "seconds",...}; errors name the reason, never a URL or a token.
t=$(now)
[[ -n "${SHADOW_RELEASE:-}" ]] || fail download "$t" "SHADOW_RELEASE_not_set"
if ! "$PYTHON" -m scripts.fetch_models "$SHADOW_RELEASE"; then
  log job error "$JOB_STARTED" "\"outcome\":\"models_unavailable\",\"release\":\"$SHADOW_RELEASE\""
  exit 1
fi
release="$MODEL_CACHE_DIR/$SHADOW_RELEASE"

# ---- 3. env ------------------------------------------------------------------------------------
t=$(now)
export CONTENT_SHADOW_BUNDLES_DIR="$release/bundles"
export CONTENT_SHADOW_ENCODER_DIR="$release/encoder"
export CONTENT_SHADOW_ENABLED=true
for key in CONTENT_SHADOW_BUNDLES_DIR CONTENT_SHADOW_ENCODER_DIR; do
  [[ -d "${!key}" ]] || fail env "$t" "${key}_missing"
done
log env ok "$t"

# ---- 4. catch-up -------------------------------------------------------------------------------
# The catch-up logs its progress on stderr (one line per batch) and prints one JSON summary on
# stdout. Captured so that "another catch-up is running" can be told apart from a real failure.
t=$(now)
log catch_up start "$t" "\"pass\":\"${SHADOW_PASS:-new}\""
set +e
# shellcheck disable=SC2086  # SHADOW_ARGS is a list of options
result=$(db_retry "$PYTHON" -m scripts.content_shadow catch-up $SHADOW_ARGS)
code=$?
set -e
printf '%s\n' "$result"
if [[ "$code" -eq 0 ]]; then
  log job done "$JOB_STARTED" "\"outcome\":\"scored\""
  exit 0
fi
if [[ "$result" == *"another catch-up is running"* ]]; then
  log job done "$JOB_STARTED" "\"outcome\":\"busy\""
  exit 0
fi
log job error "$JOB_STARTED" "\"outcome\":\"catch_up_failed\",\"exit_code\":$code"
exit 1
