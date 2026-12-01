"""T5_WORKERS (M2): generate-all scores its campaigns in worker processes.

    broadcast   the run's shared state (config, creator facts, creator table, run inputs) is
                built once in the main process and sent once to each worker (its initializer)
    scatter     one campaign per task, slowest first when an order hint is given (longest
                processing time first, LPT); "prefetch": the main process reads the campaign's
                rows and sends them with the task (workers have no database); "engine": each
                worker reads them through its own read-only engine
    gather      each task returns the campaign's payload (stored picks with their full results,
                summary counts) and, as light results, the pairs that entered the worker's own
                creator tops; the worker keeps the scored campaign
    final tops  the main process offers the light pairs to the run's creator tops in campaign
                order; then each worker builds the full results (components, evidence) of the
                final top pairs it owns, once (phase 2)
    one writer  the main process writes every campaign in the usual order, then the creator tops

A pair a worker leaves out of its own creator tops has ``limit`` better pairs for that creator
in the same run, so it cannot be in the run's final top either. Keys are unique per creator and
a light result's key is bit-identical to its full result's, so the final tops, the stored rows
and every score are the same for any number of workers.

Only scripts/discovery.py generate-all calls this (T5_WORKERS > 1). The confirm request, the
exclusions page and every other path stay serial. Workers use one thread each for numerical
libraries (no oversubscription). ``T5_WORKER_INIT=module:function`` (optional) is called in each
worker after its imports: the performance harness uses it to freeze the clock and record spans.
Timestamps across processes use time.perf_counter (system-wide on Windows and Linux; a frozen
test clock does not move time.time consistently between processes). This module imports only
the standard library at the top, so a worker's import cost is measured inside its initializer.
"""

from __future__ import annotations

import importlib
import json
import os
import pickle
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

THREAD_VARS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
FETCH_MODES = ("prefetch", "engine")


@dataclass
class TaskResult:
    """One campaign's work in a worker, sent back to the main process (picklable)."""

    index: int
    campaign_id: str
    payload: Any = None  # discovery.CampaignPayload
    tops: list[tuple[UUID, tuple]] = field(default_factory=list)  # light when lazy
    tops_full: bool = True
    status: dict[str, int] | None = None
    candidates: int = 0
    rejected: str | None = None
    worker: int = -1  # the worker's index (phase 2 goes back to it)
    pid: int = 0
    started: float = 0.0  # time.perf_counter()
    ended: float = 0.0
    cpu_s: float = 0.0  # time.process_time() spent in the task
    offered: int = 0
    start: dict[str, Any] | None = None  # the worker's start-up record
    extra: dict[str, Any] = field(default_factory=dict)  # harness hooks may add data


# ---- worker side ------------------------------------------------------------------------------

_W: dict[str, Any] = {}  # this worker's state


def _init_worker(queue: Any, t_parent: float, overrides: dict[str, Any], fetch: str,
                 counter: Any, inboxes: list[Any], barrier: Any) -> None:
    """Runs once in each worker: import the app, take the broadcast, build the services."""
    t0 = time.perf_counter()
    for name in THREAD_VARS:
        os.environ[name] = "1"
    from app.core.config import settings
    from app.services import match_storage as storage
    from app.services.discovery import creator_top_key
    from app.services.pair_scoring import PairScoringService

    for key, value in overrides.items():
        setattr(settings, key, value)
    with counter.get_lock():
        index = counter.value
        counter.value += 1
    t1 = time.perf_counter()
    data = queue.get()  # the broadcast, once per worker
    t2 = time.perf_counter()
    state = pickle.loads(data)
    t3 = time.perf_counter()
    scoring = PairScoringService(_worker_session(fetch), config=state.config)
    scoring.adopt_run_state(state)
    t4 = time.perf_counter()
    hook = os.environ.get("T5_WORKER_INIT")
    if hook:
        module, _, fn = hook.partition(":")
        getattr(importlib.import_module(module), fn)()
    t5 = time.perf_counter()
    _W.update(scoring=scoring, tops=storage.CreatorTops(creator_top_key), fetch=fetch,
              index=index, inbox=inboxes[index], barrier=barrier, kept={},
              start={"worker": index, "pid": os.getpid(), "spawn_s": round(t0 - t_parent, 3),
                     "import_s": round(t1 - t0, 3), "wait_broadcast_s": round(t2 - t1, 3),
                     "unpickle_s": round(t3 - t2, 3), "setup_s": round(t4 - t3, 3),
                     "hook_s": round(t5 - t4, 3), "ready_after_s": round(t5 - t_parent, 3),
                     "broadcast_bytes": len(data)})


def _worker_session(fetch: str) -> Any:
    """prefetch: an unbound session (any query fails, which proves the worker reads nothing);
    engine: a session on this worker's own engine, read-only at the server."""
    from sqlalchemy.orm import Session

    if fetch != "engine":
        return Session()
    from sqlalchemy import create_engine

    from app.core.config import settings

    engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=1,
                           max_overflow=0,
                           connect_args={"options": "-c default_transaction_read_only=on"})
    return Session(bind=engine)


def _ready() -> dict[str, Any]:
    """A no-op task: makes the pool start every worker at once."""
    return dict(_W["start"])


def _task(index: int, campaign_id: str, bundle: Any, today: str, run_id: str,
          dry_run: bool) -> TaskResult:
    """Score one campaign (as generate_both does) and build what the writer needs."""
    from app.core.profiling import span
    from app.services import eligibility_v4 as rules
    from app.services.discovery import campaign_payload, review_of

    scoring, tops = _W["scoring"], _W["tops"]
    res = TaskResult(index, campaign_id, worker=_W["index"], pid=os.getpid(),
                     started=time.perf_counter(), start=_W["start"])
    cpu0 = time.process_time()
    scored = None
    with span("m2.task", campaign_index=index):
        scoring.use_bundle(bundle)
        try:
            scored = scoring.score_campaign(UUID(campaign_id), today=date.fromisoformat(today),
                                            run_id=run_id, lazy=True)
        except rules.EligibilityV4Error as exc:
            res.rejected = str(exc)
        finally:
            scoring.use_bundle(None)
        if scored is not None:
            with span("match.payload"):
                res.payload = campaign_payload(scored, scoring.config, dry_run=dry_run)
            with span("match.offer_tops") as sp:
                res.tops_full = not getattr(scored, "lazy", False)
                for result in scored.ranked:
                    item = ("new", result, review_of(scored.run, result.creator_id))
                    if not tops.would_enter(result.creator_id, item):
                        continue
                    tops.add(result.creator_id, item)
                    res.tops.append((result.creator_id, item))
                res.offered = len(scored.ranked)
                if sp is not None:
                    sp.set(offered=res.offered, kept=len(res.tops))
            if not res.tops_full:
                _W["kept"][index] = scored  # phase 2 builds full results from it
            res.status = dict(scored.run.status_counts())
            res.candidates = len(scored.run.pairs)
    res.cpu_s = time.process_time() - cpu0
    res.ended = time.perf_counter()
    after_work(res, scored)
    return res


def _materialize() -> dict[str, Any]:
    """Phase 2: the full results of this worker's pairs in the run's final creator tops. Every
    worker runs exactly one of these (the barrier holds it until all have one)."""
    from app.core.profiling import span

    t0 = time.perf_counter()
    cpu0 = time.process_time()
    wanted = _W["inbox"].get()  # {campaign index: [creator ids]}
    full = {}
    with span("m2.materialize") as sp:
        for index, creator_ids in wanted.items():
            scored = _W["kept"][index]
            for creator_id in creator_ids:
                full[(index, creator_id)] = scored.full_of(creator_id)
        if sp is not None:
            sp.set(full_results=len(full))
    _W["kept"].clear()
    t1 = time.perf_counter()
    _W["barrier"].wait()
    after_work(None, None)
    return {"worker": _W["index"], "pid": os.getpid(), "full": full,
            "busy_s": round(t1 - t0, 3), "cpu_s": round(time.process_time() - cpu0, 3),
            "started": t0, "ended": t1}


def after_work(result: TaskResult | None, scored: Any) -> None:
    """Called in the worker after each task and after phase 2 (a no-op; the harness may wrap
    it: spans, and the scored set for the correctness checks)."""


# ---- main process -----------------------------------------------------------------------------


def receive(result: TaskResult) -> TaskResult:
    """Called in the main process for each task result, in campaign order (the harness may
    wrap it)."""
    return result


def load_order_hint(path: str) -> dict[str, float]:
    """{campaign_id: seconds} from T5_ORDER_HINT, or {} without one."""
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {str(k): float(v) for k, v in (data.get("seconds", data)).items()}


def lpt_order(campaign_ids: Sequence[UUID], hint: dict[str, float]) -> list[int]:
    """Indices of campaign_ids, slowest first by the hint (longest processing time first);
    campaigns the hint does not know count as the hint's median; ties keep the usual order."""
    if not hint:
        return list(range(len(campaign_ids)))
    known = sorted(hint.values())
    median = known[len(known) // 2] if known else 0.0
    return sorted(range(len(campaign_ids)),
                  key=lambda i: (-hint.get(str(campaign_ids[i]), median), i))


def imbalance(tasks: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Busy seconds per worker and max/mean (1.0 = perfectly balanced)."""
    busy: dict[int, float] = {}
    for t in tasks:
        busy[t["pid"]] = busy.get(t["pid"], 0.0) + t["busy_s"]
    if not busy:
        return {"busy_s": {}, "max_over_mean": None}
    mean = sum(busy.values()) / len(busy)
    return {"busy_s": {str(k): round(v, 3) for k, v in busy.items()},
            "max_over_mean": round(max(busy.values()) / mean, 4) if mean else None}


def final_requests(tops: Any, owner: dict[str, tuple[int, int]],
                   workers: int) -> list[dict[int, list[UUID]]]:
    """Per worker: {campaign index: [creator ids]} of the new pairs in each creator's top."""
    out: list[dict[int, list[UUID]]] = [{} for _ in range(workers)]
    for creator_id in tops.creators():
        for item in tops.top(creator_id):
            if item[0] != "new":
                continue
            index, worker = owner[str(item[1].campaign_id)]
            out[worker].setdefault(index, []).append(creator_id)
    return out


def generate_parallel(service: Any, campaign_ids: Sequence[UUID], *, run_id: str, today: date,
                      dry_run: bool, tops: Any, workers: int, fetch: str = "prefetch",
                      order_hint: dict[str, float] | None = None) -> dict[str, Any]:
    """Score ``campaign_ids`` in ``workers`` processes and write them from this process, in
    the given order. Returns {"campaigns": [...], "skipped": [...], "tops": the run's creator
    tops with full results, "stats": {...}}; campaigns and skipped as the serial loop of
    scripts/discovery.py gives them (same order, same counts)."""
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    from app.core.config import settings
    from app.core.profiling import span
    from app.services import match_storage as storage
    from app.services.discovery import creator_top_key
    from app.services.eligibility_v4 import EligibilityV4Error

    if fetch not in FETCH_MODES:
        raise ValueError(f"T5_WORKER_FETCH must be one of {FETCH_MODES}, not {fetch!r}")
    scoring = service._scoring
    overrides = {k: getattr(settings, k) for k in type(settings).model_fields
                 if k.startswith("t5_")}
    saved_env = {name: os.environ.get(name) for name in THREAD_VARS}
    for name in THREAD_VARS:  # inherited by the workers at spawn
        os.environ[name] = "1"
    ctx = mp.get_context("spawn")
    queue, counter, barrier = ctx.Queue(), ctx.Value("i", 0), ctx.Barrier(workers)
    inboxes = [ctx.Queue() for _ in range(workers)]
    t_pool = time.perf_counter()
    stats: dict[str, Any] = {"workers": workers, "fetch": fetch, "start_method": "spawn",
                             "order": "lpt" if order_hint else "given"}
    pool = ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init_worker,
                               initargs=(queue, t_pool, overrides, fetch, counter, inboxes,
                                         barrier))
    campaigns: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    ok = False
    try:
        ready = [pool.submit(_ready) for _ in range(workers)]  # start every worker now
        with span("m2.broadcast") as sp:  # overlaps the workers' start-up
            t0 = time.perf_counter()
            state = scoring.run_state()
            t1 = time.perf_counter()
            data = pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL)
            t2 = time.perf_counter()
            for _ in range(workers):
                queue.put(data)
            stats.update(broadcast_build_s=round(t1 - t0, 3),
                         broadcast_pickle_s=round(t2 - t1, 3),
                         broadcast_mb=round(len(data) / 2**20, 3))
            if sp is not None:
                sp.set(mb=stats["broadcast_mb"])
        order = lpt_order(campaign_ids, order_hint or {})
        futures: dict[int, Any] = {}
        prefetch_s = 0.0
        for i in order:
            cid = campaign_ids[i]
            bundle = None
            if fetch == "prefetch":
                with span("m2.prefetch"):
                    t = time.perf_counter()
                    try:
                        bundle = scoring.prefetch(cid, today=today)
                    except EligibilityV4Error as exc:  # unconfirmed brief: skipped, as serially
                        futures[i] = exc
                        continue
                    finally:
                        prefetch_s += time.perf_counter() - t
            futures[i] = pool.submit(_task, i, str(cid), bundle, today.isoformat(), run_id,
                                     dry_run)
        stats["prefetch_s"] = round(prefetch_s, 3)
        tasks, starts, owner = [], {}, {}
        wait_s = write_s = 0.0
        light = False
        for i, cid in enumerate(campaign_ids):
            fut = futures[i]
            if isinstance(fut, Exception):
                skipped.append({"campaign": str(cid), "reason": str(fut)})
                continue
            with span("m2.wait"):
                t = time.perf_counter()
                res = receive(fut.result())
                wait_s += time.perf_counter() - t
            starts[res.pid] = res.start
            if res.rejected is not None:
                skipped.append({"campaign": str(cid), "reason": res.rejected})
                continue
            with span("match.write"):
                t = time.perf_counter()
                try:
                    _, written = service.put_campaign(cid, res.payload, datetime.now(UTC),
                                                      dry_run=dry_run)
                    if not dry_run:
                        service._db.commit()
                except Exception:
                    service._db.rollback()
                    raise
                write_s += time.perf_counter() - t
            owner[str(cid)] = (i, res.worker)
            light = light or not res.tops_full
            for creator_id, item in res.tops:
                tops.add(creator_id, item)
            status = res.status or {}
            campaigns.append({"campaign": str(cid), "candidates": res.candidates,
                              "eligible": status.get("ELIGIBLE", 0),
                              "review": status.get("REVIEW", 0),
                              "excluded": status.get("EXCLUDED", 0),
                              "scores": written["scores"], "evidence": written["evidence"],
                              "exclusions": 0, "seconds": round(res.ended - res.started, 2)})
            tasks.append({"index": i, "campaign": str(cid), "worker": res.worker,
                          "pid": res.pid, "start": round(res.started - t_pool, 3),
                          "end": round(res.ended - t_pool, 3),
                          "busy_s": round(res.ended - res.started, 3),
                          "cpu_s": round(res.cpu_s, 3), "offered": res.offered,
                          "tops_items": len(res.tops)})
        phase2: list[dict[str, Any]] = []
        if light:  # T5_EVIDENCE_LAZY: full results for the final tops only
            with span("m2.final_tops") as sp:
                t = time.perf_counter()
                for inbox, wanted in zip(inboxes, final_requests(tops, owner, workers),
                                         strict=True):
                    inbox.put(wanted)
                done = [f.result() for f in [pool.submit(_materialize) for _ in range(workers)]]
                full = {k: v for d in done for k, v in d["full"].items()}
                final = storage.CreatorTops(creator_top_key, tops.limit)
                for creator_id in tops.creators():
                    for item in tops.top(creator_id):
                        index = owner[str(item[1].campaign_id)][0]
                        final.add(creator_id, ("new", full[(index, creator_id)], item[2]))
                tops = final
                phase2 = [{k: v for k, v in d.items() if k != "full"} | {
                    "full_results": len(d["full"]),
                    "start": round(d["started"] - t_pool, 3),
                    "end": round(d["ended"] - t_pool, 3)} for d in done]
                stats["final_tops_s"] = round(time.perf_counter() - t, 3)
                if sp is not None:
                    sp.set(full_results=len(full))
        for f in ready:
            rec = f.result()
            starts.setdefault(rec["pid"], rec)
        stats.update(main_wait_s=round(wait_s, 3), main_write_s=round(write_s, 3),
                     worker_starts=sorted(starts.values(), key=lambda s: s["worker"]),
                     tasks=tasks, phase2=phase2, imbalance=imbalance(tasks),
                     tops_items=sum(t["tops_items"] for t in tasks),
                     full_results=sum(p["full_results"] for p in phase2),
                     lpt_order=[str(campaign_ids[i]) for i in order])
        ok = True
    finally:
        with span("m2.shutdown"):  # after success the workers exit while the main process
            # writes the creator tops (nothing is left for them to do)
            pool.shutdown(wait=not ok, cancel_futures=True)
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    return {"campaigns": campaigns, "skipped": skipped, "tops": tops, "stats": stats}
