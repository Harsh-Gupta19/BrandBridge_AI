"""Read-only: list the @example.com test creators and the live campaigns best suited for an
end-to-end demo, and write them to CSV files under <repo>/.local/demo_candidates/.

    cd backend
    python -m scripts.ops.demo_candidates

Uses DATABASE_URL from your own environment or .env (never printed). The transaction is
READ ONLY: nothing is written to the database. No emails of real people are listed: only
accounts whose email ends in @example.com.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from sqlalchemy import text

from scripts._matching_eval import Deps

OUT = Path(__file__).resolve().parents[3] / ".local" / "demo_candidates"

CREATORS = text("""
with posts as (
  select creator_id, count(*) as n from creator_content_items group by 1),
preds as (
  select p.creator_id,
         count(*) filter (where m.model_version like '%-bundle-v1.1@%') as v11,
         count(*) filter (where m.model_version not like '%-bundle-v1.1@%') as old
  from content_item_predictions p join model_versions m on m.id = p.model_version_id
  where p.is_current group by 1)
select u.email, c.display_name, c.status, c.completeness_score, c.ml_split,
       coalesce(posts.n, 0) as posts, coalesce(preds.v11, 0) as v11_rows,
       coalesce(preds.old, 0) as old_rows,
       c.content_analysis -> 'output01' -> 'content_areas' as content_areas,
       c.content_analysis -> 'output01' -> 'language_shares' as languages
from creator_profiles c
join users u on u.id = c.user_id
left join posts on posts.creator_id = c.id
left join preds on preds.creator_id = c.id
where lower(u.email) like '%@example.com' and c.is_discoverable
  and c.completeness_score >= 0.6
order by (coalesce(preds.old, 0) > 0) desc, coalesce(preds.v11, 0) desc
limit 400
""")

CAMPAIGNS = text("""
select b.brand_name, bu.email as brand_login, c.title, c.starts_on, c.ends_on,
       r.category, r.preferred_categories
from campaigns c
join brand_profiles b on b.id = c.brand_profile_id
join users bu on bu.id = b.user_id
join campaign_requirements r on r.campaign_id = c.id
where c.status = 'PUBLISHED' and c.is_discoverable and b.is_discoverable
  and r.confirmed_at is not null and (c.ends_on is null or c.ends_on >= current_date)
order by (lower(bu.email) like '%@example.com') desc, c.published_at desc nulls last
limit 200
""")


def write(name: str, rows: list[dict]) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    with path.open("w", newline="", encoding="utf-8") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            for row in rows:
                w.writerow({k: json.dumps(v) if isinstance(v, (list, dict)) else v
                            for k, v in row.items()})
    return str(path)


def main(deps: Deps | None = None) -> dict:
    deps = deps or Deps()
    with deps.session() as session:
        session.execute(text("set transaction read only"))
        creators = [dict(r._mapping) for r in session.execute(CREATORS)]
        campaigns = [dict(r._mapping) for r in session.execute(CAMPAIGNS)]
        session.rollback()
    report = {"creators": len(creators), "campaigns": len(campaigns),
              "creators_file": write("creators.csv", creators),
              "campaigns_file": write("campaigns.csv", campaigns)}
    deps.out(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
