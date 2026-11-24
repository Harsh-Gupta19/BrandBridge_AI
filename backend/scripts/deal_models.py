"""Remove the legacy BARTER_PLUS_FEE and give every campaign a supported deal type
(deal-model-remap-v1; supported: PAID, AFFILIATE, BARTER, GIFTING).

    cd backend
    python -m scripts.deal_models analyze --sources <bundle>/reference/campaign_deal_sources.json  # read-only
    python -m scripts.deal_models apply   --sources <...>/campaign_deal_sources.json               # writes
    python -m scripts.deal_models show
    python -m scripts.deal_models revert  --manifest .local/deal_models/<file>.json [--apply]

Creators: BARTER_PLUS_FEE in preferred_models becomes BARTER / AFFILIATE / GIFTING from the
creator's own posts; PAID is kept. Campaigns: campaign_requirements.collaboration_model (0018) is
filled where NULL, from the campaign pipeline sources (BARTER_PLUS_FEE remapped) or from the brief
and budget. apply writes a manifest (ids, before / after, evidence counts; never captions) to
--manifest-dir; revert restores it exactly and refuses rows changed since. apply and revert --apply
need an interactive terminal and the typed confirmation. Uses DATABASE_URL; never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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


def _confirm(deps: Deps, phrase: str, report: dict) -> bool:
    if not deps.isatty():
        report["refused"] = "this needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def _sources(path: str | None) -> dict[str, dict[str, Any]]:
    from app.ml.deal_models import source_index

    if not path:
        return {}
    return source_index(json.loads(Path(path).read_text(encoding="utf-8")))


def _thresholds(args):
    from app.ml.deal_models import Thresholds

    return Thresholds(unknown_may_be_paid=not args.no_paid_for_unknown)


def _plan(args, deps: Deps):
    from app.services.deal_model_remap import DealModelService

    with deps.session() as session:
        return DealModelService(session).plan(_sources(args.sources), _thresholds(args))


def analyze(args, deps: Deps) -> dict[str, Any]:
    p = _plan(args, deps)
    report = {**p.report(), "written": 0}
    if args.output:
        rows = {"creators": p.creators, "campaigns": p.campaigns}
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps({"report": report, **rows}, indent=1), "utf-8")
        report["output"] = args.output
    return report


def apply(args, deps: Deps) -> dict[str, Any]:
    from app.services.deal_model_remap import DealModelConflictError, DealModelService

    report = analyze(args, deps)
    report["applied"] = False
    n_c, n_k = report["creators"]["with_barter_plus_fee"], report["campaigns"]["to_fill"]
    if not (n_c or n_k):
        return report
    if not _confirm(deps, f"remap {n_c} creators and fill {n_k} campaigns", report):
        return report
    with deps.session() as session:
        svc = DealModelService(session)
        try:
            manifest = svc.apply(svc.plan(_sources(args.sources), _thresholds(args)))
        except DealModelConflictError as error:
            report["refused"] = f"{error}; nothing written"
            return report
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = Path(args.manifest_dir) / f"deal_models_{stamp}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    report.update(applied=True, written=manifest["written"], manifest=str(path))
    return report


def show(args, deps: Deps) -> dict[str, Any]:
    from app.services.deal_model_remap import DealModelService

    with deps.session() as session:
        return DealModelService(session).show()


def revert(args, deps: Deps) -> dict[str, Any]:
    from app.services.deal_model_remap import DealModelService

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    with deps.session() as session:
        report = DealModelService(session).revert(manifest, dry_run=True)
    if not args.apply or report["changed_since_apply"]:
        if report["changed_since_apply"]:
            report["refused"] = "rows changed since the apply; nothing reverted"
        return report
    phrase = f"revert {report['creators']} creators and {report['campaigns']} campaigns"
    if not _confirm(deps, phrase, report):
        return report
    with deps.session() as session:
        return DealModelService(session).revert(manifest, dry_run=False)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="deal_models",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("analyze", "apply"):
        s = sub.add_parser(name)
        s.add_argument("--sources", help="reference/campaign_deal_sources.json (campaign pipeline)")
        s.add_argument(
            "--no-paid-for-unknown",
            action="store_true",
            help="campaigns with no source never become PAID (BARTER instead)",
        )
        s.add_argument(
            "--output", help="write the plan rows as JSON (ids, models, evidence counts)"
        )
        if name == "apply":
            s.add_argument("--manifest-dir", default="../.local/deal_models")
    sub.add_parser("show")
    r = sub.add_parser("revert")
    r.add_argument("--manifest", required=True)
    r.add_argument("--apply", action="store_true")
    return p


COMMANDS = {"analyze": analyze, "apply": apply, "show": show, "revert": revert}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    main()
