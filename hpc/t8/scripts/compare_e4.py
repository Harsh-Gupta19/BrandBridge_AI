"""E4 process model on top of E1 + E2 + E5 (MATCHING_V2 on, mixed load, 3 repeats each):
uvicorn workers 1 / 2 / 4 and, with 1 worker, the thread limit capped at the DB pool
(PERF_THREADPOOL_LIMIT=15). The 1-worker baseline is the E4 control (w1_v2_true), run on the same
code as the other E4 runs; the E5 mixed runs predate the merge of main (dc6bde3) and are kept only
as a reference ("e5"), so every scaling number changes one thing only.

    hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e4.py [--out reports/E4]

Course methods: strong scaling (speed-up S(p) and efficiency S/p at fixed offered load),
weak scaling (users per worker fixed), Amdahl's law fitted to S(p), Karp-Flatt serial fraction
e(p) = (1/S - 1/p) / (1 - 1/p), USL per configuration, goodput and p99, memory per worker.
Writes <out>/e4_summary.json and figures:
  K1_workers_load.png    throughput and p95 vs users for 1 / 2 / 4 workers (mean, min-max)
  K2_scaling.png         strong scaling: speed-up vs workers (ideal, Amdahl fit), efficiency,
                         Karp-Flatt serial fraction
  K3_cpu_memory.png      API CPU (% of one core, all workers) and peak memory per configuration
  K4_threads.png         1 worker, 40 vs 15 threads: p95, 5xx and goodput vs users
  K5_release.png         E4c: the sign-in connection released, with 15 and 40 threads
"""

from __future__ import annotations

import argparse
import json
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
from compare_e1e2 import (STEPS, clean, goodput, parameter_changes, pick,  # noqa: E402
                          series, valid_runs)

from report import fit_usl, usl  # noqa: E402

B1_MB = 1750
CONF = {  # key: (label, experiment, variant prefix, workers, colour, marker)
    "e5": ("1 worker, E5 runs (before the merge)", "E5", "v2_true", 1, "#9e9e9e", "v"),
    "w1": ("1 worker, 40 threads", "E4", "w1_", 1, "#264653", "s"),
    "w2": ("2 workers", "E4", "w2_", 2, "#2a9d8f", "D"),
    "w4": ("4 workers", "E4", "w4_", 4, "#e76f51", "^"),
    "t15": ("1 worker, 15 threads", "E4", "t15_", 1, "#8d6cab", "o"),
    "c15": ("15 threads + release (E4c)", "E4", "c15_", 1, "#e9c46a", "P"),
    "c40": ("40 threads + release (E4c)", "E4", "c40_", 1, "#6a994e", "X"),
}


def runs_for(R, key) -> list[str]:
    _, exp, var, *_ = CONF[key]
    return sorted(pick(R, exp, "mixed", "true", variant=var))


def stats(df, ids, group, metric, route="*") -> dict:
    a = np.array([series(df, r, group, metric, route).to_numpy() for r in ids], float)
    return {"mean": np.nanmean(a, 0), "min": np.nanmin(a, 0), "max": np.nanmax(a, 0)}


def karp_flatt(s: float, p: int) -> float | None:
    return (1 / s - 1 / p) / (1 - 1 / p) if p > 1 and s else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/E4")
    a = ap.parse_args()
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    R = valid_runs()
    df = pd.read_csv(HERE / "results.csv", low_memory=False)
    df = df[df.run_id.isin(R) & df.step.astype(str).str.match(r"^u\d+$")].copy()
    df["users"] = df.step.str[1:].astype(int)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    x = np.array(STEPS, float)
    S: dict = {"configs": {}}

    for key in CONF:
        ids = runs_for(R, key)
        if not ids:
            continue
        rps, p95 = stats(df, ids, "*", "rps"), stats(df, ids, "*", "p95")
        err = stats(df, ids, "*", "errors_5xx_pct")
        cpu = stats(df, ids, "process", "cpu_pct_mean")
        rss = stats(df, ids, "process", "rss_mb_max")
        gp = [goodput(HERE / "runs" / r, R[r]) for r in ids]
        peak_i = int(np.nanargmax(rps["mean"]))
        S["configs"][key] = {
            "label": CONF[key][0], "workers": CONF[key][3], "runs": ids, "n": len(ids),
            "usl": fit_usl(x, rps["mean"]), "peak_rps": float(rps["mean"][peak_i]),
            "peak_users": STEPS[peak_i],
            "rss_max_mb": float(np.nanmax(rss["max"])),
            "per_users": {str(n): {
                "rps_mean": rps["mean"][i], "rps_min": rps["min"][i], "rps_max": rps["max"][i],
                "p95_mean_ms": p95["mean"][i], "p95_min_ms": p95["min"][i],
                "p95_max_ms": p95["max"][i], "err_mean_pct": err["mean"][i],
                "cpu_pct": cpu["mean"][i], "rss_max_mb": rss["max"][i],
                "goodput_rps": float(np.mean([g[n]["goodput_rps"] for g in gp if g.get(n)])),
                "good_pct": float(np.mean([g[n]["good_pct"] for g in gp
                                           if g.get(n) and g[n]["good_pct"] is not None])),
                "p99_ms": float(np.mean([g[n]["p99_ms"] for g in gp
                                         if g.get(n) and g[n]["p99_ms"] is not None]))}
                for i, n in enumerate(STEPS)}}
    C = S["configs"]

    # ------------------------------------------------------------- scaling (workers)
    ws = [k for k in ("w1", "w2", "w4") if k in C]
    if "w1" in C and len(ws) > 1:
        base = C["w1"]
        strong, weak = [], []
        for k in ws:
            c, p = C[k], C[k]["workers"]
            s_peak = c["peak_rps"] / base["peak_rps"]
            s64 = c["per_users"]["64"]["rps_mean"] / base["per_users"]["64"]["rps_mean"]
            # run-to-run bound on S: worst and best pairing of the repeats
            lo = c["per_users"][str(c["peak_users"])]["rps_min"] / base["per_users"][
                str(base["peak_users"])]["rps_max"]
            hi = c["per_users"][str(c["peak_users"])]["rps_max"] / base["per_users"][
                str(base["peak_users"])]["rps_min"]
            strong.append({"config": k, "workers": p, "speedup_peak": s_peak,
                           "speedup_range": [lo, hi], "speedup_at_64": s64,
                           "efficiency_peak": s_peak / p, "efficiency_at_64": s64 / p,
                           "karp_flatt_peak": karp_flatt(s_peak, p),
                           "karp_flatt_at_64": karp_flatt(s64, p),
                           "goodput_peak": max(c["per_users"][str(n)]["goodput_rps"]
                                               for n in STEPS)})
            for upw in (8, 16):  # weak scaling: the same users per worker
                n = upw * p
                if str(n) in c["per_users"]:
                    weak.append({"config": k, "workers": p, "users_per_worker": upw, "users": n,
                                 "rps": c["per_users"][str(n)]["rps_mean"],
                                 "p95_ms": c["per_users"][str(n)]["p95_mean_ms"],
                                 "weak_efficiency": c["per_users"][str(n)]["rps_mean"]
                                 / (p * base["per_users"][str(upw)]["rps_mean"])})
        # Amdahl: least-squares serial fraction f for S(p) = 1 / (f + (1 - f) / p)
        ps = np.array([r["workers"] for r in strong], float)
        sp = np.array([r["speedup_peak"] for r in strong], float)
        grid = np.linspace(0, 1, 10001)
        err_f = [((1 / (f + (1 - f) / ps) - sp) ** 2).sum() for f in grid]
        f = float(grid[int(np.argmin(err_f))])
        S["scaling"] = {"strong": strong, "weak": weak, "amdahl_serial_fraction": f,
                        "amdahl_limit": (1 / f) if f > 0 else None}

        fig, ax = plt.subplots(1, 3, figsize=(14, 4))
        pp = np.array([1, 2, 4], float)
        ax[0].plot(pp, pp, "k--", lw=1, label="ideal (linear)")
        xs = np.linspace(1, 4, 50)
        ax[0].plot(xs, 1 / (f + (1 - f) / xs), color="#999", label=f"Amdahl fit, f = {f:.2f}")
        for r in strong:
            k = r["config"]
            ax[0].errorbar(r["workers"], r["speedup_peak"],
                           yerr=[[r["speedup_peak"] - r["speedup_range"][0]],
                                 [r["speedup_range"][1] - r["speedup_peak"]]],
                           fmt=CONF[k][5], color=CONF[k][4], capsize=3, ms=8)
        ax[0].plot([r["workers"] for r in strong], [r["speedup_at_64"] for r in strong], ":",
                   color="#555", marker="x", label="at 64 users")
        ax[0].set(title="Strong scaling: speed-up of peak req/s", xlabel="workers",
                  ylabel="S(p) = X(p) / X(1)", xticks=[1, 2, 4])
        ax[1].bar([str(r["workers"]) for r in strong], [r["efficiency_peak"] for r in strong],
                  color=[CONF[r["config"]][4] for r in strong])
        ax[1].axhline(1, color="k", ls="--", lw=1)
        ax[1].set(title="Parallel efficiency S(p) / p", xlabel="workers", ylim=(0, 1.15))
        kf = [r for r in strong if r["karp_flatt_peak"] is not None]
        ax[2].plot([r["workers"] for r in kf], [r["karp_flatt_peak"] for r in kf], marker="o",
                   color="#264653", label="peak")
        ax[2].plot([r["workers"] for r in kf], [r["karp_flatt_at_64"] for r in kf], marker="x",
                   ls=":", color="#555", label="at 64 users")
        ax[2].set(title="Karp-Flatt serial fraction e(p)", xlabel="workers", xticks=[2, 4],
                  ylim=(min(0, min(r["karp_flatt_at_64"] for r in kf) * 1.3),
                        max(0.5, max(r["karp_flatt_peak"] for r in kf) * 1.3)))
        ax[2].axhline(0, color="k", lw=.8)
        for a_ in ax:
            a_.grid(alpha=.3)
        ax[0].legend(fontsize=8)
        ax[2].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "K2_scaling.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- K1 load curves
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.6))
    for k in ("e5", "w1", "w2", "w4"):
        if k not in C:
            continue
        c = C[k]
        m = np.array([c["per_users"][str(n)]["rps_mean"] for n in STEPS])
        lo = np.array([c["per_users"][str(n)]["rps_min"] for n in STEPS])
        hi = np.array([c["per_users"][str(n)]["rps_max"] for n in STEPS])
        p = np.array([c["per_users"][str(n)]["p95_mean_ms"] for n in STEPS]) / 1000
        lab = f"{CONF[k][0]} (n={c['n']})"
        ax[0].errorbar(x, m, yerr=[m - lo, hi - m], fmt=CONF[k][5], color=CONF[k][4],
                       capsize=3, label=lab)
        if c["usl"]:
            xs = np.linspace(1, 64, 200)
            u = c["usl"]
            ax[0].plot(xs, usl(xs, u["lambda"], u["sigma"], u["kappa"]), color=CONF[k][4],
                       alpha=.5)
        ax[1].plot(x, p, marker=CONF[k][5], color=CONF[k][4], label=lab)
    ax[0].set(title="Mixed load: throughput vs users (lines = USL fit)", xlabel="users",
              ylabel="req/s")
    ax[1].set(title="Mixed load: p95, all routes", xlabel="users", ylabel="s (log)",
              yscale="log")
    for a_ in ax:
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "K1_workers_load.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- K3 CPU and memory
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.2))
    for k in CONF:
        if k not in C or k == "e5":
            continue
        cpu = [C[k]["per_users"][str(n)]["cpu_pct"] for n in STEPS]
        ax[0].plot(x, cpu, marker=CONF[k][5], color=CONF[k][4], label=CONF[k][0])
    for n_cores in (100, 200, 400):
        ax[0].axhline(n_cores, color="#bbb", ls=":", lw=1)
    ax[0].set(title="API CPU, all workers (% of one core)", xlabel="users", ylabel="%")
    ax[0].set_xscale("log", base=2)
    ax[0].set_xticks(STEPS, [str(s) for s in STEPS])
    ax[0].legend(fontsize=8)
    ax[0].grid(alpha=.3)
    keys = [k for k in CONF if k in C and k != "e5"]
    ax[1].bar([CONF[k][0] for k in keys], [C[k]["rss_max_mb"] for k in keys],
              color=[CONF[k][4] for k in keys])
    ax[1].axhline(B1_MB, color="#555", ls="--", lw=1, label="Azure B1 1.75 GB")
    ax[1].set(title="Peak resident memory, all API processes", ylabel="MB")
    ax[1].tick_params(axis="x", labelsize=7, rotation=15)
    ax[1].legend(fontsize=8)
    ax[1].grid(axis="y", alpha=.3)
    fig.tight_layout()
    fig.savefig(out / "figures" / "K3_cpu_memory.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------- K4 threads 40 vs 15
    if "w1" in C and "t15" in C:
        fig, ax = plt.subplots(1, 3, figsize=(14, 4))
        for k in ("w1", "t15"):
            c = C[k]
            for j, (key, scale) in enumerate((("p95_mean_ms", 1000), ("err_mean_pct", 1),
                                              ("goodput_rps", 1))):
                ax[j].plot(x, [c["per_users"][str(n)][key] / scale for n in STEPS],
                           marker=CONF[k][5], color=CONF[k][4], label=CONF[k][0])
        ax[0].set(title="p95, all routes", ylabel="s (log)", yscale="log")
        ax[1].set(title="5xx (% of requests)", ylabel="%")
        ax[2].set(title="Goodput (req/s within target)", ylabel="req/s")
        for a_ in ax:
            a_.set(xlabel="users")
            a_.set_xscale("log", base=2)
            a_.set_xticks(STEPS, [str(s) for s in STEPS])
            a_.grid(alpha=.3)
            a_.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "K4_threads.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- K5 E4c release
    if "c15" in C or "c40" in C:
        fig, ax = plt.subplots(1, 3, figsize=(14, 4))
        for k, ls in (("w1", "-"), ("c40", "--"), ("t15", "-"), ("c15", "--")):
            if k not in C:
                continue
            c = C[k]
            for j, (key, scale) in enumerate((("rps_mean", 1), ("p95_mean_ms", 1000),
                                              ("err_mean_pct", 1))):
                ax[j].plot(x, [c["per_users"][str(n)][key] / scale for n in STEPS], ls=ls,
                           marker=CONF[k][5], color=CONF[k][4], label=CONF[k][0])
        ax[0].set(title="Throughput", ylabel="req/s")
        ax[1].set(title="p95, all routes", ylabel="s (log)", yscale="log")
        ax[2].set(title="5xx (% of requests)", ylabel="%")
        for a_ in ax:
            a_.set(xlabel="users")
            a_.set_xscale("log", base=2)
            a_.set_xticks(STEPS, [str(s) for s in STEPS])
            a_.grid(alpha=.3)
            a_.legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(out / "figures" / "K5_release.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- parameters
    S["parameters"] = {}
    if "w1" in C:
        before = C["w1"]["runs"][-1]
        for k in ("w2", "w4", "t15"):
            if k in C:
                after = C[k]["runs"][-1]
                S["parameters"][k] = {"before_run": before, "after_run": after,
                                      "changes": parameter_changes(before, after)}
        for k, ref in (("c15", "t15"), ("c40", "w1")):  # E4c: one change vs its pair
            if k in C and ref in C:
                S["parameters"][k] = {"before_run": C[ref]["runs"][-1],
                                      "after_run": C[k]["runs"][-1], "vs": ref,
                                      "changes": parameter_changes(C[ref]["runs"][-1],
                                                                   C[k]["runs"][-1])}
        if "e5" in C:  # what the merge of main changed between the E5 runs and the E4 control
            S["parameters"]["w1_vs_e5"] = {
                "before_run": C["e5"]["runs"][-1], "after_run": before,
                "changes": parameter_changes(C["e5"]["runs"][-1], before)}
    S["runs_used"] = sorted(r for c in C.values() for r in c["runs"])
    (out / "e4_summary.json").write_text(json.dumps(clean(S), indent=2, default=str))
    print(f"wrote {out / 'e4_summary.json'}; {len(S['runs_used'])} runs used")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
