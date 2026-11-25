"""The matching weights in use: model_versions rows of task match_ranker.

    cd backend
    python -m scripts.match_ranker show
    python -m scripts.match_ranker register --file app/core/matching/config/scoring-v2.yaml \\
        --note "adopted after the final test (E5b-brand)" --apply           # 'register weights'
    python -m scripts.match_ranker activate --model-version scoring-v2@<sha12> \\
        --approved-by <email> --apply                                         # 'activate weights'
    python -m scripts.match_ranker retire --model-version scoring-v2@<sha12> --apply
                                                                              # 'retire weights'

The engine uses the active row's scoring file (it must be in app/core/matching/config/ with the
registered SHA-256), else scoring-v1. Rollback = retire the active row. Without --apply a command
only reports what it would do. --apply needs an interactive terminal and the phrase, typed by a
person. Uses DATABASE_URL (never printed).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from scripts._matching_eval import REPO_ROOT, Deps, exit_code

PHRASES = {"register": "register weights", "activate": "activate weights",
           "retire": "retire weights"}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("show")
    reg = sub.add_parser("register")
    reg.add_argument("--file", type=Path, required=True)
    reg.add_argument("--note", required=True)
    reg.add_argument("--report", help="validation / final-test report path (stored as a URI)")
    reg.add_argument("--apply", action="store_true")
    for name in ("activate", "retire"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--model-version", required=True)
        if name == "activate":
            cmd.add_argument("--approved-by", required=True, help="the approver's email")
        cmd.add_argument("--apply", action="store_true")
    return p


def _confirm(deps: Deps, phrase: str, report: dict[str, Any]) -> bool:
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def _relative(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return str(resolved)


def run(args, deps: Deps) -> dict[str, Any]:
    from app.repositories.user_repository import UserRepository
    from app.services.matching_config import (
        MatchRankerError,
        MatchRankerService,
        read_scoring_file,
    )

    host, port, path = deps.target()
    report: dict[str, Any] = {"command": args.command, "target": f"{host}:{port}{path}",
                              "applied": False}
    with deps.session() as session:
        service = MatchRankerService(session)
        if args.command == "show":
            return {**report, **service.show()}
        try:
            if args.command == "register":
                scoring, sha = read_scoring_file(args.file)
                report["would_register"] = {"model_version": f"{scoring.version}@{sha[:12]}",
                                            "manifest_sha256": sha, "note": args.note}
            else:
                report["model_version"] = args.model_version
            if not args.apply:
                report["dry_run"] = True
                return report
            if not _confirm(deps, PHRASES[args.command], report):
                return report
            if args.command == "register":
                row = service.register(args.file, note=args.note,
                                       artifact_path=_relative(args.file),
                                       report_uri=args.report)
            elif args.command == "activate":
                user = UserRepository(session).get_by_email(args.approved_by)
                if user is None:
                    report["refused"] = "no user with that email"
                    return report
                row = service.activate(args.model_version, user.id)
            else:
                row = service.retire(args.model_version)
            service.commit()
        except MatchRankerError as error:
            report["refused"] = str(error)
            return report
        report.update({"applied": True, "model_version": row.model_version,
                       "status": row.status, "engine_uses": service.show()["engine_uses"]})
    return report


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(exit_code(main()))
