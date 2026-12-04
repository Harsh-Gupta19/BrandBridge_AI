#!/usr/bin/env bash
# Topic 8's own correctness gates on the merged code, read-only, on a clone of the e5 copy.
#   bash hpc/e2e/run_t8_gates.sh      (needs bb_t5_base_e2e_t8; run from the repo root)
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
ROOT=$PWD; W=$(cygpath -m "$ROOT")
for v in $(compgen -e | grep -E '^(T5_|AI_|RAG_|PERF_|HPC_|MATCHING_)'); do unset "$v"; done
. /c/bb_t5_runtimes/t5env.sh bb_t5_base_e2e_t8 >/dev/null
export PYTHONIOENCODING=utf-8 MATCHING_V2_ENABLED=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export SEARCH_MODEL_PATH=$W/.local/models/brandbridge_models_2026-11-21/output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98
PY=$ROOT/backend/.venv/Scripts/python.exe
OUT=$W/hpc/e2e/reports/t8
# libpq variables for make_fixtures.py, taken from DATABASE_URL and never printed
eval "$("$PY" -c "import os,shlex; from urllib.parse import urlsplit,unquote; p=urlsplit(os.environ['DATABASE_URL']); print('export PGHOST=127.0.0.1 PGPORT=%d PGUSER=%s PGPASSWORD=%s' % (p.port, shlex.quote(unquote(p.username)), shlex.quote(unquote(p.password or ''))))")"
cd backend || exit 2
# the copies hold no stored matches; the fixtures need some (flags off, this clone only)
PIPELINE_TIMERS=1 "$PY" ../hpc/t5/baseline/run_generate.py --label e2e_t8_matches --campaigns 46 --apply > /dev/null || exit 1
"$PY" ../hpc/t8/scripts/make_fixtures.py --db bb_t5_base_e2e_t8 --host 127.0.0.1 || exit 1
rc=0
/c/bb_t5_runtimes/worker_py312/Scripts/python.exe -X utf8 ../hpc/t8/scripts/gate_e1e2.py --out "$OUT/gate_e1e2.json" || rc=1
for v in off:false on:true; do
  "$PY" ../hpc/t8/scripts/probe_exclusions.py --excl-once ${v#*:} --db-delay-ms 0 --repeats 1 --out "$OUT/excl_${v%:*}.json" >/dev/null || rc=1
  PERF_OPPORTUNITIES_BATCH=${v#*:} "$PY" ../hpc/t8/scripts/probe_opportunities.py --creators 20 --out "$OUT/opp_${v%:*}.json" >/dev/null || rc=1
done
"$PY" - "$OUT" <<'PY' || rc=1
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
bad = 0
for name, stem in (("exclusion suggestions (PERF_EXCL_ONCE)", "excl_{}.suggestions.json"),
                   ("opportunities responses (PERF_OPPORTUNITIES_BATCH)", "opp_{}.responses.json")):
    a, b = (json.loads((out / stem.format(m)).read_text()) for m in ("off", "on"))
    diff = sum(a.get(k) != b.get(k) for k in set(a) | set(b))
    errors = sum(isinstance(v, dict) and "error" in v for v in a.values())
    print(f"{name}: {len(a)} compared, {diff} differ, {errors} errors in the off run")
    bad += diff
sys.exit(1 if bad else 0)
PY
exit $rc
