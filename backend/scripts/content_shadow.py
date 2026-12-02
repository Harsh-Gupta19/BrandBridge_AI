"""Content bundles v1.1 in shadow mode (D201-D205): verify, check, register, status, catch-up.

    cd backend
    python -m scripts.content_shadow verify                      # hashes + load, no database
    python -m scripts.content_shadow check --reference <pack.parquet> --out <report.json>
    python -m scripts.content_shadow register --report <report.json>            # dry run
    python -m scripts.content_shadow register --report <report.json> --apply    # 'register shadow models'
    python -m scripts.content_shadow status
    python -m scripts.content_shadow pending                                    # 1 / 0: any post to score?
    python -m scripts.content_shadow catch-up [--limit N] [--retry-failed] [--skip-revisions]
    python -m scripts.content_shadow catch-up --watch [--interval 600]          # scheduled
    python -m scripts.content_shadow catch-up --creator a@x.com --creator b@y.com   # targeted
    python -m scripts.content_shadow compare --creator a@x.com --out report.md      # old vs v1.1

The bundles and the pinned base e5 come from CONTENT_SHADOW_BUNDLES_DIR and
CONTENT_SHADOW_ENCODER_DIR (or --bundles / --encoder). register writes candidate rows only;
nothing is ever activated by this script. catch-up needs CONTENT_SHADOW_ENABLED=true, writes
only predictions of the candidate versions, stops cleanly between batches on Ctrl-C / SIGTERM
and resumes where it stopped. Each run also rescores posts whose caption changed since their
candidate row (a new current row; the old one stays as history), unless --skip-revisions.
Posts of the users in CONTENT_SHADOW_EXCLUDED_EMAILS and of the profiles in the ml_split groups in
CONTENT_SHADOW_EXCLUDED_SPLITS (both comma-separated) are never scored. No caption text is printed or logged. Uses DATABASE_URL (never
printed).
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy.exc import OperationalError

from app.models.creator_profile import CreatorProfile
from scripts._matching_eval import Deps

PHRASE = "register shadow models"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bundles", type=Path, help="default: CONTENT_SHADOW_BUNDLES_DIR")
    p.add_argument("--encoder", type=Path, help="default: CONTENT_SHADOW_ENCODER_DIR")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    c = sub.add_parser("check")
    c.add_argument("--reference", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("register")
    r.add_argument("--report", type=Path, required=True)
    r.add_argument("--apply", action="store_true")
    sub.add_parser("status")
    sub.add_parser("pending", help="1 when at least one post still needs scoring, else 0; "
                                   "reads the database only (no model is loaded)")
    cmp_ = sub.add_parser("compare", help="old (active) vs v1.1 for some creators; reads only")
    cmp_.add_argument("--creator", action="append", metavar="EMAIL", required=True)
    cmp_.add_argument("--out", type=Path, required=True, help="report file (.json)")
    u = sub.add_parser("catch-up")
    u.add_argument("--limit", type=int)
    u.add_argument("--retry-failed", action="store_true")
    u.add_argument("--skip-revisions", action="store_true",
                   help="skip the edited-caption pass (only new posts)")
    u.add_argument("--watch", action="store_true", help="repeat every --interval seconds")
    u.add_argument("--interval", type=int, default=600)
    u.add_argument("--creator", action="append", metavar="EMAIL",
                   help="score only this user's profiles (repeatable); exclusions still apply")
    return p


def _folders(args) -> tuple[Path, Path]:
    from app.core.config import get_settings

    s = get_settings()
    bundles = args.bundles or s.content_shadow_bundles_dir
    encoder = args.encoder or s.content_shadow_encoder_dir
    if not bundles or not encoder:
        raise SystemExit("Set CONTENT_SHADOW_BUNDLES_DIR and CONTENT_SHADOW_ENCODER_DIR "
                         "(or pass --bundles and --encoder).")
    return Path(bundles), Path(encoder)


def _runtime(args):
    from app.core import taxonomy
    from app.core.config import get_settings
    from app.ml.inference.content_bundles.runtime import BundleRuntime

    bundles, encoder = _folders(args)
    return BundleRuntime.load(bundles, encoder, batch_size=get_settings().content_shadow_batch_size,
                              taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))


class _Stop:
    def __init__(self) -> None:
        self.requested = False

    def __call__(self, *_):
        self.requested = True


def _excluded() -> dict[str, list[str]]:
    from app.core.config import get_settings

    s = get_settings()
    split = lambda v: [x.strip() for x in v.split(",") if x.strip()]  # noqa: E731
    return {"excluded_emails": split(s.content_shadow_excluded_emails),
            "excluded_splits": split(s.content_shadow_excluded_splits)}


def _pending(deps: Deps) -> dict[str, Any]:
    """Is there a post the candidate OUTPUT01 model has not scored (exclusions applied)? One cheap
    query, no model: a scheduled job uses it to exit before downloading anything."""
    from app.repositories.content_intelligence_repo import CONTENT_TASKS
    from app.repositories.content_shadow_repo import ContentShadowRepository

    excluded = _excluded()
    with deps.session() as session:
        lookup = ContentShadowRepository(session)
        repo = ContentShadowRepository(
            session, excluded_profile_ids=lookup.profile_ids_for_emails(excluded["excluded_emails"]),
            excluded_splits=excluded["excluded_splits"])
        output01 = [v for v in repo.shadow_candidates() if v.task == CONTENT_TASKS["OUTPUT01"]]
        if not output01:
            return {"refused": "the v1.1 OUTPUT01 candidate is not registered"}
        pending = any(repo.queue(v.id, after=None, limit=1) for v in output01)
        session.rollback()
    return {"pending": int(pending)}


def run(args, deps: Deps) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.services.content_shadow import (
        ShadowCatchUp,
        ShadowError,
        ShadowRegistration,
        reproduce,
    )

    report: dict[str, Any] = {"command": args.command}
    if args.command == "verify":
        rt = _runtime(args)
        return {**report, "ok": True, "bundle_ids": rt.bundle_ids, "lora": rt.c1.lora}
    if args.command == "check":
        rt = _runtime(args)
        result = reproduce(rt, args.reference, batch_size=get_settings().content_shadow_batch_size)
        args.out.write_text(json.dumps(result, indent=1) + "\n")
        return {**report, "passed": result["passed"], "posts": result["posts"],
                "seconds": result["seconds"], "report": str(args.out)}

    host, port, path = deps.target()
    report["target"] = f"{host}:{port}{path}"
    if args.command == "register":
        from app.ml.inference.content_bundles.bundle import verify_set

        bundles, _ = _folders(args)
        manifests = verify_set(bundles)
        check = json.loads(args.report.read_text())
        with deps.session() as session:
            service = ShadowRegistration(session)
            report["plan"] = service.plan(bundles, manifests)
            report["reproduction_passed"] = bool(check.get("passed"))
            if not args.apply:
                return {**report, "dry_run": True}
            if not deps.isatty():
                return {**report, "refused": "--apply needs an interactive terminal for the typed confirmation"}
            if deps.input(f"Type '{PHRASE}' to continue: ").strip() != PHRASE:
                return {**report, "refused": "confirmation did not match; nothing written"}
            try:
                rows = service.register(bundles, manifests, check, report_uri=str(args.report))
                service.commit()
            except ShadowError as error:
                return {**report, "refused": str(error)}
            return {**report, "applied": True,
                    "registered": [{"model_version": r.model_version, "task": r.task, "status": r.status}
                                   for r in rows]}

    if args.command == "compare":
        from app.repositories.content_shadow_repo import ContentShadowRepository
        from app.services.content_shadow import compare_creator

        with deps.session() as session:
            out = []
            for email in args.creator:
                ids = ContentShadowRepository(session).profile_ids_for_emails([email])
                for creator_id in ids:
                    if session.get(CreatorProfile, creator_id) is not None:
                        out.append({"email": email, **compare_creator(session, creator_id)})
            session.rollback()
        args.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
        return {**report, "creators": len(out), "report": str(args.out),
                "agreement": {o["email"]: o["agreement"] for o in out}}

    if args.command == "pending":
        return {**report, **_pending(deps)}

    rt = _runtime(args)
    if args.command == "status":
        with deps.session() as session:
            try:
                return {**report, **ShadowCatchUp(session, rt, **_excluded()).status()}
            except ShadowError as error:
                return {**report, "refused": str(error)}

    # catch-up
    if not get_settings().content_shadow_enabled:
        return {**report, "refused": "CONTENT_SHADOW_ENABLED is false; nothing was scored"}
    stop = _Stop()
    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    runs = []
    try:
        with deps.session() as session:
            from app.repositories.content_shadow_repo import ContentShadowRepository

            repo = ContentShadowRepository(session)
            if not repo.try_lock():
                return {**report, "refused": "another catch-up is running"}
            try:
                job = ShadowCatchUp(session, rt, batch_size=get_settings().content_shadow_batch_size,
                                    should_stop=lambda: stop.requested,
                                    only_emails=args.creator, **_excluded())
                while True:
                    try:
                        runs.append(job.run(limit=args.limit, retry_failed=args.retry_failed,
                                            revisions=not args.skip_revisions))
                    except OperationalError as error:
                        # the database is slow or dropped the connection (statement timeout):
                        # with --watch, try again next interval; scored posts are already saved
                        session.rollback()
                        if not args.watch:
                            raise
                        logging.getLogger(__name__).exception(
                            "content shadow catch-up: the run stopped on a database error; "
                            "retrying in %d s", args.interval)
                        runs.append({"error": type(error.orig or error).__name__})
                    if not args.watch or stop.requested:
                        break
                    for _ in range(args.interval):
                        if stop.requested:
                            break
                        time.sleep(1)
                    if stop.requested:
                        break
                status = job.status()
            except ShadowError as error:
                return {**report, "refused": str(error)}
            finally:
                session.rollback()  # an aborted transaction would refuse the unlock
                repo.release_lock()
    finally:
        for s, h in previous.items():
            signal.signal(s, h)
    return {**report, "runs": runs, "stopped_by_signal": stop.requested, "status": status}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    if result.get("command") == "pending" and "pending" in result:
        deps.out(str(result["pending"]))  # a bare 0 / 1, like content_intelligence queue-count
    else:
        deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    out = main()
    sys.exit(1 if out.get("refused") or out.get("passed") is False else 0)
