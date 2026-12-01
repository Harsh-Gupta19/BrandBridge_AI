#!/usr/bin/env bash
# P3.1 demo: for each check, dump the reference, compare old vs old (must PASS), compare with one
# deliberately changed value (must FAIL). Reports go to hpc/t5/reports/data/P3_<check>_*.json.
# Needs DATABASE_URL for the throwaway in THROWAWAY_URL and for the clone in CHECKS_URL (set by the
# caller; never printed). Run from the repo root.
set -uo pipefail
PY=backend/.venv/Scripts/python
OUT=hpc/t5/reports/data
cd backend
for check in same_scores same_exclusions same_opportunities same_stored; do
  if [[ $check == same_stored ]]; then export DATABASE_URL="$CHECKS_URL"; else export DATABASE_URL="$THROWAWAY_URL"; fi
  echo "=== $check dump"
  ../$PY ../hpc/t5/checks/$check.py dump | tail -n 4
  echo "=== $check compare (old vs old)"
  ../$PY ../hpc/t5/checks/$check.py compare --report ../$OUT/P3_${check}_old_vs_old.json | tail -n 1
  echo "exit=${PIPESTATUS[0]}"
  echo "=== $check compare --tamper (one value changed)"
  ../$PY ../hpc/t5/checks/$check.py compare --tamper --report ../$OUT/P3_${check}_tampered.json | tail -n 1
  echo "exit=${PIPESTATUS[0]}"
done
