"""Load a label file into pair_labels: the AI sets (frozen by scripts/pair_cards.py) or the human
test export (eval/pair_labels_v2.json), with pair_labels.ml_split from the campaign's brand split.

    cd backend
    python -m scripts.pair_labels_file verify --file ../.local/ai_labels/ai_labels_v4_train.json --label-set pairs-v4-ai-train --splits-file <...>/splits_v1.json
    python -m scripts.pair_labels_file load   --file ../.local/ai_labels/ai_labels_v4_train.json --label-set pairs-v4-ai-train --splits-file <...>/splits_v1.json --apply
    python -m scripts.pair_labels_file load   --file <...>/eval/pair_labels_v2.json --label-set pairs-v1-human --apply
    python -m scripts.pair_labels_file remove --label-set pairs-v4-ai-train [--apply]     # undo one set

Label sets: pairs-v4-ai-train (train), pairs-v4-ai-val (validation); pairs-v1-human,
pairs-v2-human-adj, pairs-v2-rubric (test). ids uuid5("pair-label:<label set>:<record id>"),
ON CONFLICT DO NOTHING. Any refused record blocks the whole file (see app/ml/labels/label_file.py).
--splits-file (the held-out creators) is required for the AI sets. Without --apply, load is a dry
run. --apply needs an interactive terminal and the typed confirmation. Uses DATABASE_URL; never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from app.ml.labels import label_file as lf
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


def _held_out(args, ls: lf.LabelSet) -> list[str]:
    if not args.splits_file:
        if ls.kind == "ai":
            raise lf.LabelFileError("--splits-file is required for the AI sets (held-out creators)")
        return []
    from app.ml.brand_split import FREEZE_SPLITS_SHA256, load

    return load(args.splits_file, args.expected_sha256 or FREEZE_SPLITS_SHA256).test_only_creators


def _file(args, ls: lf.LabelSet) -> lf.LabelFile:
    return lf.read(args.file, ls, manifest_path=args.manifest, expected_sha256=args.file_sha256)


def verify(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_file import PairLabelFileService

    ls = lf.label_set(args.label_set)
    held, file = _held_out(args, ls), _file(args, ls)
    with deps.session() as session:
        return {**PairLabelFileService(session).verify(file, ls, held), "written": 0}


def load(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_file import PairLabelFileService

    report = verify(args, deps)
    report["applied"] = False
    if report["blocked"]:
        report["refused"] = "refused records or file problems; nothing written"
        return report
    if not args.apply:
        report["dry_run"] = True
        return report
    if not _confirm(deps, f"load {report['loadable']} labels into {args.label_set}", report):
        return report
    ls = lf.label_set(args.label_set)
    held, file = _held_out(args, ls), _file(args, ls)
    with deps.session() as session:
        done = PairLabelFileService(session).load(file, ls, held)
    return {**report, **done, "applied": True}


def remove(args, deps: Deps) -> dict[str, Any]:
    from app.services.pair_label_file import PairLabelFileService

    ls = lf.label_set(args.label_set)
    with deps.session() as session:
        n = PairLabelFileService(session).count(ls)
    report: dict[str, Any] = {"label_set": ls.name, "rows": n, "removed": 0}
    if not args.apply or not n:
        return report
    if not _confirm(deps, f"remove {n} labels from {ls.name}", report):
        return report
    with deps.session() as session:
        report["removed"] = PairLabelFileService(session).remove(ls)
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pair_labels_file", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("verify", "load"):
        s = sub.add_parser(name)
        s.add_argument("--file", required=True)
        s.add_argument("--label-set", required=True, choices=sorted(lf.LABEL_SETS))
        s.add_argument("--manifest", help="default: <file>.manifest.json next to an AI file")
        s.add_argument("--splits-file", help="the freeze's splits_v1.json (held-out creators)")
        s.add_argument("--expected-sha256", help="override the freeze hash (tests only)")
        s.add_argument("--file-sha256", help="override the human export hash (tests only)")
        if name == "load":
            s.add_argument("--apply", action="store_true")
    r = sub.add_parser("remove")
    r.add_argument("--label-set", required=True, choices=sorted(lf.LABEL_SETS))
    r.add_argument("--apply", action="store_true")
    return p


COMMANDS = {"verify": verify, "load": load, "remove": remove}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    from app.ml.brand_split import FreezeSplitError

    deps = deps or Deps()
    args = parser().parse_args(argv)
    try:
        result = COMMANDS[args.command](args, deps)
    except (lf.LabelFileError, FreezeSplitError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"refused": str(error), "written": 0}
    deps.out(json.dumps(result, indent=2, default=str))
    return result


def exit_code(result: dict[str, Any]) -> int:
    """0 for a clean verify, dry run or load; 1 when the file is blocked or the run was refused.
    (The report's "refused" is the count of refused records unless a refusal message replaced it.)"""
    return 1 if result.get("blocked") or isinstance(result.get("refused"), str) else 0


if __name__ == "__main__":
    sys.exit(exit_code(main()))
