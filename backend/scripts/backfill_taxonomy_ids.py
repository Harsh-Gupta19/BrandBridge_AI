"""Optional: rewrite stored legacy category words as taxonomy ids. Never needed for matching
(every read normalises through app/core/taxonomy/normalise.py) and never run automatically.

    cd backend
    python -m scripts.backfill_taxonomy_ids                 # dry run: writes ../.local/taxonomy_backfill.csv
    python -m scripts.backfill_taxonomy_ids --apply         # LOCAL COPY only, typed confirmation

Columns read: creator_profiles.categories, campaigns.creator_categories,
campaign_requirements.category / preferred_categories, brand_profiles.vertical. Creator
preference words (accepted / excluded categories) and product categories are not taxonomy
categories and are left alone. An ambiguous value (``entertainment``) is resolved from the
campaign's preferred categories, or for a brand from the majority of its campaigns; when that
gives nothing the row is reported with needs_confirmation = true and is not changed.

The CSV has: table, id, column, old, new, needs_confirmation. --apply refuses any database that
is not on 127.0.0.1 / localhost. Uses DATABASE_URL; the URL is never printed.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import sqlalchemy as sa

import app.models  # noqa: F401  (registers every mapper)
from app.core.config import get_settings
from app.core.taxonomy import normalise
from scripts.content_intelligence import connection_session

DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / ".local" / "taxonomy_backfill.csv"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
FIELDS = ("table", "id", "column", "old", "new", "needs_confirmation")


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print
    database_host: Callable[[], str] = lambda: (
        urlsplit(get_settings().database_url.replace("+psycopg", "")).hostname or ""
    )


def _one(value: Any, hints: list[Any]) -> tuple[Any, bool]:
    """(new value, needs_confirmation) for one stored word; unknown words are kept."""
    ref = normalise.normalise_category(value, hints)
    if ref is None:
        return value, False
    if ref.needs_confirmation:
        return value, True
    return ref.id, False


def _many(values: list[Any] | None, hints: list[Any]) -> tuple[list[Any], bool]:
    new: list[Any] = []
    unsure = False
    for value in values or []:
        mapped, needs = _one(value, hints)
        unsure = unsure or needs
        if mapped not in new:
            new.append(mapped)
    return new, unsure


def plan(session: Any) -> list[dict[str, Any]]:
    """Every row whose stored value would change or needs a person to decide."""
    rows: list[dict[str, Any]] = []

    def add(table: str, row_id: Any, column: str, old: Any, new: Any, needs: bool) -> None:
        if old != new or needs:
            rows.append({"table": table, "id": str(row_id), "column": column,
                         "old": old, "new": new, "needs_confirmation": needs})

    for row_id, categories in session.execute(
        sa.text("SELECT id, categories FROM creator_profiles ORDER BY id")
    ):
        new, needs = _many(categories, [])
        add("creator_profiles", row_id, "categories", categories or [], new, needs)

    campaign_refs: dict[Any, list[normalise.TaxonomyRef | None]] = {}
    for campaign_id, brand_id, category, preferred in session.execute(sa.text(
        "SELECT r.campaign_id, c.brand_profile_id, r.category, r.preferred_categories "
        "FROM campaign_requirements r JOIN campaigns c ON c.id = r.campaign_id "
        "ORDER BY r.campaign_id"
    )):
        hints = list(preferred or [])
        new_category, needs = _one(category, hints) if category else (category, False)
        add("campaign_requirements", campaign_id, "category", category, new_category, needs)
        new_preferred, needs = _many(preferred, hints)
        add("campaign_requirements", campaign_id, "preferred_categories", preferred or [],
            new_preferred, needs)
        campaign_refs.setdefault(brand_id, []).append(normalise.normalise_category(category, hints))

    for campaign_id, categories in session.execute(
        sa.text("SELECT id, creator_categories FROM campaigns ORDER BY id")
    ):
        new, needs = _many(categories, list(categories or []))
        add("campaigns", campaign_id, "creator_categories", categories or [], new, needs)

    for brand_id, vertical in session.execute(
        sa.text("SELECT id, vertical FROM brand_profiles WHERE vertical IS NOT NULL ORDER BY id")
    ):
        ref = normalise.resolve_vertical(vertical, campaign_refs.get(brand_id, []))
        if ref is None:
            continue
        # A default is a guess made at read time: it is reported, never written.
        needs = ref.needs_confirmation or ref.source == "default"
        add("brand_profiles", brand_id, "vertical", vertical,
            vertical if needs else ref.category_id, needs)
    return rows


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                **row,
                "old": row["old"] if isinstance(row["old"], str) or row["old"] is None
                else json.dumps(row["old"]),
                "new": row["new"] if isinstance(row["new"], str) or row["new"] is None
                else json.dumps(row["new"]),
            })


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_column: dict[str, dict[str, int]] = {}
    for row in rows:
        key = f"{row['table']}.{row['column']}"
        entry = by_column.setdefault(key, {"to_change": 0, "needs_confirmation": 0})
        entry["needs_confirmation" if row["needs_confirmation"] else "to_change"] += 1
    return by_column


def _apply(session: Any, rows: list[dict[str, Any]]) -> int:
    written = 0
    for row in rows:
        if row["needs_confirmation"] or row["old"] == row["new"]:
            continue
        key = "campaign_id" if row["table"] == "campaign_requirements" else "id"
        is_list = isinstance(row["new"], list)
        value = json.dumps(row["new"]) if is_list else row["new"]
        cast = "CAST(:value AS jsonb)" if is_list else ":value"
        session.execute(
            sa.text(f"UPDATE {row['table']} SET {row['column']} = {cast} WHERE {key} = :id"),  # noqa: S608
            {"value": value, "id": row["id"]},
        )
        written += 1
    session.commit()
    return written


def run(args: argparse.Namespace, deps: Deps) -> dict[str, Any]:
    with deps.session() as session:
        rows = plan(session)
    output = Path(args.output)
    write_csv(rows, output)
    changes = sum(1 for r in rows if not r["needs_confirmation"])
    report: dict[str, Any] = {
        "rows_to_change": changes,
        "rows_needing_confirmation": len(rows) - changes,
        "by_column": _summary(rows),
        "csv": str(output),
        "applied": False,
        "written": 0,
    }
    if not args.apply:
        report["dry_run"] = True
        return report
    host = deps.database_host()
    if host not in LOCAL_HOSTS:
        report["refused"] = "--apply runs only on the LOCAL COPY (127.0.0.1); nothing written"
        return report
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return report
    phrase = f"rewrite {changes} category values"
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return report
    with deps.session() as session:
        report["written"] = _apply(session, rows)
    report["applied"] = True
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="backfill_taxonomy_ids", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true",
                   help="write the changes (LOCAL COPY only); the default is a dry run")
    p.add_argument("--dry-run", action="store_true", help="the default: only write the CSV")
    p.add_argument("--output", default=str(DEFAULT_OUTPUT))
    return p


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    if args.apply and args.dry_run:
        result: dict[str, Any] = {"refused": "choose --apply or --dry-run, not both", "written": 0}
    else:
        result = run(args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(1 if isinstance(main().get("refused"), str) else 0)
