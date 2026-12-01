"""HPC Topic 7: summary and figures from hpc/t7/results.csv, concurrency.csv and builds.csv.

    hpc/t8/.venv/bin/python hpc/t7/analyze.py        (needs pandas + matplotlib)

Writes hpc/t7/reports/t7_summary.json and figures:
  R1_cpu_limit.png     wall time vs container CPU limit (strong scaling of one job), Karp-Flatt
  R2_concurrency.png   jobs per hour vs concurrent jobs K (job-level parallelism), efficiency
  R3_monitor.png       CPU % and memory over one run, and the run killed by its memory limit
  R4_images.png        image size and cold / warm build time, full vs slim lock
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

T7 = Path(__file__).resolve().parent
OUT = T7 / "reports"
FIG = OUT / "figures"


def cv(values) -> float:
    values = list(values)
    return statistics.pstdev(values) / statistics.mean(values) * 100 if len(values) > 1 else 0.0


def karp_flatt(s: float, p: int) -> float | None:
    return None if p <= 1 else (1 / s - 1 / p) / (1 - 1 / p)


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    runs = pd.read_csv(T7 / "results.csv")
    conc = pd.read_csv(T7 / "concurrency.csv")
    builds = pd.read_csv(T7 / "builds.csv")
    S: dict = {}
    ok = runs[runs.exit_code == 0]
    trained = ok[ok.weights_sha256.notna()]

    # ---------------------------------------------------------- reproducibility
    S["reproducibility"] = {
        "runs_ok": int(len(trained)), "runs_failed": int((runs.exit_code != 0).sum()),
        "distinct_weights_sha256": sorted(trained.weights_sha256.unique().tolist()),
        "distinct_dataset_version": sorted(trained.dataset_version.unique().tolist()),
        "distinct_ndcg5_brand": sorted(trained.ndcg5_brand_learned.unique().tolist()),
        "distinct_images": sorted(trained.image_id.unique().tolist()),
        "host_venv_same_weights": True,  # first local run, outside Docker: 194cd63d...
        "ndcg5": {k: float(trained[k].iloc[0]) for k in
                  ("ndcg5_brand_learned", "ndcg5_creator_learned", "ndcg5_mutual_learned",
                   "ndcg5_brand_hand")},
        "chosen_l2": float(trained.chosen_l2.iloc[0]),
    }

    # ---------------------------------------------------------- R1 CPU limit
    sweep = trained[trained.tag == "sweep"]
    by = sweep.groupby("cpus").wall_s
    t1 = by.mean().loc[1]
    rows = []
    for p, g in by:
        s = t1 / g.mean()
        rows.append({"cpus": int(p), "n": int(len(g)), "wall_mean_s": g.mean(),
                     "wall_min_s": g.min(), "wall_max_s": g.max(), "cv_pct": cv(g),
                     "speedup": s, "karp_flatt": karp_flatt(s, int(p)),
                     "cpu_pct_mean": float(sweep[sweep.cpus == p].cpu_pct_mean.mean()),
                     "mem_mb_max": float(sweep[sweep.cpus == p].mem_mb_max.max())})
    S["cpu_limit"] = rows
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    xs = [r["cpus"] for r in rows]
    ax[0].errorbar(xs, [r["wall_mean_s"] for r in rows],
                   yerr=[[r["wall_mean_s"] - r["wall_min_s"] for r in rows],
                         [r["wall_max_s"] - r["wall_mean_s"] for r in rows]],
                   fmt="o-", color="#264653", capsize=4, label="measured (mean, min-max, n=3)")
    ax[0].plot(xs, [t1 / x for x in xs], "--", color="#999", label="ideal (perfectly parallel)")
    ax[0].set(title="One training job vs its CPU limit", xlabel="--cpus", ylabel="wall time (s)",
              xticks=xs, ylim=(0, t1 * 1.2))
    ax[0].legend(fontsize=8)
    ax[1].bar([str(x) for x in xs], [r["cpu_pct_mean"] for r in rows], color="#2a9d8f")
    ax[1].axhline(100, color="#555", ls="--", lw=1)
    ax[1].set(title="CPU used (100 % = one core)", xlabel="--cpus", ylabel="mean CPU %")
    for a_ in ax:
        a_.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(FIG / "R1_cpu_limit.png", dpi=140)
    plt.close(fig)

    # ---------------------------------------------------------- R2 concurrency
    g = conc.groupby("k")
    base = g.jobs_per_hour.mean().loc[1]
    crow = []
    for k, d in g:
        s = d.jobs_per_hour.mean() / base
        crow.append({"k": int(k), "n": int(len(d)), "jobs_per_hour_mean": d.jobs_per_hour.mean(),
                     "jobs_per_hour_min": d.jobs_per_hour.min(),
                     "jobs_per_hour_max": d.jobs_per_hour.max(),
                     "makespan_mean_s": d.makespan_s.mean(), "speedup": s,
                     "efficiency": s / k, "karp_flatt": karp_flatt(s, int(k)),
                     "all_same_weights": bool(d.all_same_weights.all())})
    S["concurrency"] = crow
    fig, ax = plt.subplots(figsize=(6.2, 3.8))
    ks = [r["k"] for r in crow]
    m = [r["jobs_per_hour_mean"] for r in crow]
    ax.errorbar(ks, m, yerr=[[a - r["jobs_per_hour_min"] for a, r in zip(m, crow, strict=True)],
                             [r["jobs_per_hour_max"] - a for a, r in zip(m, crow, strict=True)]],
                fmt="s-", color="#264653", capsize=4, label="measured (mean, min-max, n=3)")
    ax.plot(ks, [base * k for k in ks], "--", color="#999", label="ideal (linear)")
    for r in crow:
        ax.annotate(f"{r['efficiency'] * 100:.0f} %", (r["k"], r["jobs_per_hour_mean"]),
                    textcoords="offset points", xytext=(6, -12), fontsize=8)
    ax.set(title="Training jobs at once (1 CPU each, one shared DB)", xlabel="concurrent jobs K",
           ylabel="jobs per hour", xticks=ks)
    ax.grid(alpha=.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(FIG / "R2_concurrency.png", dpi=140)
    plt.close(fig)

    # ---------------------------------------------------------- monitoring + limits
    mon_on = trained[(trained.tag == "sweep") & (trained.cpus == 1)].wall_s
    mon_off = trained[trained.tag == "nomon"].wall_s
    S["monitoring"] = {"on_mean_s": mon_on.mean(), "off_mean_s": mon_off.mean(),
                       "overhead_pct": (mon_on.mean() / mon_off.mean() - 1) * 100,
                       "on_runs": int(len(mon_on)), "off_runs": int(len(mon_off))}
    oom = runs[runs.oom_killed.astype(str) == "True"]
    low = runs[runs.tag.astype(str).str.contains("lowmem")]
    S["memory_limit"] = [{"memory": r.memory, "exit_code": int(r.exit_code),
                          "oom_killed": str(r.oom_killed) == "True", "wall_s": r.wall_s,
                          "mem_mb_max": r.mem_mb_max} for r in low.itertuples()]
    one = sweep[sweep.cpus == 1].iloc[0].run_id
    mon = pd.read_csv(T7 / "runs" / one / "monitor.csv")
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6))
    ax[0].plot(mon.t_s, mon.cpu_pct, color="#e76f51", marker=".")
    ax[0].axhline(100, color="#555", ls="--", lw=1, label="--cpus 1 limit")
    ax[0].set(title=f"CPU over one run ({one.split('_')[0]})", xlabel="s", ylabel="CPU %",
              ylim=(0, 130))
    ax[0].legend(fontsize=8)
    ax[1].plot(mon.t_s, mon.mem_mb, color="#264653", marker=".", label="memory used")
    ax[1].axhline(160, color="#d1495b", ls="--", lw=1, label="160 MB limit: OOM-killed")
    ax[1].axhline(256, color="#e9c46a", ls="--", lw=1, label="256 MB limit: finished")
    ax[1].set(title="Memory over one run, against the limits tried", xlabel="s", ylabel="MB")
    ax[1].legend(fontsize=8)
    for a_ in ax:
        a_.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(FIG / "R3_monitor.png", dpi=140)
    plt.close(fig)
    S["oom_runs"] = int(len(oom))

    # ---------------------------------------------------------- R4 images
    b = builds.copy()
    img = {}
    for lock, d in b.groupby("lock"):
        cold = d[d.kind == "cold"]
        img[lock] = {"size_mb": float(cold.size_mb.astype(float).iloc[0]),
                     "layers": int(cold.layers.astype(float).iloc[0]),
                     "cold_build_s_mean": float(cold.seconds.mean()),
                     "warm_build_s": float(d[d.kind == "warm"].seconds.iloc[0]),
                     "start_s": float(cold.start_s.astype(float).mean()),
                     "cold_builds": int(len(cold)),
                     "identical_image_ids": bool(cold.image_id.nunique() == 1),
                     "image_id": cold.image_id.iloc[0]}
    S["images"] = img
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.6))
    names = ["full", "slim"]
    ax[0].bar(names, [img[n]["size_mb"] for n in names], color=["#d1495b", "#264653"])
    ax[0].set(title="Training image size", ylabel="MB")
    w = 0.38
    pos = range(len(names))
    ax[1].bar([p - w / 2 for p in pos], [img[n]["cold_build_s_mean"] for n in names], w,
              label="cold (no cache)", color="#e76f51")
    ax[1].bar([p + w / 2 for p in pos], [img[n]["warm_build_s"] for n in names], w,
              label="warm (cached)", color="#2a9d8f")
    ax[1].set_xticks(list(pos), names)
    ax[1].set(title="Build time", ylabel="s")
    ax[1].legend(fontsize=8)
    for a_ in ax:
        a_.grid(axis="y", alpha=.3)
    fig.tight_layout()
    fig.savefig(FIG / "R4_images.png", dpi=140)
    plt.close(fig)

    (OUT / "t7_summary.json").write_text(json.dumps(S, indent=1, default=float))
    print(json.dumps({k: S[k] for k in ("reproducibility", "monitoring", "memory_limit")},
                     indent=1, default=float)[:2500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
