"""The freeze split carried into this database: the same train / validation / test split as the
Docker freeze images v1 and v2, read from the freeze's splits_v1.json FILE (no freeze DB needed).
Brands -> brand_profiles.ml_split (0018); campaigns follow their brand (checked); creators ->
creator_profiles.ml_split (0016 column) revised to match v2: the v2 creators split 70 / 15 / 15
with every held-out (test_only) creator in test; creators added after v2 -> NULL.

    cd backend
    python -m scripts.brand_splits analyze --splits-file <BB_DATA>/splits/splits_v1.json   # read-only
    python -m scripts.brand_splits assign  --splits-file <...>/splits_v1.json              # dry run
    python -m scripts.brand_splits assign  --splits-file <...>/splits_v1.json --apply      # writes once
    python -m scripts.brand_splits show
    python -m scripts.brand_splits export --split test [--output <file>]
    python -m scripts.brand_splits export-test-only --splits-file <...>/splits_v1.json --output <file>
    python -m scripts.brand_splits restore-creators --manifest <file> [--apply]           # undo creators
    python -m scripts.brand_splits reset --apply                                           # rarely

The file must be the freeze's splits_v1.json (SHA-256 checked; 231 / 51 / 44 brands). Brands
created after the freeze stay NULL. assign is refused when a campaign's brand disagrees with the
file, and once any brand has a split. assign writes a creator manifest (before / after per changed
creator) to --manifest-dir; restore-creators undoes it. --apply needs an interactive terminal and the typed
confirmation. Uses DATABASE_URL (the app setting); the URL is never printed. Every command prints
one JSON report.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print


def _sha(args) -> str | None:
    from app.ml.brand_split import FREEZE_SPLITS_SHA256

    return args.expected_sha256 or FREEZE_SPLITS_SHA256


def _confirm(deps: Deps, phrase: str, report: dict) -> bool:
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def analyze(args, deps: Deps) -> dict[str, Any]:
    from app.ml.brand_split import FreezeSplitError
    from app.services.brand_split import BrandSplitService

    try:
        with deps.session() as session:
            return {
                **BrandSplitService(session).analyze(args.splits_file, _sha(args)),
                "written": 0,
            }
    except (FreezeSplitError, FileNotFoundError) as error:
        return {"refused": str(error), "written": 0}


def assign(args, deps: Deps) -> dict[str, Any]:
    from app.services.brand_split import (
        BrandSplitAlreadyAssignedError,
        BrandSplitMismatchError,
        BrandSplitService,
    )

    report = analyze(args, deps)
    report["applied"] = False
    if not args.apply or "refused" in report:
        return report
    if report["already_assigned"]:
        report["refused"] = "a split already exists; it is frozen (see `show`)"
        return report
    if report["campaign_mismatch_count"]:
        report["refused"] = "some campaigns are not in their brand's freeze split; nothing written"
        return report
    if not report["creators"]["all_held_out_in_test"]:
        report["refused"] = "the creator plan does not put every held-out creator in test"
        return report
    phrase = (
        f"assign {report['brands_to_assign']} brands and "
        f"revise {report['creators']['rows_to_change']} creators"
    )
    if not _confirm(deps, phrase, report):
        return report
    with deps.session() as session:
        try:
            done = BrandSplitService(session).assign(args.splits_file, _sha(args))
        except (BrandSplitAlreadyAssignedError, BrandSplitMismatchError) as error:
            report["refused"] = str(error)
            return report
    stamp = done["creator_manifest"]["applied_at"].replace(":", "").replace("-", "")[:15]
    path = Path(args.manifest_dir) / f"creator_split_{stamp}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(done["creator_manifest"], indent=1), encoding="utf-8")
    report.update(
        applied=True,
        written=done["written"],
        creators_written=done["creators_written"],
        counts=done["counts"],
        creators=done["creators"],
        creator_manifest=str(path),
    )
    return report


def show(args, deps: Deps) -> dict[str, Any]:
    from app.services.brand_split import BrandSplitService

    with deps.session() as session:
        return BrandSplitService(session).show()


def export(args, deps: Deps) -> dict[str, Any]:
    from app.services.brand_split import BrandSplitService

    with deps.session() as session:
        ids = BrandSplitService(session).export(args.split)
    if args.output:
        Path(args.output).write_text("\n".join(ids) + ("\n" if ids else ""), encoding="utf-8")
        return {"split": args.split, "brands": len(ids), "output": args.output}
    return {"split": args.split, "brands": len(ids), "brand_ids": ids}


def export_test_only(args, deps: Deps) -> dict[str, Any]:
    from app.ml.brand_split import FreezeSplitError
    from app.services.brand_split import BrandSplitService

    try:
        with deps.session() as session:
            ids = BrandSplitService(session).test_only_creators(args.splits_file, _sha(args))
    except (FreezeSplitError, FileNotFoundError) as error:
        return {"refused": str(error)}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text("\n".join(ids) + ("\n" if ids else ""), encoding="utf-8")
    return {"test_only_creators": len(ids), "output": args.output}


def restore_creators(args, deps: Deps) -> dict[str, Any]:
    from app.services.brand_split import BrandSplitService

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    with deps.session() as session:
        report = BrandSplitService(session).restore_creators(manifest, dry_run=True)
    if report["changed_since"]:
        report["refused"] = "creators changed since the manifest; nothing restored"
        return report
    if not args.apply:
        return report
    if not _confirm(deps, f"restore {report['rows']} creators", report):
        return report
    with deps.session() as session:
        return BrandSplitService(session).restore_creators(manifest, dry_run=False)


def reset(args, deps: Deps) -> dict[str, Any]:
    from app.services.brand_split import BrandSplitService

    with deps.session() as session:
        assigned = len(BrandSplitService(session).repo.assigned())
    report: dict[str, Any] = {"assigned": assigned, "cleared": 0}
    if not args.apply or assigned == 0:
        return report
    if not _confirm(deps, f"reset {assigned} brands", report):
        return report
    with deps.session() as session:
        report["cleared"] = BrandSplitService(session).reset()
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="brand_splits",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("analyze", "assign"):
        s = sub.add_parser(name)
        s.add_argument("--splits-file", required=True, help="the freeze's splits/splits_v1.json")
        s.add_argument("--expected-sha256", help="override the freeze hash (tests only)")
        if name == "assign":
            s.add_argument("--apply", action="store_true")
            s.add_argument("--manifest-dir", default="../.local/freeze_split")
    sub.add_parser("show")
    e = sub.add_parser("export")
    e.add_argument("--split", choices=["train", "validation", "test"], required=True)
    e.add_argument("--output")
    t = sub.add_parser("export-test-only")
    t.add_argument("--splits-file", required=True)
    t.add_argument("--expected-sha256", help="override the freeze hash (tests only)")
    t.add_argument("--output", required=True)
    rc = sub.add_parser("restore-creators")
    rc.add_argument("--manifest", required=True)
    rc.add_argument("--apply", action="store_true")
    r = sub.add_parser("reset")
    r.add_argument("--apply", action="store_true")
    return p


COMMANDS = {
    "analyze": analyze,
    "assign": assign,
    "show": show,
    "export": export,
    "export-test-only": export_test_only,
    "restore-creators": restore_creators,
    "reset": reset,
}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    main()
