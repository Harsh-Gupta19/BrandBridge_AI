#!/usr/bin/env bash
# HPC Topic 2 · P7 — sampling profilers, no code change. Read hpc/t2/PROFILING.md first.
#
#   hpc/t2/profile.sh pyinstrument          # call trees of one explain (cold + warm), one RAG
#                                           # answer and one LangGraph start → profiles/*.html
#   hpc/t2/profile.sh memray                # memory of 50 explain calls → flame graph + stats
#   sudo hpc/t2/profile.sh pyspy            # py-spy on the in-process load (macOS needs sudo)
#   sudo PID=<uvicorn pid> BENCH_URL=http://127.0.0.1:8000 hpc/t2/profile.sh pyspy api
#                                           # py-spy on the running API while bench.py sends
#                                           # requests at concurrency 8 (needs BENCH_TOKEN)
#
# Install the tools once:  backend/.venv/bin/pip install -r hpc/t2/requirements-profiling.txt
# Everything stays on this machine (127.0.0.1); outputs go to hpc/t2/profiles/ (git-ignored
# except the text summaries).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"
PYSPY="$ROOT/backend/.venv/bin/py-spy"
OUT="$ROOT/hpc/t2/profiles"
DURATION="${DURATION:-60}"
export DATABASE_URL="${HPC_PROFILE_DATABASE_URL:-postgresql+psycopg://x:x@127.0.0.1:1/x}"  # Rule A
mkdir -p "$OUT"

case "${1:-help}" in
  pyinstrument)
    "$PY" "$ROOT/hpc/t2/profile_targets.py" pyinstrument
    ;;

  memray)
    "$PY" -m memray run --force --output "$OUT/memray_explain50.bin" \
      "$ROOT/hpc/t2/profile_targets.py" explain50
    "$PY" -m memray flamegraph --force --output "$OUT/memray_explain50_flamegraph.html" \
      "$OUT/memray_explain50.bin"
    "$PY" -m memray stats "$OUT/memray_explain50.bin" > "$OUT/memray_explain50_stats.txt"
    # not "memray tree": that is an interactive viewer and waits for the keyboard forever
    COLUMNS=160 "$PY" -m memray summary -r 25 "$OUT/memray_explain50.bin" \
      > "$OUT/memray_explain50_summary.txt"
    echo "flame graph: $OUT/memray_explain50_flamegraph.html"
    echo "stats:       $OUT/memray_explain50_stats.txt"
    ;;

  pyspy)
    target="${2:-load}"
    flags=(--idle --threads --rate 200 --nonblocking)
    if [[ "$target" == "api" ]]; then
      : "${PID:?set PID to the uvicorn process id (pgrep -f uvicorn)}"
      : "${BENCH_URL:?set BENCH_URL, e.g. http://127.0.0.1:8000}"
      "$PY" "$ROOT/hpc/t2/bench.py" --target api --file "$ROOT/hpc/t2/prompts/api_rag.jsonl" \
        --base-url "$BENCH_URL" --concurrency 8 --n 400 --item P7 --setting pyspy-load &
      bench_pid=$!
      sleep 3  # let the load start
      "$PYSPY" record "${flags[@]}" --duration "$DURATION" --pid "$PID" \
        --output "$OUT/pyspy_api.svg" &
      "$PYSPY" record "${flags[@]}" --duration "$DURATION" --pid "$PID" \
        --format speedscope --output "$OUT/pyspy_api.speedscope.json" &
      wait %2 %3
      kill "$bench_pid" 2>/dev/null || true
    else
      # the app's real RAG + LangGraph code against the mock, for DURATION seconds
      "$PYSPY" record "${flags[@]}" --output "$OUT/pyspy_load.svg" -- \
        "$PY" "$ROOT/hpc/t2/profile_targets.py" load "$DURATION"
      "$PYSPY" record "${flags[@]}" --format speedscope \
        --output "$OUT/pyspy_load.speedscope.json" -- \
        "$PY" "$ROOT/hpc/t2/profile_targets.py" load "$DURATION"
    fi
    echo "flame graph: open the .svg in a browser; timeline: drop the .json on https://www.speedscope.app (runs in your browser, nothing is uploaded)"
    ;;

  *)
    sed -n '2,16p' "$0"
    ;;
esac
