"""Content intelligence CLI: register models, run the worker, refresh summaries, build clusters,
prune history.

    cd backend
    set -a; source ../.local/runtime.env; set +a      # OUTPUT0x_* paths (git-ignored)
    python -m scripts.content_intelligence register-models
    ../.local/venvs/output01/bin/python -m scripts.content_intelligence worker [--creator ID]
    ../.local/venvs/output01/bin/python -m scripts.content_intelligence worker --watch
        [--split test] [--interval 10] [--max-creators 20] [--once]
    python -m scripts.content_intelligence refresh-summaries (--creator ID ... | --all)
        [--model-ids ID ...] [--dry-run]
    python -m scripts.content_intelligence build-clusters --role passage|query
        (--creator ID ... | --all) [--model-ids ...] [--dry-run]
    python -m scripts.content_intelligence prune --older-than 90d [--apply]
    python -m scripts.content_intelligence queue-count [--split test]

worker --watch answers creators' run requests (the "What you create" step asks for one): models
load once and stay loaded; each request runs Output01/02/03 for that creator and refreshes the
summary, storing each post's vector) and then rebuilds that creator's content clusters from the
stored vectors (role CONTENT_CLUSTER_ROLE, default query; a cluster failure is logged and never
fails the request). --split limits it to creators in those ml_split groups (e.g. --split test
while testing); other requests wait. One watcher answers the queue at a time (exclusive advisory lock per tick); a
second one skips its tick. queue-count prints the number of open requests the watch would take
(same --split) and loads no model, so the scheduled job (scripts/worker_job.sh) exits early when
it is 0.

refresh-summaries and build-clusters need either --creator or --all. --all selects only creators
with at least one current prediction from the selected models (given, or the active ones), so a
creator nobody has analysed keeps no summary. --dry-run reports what would be written and
changes nothing.

The database is the app setting DATABASE_URL; the URL is never printed. The worker runs on the
worker environment (.local/venvs/output01, backend/requirements-worker.txt); build-clusters needs
sentence-transformers (backend/requirements-ml.txt). Every command prints one JSON report (one
line per tick and one for the result with --watch; a bare integer for queue-count).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every mapper)

SessionFactory = Callable[..., Any]


@contextmanager
def connection_session(isolation_level: str | None = None) -> Iterator[Session]:
    """One session bound to one connection, so a session-level advisory lock stays with it.
    The engine is a job engine (app/database/job_engine.py): pool 1 + 1 overflow unless
    DB_POOL_SIZE / DB_MAX_OVERFLOW are set, and application_name DB_APPLICATION_NAME (default
    bb-worker). Jobs stay on the session pooler (port 5432): the advisory lock needs it."""
    from app.database.job_engine import job_connection_session

    with job_connection_session(os.environ.get("DB_APPLICATION_NAME", "bb-worker"),
                                isolation_level) as session:
        yield session


def _runtimes():
    from app.services.content_worker import EnvironmentRuntimes

    return EnvironmentRuntimes()


def _encoder():
    from app.ml.inference.content_encoder import PinnedContentEncoder

    return PinnedContentEncoder.from_env()


def _bundle_runtime():
    """The content models v1.1 runtime, from CONTENT_SHADOW_BUNDLES_DIR / CONTENT_SHADOW_ENCODER_DIR."""
    from types import SimpleNamespace

    from scripts.content_shadow import _runtime

    return _runtime(SimpleNamespace(bundles=None, encoder=None))


@dataclass
class Deps:
    session: SessionFactory = connection_session
    runtimes: Callable[[], Any] = _runtimes
    bundle_runtime: Callable[[], Any] = _bundle_runtime
    encoder: Callable[[], Any] = _encoder
    env: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = lambda text: print(text, flush=True)
    sleep: Callable[[float], None] = time.sleep
    on_stop: Callable[[], Callable[[], None]] = lambda: _on_stop()


def _duration(text: str) -> timedelta:
    match = re.fullmatch(r"(\d+)([dh])", text.strip())
    if not match:
        raise argparse.ArgumentTypeError("use e.g. 90d or 12h")
    value = int(match.group(1))
    return timedelta(days=value) if match.group(2) == "d" else timedelta(hours=value)


def _creators(session, args) -> list[UUID]:
    """--creator: those creators (if they have posts); --all: creators with at least one current
    prediction from the selected models (given, or the active ones)."""
    from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
    from app.repositories.content_worker_repo import ContentWorkerRepository

    repo = ContentWorkerRepository(session)
    if args.creator:
        return repo.creators_with_content(args.creator)
    intelligence = ContentIntelligenceRepository(session)
    models = (intelligence.models(args.model_ids) if args.model_ids
              else intelligence.active_models())
    return repo.creators_with_predictions([m.id for m in models.values()])


def _require(env: dict[str, str], *keys: str) -> list[Path]:
    missing = [k for k in keys if not env.get(k)]
    if missing:
        raise SystemExit("Set " + ", ".join(missing) + " (see docs/content_intelligence/README.md)")
    return [Path(env[k]) for k in keys]


# ---- commands ---------------------------------------------------------------------------------

def register_models(args, deps: Deps) -> dict[str, Any]:
    from app.services import content_models as cm

    if "01" in args.outputs and args.trained_at_01 is None:
        raise SystemExit("Output01 needs its training date: pass --trained-at-01 YYYY-MM-DD "
                         "(its release name carries none).")
    registrations = []
    base = args.artifact_base.rstrip("/") if args.artifact_base else None
    for output in args.outputs:
        uri = f"{base}/output{output}/bundle" if base else None
        when = getattr(args, f"trained_at_{output}")
        if output == "01":
            bundle, encoder = _require(deps.env, "OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR")
            registrations.append(cm.output01(bundle, encoder, artifact_uri=uri, trained_at=when,
                                             trained_at_source=args.trained_at_01_source))
        else:
            (bundle,) = _require(deps.env, f"OUTPUT{output}_BUNDLE_DIR")
            registrations.append(cm.auxiliary(output, bundle, artifact_uri=uri, trained_at=when))
    with deps.session() as session:
        return {"models": cm.ContentModelRegistry(session).register(registrations)}


def _model_set(args) -> str:
    chosen = getattr(args, "model_set", None) or "v1"
    if chosen not in ("v1", "v1.1"):
        raise SystemExit(f"CONTENT_MODEL_SET / --model-set must be v1 or v1.1, not {chosen!r}.")
    return chosen


def _load_runtimes(args, deps: Deps):
    """The old models' runtimes, or the v1.1 bundle runtime when --model-set v1.1."""
    return deps.bundle_runtime() if _model_set(args) == "v1.1" else deps.runtimes()


def _content_worker(session, runtimes, args):
    from app.core.config import get_settings
    from app.services.content_worker import ContentWorker

    if _model_set(args) == "v1.1":
        from app.services.content_worker_v11 import V11ContentWorker

        return V11ContentWorker(session, runtimes, batch_size=args.batch_size,
                                retry_failed=args.retry_failed)

    run_models = ContentWorker(session, runtimes, store_vectors=False,
                               model_ids=args.model_ids).select_models(_Report())
    summary_ids = [m.id for m in run_models.values()] if args.summaries == "run" else None
    store = (args.store_vectors if args.store_vectors is not None
             else get_settings().content_store_post_vectors)
    return ContentWorker(
        session, runtimes, store_vectors=store, model_ids=args.model_ids,
        summary_model_ids=summary_ids, batch_size=args.batch_size,
        retry_failed=args.retry_failed,
    )


def worker(args, deps: Deps) -> dict[str, Any]:
    if args.watch:
        return watch(args, deps)
    if args.split:
        raise SystemExit("--split works with --watch only")
    runtimes = _load_runtimes(args, deps)
    try:
        with deps.session() as session:
            return _content_worker(session, runtimes, args).run(args.creator or None)
    finally:
        getattr(runtimes, "close", lambda: None)()


def watch(args, deps: Deps) -> dict[str, Any]:
    """Answer creators' run requests (POST /creators/{id}/content-analysis/run) until stopped.

    The models load once, on the first request, and stay loaded. Each tick opens a fresh
    session, takes up to --max-creators open requests (only from --split groups, if given),
    runs the models for each and closes the request. --once: one tick, then exit."""
    from collections import Counter

    from app.services.content_analysis_runs import ContentAnalysisQueue

    if args.creator:
        raise SystemExit("--watch takes creators from their run requests; drop --creator")
    runtimes = _load_runtimes(args, deps)
    loaded: dict[str, Any] = {}  # the cluster encoder, loaded on the first completed run
    totals: Counter = Counter()
    clusters: Counter = Counter()
    ticks = errors = 0
    restore = deps.on_stop()
    skipped = 0
    try:
        while True:
            ticks += 1
            started = time.perf_counter()
            try:
                with deps.session() as session:
                    report = ContentAnalysisQueue(
                        session, args.split, after_run=_cluster_rebuilder(session, deps, loaded, _model_set(args)),
                    ).process(_content_worker(session, runtimes, args), limit=args.max_creators)
            except KeyboardInterrupt:
                raise
            except Exception as error:  # e.g. the database is unreachable: keep watching
                if args.once:
                    raise
                errors += 1
                deps.out(json.dumps({"tick": ticks, "error": type(error).__name__}))
            else:
                totals.update(report["outcomes"])
                clusters.update(report.get("clusters", {}))
                skipped += "skipped" in report
                if report["processed"] or args.once:
                    deps.out(json.dumps({"tick": ticks, **report,
                                         "seconds": round(time.perf_counter() - started, 3)}))
            if args.once:
                break
            deps.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        restore()
        getattr(runtimes, "close", lambda: None)()
    result = {"watch": True, "ticks": ticks, "splits": args.split or "all",
              "outcomes": dict(totals), "tick_errors": errors}
    if clusters:
        result["clusters"] = dict(clusters)
    if skipped:
        result["ticks_skipped_another_watcher"] = skipped
    return result


def _cluster_rebuilder(session, deps: Deps, loaded: dict[str, Any],
                       model_set: str = "v1") -> Callable[[UUID], str]:
    """After a completed run: rebuild the creator's content clusters from the vectors the run
    just stored. The pinned encoder is checked and kept once per watch; it only encodes a post
    whose vector is missing. With the v1.1 set the clusters come from the v1.1 rows (the same
    models as the summary the run wrote), not from whichever set is active."""
    from app.core.config import get_settings
    from app.services.content_clusters import ContentClusterService

    role = get_settings().content_cluster_role

    def rebuild(creator_id: UUID) -> str:
        model_ids = None
        if model_set == "v1.1":
            from app.repositories.content_shadow_repo import ContentShadowRepository

            model_ids = [v.id for v in ContentShadowRepository(session).shadow_candidates()]
            if not model_ids:  # an empty list would silently mean "the active models"
                return "no_models"
        if "encoder" not in loaded:
            loaded["encoder"] = deps.encoder()
        outcome = ContentClusterService(session, loaded["encoder"], role=role,
                                        model_ids=model_ids).rebuild(creator_id)
        return str(outcome["status"])

    return rebuild


def queue_count(args, deps: Deps) -> int:
    """Open run requests the watch would answer (--split: only those groups). One COUNT query;
    imports no model runtime (no torch), so a scheduled job can exit before loading anything."""
    from app.services.content_analysis_runs import ContentAnalysisQueue

    with deps.session() as session:
        return ContentAnalysisQueue(session, args.split).pending()


def _on_stop() -> Callable[[], None]:
    """SIGTERM (e.g. a container stop) ends the watch like Ctrl-C; returns the restorer."""
    import signal
    import threading

    if threading.current_thread() is not threading.main_thread():
        return lambda: None

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, stop)
    return lambda: signal.signal(signal.SIGTERM, previous)


class _Report:
    """Throw-away report for selecting the models before the run."""

    def __init__(self) -> None:
        self.models: dict[str, str] = {}
        self.skipped_outputs: dict[str, str] = {}


def refresh_summaries(args, deps: Deps) -> dict[str, Any]:
    from app.services.content_signals import ContentSignalsService

    results: dict[str, int] = {}
    with deps.session() as session:
        service = ContentSignalsService(session, model_ids=args.model_ids)
        selected = _creators(session, args)
        for creator_id in selected:
            status = service.refresh_creator(creator_id, dry_run=args.dry_run)["status"]
            results[status] = results.get(status, 0) + 1
    report: dict[str, Any] = {"summaries": results,
                              "models": "given" if args.model_ids else "active"}
    if args.dry_run:
        report.update(dry_run=True, selected=len(selected),
                      would_write=results.get("would_refresh", 0))
    return report


def build_clusters(args, deps: Deps) -> dict[str, Any]:
    from app.services.content_clusters import ContentClusterService

    if args.dry_run:  # no encoder is loaded and nothing is written
        with deps.session() as session:
            selected = _creators(session, args)
        return {"role": args.role, "dry_run": True, "selected": len(selected),
                "would_write_at_most": len(selected)}
    encoder = deps.encoder()
    results: dict[str, int] = {}
    clusters = 0
    with deps.session() as session:
        service = ContentClusterService(session, encoder, role=args.role, model_ids=args.model_ids)
        for creator_id in _creators(session, args):
            outcome = service.rebuild(creator_id)
            results[str(outcome.get("status"))] = results.get(str(outcome.get("status")), 0) + 1
            clusters += int(outcome.get("clusters", 0) or 0)
    return {"role": args.role, "creators": results, "clusters": clusters,
            "encoder_revision": encoder.revision}


def prune(args, deps: Deps) -> dict[str, Any]:
    from app.services.content_retention import ContentRetentionService

    with deps.session("READ COMMITTED") as session:
        dry = ContentRetentionService(session).prune(args.older_than)
    report: dict[str, Any] = {"older_than": str(args.older_than), "dry_run": dry,
                              "applied": False}
    total = sum(dry.values())
    if not args.apply or total == 0:
        return report
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return report
    expected = f"prune {total} rows"
    deps.out(json.dumps({"dry_run": dry}, indent=2))
    if deps.input(f"Type '{expected}' to delete them: ").strip() != expected:
        report["refused"] = "confirmation did not match; nothing deleted"
        return report
    with deps.session("READ COMMITTED") as session:
        try:
            report["deleted"] = ContentRetentionService(session).prune(args.older_than,
                                                                        apply=True)
        except RuntimeError as error:
            report["refused"] = str(error)
            return report
    report["applied"] = True
    return report


# ---- entry point ------------------------------------------------------------------------------

def _target_arguments(p: argparse.ArgumentParser) -> None:
    """Either named creators or --all (analysed creators only); never an implicit "everyone"."""
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--creator", type=UUID, action="append")
    target.add_argument("--all", action="store_true",
                        help="every creator with a current prediction from the selected models")
    p.add_argument("--dry-run", action="store_true",
                   help="report how many creators would be written; change nothing")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="content_intelligence", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    ids = {"type": UUID, "nargs": "+", "default": None}

    r = sub.add_parser("register-models", help="register the staged bundles as candidates")
    r.add_argument("--outputs", nargs="+", choices=["01", "02", "03"], default=["01", "02", "03"])
    r.add_argument("--artifact-base", help="where the bundles live, e.g. an Azure Blob URL "
                   "(no SAS token); default: the local bundle folders")
    r.add_argument("--trained-at-01", type=datetime.fromisoformat, default=None,
                   help="Output01 training date (ISO, required for Output01: its release name "
                   "carries none)")
    r.add_argument("--trained-at-01-source", default=None,
                   help='where the Output01 date comes from (default "given"), e.g. '
                   '"git_first_commit_upper_bound:<commit>"')
    for output in ("02", "03"):
        r.add_argument(f"--trained-at-{output}", type=datetime.fromisoformat, default=None,
                       help="override the timestamp in the model version")

    w = sub.add_parser("worker", help="run Output01/02/03 over posts that need it")
    w.add_argument("--creator", type=UUID, action="append")
    w.add_argument("--model-ids", **ids)
    w.add_argument("--batch-size", type=int, default=64)
    w.add_argument("--retry-failed", action="store_true")
    w.add_argument("--summaries", choices=["run", "active"], default="run",
                   help="summaries from the models this run used (default) or the active ones")
    w.add_argument("--store-vectors", dest="store_vectors", action="store_true", default=None)
    w.add_argument("--no-store-vectors", dest="store_vectors", action="store_false")
    w.add_argument("--model-set", choices=["v1", "v1.1"],
                   default=os.environ.get("CONTENT_MODEL_SET", "v1"),
                   help="which models answer: the current set (v1, default) or content models v1.1 "
                   "(CONTENT_SHADOW_BUNDLES_DIR / _ENCODER_DIR); env CONTENT_MODEL_SET")
    w.add_argument("--watch", action="store_true",
                   help="keep running and answer creators' run requests (POST "
                   "/creators/{id}/content-analysis/run)")
    w.add_argument("--split", action="append", choices=["train", "validation", "test"],
                   help="with --watch: only creators in this ml_split group (repeatable)")
    w.add_argument("--interval", type=float, default=10.0,
                   help="with --watch: seconds between looks at the queue")
    w.add_argument("--max-creators", type=int, default=20,
                   help="with --watch: requests taken per tick")
    w.add_argument("--once", action="store_true", help="with --watch: one tick, then exit")

    s = sub.add_parser("refresh-summaries", help="recompute creator summaries")
    _target_arguments(s)
    s.add_argument("--model-ids", **ids)

    c = sub.add_parser("build-clusters", help="rebuild creator content clusters")
    c.add_argument("--role", choices=["passage", "query"], required=True)
    c.add_argument("--model-ids", **ids)
    _target_arguments(c)

    q = sub.add_parser("prune", help="delete content history nobody needs (dry run by default)")
    q.add_argument("--older-than", type=_duration, required=True)
    q.add_argument("--apply", action="store_true")

    n = sub.add_parser("queue-count", help="print the number of open analysis run requests")
    n.add_argument("--split", action="append", choices=["train", "validation", "test"],
                   help="only creators in this ml_split group (repeatable), as worker --watch")
    return p


COMMANDS = {"register-models": register_models, "worker": worker,
            "refresh-summaries": refresh_summaries, "build-clusters": build_clusters,
            "prune": prune, "queue-count": queue_count}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> Any:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    # --watch writes a log: one JSON object per line. queue-count prints a bare number.
    compact = getattr(args, "watch", False) or args.command == "queue-count"
    deps.out(json.dumps(result, indent=None if compact else 2, default=str))
    return result


if __name__ == "__main__":
    main()
