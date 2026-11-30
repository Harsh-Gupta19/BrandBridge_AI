"""Turn Topic 8 runs into rows of hpc/t8/results.csv (one row per metric, the plan's schema).

    hpc/t8/.venv/bin/python hpc/t8/analyze.py                 # every run not yet in results.csv
    hpc/t8/.venv/bin/python hpc/t8/analyze.py runs/<run_id>   # one run (replaces its rows)

Per load step (users) and route, from the API's own per-request lines (requests.jsonl):
count, req/s, p50/p90/p95/p99/max time to first byte, 5xx share, mean SQL statements and SQL
ms per request, mean worker threads busy, worst event-loop lag. Per step for the API process
(process.csv): mean and max CPU % of one core, max RSS, threads, context switches per second.
The first step of a mixed/ramp run is the warm-up and is labelled ``warmup``.
Latency is measured inside the API (from the request reaching the app to its first byte); the
client-side numbers stay in locust_stats.csv.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.csv"
FIELDS = [
    "run_id", "experiment", "variant", "shape", "tags", "repeat", "git_sha", "git_dirty",
    "config_sha256", "data_manifest_sha256", "hardware", "workers", "flags", "step", "users",
    "group", "route", "metric", "value", "unit", "started_at",
]

GROUPS = {
    "/health": "health",
    "/auth": "auth",
    "/search": "search",
    "/creators/me/opportunities": "opportunities",
    "/campaigns/{campaign_id}/recommendations/generate": "generate",
    "/campaigns/{campaign_id}/exclusions": "exclusions",
    "/campaigns/{campaign_id}/recommendations": "discover",
    "/matches/{campaign_id}/{creator_id}/explain": "ai",
    "/ai": "ai",
    "/matches": "discover",
    "/campaigns/{campaign_id}/creators": "discover",
    "/campaigns/{campaign_id}/shortlist": "discover",
    "/brands/{brand_id}/public": "discover",
    "/campaigns/{campaign_id}/invitations": "deals",
    "/proposals": "deals",
    "/collaborations": "deals",
    "/campaigns/{campaign_id}/results": "deals",
    "/wall": "wall",
    "/knowledge": "knowledge",
    "/creators/{creator_id}/content-analysis": "polling",
    "/creators": "profile",
    "/brands": "profile",
    "/campaigns": "profile",
}


def group_of(route: str) -> str:
    best = max((p for p in GROUPS if route.startswith(p)), key=len, default=None)
    return GROUPS[best] if best else "other"


def _steps(run: Path, meta: dict) -> list[tuple[str, int, float, float]]:
    """(label, users, start, end) in epoch seconds for each step of the run."""
    plan = json.loads((run / "steps.json").read_text())["plan"]
    t = meta["load_started_epoch"]
    out = []
    for i, (seconds, users) in enumerate(plan):
        label = "warmup" if i == 0 and meta["shape"] in ("mixed", "ramp") else f"u{users}"
        out.append((label, users, t, t + seconds))
        t += seconds
    return out


def rows_for(run: Path) -> list[dict]:
    meta = json.loads((run / "meta.json").read_text())
    base = {
        "run_id": meta["run_id"], "experiment": meta["experiment"], "variant": meta["variant"],
        "shape": meta["shape"], "tags": meta.get("tags", ""), "repeat": meta["repeat"],
        "git_sha": meta["git"]["sha"][:12], "git_dirty": meta["git"]["dirty"],
        "config_sha256": meta["config_sha256"][:12],
        "data_manifest_sha256": meta["data_manifest_sha256"][:12],
        "hardware": meta["hardware"]["label"], "workers": meta["workers"],
        "flags": ";".join(f"{k}={v}" for k, v in sorted(meta["flags"].items())),
        "started_at": meta["started_at"],
    }
    lines = [json.loads(x) for x in (run / "requests.jsonl").read_text().splitlines() if x]
    req = pd.DataFrame(lines)
    req = req[~req["route"].str.startswith("/health")] if len(req) else req
    proc = pd.read_csv(run / "process.csv") if (run / "process.csv").exists() else pd.DataFrame()
    proc_t0 = meta.get("sampler_started_epoch", meta["load_started_epoch"])
    out: list[dict] = []

    def add(step, users, group, route, metric, value, unit):
        out.append({**base, "step": step, "users": users, "group": group, "route": route,
                    "metric": metric, "value": round(float(value), 3), "unit": unit})

    for label, users, start, end in _steps(run, meta):
        window = req[(req["ts"] >= start) & (req["ts"] < end)] if len(req) else req
        seconds = end - start
        if len(window):
            window = window.assign(group=window["route"].map(group_of))
            for (group, route), g in [*window.groupby(["group", "route"]),
                                      *(((grp, "*"), gg) for grp, gg in window.groupby("group")),
                                      (("*", "*"), window)]:
                ttfb = g["ttfb_ms"]
                add(label, users, group, route, "count", len(g), "requests")
                add(label, users, group, route, "rps", len(g) / seconds, "req/s")
                for q in (50, 90, 95, 99):
                    add(label, users, group, route, f"p{q}", ttfb.quantile(q / 100), "ms")
                add(label, users, group, route, "max", ttfb.max(), "ms")
                add(label, users, group, route, "errors_5xx_pct",
                    100 * (g["status"].fillna(500) >= 500).mean(), "%")
                add(label, users, group, route, "sql_per_request", g["sql_count"].mean(), "queries")
                add(label, users, group, route, "sql_ms_per_request", g["sql_ms"].mean(), "ms")
                add(label, users, group, route, "threads_busy_mean",
                    g["threads_busy"].dropna().mean() if g["threads_busy"].notna().any() else 0,
                    "threads")
                add(label, users, group, route, "loop_lag_max", g["loop_lag_ms"].max(), "ms")
        if len(proc):
            p = proc[(proc["t"] + proc_t0 >= start) & (proc["t"] + proc_t0 < end)]
            if len(p):
                add(label, users, "process", "*", "cpu_pct_mean", p["cpu_pct"].mean(), "% of 1 core")
                add(label, users, "process", "*", "cpu_pct_max", p["cpu_pct"].max(), "% of 1 core")
                add(label, users, "process", "*", "rss_mb_max", p["rss_mb"].max(), "MB")
                add(label, users, "process", "*", "threads_max", p["threads"].max(), "threads")
                span = max(p["t"].iloc[-1] - p["t"].iloc[0], 1)
                for col in ("ctx_voluntary", "ctx_involuntary"):
                    add(label, users, "process", "*", f"{col}_per_s",
                        (p[col].iloc[-1] - p[col].iloc[0]) / span, "1/s")
    add("run", 0, "process", "*", "api_ready_s", meta.get("api_ready_s") or 0, "s")
    add("run", 0, "process", "*", "db_clone_s", meta.get("db_clone_s") or 0, "s")
    return out


def main(argv: list[str]) -> int:
    existing = pd.read_csv(RESULTS) if RESULTS.exists() else pd.DataFrame(columns=FIELDS)
    if argv:
        runs = [Path(a) if Path(a).is_absolute() else HERE / a for a in argv]
    else:
        done = set(existing["run_id"]) if len(existing) else set()
        runs = [r for r in sorted((HERE / "runs").glob("*")) if r.name not in done
                and (r / "meta.json").exists() and (r / "steps.json").exists()
                and "load_started_epoch" in json.loads((r / "meta.json").read_text())]
    new_rows = []
    for run in runs:
        rows = rows_for(run)
        new_rows += rows
        print(f"{run.name}: {len(rows)} rows")
    if not new_rows:
        print("nothing new")
        return 0
    replaced = {r["run_id"] for r in new_rows}
    keep = existing[~existing["run_id"].isin(replaced)] if len(existing) else existing
    merged = pd.concat([keep, pd.DataFrame(new_rows)], ignore_index=True)[FIELDS]
    merged.to_csv(RESULTS, index=False, quoting=csv.QUOTE_MINIMAL)
    print(f"{RESULTS.relative_to(HERE.parents[1])}: {len(merged)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
