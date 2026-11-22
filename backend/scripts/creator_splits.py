"""Creator train / validation / test split for model work (creator_profiles.ml_split, 0016).

    cd backend
    python -m scripts.creator_splits analyze --force-test-file <ids.txt>   # read-only
    python -m scripts.creator_splits assign  --force-test-file <ids.txt>   # dry run
    python -m scripts.creator_splits assign  --force-test-file <ids.txt> --apply
    python -m scripts.creator_splits show
    python -m scripts.creator_splits export --split train [--output <file>]
    python -m scripts.creator_splits reset --apply                          # rarely; confirmed

The split is 70 / 15 / 15 over creators with at least 10 Instagram / YouTube posts, by creator
(never by post), deterministic, balanced on main platform, first declared category and follower
band. --force-test-file lists creator ids (one per line) that must go to test, e.g. the data
freeze's held-out creators. assign is refused once any creator has a split: creators who join
later stay outside it. --apply needs an interactive terminal and the typed confirmation. Uses
DATABASE_URL (the app setting); the URL is never printed. Every command prints one JSON report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print


def _forced(path: str | None) -> tuple[list[str], dict[str, Any]]:
    if not path:
        return [], {"force_test_file": None}
    text = Path(path).read_text(encoding="utf-8")
    ids = [str(UUID(line.strip())) for line in text.splitlines() if line.strip()]
    return ids, {"force_test_file": Path(path).name, "force_test_ids": len(ids),
                 "force_test_sha256": hashlib.sha256(text.encode()).hexdigest()[:16]}


def _gaps(report: dict) -> dict[str, float]:
    return {k: v["max_gap_pp"] for k, v in report.get("balance", {}).items()}


def _confirm(deps: Deps, phrase: str, report: dict) -> bool:
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def analyze(args, deps: Deps) -> dict[str, Any]:
    from app.services.creator_split import CreatorSplitService

    forced, source = _forced(args.force_test_file)
    with deps.session() as session:
        report = CreatorSplitService(session).plan(forced).report()
    return {**source, **report, "max_gap_pp": _gaps(report), "written": 0}


def assign(args, deps: Deps) -> dict[str, Any]:
    from app.services.creator_split import CreatorSplitService, SplitAlreadyAssignedError

    report = analyze(args, deps)
    report["applied"] = False
    if not args.apply:
        return report
    with deps.session() as session:
        if CreatorSplitService(session).repo.assigned():
            report["refused"] = "a split already exists; it is frozen (see `show`)"
            return report
    if not _confirm(deps, f"assign {report['eligible']} creators", report):
        return report
    forced, _ = _forced(args.force_test_file)
    with deps.session() as session:
        try:
            written = CreatorSplitService(session).assign(forced)
        except SplitAlreadyAssignedError as error:
            report["refused"] = str(error)
            return report
    report.update(applied=True, written=written["written"], counts=written["counts"])
    return report


def show(args, deps: Deps) -> dict[str, Any]:
    from app.services.creator_split import CreatorSplitService

    with deps.session() as session:
        report = CreatorSplitService(session).show()
    return {**report, "max_gap_pp": _gaps(report)}


def export(args, deps: Deps) -> dict[str, Any]:
    from app.services.creator_split import CreatorSplitService

    with deps.session() as session:
        ids = CreatorSplitService(session).export(args.split)
    if args.output:
        Path(args.output).write_text("\n".join(ids) + ("\n" if ids else ""), encoding="utf-8")
        return {"split": args.split, "creators": len(ids), "output": args.output}
    return {"split": args.split, "creators": len(ids), "creator_ids": ids}


def reset(args, deps: Deps) -> dict[str, Any]:
    from app.services.creator_split import CreatorSplitService

    with deps.session() as session:
        assigned = len(CreatorSplitService(session).repo.assigned())
    report: dict[str, Any] = {"assigned": assigned, "cleared": 0}
    if not args.apply or assigned == 0:
        return report
    if not _confirm(deps, f"reset {assigned} creators", report):
        return report
    with deps.session() as session:
        report["cleared"] = CreatorSplitService(session).reset()
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="creator_splits", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("analyze", "assign"):
        s = sub.add_parser(name)
        s.add_argument("--force-test-file", help="creator ids (one per line) that must go to test")
        if name == "assign":
            s.add_argument("--apply", action="store_true")
    sub.add_parser("show")
    e = sub.add_parser("export")
    e.add_argument("--split", choices=["train", "validation", "test"], required=True)
    e.add_argument("--output")
    r = sub.add_parser("reset")
    r.add_argument("--apply", action="store_true")
    return p


COMMANDS = {"analyze": analyze, "assign": assign, "show": show, "export": export, "reset": reset}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    main()
