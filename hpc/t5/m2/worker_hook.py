"""Harness side of T5_WORKERS (M2): what a generate-all worker needs to be measured and checked
like the serial run. The app calls ``setup()`` in each worker after its imports when
T5_WORKER_INIT=m2.worker_hook:setup (set by checks/capture.run_generate_all).

- clock: T5_FROZEN_AS_OF / T5_FROZEN_CLOCK (set by common.frozen_date) freeze the worker's
  clock the same way as the main process (ticking from as_of + clock, real perf counters)
- spans: with PIPELINE_TIMERS=1 the worker writes its in-code spans (and SQL counters) to its
  own file, profiles/spans/<main run id>-w<pid>.jsonl (flushed after every task
  and after phase 2)
- capture: with T5_CAPTURE_SCORED=1 each task result carries its ScoredSet (without the lazy
  closure), which capture() in the main process collects in campaign order
"""

from __future__ import annotations

import dataclasses
import os

_frozen = None


def setup() -> None:
    global _frozen
    timers = os.environ.get("PIPELINE_TIMERS") == "1"
    if timers:  # the in-code spans only (match.*, m2.*): instrument.apply() would import
        # modules a worker never uses (routes, LLM chains), seconds of start-up per worker
        from hpc.profiling import spans

        spans.configure(run_id=f"{os.environ.get('PIPELINE_RUN_ID', 'run')}-w{os.getpid()}")
    # the clock is frozen after every import (pydantic models must see the real datetime)
    import app.repositories.campaign_repo  # noqa: F401  (as run_generate_all does)
    import app.services.discovery  # noqa: F401

    as_of = os.environ.get("T5_FROZEN_AS_OF")
    if as_of:
        import time

        import freezegun
        import freezegun.api as fapi
        from common import _NOT_FROZEN, _REAL_TIMERS

        clock = os.environ.get("T5_FROZEN_CLOCK", "12:00:00")
        _frozen = freezegun.freeze_time(f"{as_of}T{clock}+00:00", tick=True,
                                        ignore=list(_NOT_FROZEN))
        _frozen.start()
        for n in _REAL_TIMERS:
            setattr(time, n, getattr(fapi, f"real_{n}"))
    capture = os.environ.get("T5_CAPTURE_SCORED") == "1"
    if not (timers or capture):
        return
    from app.services import parallel_discovery as par

    original = par.after_work

    def after_work(result, scored):
        original(result, scored)
        if capture and result is not None and scored is not None:
            result.extra["scored"] = dataclasses.replace(scored, full_of=None)
        if timers:
            from hpc.profiling import spans

            spans.flush()

    par.after_work = after_work
