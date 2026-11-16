"""Rank creators against a campaign brief with the embeddings. READ-ONLY dev helper.

    python scripts/probe_brief.py --campaign <uuid>            # the campaign's brief, eligible creators
    python scripts/probe_brief.py --campaign <uuid> --all      # ignore eligibility, every creator
    python scripts/probe_brief.py --text "Hindi tech reviewer for a budget phone launch"
    python scripts/probe_brief.py --text "..." --top 30

Encodes the brief as a *query* (e5 prefix) and lists the creators whose current vector is
closest, with their categories and detected language. Not the scoring pipeline: no budget,
engagement or language fit here, only the semantic part. Needs the encoder, so run it in the
ML container (docker compose --profile ml run --rm ml python scripts/probe_brief.py ...).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

import app.models  # noqa: E402, F401
from app.ai.embeddings.encoder import EncoderUnavailableError, get_encoder  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402

CAMPAIGN_SQL = """
select c.title, coalesce(c.brief, c.raw_brief, '') as brief,
       r.category, r.preferred_categories, r.languages
from campaigns c left join campaign_requirements r on r.campaign_id = c.id
where c.id = :id
"""

RANK_SQL = """
select p.display_name, p.categories::text, r.topic_metadata->>'dominant_language' as lang,
       1 - (r.overall_embedding <=> cast(:v as vector)) as similarity,
       exists (select 1 from eligibility_exclusions e
               where e.campaign_id = :campaign and e.creator_id = p.id and e.confidence < 1) as review
from creator_representations r join creator_profiles p on p.id = r.creator_id
where r.is_current
  and (:all or p.is_discoverable)
  and (:all or :campaign is null or not exists (
        select 1 from eligibility_exclusions e
        where e.campaign_id = :campaign and e.creator_id = p.id and e.confidence = 1))
order by r.overall_embedding <=> cast(:v as vector)
limit :top
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--campaign", type=UUID, default=None)
    parser.add_argument("--text", default=None, help="an ad-hoc brief instead of a campaign")
    parser.add_argument("--all", action="store_true", help="ignore eligibility and discoverability")
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args()
    if not args.campaign and not args.text:
        parser.error("give --campaign <uuid> or --text '...'")

    try:
        encoder = get_encoder()
    except EncoderUnavailableError as exc:
        print(f"ERROR {exc}")
        return 1

    with SessionLocal() as db:
        brief = args.text or ""
        if args.campaign:
            row = db.execute(text(CAMPAIGN_SQL), {"id": args.campaign}).one_or_none()
            if row is None:
                print("campaign not found")
                return 1
            title, body, category, preferred, languages = row
            if not args.text:
                hints = " ".join(x for x in [category, *(preferred or [])] if x)
                brief = " \n".join(part for part in (title, hints, body) if part)
            print(
                f"campaign: {title!r}  category={category} preferred={preferred} languages={languages}"
            )
        print(f"brief ({len(brief)} chars): {brief[:300]!r}{'...' if len(brief) > 300 else ''}\n")

        [vector] = encoder.encode([brief], kind="query")
        # The HNSW index returns its nearest candidates BEFORE the eligibility filter is
        # applied, so a selective filter leaves fewer rows than asked (or none). The
        # iterative scan (pgvector >= 0.8) keeps searching until the limit is met; older
        # servers fall back to an exact scan, which is fine at this table size.
        try:
            db.execute(text("set local hnsw.iterative_scan = relaxed_order"))
        except Exception:  # noqa: BLE001 - unknown GUC on older pgvector
            db.rollback()
            db.execute(text("set local enable_indexscan = off"))
        rows = db.execute(
            text(RANK_SQL),
            {
                "v": str(vector),
                "campaign": args.campaign,
                "all": args.all,
                "top": args.top,
            },
        ).fetchall()

    scope = (
        "every creator"
        if args.all
        else "eligible creators"
        if args.campaign
        else "discoverable creators"
    )
    print(f"top {len(rows)} of {scope} by semantic similarity to the brief:")
    print(f"{'sim':>6}  {'creator':<34} {'lang':<8} {'flag':<7} categories")
    for name, cats, lang, sim, review in rows:
        print(
            f"{sim:6.3f}  {name[:34]:<34} {lang or '-':<8} {'REVIEW' if review else '':<7} {cats}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
