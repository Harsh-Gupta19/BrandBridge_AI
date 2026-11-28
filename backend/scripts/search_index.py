"""Search vectors on the pinned encoder (intfloat/multilingual-e5-small @ fd1525a9…).

    cd backend
    python -m scripts.search_index status                 # rows per kind by encoder revision
    python -m scripts.search_index rebuild                # dry run: how many would be written
    python -m scripts.search_index rebuild --apply        # phrase 'rebuild search index'
    python -m scripts.search_index prune                  # dry run: old rows to delete
    python -m scripts.search_index prune --apply          # phrase 'delete old vectors'

``rebuild`` encodes every public creator / brand / campaign whose current vector is missing or of
another version (SEARCH_MODEL_PATH must be the fd1525a9 snapshot) and swaps each atomically.
``prune`` deletes only rows that are NOT current and NOT of the pinned revision, and refuses while
any current row is on another revision (rebuild and verify first). Any database: the target is
printed first; every write needs an interactive terminal and the phrase, typed by a person.
Uses DATABASE_URL (never printed).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from scripts._matching_eval import Deps as _BaseDeps
from scripts._matching_eval import exit_code

PHRASES = {"rebuild": "rebuild search index", "prune": "delete old vectors"}


def _encoder():
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings

    return E5SearchEncoder(settings.search_model_path)


@dataclass
class Deps(_BaseDeps):
    encoder: Callable[[], Any] = _encoder


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    for name in ("rebuild", "prune"):
        sub.add_parser(name).add_argument("--apply", action="store_true")
    return p


def confirm(deps: Deps, phrase: str, report: dict[str, Any]) -> bool:
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def run(args, deps: Deps) -> dict[str, Any]:
    from app.core import content_policy
    from app.repositories.search_maintenance_repo import SearchMaintenanceRepository

    host, port, path = deps.target()
    target = f"{host}:{port}{path}"
    deps.out(f"target: {target}")  # before anything is read or written
    pinned = content_policy.ENCODER_REVISION
    report: dict[str, Any] = {"command": args.command, "target": target,
                              "pinned_revision": pinned, "applied": False}
    with deps.session() as session:
        repo = SearchMaintenanceRepository(session)
        counts = repo.counts()
        report["rows"] = counts
        off_pin = {kind: sum(n for rev, n in c["current"].items() if rev != pinned)
                   for kind, c in counts.items()}
        report["current_rows_not_on_pinned_revision"] = off_pin
        if args.command == "status":
            return report
        if args.command == "rebuild":
            from app.repositories.search_repo import (
                SearchRepository,
                SearchRepresentationRepository,
            )
            from app.services.search import SearchIndexService, representation_version

            encoder = deps.encoder()
            docs = SearchRepository(session).documents()
            current = SearchRepresentationRepository(session).current(docs)
            stale = sum(1 for d in docs if (current.get((d.kind, d.id)) is None or
                        current[(d.kind, d.id)].version != representation_version(d, encoder)))
            report["would_write"] = {"documents": len(docs), "to_encode": stale}
            if not args.apply:
                report["dry_run"] = True
                return report
            if not confirm(deps, PHRASES["rebuild"], report):
                return report
            report["result"] = SearchIndexService(session, encoder).rebuild()
            report["applied"] = True
            report["rows_after"] = SearchMaintenanceRepository(session).counts()
            return report
        old = {kind: sum(n for rev, n in c["old"].items() if rev != pinned)
               for kind, c in counts.items()}
        report["would_delete"] = old
        if any(off_pin.values()):
            report["refused"] = ("some current rows are not on the pinned revision: rebuild and "
                                 "verify before deleting old rows")
            return report
        if not args.apply:
            report["dry_run"] = True
            return report
        if not confirm(deps, PHRASES["prune"], report):
            return report
        report["deleted"] = repo.delete_old(pinned)
        session.commit()
        report["applied"] = True
    return report


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(exit_code(main()))
