#!/usr/bin/env bash
# P2d smoke (not idle-gated): the incremental rebuild that already exists (index() skips every
# document whose representation_version = sha256(text hash, encoder name, revision, recipe) is
# unchanged; the text hash is the source_hash column, so no schema change). On a clone of
# bb_t5_throwaway_e5 (index current): rebuild with no change, then append a synthetic sentence to
# ONE discoverable creator's bio (the flow B/C case: one new or edited creator) and rebuild again;
# per-document writes, then with T5_SEARCH_BULKWRITE=1. Nothing is printed from the data.
#   bash hpc/t5/p2/incremental.sh
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
WPY=/c/bb_t5_runtimes/worker_py312/Scripts/python.exe
psqlc() { docker exec bb-t5-throwaway psql -U postgres -At -v ON_ERROR_STOP=1 -d "$1" -c "$2"; }
cd "$REPO/backend" || exit 1
db=bb_t5_base_p2inc
for flags in "T5_SEARCH_BULKWRITE=0" "T5_SEARCH_BULKWRITE=1"; do
  tag=perdoc; [[ $flags == *=1 ]] && tag=bulk
  psqlc postgres "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
  psqlc postgres "CREATE DATABASE $db TEMPLATE bb_t5_throwaway_e5" >/dev/null || exit 1
  . /c/bb_t5_runtimes/t5env.sh $db
  for case in nochange onecreator; do
    if [[ $case == onecreator ]]; then
      psqlc $db "UPDATE creator_profiles SET bio = coalesce(bio, '') || ' Also posts weekend travel vlogs.' WHERE id = (SELECT id FROM creator_profiles WHERE is_discoverable ORDER BY md5(id::text) LIMIT 1)" >/dev/null || exit 1
    fi
    label=p2_smoke_incr_${tag}_$case
    echo "$(date -u +%FT%TZ) $label $flags"
    env $flags "$WPY" -X utf8 ../hpc/t5/baseline/run_search.py --label "$label" > "../hpc/t5/reports/data/$label.out" 2>&1 \
      || echo "  FAILED $label"
  done
  psqlc postgres "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null
done
