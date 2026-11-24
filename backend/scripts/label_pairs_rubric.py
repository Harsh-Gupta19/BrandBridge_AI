"""Sample train / validation pairs (and rate them with the pair-rubric-v2 engine).

Used for the train / validation pair sets: `plan --quota fit=2,near_rate=1,far=1 --output …` gives
the pairs. The labels are AI labels by Claude Code (pairs-v4-ai-*), never these rubric ratings;
`apply` (rubric labels into pair_labels) is kept for experiments only and is not part of the plan.

    cd backend
    python -m scripts.label_pairs_rubric plan  --split train      --splits-file <...>/splits_v1.json
    python -m scripts.label_pairs_rubric plan  --split validation --splits-file <...>/splits_v1.json
    python -m scripts.label_pairs_rubric apply --split train      --splits-file <...>/splits_v1.json
    python -m scripts.label_pairs_rubric counts
    python -m scripts.label_pairs_rubric remove --split train                              # undo

Needs the brand split first (scripts/brand_splits.py assign): a campaign's split is its brand's.
The freeze's held-out creators never appear in train or validation pairs. They come from
--splits-file (the freeze's splits_v1.json, creators.test_only; SHA-256 checked) or from
--test-only-creators (one id per line). The campaign deal type is
campaign_requirements.collaboration_model (filled by scripts/deal_models.py); --campaign-meta
(optional) only fills the creator tier, or a deal type where the column is still NULL.
--output writes the plan (ids, groups, ratings, reasons; no profile text) as JSON.
apply needs an interactive terminal and the typed confirmation. Uses DATABASE_URL; never printed.
"""

from __future__ import annotations

import argparse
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


def _ids(path: str | None) -> list[str]:
    if not path:
        return []
    return [
        str(UUID(x.strip()))
        for x in Path(path).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]


def _quota(text: str | None) -> dict[str, int] | None:
    """'fit=2,near_rate=1,far=1' -> {'fit': 2, 'near_rate': 1, 'far': 1}"""
    if not text:
        return None
    out = {}
    for part in text.split(","):
        k, _, v = part.partition("=")
        out[k.strip()] = int(v)
    return out


def _held_out(args) -> list[str]:
    ids = set(_ids(getattr(args, "test_only_creators", None)))
    if getattr(args, "splits_file", None):
        from app.ml.brand_split import FREEZE_SPLITS_SHA256, load

        ids |= set(
            load(args.splits_file, args.expected_sha256 or FREEZE_SPLITS_SHA256).test_only_creators
        )
    return sorted(ids)


def _meta(path: str | None) -> dict[str, dict[str, Any]]:
    if not path:
        return {}
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    items = doc["campaigns"] if isinstance(doc, dict) else doc
    return {str(x["campaign"]["id"]): x.get("_meta") or {} for x in items if "campaign" in x}


def _plan(args, deps: Deps):
    from app.services.rubric_labelling import RubricLabellingService

    with deps.session() as session:
        svc = RubricLabellingService(session)
        return svc.plan(
            args.split,
            _held_out(args),
            _meta(args.campaign_meta),
            per_campaign=args.per_campaign,
            quota=_quota(args.quota),
            max_use=args.max_use,
        )


def _write_output(args, plan) -> None:
    if args.output:
        rows = [{k: (str(v) if k == "id" else v) for k, v in r.items()} for r in plan.rows]
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(
            json.dumps({"report": plan.report(), "labels": rows}, indent=1), encoding="utf-8"
        )


def plan_cmd(args, deps: Deps) -> dict[str, Any]:
    from app.ml.brand_split import FreezeSplitError
    from app.services.rubric_labelling import RubricLabellingError

    try:
        plan = _plan(args, deps)
    except (RubricLabellingError, FreezeSplitError, FileNotFoundError) as error:
        return {"refused": str(error), "written": 0}
    _write_output(args, plan)
    report = {**plan.report(), "written": 0}
    if not (args.test_only_creators or args.splits_file):
        report["warning"] = "no --splits-file: held-out creators are not excluded"
    return report


def apply_cmd(args, deps: Deps) -> dict[str, Any]:
    from app.services.rubric_labelling import RubricLabellingService

    report = plan_cmd(args, deps)
    report["applied"] = False
    if "refused" in report:
        return report
    if not (args.test_only_creators or args.splits_file):
        report["refused"] = "--splits-file (or --test-only-creators) is required to write labels"
        return report
    if report["test_only_creators_excluded"] and not report["test_only_creators_found_in_db"]:
        report["refused"] = (
            "none of the --test-only-creators ids exist in this database: "
            "wrong file or wrong database; nothing written"
        )
        return report
    phrase = f"label {report['pairs']} {args.split} pairs"
    if not deps.isatty():
        report["refused"] = "apply needs an interactive terminal for the typed confirmation"
        return report
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return report
    with deps.session() as session:
        svc = RubricLabellingService(session)
        plan = svc.plan(
            args.split,
            _held_out(args),
            _meta(args.campaign_meta),
            per_campaign=args.per_campaign,
            quota=_quota(args.quota),
            max_use=args.max_use,
        )
        report.update(applied=True, written=svc.apply(plan))
    return report


def counts_cmd(args, deps: Deps) -> dict[str, Any]:
    from app.services.rubric_labelling import RubricLabellingService

    with deps.session() as session:
        return {"pair_labels_by_source": RubricLabellingService(session).counts()}


def remove_cmd(args, deps: Deps) -> dict[str, Any]:
    from app.services.rubric_labelling import LABEL_SETS, RubricLabellingService

    phrase = f"remove {LABEL_SETS[args.split]}"
    report: dict[str, Any] = {"label_source": LABEL_SETS[args.split], "removed": 0}
    if not deps.isatty() or deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing removed"
        return report
    with deps.session() as session:
        report["removed"] = RubricLabellingService(session).remove(args.split)
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="label_pairs_rubric",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply"):
        s = sub.add_parser(name)
        s.add_argument("--split", choices=["train", "validation", "test"], required=True)
        s.add_argument("--splits-file", help="the freeze's splits_v1.json (held-out creators)")
        s.add_argument("--expected-sha256", help="override the freeze hash (tests only)")
        s.add_argument("--test-only-creators", help="freeze held-out creator ids, one per line")
        s.add_argument(
            "--campaign-meta", help="campaign pipeline brandbridge_campaigns.json (optional)"
        )
        s.add_argument("--per-campaign", type=int, default=9)
        s.add_argument(
            "--quota", help="e.g. fit=2,near_rate=1,far=1 (train / validation sets: 4 per campaign)"
        )
        s.add_argument("--max-use", type=int, default=3, help="max pairs per creator in this split")
        s.add_argument("--output", help="write the plan as JSON (no profile text)")
    sub.add_parser("counts")
    r = sub.add_parser("remove")
    r.add_argument("--split", choices=["train", "validation"], required=True)
    return p


COMMANDS = {"plan": plan_cmd, "apply": apply_cmd, "counts": counts_cmd, "remove": remove_cmd}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    main()
