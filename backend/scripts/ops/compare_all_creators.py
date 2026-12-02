"""Old (active) vs content models v1.1, for every creator that has v1.1 rows. READ ONLY.

    cd backend
    python -m scripts.ops.compare_all_creators --out ../.local/compare_v1_vs_v1_1 \\
        --exclude-email someone@example.com            # the test split is left out by default

Per creator it runs the same comparison as `content_shadow compare` (services.content_shadow.
compare_creator), keeps a small record of it, and rolls all of them up. Nothing is written to the
database: every session is rolled back. Captions are never read into the report; examples are
post ids and links only.

Files in --out:
    creators.jsonl   one compact record per creator; a re-run skips creators already in it
    rollup.json      the numbers across all creators
    SUMMARY.md       the same, for a person
The folder belongs under .local (git-ignored): the records name creators by id.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select, true
from sqlalchemy.orm import Session

FIELDS = ("category", "language", "commercial_intent")
AGREEMENT_BUCKETS = ((0.95, "95-100%"), (0.8, "80-95%"), (0.5, "50-80%"), (0.0, "below 50%"))
MIN_POSTS_FOR_WORST = 10  # a creator with fewer compared posts is too noisy to rank
SPONSORED_SHIFT = 0.10  # a change of the sponsored share that is worth a look


# ---- one creator -------------------------------------------------------------------------------

def _top(shares: dict[str, float] | None) -> str | None:
    """The label with the largest share (ties: the label that sorts first, so it is stable)."""
    if not shares:
        return None
    return sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def record(creator_id: UUID | str, report: dict[str, Any]) -> dict[str, Any]:
    """The compact record kept for one creator (no captions, no examples beyond ids)."""
    old, new = report.get("old") or {}, report.get("new") or {}
    return {
        "creator_id": str(creator_id),
        "posts_compared": report["posts_compared"],
        "agreement": report["agreement"],
        "has_old": bool(old), "has_new": bool(new),
        "top_category": {"old": _top(old.get("category_shares")), "new": _top(new.get("category_shares"))},
        "top_language": {"old": _top(old.get("language_shares")), "new": _top(new.get("language_shares"))},
        "areas": {"old": sorted(old.get("content_areas") or []), "new": sorted(new.get("content_areas") or [])},
        "sponsored_share": {"old": old.get("sponsored_share"), "new": new.get("sponsored_share")},
        "sufficient_support": {"old": old.get("sufficient_support"), "new": new.get("sufficient_support")},
        "disagreements": {k: [{"item_id": e["item_id"], "url": e.get("url"), "old": e["old"], "new": e["new"]}
                              for e in report["disagreements"].get(k, [])] for k in FIELDS},
    }


# ---- the roll-up (pure: records in, numbers out) ----------------------------------------------

def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def rollup(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    both = [r for r in records if r["posts_compared"] > 0]
    posts = sum(r["posts_compared"] for r in both)
    out: dict[str, Any] = {
        "creators_in_report": len(records),
        "creators_with_posts_in_both": len(both),
        "creators_without_old_summary": sum(not r["has_old"] for r in records),
        "creators_without_new_summary": sum(not r["has_new"] for r in records),
        "posts_compared": posts,
    }

    # post level agreement, weighted by posts (a creator with 400 posts counts 400 times)
    post_level = {}
    for field in FIELDS:
        agreeing = sum(r["posts_compared"] * r["agreement"][field] for r in both
                       if r["agreement"].get(field) is not None)
        post_level[field] = round(agreeing / posts, 4) if posts else None
    out["post_level_agreement"] = post_level

    # how many creators fall into each agreement band (per field)
    bands: dict[str, dict[str, int]] = {}
    for field in FIELDS:
        counter: Counter[str] = Counter()
        for r in both:
            value = r["agreement"].get(field)
            if value is None:
                continue
            counter[next(label for floor, label in AGREEMENT_BUCKETS if value >= floor)] += 1
        bands[field] = {label: counter.get(label, 0) for _, label in AGREEMENT_BUCKETS}
    out["creators_by_agreement"] = bands

    # what a creator would see change: only creators with posts scored by BOTH sets (an old
    # summary with nothing completed would make every area and flag look "changed") on the screen
    both_top = [r for r in both if r["top_category"]["old"] and r["top_category"]["new"]]
    cat_changes = [r for r in both_top if r["top_category"]["old"] != r["top_category"]["new"]]
    lang_pairs = [r for r in both if r["top_language"]["old"] and r["top_language"]["new"]]
    area_pairs = list(both)
    sponsored = [r for r in both if r["sponsored_share"]["old"] is not None
                 and r["sponsored_share"]["new"] is not None]
    deltas = [r["sponsored_share"]["new"] - r["sponsored_share"]["old"] for r in sponsored]
    support = [r for r in both if r["sufficient_support"]["old"] is not None
               and r["sufficient_support"]["new"] is not None]
    out["creator_level"] = {
        "top_category_changed": {"creators": len(cat_changes), "of": len(both_top),
                                 "share": _rate(len(cat_changes), len(both_top))},
        "top_language_changed": {
            "creators": sum(r["top_language"]["old"] != r["top_language"]["new"] for r in lang_pairs),
            "of": len(lang_pairs)},
        "content_areas_changed": {
            "creators": sum(r["areas"]["old"] != r["areas"]["new"] for r in area_pairs),
            "of": len(area_pairs)},
        "sponsored_share_moved_by_10pt_or_more": {
            "creators": sum(abs(d) >= SPONSORED_SHIFT for d in deltas), "of": len(sponsored),
            "mean_change": round(sum(deltas) / len(deltas), 4) if deltas else None},
        "support_flag_flipped": {
            "creators": sum(r["sufficient_support"]["old"] != r["sufficient_support"]["new"] for r in support),
            "of": len(support)},
    }

    transitions = Counter((r["top_category"]["old"], r["top_category"]["new"]) for r in cat_changes)
    out["top_category_moves"] = [{"from": a, "to": b, "creators": n}
                                 for (a, b), n in transitions.most_common(15)]

    # where the two sets disagree most: ids only
    ranked = sorted((r for r in both if r["posts_compared"] >= MIN_POSTS_FOR_WORST),
                    key=lambda r: (min(v for v in r["agreement"].values() if v is not None)
                                   if any(v is not None for v in r["agreement"].values()) else 1.0,
                                   -r["posts_compared"]))
    out["lowest_agreement_creators"] = [
        {"creator_id": r["creator_id"], "posts_compared": r["posts_compared"], "agreement": r["agreement"]}
        for r in ranked[:20]]
    return out


def markdown(roll: dict[str, Any]) -> str:
    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:.1f}%"

    lines = ["# Content models: old (active) vs v1.1", "",
             f"Creators compared: **{roll['creators_with_posts_in_both']}** of {roll['creators_in_report']} "
             f"with v1.1 rows; posts compared: **{roll['posts_compared']:,}**.",
             f"Without an old summary: {roll['creators_without_old_summary']}; "
             f"without a v1.1 summary: {roll['creators_without_new_summary']}.", "",
             "## Post-level agreement (the same post gets the same label)", "",
             "| Field | Agreement |", "|---|---|"]
    lines += [f"| {f} | {pct(v)} |" for f, v in roll["post_level_agreement"].items()]
    lines += ["", "## Creators by agreement band", "",
              "| Field | " + " | ".join(label for _, label in AGREEMENT_BUCKETS) + " |",
              "|---|" + "---|" * len(AGREEMENT_BUCKETS)]
    for field, counts in roll["creators_by_agreement"].items():
        lines.append(f"| {field} | " + " | ".join(str(counts[label]) for _, label in AGREEMENT_BUCKETS) + " |")
    c = roll["creator_level"]
    lines += ["", "## What a creator would see change", "",
              f"- Top category differs: {c['top_category_changed']['creators']} of "
              f"{c['top_category_changed']['of']} ({pct(c['top_category_changed']['share'])})",
              f"- Top language differs: {c['top_language_changed']['creators']} of {c['top_language_changed']['of']}",
              f"- Content areas differ: {c['content_areas_changed']['creators']} of {c['content_areas_changed']['of']}",
              f"- Sponsored share moves by 10 points or more: "
              f"{c['sponsored_share_moved_by_10pt_or_more']['creators']} of "
              f"{c['sponsored_share_moved_by_10pt_or_more']['of']} "
              f"(mean change {c['sponsored_share_moved_by_10pt_or_more']['mean_change']})",
              f"- 'Enough posts' flag flips: {c['support_flag_flipped']['creators']} of "
              f"{c['support_flag_flipped']['of']}"]
    if roll["top_category_moves"]:
        lines += ["", "## Most common top-category moves", "", "| From | To | Creators |", "|---|---|---|"]
        lines += [f"| {m['from']} | {m['to']} | {m['creators']} |" for m in roll["top_category_moves"]]
    lines += ["", f"Lowest-agreement creators (at least {MIN_POSTS_FOR_WORST} posts compared) are in "
              "rollup.json, as ids only."]
    return "\n".join(lines) + "\n"


# ---- running it --------------------------------------------------------------------------------

def creator_ids(db: Session, *, excluded_emails: Sequence[str] = (), excluded_splits: Sequence[str] = ("test",)
                ) -> list[UUID]:
    """Creators with at least one current v1.1 row, minus the excluded users and splits."""
    from app.models import ContentItemPrediction, CreatorProfile
    from app.repositories.content_shadow_repo import ContentShadowRepository

    repo = ContentShadowRepository(db)
    versions = repo.shadow_candidates()
    if not versions:
        raise SystemExit("The v1.1 candidates are not registered in this database.")
    stmt = select(ContentItemPrediction.creator_id).where(
        ContentItemPrediction.model_version_id.in_([v.id for v in versions]),
        ContentItemPrediction.is_current == true()).distinct()
    ids = set(db.scalars(stmt))
    ids -= set(repo.profile_ids_for_emails(excluded_emails))
    splits = [s.strip() for s in excluded_splits if s.strip()]
    if splits:
        ids -= set(db.scalars(select(CreatorProfile.id).where(CreatorProfile.ml_split.in_(splits))))
    return sorted(ids, key=str)


def _done(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            out[rec["creator_id"]] = rec
    return out


def run(session_factory: Callable[[], AbstractContextManager[Session]], out_dir: Path, *,
        excluded_emails: Sequence[str] = (), excluded_splits: Sequence[str] = ("test",),
        limit: int | None = None, log: Callable[[str], None] = lambda text: None,
        compare: Callable[[Session, UUID], dict[str, Any]] | None = None) -> dict[str, Any]:
    if compare is None:
        from app.services.content_shadow import compare_creator as compare
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "creators.jsonl"
    done = _done(jsonl)
    # One connection for the whole run: the session pooler only has a few client slots, and they
    # are shared with the live site. Every read is rolled back; nothing is written.
    with session_factory() as db:
        ids = creator_ids(db, excluded_emails=excluded_emails, excluded_splits=excluded_splits)
        db.rollback()
        todo = [i for i in ids if str(i) not in done]
        if limit is not None:
            todo = todo[:limit]
        log(f"{len(ids)} creators with v1.1 rows; {len(done)} already in the report; {len(todo)} to do")
        started = time.monotonic()
        with jsonl.open("a", encoding="utf-8") as handle:
            for n, creator_id in enumerate(todo, 1):
                try:
                    rec = record(creator_id, compare(db, creator_id))
                finally:
                    db.rollback()
                handle.write(json.dumps(rec) + "\n")
                handle.flush()
                done[str(creator_id)] = rec
                if n % 25 == 0 or n == len(todo):
                    log(f"{n}/{len(todo)} creators, {time.monotonic() - started:.0f} s")
    records = [done[str(i)] for i in ids if str(i) in done]
    roll = rollup(records)
    (out_dir / "rollup.json").write_text(json.dumps(roll, indent=2) + "\n", encoding="utf-8")
    (out_dir / "SUMMARY.md").write_text(markdown(roll), encoding="utf-8")
    return {"out": str(out_dir), "creators": len(ids), "compared_now": len(todo),
            "posts_compared": roll["posts_compared"], "post_level_agreement": roll["post_level_agreement"]}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True, help="folder for the report (under .local)")
    p.add_argument("--exclude-email", action="append", default=[], metavar="EMAIL")
    p.add_argument("--exclude-split", action="append", default=None, metavar="SPLIT",
                   help="ml_split to leave out (repeatable; default: test)")
    p.add_argument("--limit", type=int, help="compare at most this many new creators (a trial run)")
    return p


def main(argv: Iterable[str] | None = None) -> dict[str, Any]:
    args = parser().parse_args(None if argv is None else list(argv))
    from sqlalchemy.exc import OperationalError

    import app.models  # noqa: F401  (registers every mapper)
    from scripts.content_intelligence import connection_session

    def log(text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    for attempt in range(1, 7):  # a full connection pool is temporary; a re-run resumes where it stopped
        try:
            result = run(connection_session, args.out, excluded_emails=args.exclude_email,
                         excluded_splits=args.exclude_split if args.exclude_split is not None else ["test"],
                         limit=args.limit, log=log)
            break
        except OperationalError as error:
            if attempt == 6:
                raise SystemExit(f"The database stayed unavailable ({type(error.orig).__name__}); "
                                 "run it again later, it resumes.") from None
            log(f"database busy or unreachable (try {attempt}/6); waiting 30 s")
            time.sleep(30)
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
