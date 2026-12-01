"""One baseline repeat of generate-all on the pinned workload (one process = one cold repeat).

    cd backend
    PIPELINE_TIMERS=1 DATABASE_URL=<throwaway or clone> .venv/Scripts/python \
        ../hpc/t5/baseline/run_generate.py --label a_dry_r1 [--campaigns 46] [--apply]

Dry run: read-only connection (same path as smoke_generate.py). --apply: the database must be a
bb_t5_flow_* / bb_t5_base_* clone (never the template); generate-all --apply --yes-local writes
match rows there. The clock is frozen at the pin's as_of_date. PIPELINE_PROFILE=match.score adds
pyinstrument profiles (profiles/pyinstrument/). Writes hpc/t5/reports/data/<label>.json
(run id, per-campaign seconds, totals; IDs only, no personal data); spans go to
profiles/spans/<run_id>.jsonl.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
T5 = HERE.parent
sys.path[:0] = [str(T5 / "checks"), str(T5)]
import instrument  # noqa: E402  (puts the repo root and backend/ on the path)
from capture import run_generate_all, safe_report  # noqa: E402
from common import app_db, load_pin, subset  # noqa: E402
from hpc.profiling import spans  # noqa: E402

DATA = T5 / "reports" / "data"
CLONE_PREFIXES = ("bb_t5_flow_", "bb_t5_base_")


def combine_profiles(sessions: list, label: str, top: int = 10) -> dict:
    """One pyinstrument session over every profiled span: HTML in profiles/pyinstrument/ and the
    top frames by self time (function, file:line, self s, share of the profiled time)."""
    from collections import defaultdict

    from pyinstrument.renderers import HTMLRenderer
    from pyinstrument.session import Session

    combined = sessions[0]
    for s in sessions[1:]:
        combined = Session.combine(combined, s)
    html = T5.parents[1] / "profiles" / "pyinstrument" / f"{label}.html"
    html.parent.mkdir(parents=True, exist_ok=True)
    html.write_text(HTMLRenderer().render(combined), encoding="utf-8")
    self_time: dict[tuple[str, str], float] = defaultdict(float)
    stack = [combined.root_frame()]
    while stack:
        f = stack.pop()
        if f is None:
            continue
        real = [c for c in f.children if not (c.function or "").startswith("[")]
        if not (f.function or "?").startswith("["):  # "[self]" pseudo frames count for the parent
            where = f"{Path(f.file_path or '?').name}:{f.line_no}"
            self_time[(f.function or "?", where)] += f.time - sum(c.time for c in real)
        stack.extend(real)
    total = combined.duration or 1.0
    rows = sorted(self_time.items(), key=lambda kv: -kv[1])[:top]
    return {"html": str(html.relative_to(T5.parents[1])), "spans_profiled": len(sessions),
            "duration_s": round(combined.duration, 3), "sample_count": combined.sample_count,
            "top_self": [{"function": fn, "where": w, "self_s": round(t, 3),
                          "share": round(t / total, 4)} for (fn, w), t in rows]}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--campaigns", type=int, default=46)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--proc-sample", action="store_true",
                   help="per-process CPU and RSS of the main process and its workers (M2)")
    a = p.parse_args(argv)
    if os.environ.get("PIPELINE_TIMERS") != "1":
        raise SystemExit("set PIPELINE_TIMERS=1")
    db_name = urlsplit(os.environ.get("DATABASE_URL", "")).path.lstrip("/")
    if a.apply and not db_name.startswith(CLONE_PREFIXES):
        raise SystemExit("--apply only on a bb_t5_flow_*/bb_t5_base_* clone")
    applied = instrument.apply()
    rid = spans.new_run_id(a.label.replace("_", "-"))
    spans.configure(run_id=rid)
    sessions: list = []
    if os.environ.get("PIPELINE_PROFILE"):
        # spans writes one HTML per profiled span under the same name (each overwrites the
        # last); keep every session instead and combine them at the end.
        spans._write_profile = lambda profiler, name: sessions.append(profiler.last_session)
    pin = load_pin()
    ids = subset(pin, a.campaigns)
    sampler = None
    if a.proc_sample:
        from m2.proc_sampler import ProcSampler

        sampler = ProcSampler()
    started = time.perf_counter()
    with app_db(read_only=not a.apply) as target, (sampler or contextlib.nullcontext()):
        rep, _ = run_generate_all(ids, pin["as_of_date"], apply=a.apply, keep=False)
    wall = time.perf_counter() - started
    spans.flush()
    out = {"label": a.label, "run_id": rid, "target": target, "database": db_name,
           "apply": a.apply, "campaigns": len(ids), "as_of_date": pin["as_of_date"],
           "wall_s": round(wall, 3), "wrapped": len(applied.wrapped),
           "missing": applied.missing, "profile_span": os.environ.get("PIPELINE_PROFILE"),
           "workers": int(os.environ.get("T5_WORKERS", "1") or 1),
           "worker_fetch": os.environ.get("T5_WORKER_FETCH", "prefetch"),
           "order_hint": os.path.basename(os.environ.get("T5_ORDER_HINT", "")) or None,
           "run": safe_report(rep)}
    if sampler is not None:
        out["proc"] = sampler.summary()
    if sessions:
        out["pyinstrument"] = combine_profiles(sessions, a.label)
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                                   encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "run"}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
