#!/usr/bin/env bash
# P13 smokes in order (not idle-gated): B1 chunk bench, B1 ingest (exact), B2 batch sweep (cosine),
# B4 bulk write commit vs copy (exact). Each ingest: fresh clone + same_chunks vs the reference.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
S=$REPO/hpc/t5/p13/ingest_smoke.sh
cd "$REPO/backend" || exit 1
echo "$(date -u +%FT%TZ) chunk bench"
/c/bb_t5_runtimes/worker_py312/Scripts/python.exe -X utf8 ../hpc/t5/p13/chunk_bench.py --label p13_chunk_bench \
  > ../hpc/t5/reports/data/p13_chunk_bench.out 2>&1; echo "  chunk bench rc=$?"
VEC_EXACT=1 bash "$S" run p13_smoke_b1 T5_INGEST_LINEAR_CHUNK=1
for b in 16 32 64; do bash "$S" run "p13_smoke_b2_b$b" T5_INGEST_BATCH=1 T5_INGEST_BATCH_SIZE=$b; done
for m in commit copy; do VEC_EXACT=1 bash "$S" run "p13_smoke_b4_$m" T5_INGEST_BULKWRITE=1 T5_INGEST_WRITE_MODE=$m; done
echo "$(date -u +%FT%TZ) all done"
