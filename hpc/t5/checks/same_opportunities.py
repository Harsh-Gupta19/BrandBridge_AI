"""same_opportunities: the Opportunities list of 5 fixed pool creators is unchanged.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_opportunities.py dump
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_opportunities.py compare

The 5 creators are the pool creators with the smallest sha256(id) (fixed, no IDs stored; the dump
keeps creator_key = sha256(id)[:16]). For each one, at the pin's as_of date, it runs the app's own
Opportunities refresh as a dry run (DiscoveryService.refresh_for_creator(dry_run=True): every
live campaign = the 46 pinned) and records every campaign in the Opportunities order
(discovery.creator_top_key): campaign id, rank, Sb/Sc/Sr (5 dp), status, and whether it is in the
stored top MATCHING_STORE_PER_CREATOR (3). Excluded campaigns get rank null.
Tolerance: scores equal at 5 dp; IDs, order and status exact. Read-only connection.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import capture
from common import Spec, app_db, creator_key, frozen_date, load_pin, run_cli, sha256_text

SPEC = Spec(name="same_opportunities", keys=("creator_key", "campaign_id"),
            floats=("sb", "sc", "sr"), tol=5e-6,
            gates="flow B5 (opportunities refresh), the creator top-3, M1/M2 on the creator side")
N_CREATORS = 5


def _r5(x):
    return None if x is None else round(float(x), 5)


def build(args):
    """Opportunities refresh (dry run) for 5 fixed pool creators at the pin's as_of date."""
    import app.models  # noqa: F401
    import pandas as pd
    from app.repositories.creator_repo import CreatorRepository
    from app.services import match_storage as storage
    from app.services.discovery import DiscoveryService, creator_top_key
    from scripts.content_intelligence import connection_session

    pin = load_pin(args.pin)
    rows, live_counts = [], []
    with app_db(read_only=True) as target, connection_session() as session:
        pool = [p.id for p in CreatorRepository(session).list_discoverable()]
        chosen = sorted(pool, key=lambda i: sha256_text(str(i)))[:N_CREATORS]
        service = DiscoveryService(session)
        keep = storage.per_creator()
        with frozen_date(pin["as_of_date"]), capture() as cap:
            for creator_id in chosen:
                service.refresh_for_creator(creator_id, dry_run=True)
                scored = cap.creator_sets[-1]
                live_counts.append(len(scored.runs))
                ordered = sorted(scored.ranked, key=lambda r: creator_top_key(("new", r, [])))
                ranks = {r.campaign_id: i for i, r in enumerate(ordered, 1)}
                for r in scored.results:
                    rank = ranks.get(r.campaign_id)
                    rows.append({"creator_key": creator_key(creator_id),
                                 "campaign_id": str(r.campaign_id), "rank": rank,
                                 "in_top": bool(rank is not None and rank <= keep),
                                 "status": r.status,
                                 "eligibility_status": str(r.eligibility_status),
                                 "sb": _r5(r.brand_side_score), "sc": _r5(r.creator_side_score),
                                 "sr": _r5(r.reciprocal_score)})
    df = pd.DataFrame(rows)
    df["rank"] = df["rank"].astype("Int64")
    off_pin = sorted(set(df["campaign_id"]) - set(pin["campaign_ids"]))
    if off_pin:
        raise SystemExit(f"{len(off_pin)} campaigns outside the pin were live; clock not frozen?")
    return df, {"target": target, "as_of_date": pin["as_of_date"], "creators": N_CREATORS,
                "pool_size": len(pool), "live_campaigns_per_creator": live_counts,
                "top_per_creator": keep}


if __name__ == "__main__":
    sys.exit(run_cli(SPEC, build))
