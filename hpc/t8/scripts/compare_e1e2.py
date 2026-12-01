"""E1 (search corpus cache) and E2 (shared encoder + query LRU) against the E0 baseline.

    hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e1e2.py [--out reports/E1E2]

Reads only valid runs (scripts/check_run.py), their rows in results.csv, requests.jsonl,
process.csv, profiles/ and parameters.json, plus reports/E1E2/gate.json (scripts/gate_e1e2.py).
Writes <out>/e1e2_summary.json and figures:
  G1_search_ramp.png      search-only ramp: p95 and req/s vs users, E0 / E1 / E1+E2, flag off/on
  G2_search_time.png      where one search's time goes at 1 user (round trips, Postgres, Python)
  G3_mixed_repeats.png    mixed load, 3 repeats: throughput (+ USL) and p95, E0 vs E1+E2
  G4_groups.png           p95 per route group at 8 and 32 users, E0 vs E1+E2 (flag on)
  G5_soak_memory.png      resident memory over the 20-min soak: E0, E2 alone, E1+E2
  G6_cpu_profile.png      yappi CPU at 8 users (flag on): top app functions, E0 vs E1+E2
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "scripts"))
from check_run import check

import params
from analyze import _steps, group_of
from report import TARGET_P95_MS, fit_usl, usl

STEPS = [1, 2, 4, 8, 16, 32, 64]
VAR = {"E0": ("E0 baseline", "#7a7a7a", "o"), "E1": ("E1 corpus cache", "#2a9d8f", "s"),
       "E2": ("E2 shared encoder", "#e9c46a", "^"), "E1E2": ("E1 + E2", "#d1495b", "D")}
FLAG = {"false": "MATCHING_V2 off", "true": "MATCHING_V2 on"}


def clean(v):
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else round(float(v), 4)
    if isinstance(v, np.integer):
        return int(v)
    return v


def valid_runs() -> dict[str, dict]:
    out = {}
    for d in sorted((HERE / "runs").glob("2026*")):
        if (d / "meta.json").exists() and check(d)[0]:
            out[d.name] = json.loads((d / "meta.json").read_text())
    return out


def pick(R, exp, shape, v, *, tags=None, variant=None, profile=None) -> list[str]:
    return [r for r, m in R.items() if m["experiment"] == exp and m["shape"] == shape
            and m["flags"].get("MATCHING_V2_ENABLED") == v
            and (tags is None or m.get("tags") == tags)
            and (variant is None or m["variant"].startswith(variant))
            and (profile is None or m.get("profile", "none") == profile)]


def series(df, run_id, group, metric, route="*"):
    s = df[(df.run_id == run_id) & (df.group == group) & (df.route == route)
           & (df.metric == metric)]
    return s.groupby("users")["value"].mean().reindex(STEPS)


def search_lines(run: Path, meta: dict, users: int) -> list[dict]:
    """The API's request lines for GET /search during the step with ``users`` users."""
    win = [(a, b) for label, n, a, b in _steps(run, meta) if label == f"u{users}"]
    if not win:
        return []
    a, b = win[0]
    out = []
    for line in (run / "requests.jsonl").open():
        try:
            q = json.loads(line)
        except ValueError:
            continue
        if q.get("route") == "/search" and a <= q.get("ts", 0) < b and q.get("status") == 200:
            out.append(q)
    return out


def goodput(run: Path, meta: dict) -> dict[int, dict]:
    """Per step: requests/s that met their route group's target p95 (the course's goodput:
    throughput of requests within their latency target), all requests/s, and p99."""
    steps = [(n, a, b) for label, n, a, b in _steps(run, meta) if label.startswith("u")]
    acc = {n: [0, 0, []] for n, _, _ in steps}
    for line in (run / "requests.jsonl").open():
        try:
            q = json.loads(line)
        except ValueError:
            continue
        ts = q.get("ts", 0)
        for n, a, b in steps:
            if a <= ts < b:
                g = group_of(q.get("route", ""))
                ok = (q.get("status") or 500) < 500 and q["ttfb_ms"] <= TARGET_P95_MS.get(g, 1000)
                acc[n][0] += 1
                acc[n][1] += ok
                acc[n][2].append(q["ttfb_ms"])
                break
    dur = {n: b - a for n, a, b in steps}
    return {n: {"rps": c / dur[n], "goodput_rps": g / dur[n],
                "good_pct": 100 * g / c if c else None,
                "p99_ms": float(np.percentile(t, 99)) if t else None}
            for n, (c, g, t) in acc.items()}


def yappi_top(run: Path) -> list[dict]:
    f = run / "profiles" / "yappi_cpu_top.txt"
    if not f.exists():
        return []
    block = next((b for b in f.read_text().split("\n\n")
                  if b.startswith("Top 40 by total time, app code only")), "")
    rows = []
    for line in block.splitlines()[2:]:
        m = re.match(r"\s*([\d.]+)\s+([\d.]+)\s+(\d+)\s+([\d.]+)%\s+(.*)", line)
        if m:
            rows.append({"ttot": float(m[1]), "ncall": int(m[3]), "share": float(m[4]),
                         "name": m[5]})
    return rows


def parameter_changes(a: str, b: str) -> list[dict]:
    """Every parameter that differs between two runs, without run bookkeeping. A setting that
    did not exist at E0 is shown with its default (the code path was not there: off)."""
    fa, fb = params.flatten(params.load(a)), params.flatten(params.load(b))
    noise = ("experiment", "shape", "load.shape", "git.sha", "settings_set_by_run", "variant",
             "repeat", "profile", "pg_stats", "load.load_overrides")
    defaults = {"settings.perf_search_corpus_cache": False, "settings.perf_search_corpus_ttl_s":
                60.0, "settings.perf_shared_encoder": False,
                "settings.perf_query_cache_size": 512,
                "settings.perf_opportunities_batch": False,
                "settings.perf_threadpool_limit": None, "settings.perf_release_auth_connection": False,
                "settings.perf_excl_once": False}
    out = []
    for k in sorted({*fa, *fb}):
        if k in params.SKIP or k.startswith(noise):
            continue
        va, vb = fa.get(k, defaults.get(k, "<absent>")), fb.get(k, defaults.get(k, "<absent>"))
        if k.startswith("flags.PERF_"):
            continue  # the same switch as settings.perf_*, listed once
        if va != vb:
            out.append({"parameter": k.replace("settings.", ""), "before": va, "after": vb})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/E1E2")
    a = ap.parse_args()
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    R = valid_runs()
    df = pd.read_csv(HERE / "results.csv")
    df = df[df.run_id.isin(R) & df.step.astype(str).str.match(r"^u\d+$")].copy()
    df["users"] = df.step.str[1:].astype(int)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    S: dict = {}
    gate = out / "gate.json"
    if gate.exists():
        g = json.loads(gate.read_text())
        S["gate"] = {"passed": g["passed"], "compared": g["compared"],
                     "mismatches": g["mismatches"], "cases": g["cases"],
                     "lru_vectors_identical": g["lru_vectors_identical"]}
    x = np.array(STEPS, float)

    # ------------------------------------------------------------- G1 search ramp
    S["search_ramp"] = {}
    fig, ax = plt.subplots(2, 2, figsize=(12, 7.5), sharex=True)
    target = TARGET_P95_MS["search"]
    for j, v in enumerate(("false", "true")):
        S["search_ramp"][v] = {}
        for exp in ("E0", "E1", "E1E2"):
            ids = pick(R, exp, "ramp", v, tags="search")
            if not ids:
                continue
            rid = ids[-1]
            p95, rps = series(df, rid, "search", "p95"), series(df, rid, "search", "rps")
            err, sql = (series(df, rid, "search", "errors_5xx_pct"),
                        series(df, rid, "search", "sql_per_request"))
            cap = max([n for n in STEPS if pd.notna(p95.get(n)) and p95[n] < target
                       and (pd.isna(err.get(n)) or err[n] < 1)], default=0)
            S["search_ramp"][v][exp] = {
                "run": rid, "capacity_users": cap, "peak_rps": float(np.nanmax(rps)),
                "peak_rps_users": int(rps.idxmax()), "p95_ms": dict(p95.items()),
                "rps": dict(rps.items()), "err_pct": dict(err.items()),
                "sql_per_request": dict(sql.items())}
            name, col, mk = VAR[exp]
            ax[0][j].plot(x, p95, marker=mk, color=col, label=name)
            ax[1][j].plot(x, rps, marker=mk, color=col, label=name)
        ax[0][j].axhline(target, color="#555", ls="--", lw=1, label=f"target {target} ms")
        ax[0][j].set(title=f"GET /search, search-only ramp - {FLAG[v]}", ylabel="p95 (ms, log)",
                     yscale="log")
        ax[1][j].set(ylabel="req/s", xlabel="users")
        for i in (0, 1):
            ax[i][j].set_xscale("log", base=2)
            ax[i][j].set_xticks(STEPS, [str(s) for s in STEPS])
            ax[i][j].grid(alpha=.3)
            ax[i][j].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "G1_search_ramp.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- G2 time of one search
    S["search_time_u1"] = {}
    rows = []
    for v in ("false", "true"):
        for exp in ("E0", "E1", "E1E2"):
            ids = pick(R, exp, "ramp", v, tags="search")
            if not ids:
                continue
            run = HERE / "runs" / ids[-1]
            lines = search_lines(run, R[ids[-1]], 1)
            if not lines:
                continue
            delay = params.load(ids[-1])["database"]["perf_db_delay_ms"]
            q = pd.DataFrame(lines)
            stages = pd.DataFrame(list(q.stages)).fillna(0.0)
            ttfb = q.ttfb_ms.mean()
            trips = q.sql_count.mean() * delay
            pg = q.sql_ms.mean()
            rec = {"n": len(q), "ttfb_mean_ms": ttfb, "ttfb_p50_ms": q.ttfb_ms.median(),
                   "sql_count": q.sql_count.mean(), "round_trips_ms": trips, "postgres_ms": pg,
                   "python_ms": max(ttfb - trips - pg, 0.0),
                   "stages_ms": {k: stages[k].mean() for k in stages.columns},
                   # corpus_hit is a zero-length marker stage: present means a cache hit
                   "corpus_hit_pct": (100 * sum("corpus_hit" in s for s in q.stages) / len(q)
                                      if exp != "E0" else None)}
            S["search_time_u1"].setdefault(v, {})[exp] = rec
            rows.append((f"{VAR[exp][0]}\n{FLAG[v]}", rec))
    if rows:
        fig, axb = plt.subplots(figsize=(10, 0.75 * len(rows) + 1.6))
        parts = [("round_trips_ms", "emulated DB round trips (30 ms x statements)", "#f0a202"),
                 ("postgres_ms", "inside Postgres", "#2a6fb0"),
                 ("python_ms", "Python (encode, scoring, ranking, response)", "#9aa5b1")]
        labels = [r[0] for r in rows][::-1]
        left = np.zeros(len(rows))
        for key, name, col in parts:
            vals = np.array([r[1][key] for r in rows][::-1])
            axb.barh(labels, vals, left=left, color=col, label=name)
            left += vals
        for i, r in enumerate(rows[::-1]):
            axb.text(left[i] + 8, i, f"{r[1]['ttfb_mean_ms']:.0f} ms, "
                     f"{r[1]['sql_count']:.0f} SQL", va="center", fontsize=8)
        axb.set(title="Where one search's time goes (search-only ramp, 1 user, mean)",
                xlabel="ms", xlim=(0, left.max() * 1.25))
        axb.legend(fontsize=8, loc="lower right")
        axb.grid(axis="x", alpha=.3)
        fig.tight_layout()
        fig.savefig(out / "figures" / "G2_search_time.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- G3 mixed repeats
    S["mixed"] = {}
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.6))
    for v in ("false", "true"):
        for exp in ("E0", "E1E2"):
            ids = sorted(pick(R, exp, "mixed", v))
            if not ids:
                continue
            rps = np.array([series(df, r, "*", "rps").to_numpy() for r in ids])
            p95 = np.array([series(df, r, "*", "p95").to_numpy() for r in ids])
            err = np.array([series(df, r, "*", "errors_5xx_pct").to_numpy() for r in ids])
            m_rps, m_p95 = np.nanmean(rps, 0), np.nanmean(p95, 0)
            fit = fit_usl(x, m_rps)
            gp = [goodput(HERE / "runs" / r, R[r]) for r in ids]
            S["goodput"] = S.get("goodput", {})
            S["goodput"].setdefault(v, {})[exp] = {str(n): {
                k: float(np.mean([g[n][k] for g in gp if g.get(n) and g[n][k] is not None]))
                for k in ("rps", "goodput_rps", "good_pct", "p99_ms")} for n in STEPS}
            S["mixed"].setdefault(v, {})[exp] = {
                "runs": ids, "n": len(ids), "usl": fit,
                "peak_rps": float(np.nanmax(m_rps)), "peak_users": STEPS[int(np.nanargmax(m_rps))],
                "per_users": {str(n): {"rps_mean": m_rps[i], "rps_min": np.nanmin(rps[:, i]),
                                       "rps_max": np.nanmax(rps[:, i]), "p95_mean_ms": m_p95[i],
                                       "p95_min_ms": np.nanmin(p95[:, i]),
                                       "p95_max_ms": np.nanmax(p95[:, i]),
                                       "err_mean_pct": np.nanmean(err[:, i])}
                              for i, n in enumerate(STEPS)}}
            name, col, mk = VAR[exp]
            ls = "-" if v == "true" else ":"
            lab = f"{name}, {FLAG[v]} (n={len(ids)})"
            ax[0].errorbar(x, m_rps, yerr=[m_rps - np.nanmin(rps, 0), np.nanmax(rps, 0) - m_rps],
                           fmt=mk, color=col, capsize=3, label=lab,
                           mfc=col if v == "true" else "white")
            if fit:
                xs = np.linspace(1, 64, 200)
                ax[0].plot(xs, usl(xs, fit["lambda"], fit["sigma"], fit["kappa"]), color=col,
                           ls=ls, alpha=.6)
            ax[1].errorbar(x, m_p95 / 1000, yerr=[(m_p95 - np.nanmin(p95, 0)) / 1000,
                                                  (np.nanmax(p95, 0) - m_p95) / 1000],
                           fmt=mk, ls=ls, color=col, capsize=3, label=lab,
                           mfc=col if v == "true" else "white")
    ax[0].set(title="Mixed load: throughput vs users (mean, min-max; lines = USL fit)",
              xlabel="users", ylabel="req/s")
    ax[1].set(title="Mixed load: p95 time to first byte, all routes", xlabel="users",
              ylabel="s (log)", yscale="log")
    for a_ in ax:
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.grid(alpha=.3)
        a_.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "figures" / "G3_mixed_repeats.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- G4 groups
    S["groups"] = {}
    groups = [g for g in TARGET_P95_MS if g not in ("health", "other")]
    for v in ("false", "true"):
        for exp in ("E0", "E1E2"):
            ids = sorted(pick(R, exp, "mixed", v))
            for g in groups:
                for n in (8, 32):
                    vals = [series(df, r, g, "p95").get(n) for r in ids]
                    vals = [x_ for x_ in vals if pd.notna(x_)]
                    sqls = [series(df, r, g, "sql_per_request").get(n) for r in ids]
                    sqls = [x_ for x_ in sqls if pd.notna(x_)]
                    if vals:
                        S["groups"].setdefault(v, {}).setdefault(g, {}).setdefault(exp, {})[
                            f"u{n}"] = {"p95_ms": float(np.mean(vals)),
                                        "sql_per_request": float(np.mean(sqls)) if sqls else None}
    gv = S["groups"].get("true", {})
    shown = [g for g in groups if "E0" in gv.get(g, {}) and "E1E2" in gv.get(g, {})]
    if shown:
        fig, axg = plt.subplots(1, 2, figsize=(13, 4.4), sharey=True)
        w = 0.38
        for k, n in enumerate((8, 32)):
            pos = np.arange(len(shown))
            for i, exp in enumerate(("E0", "E1E2")):
                vals = [gv[g][exp].get(f"u{n}", {}).get("p95_ms", np.nan) / 1000 for g in shown]
                axg[k].bar(pos + (i - .5) * w, vals, w, color=VAR[exp][1], label=VAR[exp][0])
            axg[k].scatter(pos, [TARGET_P95_MS[g] / 1000 for g in shown], marker="_", s=300,
                           color="black", label="target p95", zorder=3)
            axg[k].set_xticks(pos, shown, rotation=30, fontsize=8)
            axg[k].set(title=f"p95 by route group at {n} users (MATCHING_V2 on, mean of repeats)",
                       yscale="log")
            axg[k].grid(axis="y", alpha=.3)
        axg[0].set_ylabel("s (log)")
        axg[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "G4_groups.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- G5 soak memory
    S["soak"] = {}
    fig, axm = plt.subplots(1, 2, figsize=(13, 4.2))
    for v in ("false", "true"):
        for exp in ("E0", "E2", "E1E2"):
            ids = pick(R, exp, "soak", v, variant="soak")
            if not ids:
                continue
            rid = ids[-1]
            d = HERE / "runs" / rid
            meta = R[rid]
            pc = pd.read_csv(d / "process.csv")
            t0 = meta["load_started_epoch"] - meta["sampler_started_epoch"]
            pc["min"] = (pc.t - t0) / 60
            pc = pc[(pc["min"] >= 0) & (pc["min"] <= 20.5)]
            rq = pd.DataFrame([json.loads(x_) for x_ in (d / "requests.jsonl").open()
                               if x_.strip()])
            S["soak"].setdefault(v, {})[exp] = {
                "run": rid, "rss_first_mb": pc[pc["min"].between(1, 5)].rss_mb.mean(),
                "rss_last_mb": pc[pc["min"].between(15, 20)].rss_mb.mean(),
                "rss_max_mb": pc.rss_mb.max(), "cpu_mean_pct": pc.cpu_pct.mean(),
                "threads_max": int(pc.threads.max()), "requests": len(rq),
                "p95_ms": float(rq.ttfb_ms.quantile(.95)),
                "errors_5xx": int((rq.status >= 500).sum())}
            k = 1 if v == "true" else 0
            name, col, _ = VAR[exp]
            axm[k].plot(pc["min"], pc.rss_mb.rolling(10, min_periods=1).mean(), color=col,
                        label=f"{name} (max {pc.rss_mb.max():.0f} MB)")
    for k, v in enumerate(("false", "true")):
        axm[k].axhline(1750, color="#555", ls="--", lw=1, label="Azure B1 1.75 GB")
        axm[k].set(title=f"Resident memory, 20-min soak at 8 users - {FLAG[v]}",
                   xlabel="minutes", ylabel="MB (10 s mean)")
        axm[k].grid(alpha=.3)
        axm[k].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "G5_soak_memory.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- G6 CPU profile
    before = pick(R, "E0", "soak", "true", variant="prof_cpu")
    after = pick(R, "E1E2", "soak", "true", variant="prof_cpu")
    if before and after:
        tb, ta = yappi_top(HERE / "runs" / before[-1]), yappi_top(HERE / "runs" / after[-1])
        keys = ["SearchService.search", "SearchRepository.documents", "read_partial",
                "SearchRepresentationRepository.current", "lexical_score", "E5SearchEncoder.query",
                "score_campaign", "opportunities_for_user", "DiscoveryService.exclusions"]

        def share(rows, key):
            r = next((r_ for r_ in rows if r_["name"].split(" ")[-1].endswith(key)), None)
            return (r["share"], r["ttot"], r["ncall"]) if r else (0.0, 0.0, 0)

        S["cpu_profile"] = {"before": before[-1], "after": after[-1], "functions": {
            k: {"before_share": share(tb, k)[0], "after_share": share(ta, k)[0],
                "before_s": share(tb, k)[1], "after_s": share(ta, k)[1],
                "before_calls": share(tb, k)[2], "after_calls": share(ta, k)[2]} for k in keys}}
        fig, axp = plt.subplots(figsize=(10, 4.6))
        pos = np.arange(len(keys))
        axp.barh(pos + .2, [share(tb, k)[1] for k in keys], .4, color=VAR["E0"][1],
                 label=VAR["E0"][0])
        axp.barh(pos - .2, [share(ta, k)[1] for k in keys], .4, color=VAR["E1E2"][1],
                 label=VAR["E1E2"][0])
        axp.set_yticks(pos, keys, fontsize=8)
        axp.invert_yaxis()
        axp.set(title="CPU seconds incl. callees (yappi, MATCHING_V2 on, 8 users, 240 s)",
                xlabel="CPU s")
        axp.grid(axis="x", alpha=.3)
        axp.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "G6_cpu_profile.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- parameters
    e0 = pick(R, "E0", "mixed", "true")
    e12 = pick(R, "E1E2", "mixed", "true")
    if e0 and e12:
        # Latest E0 repeat: r1 ran before the profiling extensions were preloaded (with
        # tracking off), so r2/r3 share the exact Postgres setup of every E1/E2 run.
        before, after = sorted(e0)[-1], sorted(e12)[-1]
        S["parameters"] = {"before_run": before, "after_run": after,
                           "changes": parameter_changes(before, after)}
    e1 = pick(R, "E1", "ramp", "true", tags="search")
    e0r = pick(R, "E0", "ramp", "true", tags="search")
    if e1 and e0r:
        S["parameters_e1"] = {"before_run": e0r[-1], "after_run": e1[-1],
                              "changes": parameter_changes(e0r[-1], e1[-1])}
    e2 = pick(R, "E2", "soak", "true", variant="soak")
    e0s = pick(R, "E0", "soak", "true", variant="soak")
    if e2 and e0s:
        S["parameters_e2"] = {"before_run": e0s[-1], "after_run": e2[-1],
                              "changes": parameter_changes(e0s[-1], e2[-1])}

    S["runs_used"] = sorted({r for k in ("search_ramp", "mixed", "soak") for v in S[k].values()
                             for e in v.values() for r in ([e["run"]] if "run" in e else e["runs"])})
    (out / "e1e2_summary.json").write_text(json.dumps(clean(S), indent=1, default=str))
    print(f"wrote {out}/e1e2_summary.json; {len(S['runs_used'])} runs used")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
