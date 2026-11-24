"""pair_labels.ml_split (0018): mark every label with its split (= its campaign's brand split).

Run after `brand_splits assign`. The labels that already exist (pairs-v1-human,
pairs-v2-human-adj, pairs-v2-rubric) all sit on test campaigns, so they become 'test'; anything
else blocks the write. New train / validation labels get their split from the loader.

    cd backend
    python -m scripts.pair_label_splits analyze            # read-only
    python -m scripts.pair_label_splits apply --apply      # writes (typed confirmation)
    python -m scripts.pair_label_splits show
    python -m scripts.pair_label_splits reset --apply      # before a 0018 rollback only

Only NULL values are written; a label already marked is never changed. --apply needs an
interactive terminal and the typed confirmation. Uses DATABASE_URL (never printed). Every
command prints one JSON report.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print


def _confirm(deps: Deps, phrase: str, report: dict) -> bool:
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def analyze(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_split import PairLabelSplitService

    with deps.session() as session:
        return {**PairLabelSplitService(session).analyze(), "written": 0}


def apply(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_split import PairLabelSplitBlockedError, PairLabelSplitService

    report = analyze(args, deps)
    report["applied"] = False
    if not args.apply:
        return report
    if report["blocked"]:
        report["refused"] = "some labels cannot be marked (see the counts); nothing written"
        return report
    total = sum(report["labels_to_mark"].values())
    if total == 0:
        return report
    if not _confirm(deps, f"mark {total} pair labels", report):
        return report
    with deps.session() as session:
        try:
            done = PairLabelSplitService(session).apply()
        except PairLabelSplitBlockedError as error:
            report["refused"] = str(error)
            return report
    return {**done, "applied": True}


def show(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_split import PairLabelSplitService

    with deps.session() as session:
        return PairLabelSplitService(session).show()


def reset(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_split import PairLabelSplitService

    with deps.session() as session:
        marked = sum(
            n
            for splits in PairLabelSplitService(session)
            .show()["pair_labels_by_source_and_split"]
            .values()
            for split, n in splits.items()
            if split != "(not marked)"
        )
    report: dict[str, Any] = {"marked": marked, "cleared": 0}
    if not args.apply or marked == 0:
        return report
    if not _confirm(deps, f"clear {marked} pair label splits", report):
        return report
    with deps.session() as session:
        report["cleared"] = PairLabelSplitService(session).reset()
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pair_label_splits",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("analyze")
    a = sub.add_parser("apply")
    a.add_argument("--apply", action="store_true")
    sub.add_parser("show")
    r = sub.add_parser("reset")
    r.add_argument("--apply", action="store_true")
    return p


COMMANDS = {"analyze": analyze, "apply": apply, "show": show, "reset": reset}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    main()
