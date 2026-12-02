"""Switch the content models between the current set (v1) and v1.1. Dry run by default.

    cd backend
    python -m scripts.ops.switch_content_models report                  # what stands in the way
    python -m scripts.ops.switch_content_models report --to v1          # the way back
    python -m scripts.ops.switch_content_models switch --to v1.1 \\
        --approved-by you@example.com --validation-report <uri>         # dry run: the plan only
    python -m scripts.ops.switch_content_models switch --to v1.1 \\
        --approved-by you@example.com --validation-report <uri> --apply # writes

`report` and a `switch` without --apply read the database and write nothing. --apply needs: a ready
report (every check ok), an interactive terminal, and two typed phrases (one of them says the
backup is taken). The row switched away from becomes a candidate, never retired, so the standby set
keeps running and the way back stays open. Take a backup of the production database first.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from scripts._matching_eval import Deps, exit_code

PHRASE = "SWITCH CONTENT MODELS TO {target}"
BACKUP_PHRASE = "BACKUP TAKEN"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("report", "switch"):
        s = sub.add_parser(name)
        s.add_argument("--to", dest="target", choices=("v1.1", "v1"), default="v1.1")
        s.add_argument("--exclude-split", action="append", default=None, metavar="SPLIT",
                       help="ml_split left out of the coverage count (repeatable; default: test)")
        s.add_argument("--exclude-email", action="append", default=[], metavar="EMAIL")
        s.add_argument("--max-missing", type=int, default=0,
                       help="eligible posts allowed to lack a usable v1.1 row (default 0)")
    sw = sub.choices["switch"]
    sw.add_argument("--approved-by", metavar="EMAIL", help="the user who approves the switch")
    sw.add_argument("--validation-report", metavar="URI", help="where the validation evidence is")
    sw.add_argument("--apply", action="store_true")
    return p


def _render(report: dict[str, Any], out) -> None:
    out(f"Target: {report['target']}   active now: {report['active_set']}")
    for move in report["moves"]:
        out(f"  {move['output_type']:<18} {move['demote'] or '(nothing)'}  ->  candidate\n"
            f"  {'':<18} {move['promote']}  ->  active"
            + ("   (already active)" if move["already_active"] else ""))
    for check in report["checks"]:
        out(f"  [{'ok' if check['ok'] else 'NO'}] {check['check']}: {check['detail']}")
    out("READY" if report["ready"] else "NOT READY")


def run(args, deps: Deps) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.models import User
    from app.repositories.content_shadow_repo import ContentShadowRepository
    from app.services.content_model_switch import ContentModelSwitch, SwitchError

    splits = args.exclude_split if args.exclude_split is not None else ["test"]
    with deps.session() as session:
        excluded = ContentShadowRepository(session).profile_ids_for_emails(args.exclude_email)
        service = ContentModelSwitch(session, excluded_profile_ids=excluded, excluded_splits=splits,
                                     max_missing=args.max_missing)
        report = service.readiness(args.target)
        host, port, path = deps.target()
        result: dict[str, Any] = {"command": args.command, "target": f"{host}:{port}{path}", **report}
        _render(report, deps.out)
        if args.command == "report" or not args.apply:
            session.rollback()
            result["written"] = False
            if args.command == "switch":
                deps.out("Dry run: nothing was written. Add --apply to switch.")
            return result

        # ---- --apply -------------------------------------------------------------------------
        if not report["ready"]:
            result["refused"] = "not ready: nothing was written"
        elif not args.approved_by:
            result["refused"] = "--approved-by is required"
        elif not deps.isatty():
            result["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        else:
            user = session.scalar(select(User).where(func.lower(User.email) == args.approved_by.strip().lower()))
            phrase = PHRASE.format(target=args.target)
            if user is None:
                result["refused"] = "the approver is not a user"
            elif deps.input(f"Type '{BACKUP_PHRASE}' once the database backup is taken: ").strip() != BACKUP_PHRASE:
                result["refused"] = "backup not confirmed; nothing written"
            elif deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
                result["refused"] = "confirmation did not match; nothing written"
            else:
                try:
                    result["switched"] = service.apply(args.target, approved_by=user.id,
                                                       validation_report=args.validation_report)
                    session.commit()
                    result["written"] = True
                    deps.out("Switched. Reads follow the new set at once.")
                    return result
                except SwitchError as error:
                    session.rollback()
                    result["refused"] = str(error)
        session.rollback()
        result["written"] = False
        deps.out(f"Refused: {result['refused']}")
        return result


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    args = parser().parse_args(argv)
    result = run(args, deps or Deps())
    if deps is None:
        sys.exit(exit_code(result))
    return result


if __name__ == "__main__":
    main()
