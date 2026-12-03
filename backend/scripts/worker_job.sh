#!/usr/bin/env bash
# Content-analysis worker as a scheduled job (Azure Container Apps Job, every 5 minutes).
# The image carries no model: each run that has work downloads the release from Azure Blob.
#
#   1. queue_count  python -m scripts.content_intelligence queue-count [--split ...]
#                   (one COUNT query, no model import); 0 -> exit 0 at once, nothing downloaded.
#   2. download     python -m scripts.fetch_models $MODEL_RELEASE into $MODEL_CACHE_DIR:
#                   managed identity in Azure, or BRANDBRIDGE_MODELS_SAS when set (local tests).
#                   Every file is checked against the release's SHA256SUMS; any mismatch,
#                   missing or extra file fails the run (exit 1) and nothing is kept. A copy
#                   that already verifies in the cache is not downloaded again.
#   3. env          export the OUTPUT01/02/03_* paths (from the cache) and the Output02/03
#                   interpreters.
#   4. worker       exec python -m scripts.content_intelligence worker --watch --once $WATCH_ARGS
#                   (one tick: up to --max-creators requests; one watcher at a time via an
#                   advisory lock, so overlapping runs never take the same request).
#
# CONTENT_MODEL_SET (default v1) chooses the models: v1 = the current set (MODEL_RELEASE), v1.1 =
# content models v1.1 (SHADOW_RELEASE: bundles/ + encoder/); the same job, one setting.
#
# Settings (environment): DATABASE_URL (never printed), MODEL_RELEASE, WATCH_ARGS (e.g.
# "--split test --max-creators 20"), BRANDBRIDGE_MODELS_ACCOUNT / _CONTAINER (/ _SAS), optional
# MODEL_CACHE_DIR (default /tmp/models), WORKER_PYTHON, OUTPUT02_PYTHON, OUTPUT03_PYTHON.
# DB_RETRIES (default 3) / DB_RETRY_WAIT_SECONDS (default 20): the queue count is run again, only
# when the error says the pooler is full or unreachable (EMAXCONNSESSION, "could not connect",
# ...), never for a logic error. The worker itself is not retried (it streams its log lines and
# the 5-minute schedule is its retry). DB_APPLICATION_NAME defaults to bb-worker. The job stays
# on the session pooler (port 5432): the watcher takes an advisory lock.
# Every stage logs one JSON line: {"stage", "status", "seconds", ...}; no value of a secret.
set -euo pipefail

cd "$(dirname "$0")/.."  # backend/
PYTHON="${WORKER_PYTHON:-python}"
export MODEL_CACHE_DIR="${MODEL_CACHE_DIR:-/tmp/models}"
export DB_APPLICATION_NAME="${DB_APPLICATION_NAME:-bb-worker}"
DB_RETRIES="${DB_RETRIES:-3}"
DB_RETRY_WAIT_SECONDS="${DB_RETRY_WAIT_SECONDS:-20}"
# Keep in step with CONNECTION_ERROR_PATTERN in app/database/job_engine.py.
CONNECTION_ERROR_RE='EMAXCONNSESSION|max clients reached|too many clients|could not connect|connection refused|connection timeout expired|server closed the connection unexpectedly|terminating connection|timeout expired'
WATCH_ARGS="${WATCH_ARGS:-}"
JOB_STARTED=$(date +%s%N)

now() { date +%s%N; }
seconds() { awk -v a="$1" -v b="$(now)" 'BEGIN { printf "%.3f", (b - a) / 1e9 }'; }
# log <stage> <status> <started_ns> [extra JSON members, already formatted]
log() {
  printf '{"stage":"%s","status":"%s","seconds":%s%s}\n' "$1" "$2" "$(seconds "$3")" "${4:+,$4}"
}
fail() {  # fail <stage> <started_ns> <reason>: one line, then a non-zero exit (job run failed)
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

# --split values from WATCH_ARGS, so the count covers exactly what the watch would take.
# shellcheck disable=SC2206  # word splitting of WATCH_ARGS is intended
watch_args=($WATCH_ARGS)
split_args=()
for ((i = 0; i < ${#watch_args[@]}; i++)); do
  case "${watch_args[$i]}" in
    --split) split_args+=(--split "${watch_args[$((i + 1))]:-}"); i=$((i + 1)) ;;
    --split=*) split_args+=("${watch_args[$i]}") ;;
  esac
done

# ---- 0. which models ---------------------------------------------------------------------------
MODEL_SET="${CONTENT_MODEL_SET:-v1}"
case "$MODEL_SET" in
  v1) RELEASE_NAME="${MODEL_RELEASE:-}"; RELEASE_VAR=MODEL_RELEASE ;;
  v1.1) RELEASE_NAME="${SHADOW_RELEASE:-}"; RELEASE_VAR=SHADOW_RELEASE ;;
  *) fail env "$(now)" "CONTENT_MODEL_SET_must_be_v1_or_v1.1" ;;
esac
export CONTENT_MODEL_SET="$MODEL_SET"

# ---- 1. queue_count ----------------------------------------------------------------------------
t=$(now)
if ! pending=$(db_retry "$PYTHON" -m scripts.content_intelligence queue-count "${split_args[@]}"); then
  fail queue_count "$t" "queue_count_failed"
fi
pending=$(printf '%s' "$pending" | tail -n 1 | tr -d '[:space:]')
[[ "$pending" =~ ^[0-9]+$ ]] || fail queue_count "$t" "not_a_number"
log queue_count ok "$t" "\"pending\":$pending,\"splits\":\"${split_args[*]:-all}\""
if [[ "$pending" -eq 0 ]]; then
  log job done "$JOB_STARTED" "\"outcome\":\"empty_queue\""
  exit 0
fi

# ---- 2. download -------------------------------------------------------------------------------
# fetch_models prints its own line: {"stage":"download","status","auth","cache","files","bytes",
# "seconds",...} (errors name the reason, never a URL or token).
t=$(now)
[[ -n "$RELEASE_NAME" ]] || fail download "$t" "${RELEASE_VAR}_not_set"
if ! "$PYTHON" -m scripts.fetch_models "$RELEASE_NAME"; then
  log job error "$JOB_STARTED" "\"outcome\":\"models_unavailable\",\"release\":\"$RELEASE_NAME\""
  exit 1
fi
release="$MODEL_CACHE_DIR/$RELEASE_NAME"

# ---- 3. env ------------------------------------------------------------------------------------
t=$(now)
if [[ "$MODEL_SET" == v1.1 ]]; then
  # The v1.1 release: bundles/ and the pinned encoder/ (also the cluster encoder).
  export CONTENT_SHADOW_BUNDLES_DIR="$release/bundles"
  export CONTENT_SHADOW_ENCODER_DIR="$release/encoder"
  export OUTPUT01_ENCODER_DIR="$release/encoder"
  for key in CONTENT_SHADOW_BUNDLES_DIR CONTENT_SHADOW_ENCODER_DIR; do
    [[ -d "${!key}" ]] || fail env "$t" "${key}_missing"
  done
  log env ok "$t" "\"model_set\":\"v1.1\""
else
encoder=$(find "$release/output01" -maxdepth 1 -type d -name 'encoder_*' | sort | head -n 1)
[[ -n "$encoder" ]] || fail env "$t" "output01_encoder_missing"
export OUTPUT01_BUNDLE_DIR="$release/output01/bundle"
export OUTPUT01_ENCODER_DIR="$encoder"
export OUTPUT02_BUNDLE_DIR="$release/output02/bundle"
export OUTPUT03_BUNDLE_DIR="$release/output03/bundle"
export OUTPUT02_PYTHON="${OUTPUT02_PYTHON:-/opt/output02/bin/python}"
export OUTPUT03_PYTHON="${OUTPUT03_PYTHON:-/opt/output03/bin/python}"
for key in OUTPUT01_BUNDLE_DIR OUTPUT01_ENCODER_DIR OUTPUT02_BUNDLE_DIR OUTPUT03_BUNDLE_DIR; do
  [[ -d "${!key}" ]] || fail env "$t" "${key}_missing"
done
for key in OUTPUT02_PYTHON OUTPUT03_PYTHON; do
  [[ -x "${!key}" ]] || fail env "$t" "${key}_missing"
done
log env ok "$t"
fi

# ---- 4. worker ---------------------------------------------------------------------------------
# The worker prints one JSON line per tick ("seconds" = tick time) and one for its result.
log worker start "$JOB_STARTED" "\"watch_args\":\"$WATCH_ARGS\""
# shellcheck disable=SC2086  # WATCH_ARGS is a list of options
exec "$PYTHON" -m scripts.content_intelligence worker --watch --once $WATCH_ARGS
