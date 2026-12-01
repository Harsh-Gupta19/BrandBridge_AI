"""Build the E0 baseline report (figures, tables, summary.json) from hpc/t8/results.csv.

    hpc/t8/.venv/bin/python hpc/t8/report.py --off <run_id> --on <run_id> [--out reports/E0_baseline]

``--off`` / ``--on`` are the mixed runs with MATCHING_V2_ENABLED false / true (rows already in
results.csv, written by analyze.py). Everything is read from results.csv and the runs' meta.json;
nothing is measured here. Latency is the API's own time to first byte (requests.jsonl).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import curve_fit

HERE = Path(__file__).resolve().parent

# Target p95 per route group (ms), from the Topic 8 v3 endpoint catalogue.
TARGET_P95_MS = {
    "health": 20, "auth": 500, "search": 500, "opportunities": 1000, "discover": 300,
    "exclusions": 300, "generate": 1000, "ai": 3000, "deals": 300, "wall": 300,
    "knowledge": 3000, "profile": 300, "polling": 100,
}
STEPS = [1, 2, 4, 8, 16, 32, 64]
COLORS = {"off": "#2a6fb0", "on": "#d1495b"}
LABEL = {"off": "MATCHING_V2 off", "on": "MATCHING_V2 on"}


def load(run_ids: dict[str, str]) -> pd.DataFrame:
    df = pd.read_csv(HERE / "results.csv")
    df = df[df["run_id"].isin(run_ids.values())].copy()
    df["variant_key"] = df["run_id"].map({v: k for k, v in run_ids.items()})
    df = df[df["step"].astype(str).str.match(r"^u\d+$")]
    df["users"] = df["step"].str[1:].astype(int)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df


def metric(df: pd.DataFrame, key: str, group: str, name: str) -> pd.Series:
    sel = df[(df.variant_key == key) & (df.group == group) & (df.route == "*") & (df.metric == name)]
    return sel.groupby("users")["value"].mean().reindex(STEPS)


def usl(n, lam, sigma, kappa):
    return lam * n / (1 + sigma * (n - 1) + kappa * n * (n - 1))


def fit_usl(x: np.ndarray, y: np.ndarray) -> dict | None:
    ok = ~np.isnan(y)
    if ok.sum() < 4:
        return None
    try:
        (lam, sigma, kappa), _ = curve_fit(usl, x[ok], y[ok], p0=[y[ok][0] or 0.3, 0.05, 0.001],
                                           bounds=([0, 0, 0], [np.inf, 1, 1]), maxfev=20000)
    except RuntimeError:
        return None
    n_star = float(np.sqrt((1 - sigma) / kappa)) if kappa > 0 else float("inf")
    pred = usl(x[ok], lam, sigma, kappa)
    ss_res = float(((y[ok] - pred) ** 2).sum())
    ss_tot = float(((y[ok] - y[ok].mean()) ** 2).sum()) or 1.0
    return {"lambda": float(lam), "sigma": float(sigma), "kappa": float(kappa),
            "n_star": n_star, "peak_rps": float(usl(n_star, lam, sigma, kappa)),
            "r2": 1 - ss_res / ss_tot}


def capacity(p95: pd.Series, err: pd.Series, target: float) -> int:
    """Largest user count whose p95 is under target with < 1 % 5xx (0 if none)."""
    best = 0
    for n in STEPS:
        if pd.notna(p95.get(n)) and p95[n] < target and (pd.isna(err.get(n)) or err[n] < 1):
            best = n
    return best


def _clean(v):
    """JSON-safe copy: NaN/inf -> None, numpy scalars -> Python numbers."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, (np.floating, float)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--off", required=True)
    ap.add_argument("--on", required=True)
    ap.add_argument("--out", default="reports/E0_baseline")
    a = ap.parse_args()
    runs = {"off": a.off, "on": a.on}
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    df = load(runs)
    x = np.array(STEPS, dtype=float)
    summary: dict = {"runs": runs, "meta": {}, "aggregate": {}, "usl": {}, "groups": {},
                     "process": {}}
    for k, rid in runs.items():
        meta_path = HERE / "runs" / rid / "meta.json"
        if meta_path.exists():
            summary["meta"][k] = json.loads(meta_path.read_text())

    # ---- F2: throughput vs users with USL fit; aggregate p95 and errors ----------------------
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    for k in runs:
        rps, p95 = metric(df, k, "*", "rps"), metric(df, k, "*", "p95")
        p50, err = metric(df, k, "*", "p50"), metric(df, k, "*", "errors_5xx_pct")
        fit = fit_usl(x, rps.to_numpy())
        summary["usl"][k] = fit
        summary["aggregate"][k] = {
            str(n): {"rps": rps[n], "p50_ms": p50[n], "p95_ms": p95[n], "errors_5xx_pct": err[n]}
            for n in STEPS}
        axes[0].plot(x, rps, "o", color=COLORS[k], label=f"{LABEL[k]} (measured)")
        if fit:
            xs = np.linspace(1, 64, 200)
            axes[0].plot(xs, usl(xs, fit["lambda"], fit["sigma"], fit["kappa"]), "-",
                         color=COLORS[k], alpha=.6,
                         label=f"USL σ={fit['sigma']:.3f} κ={fit['kappa']:.4f} N*={fit['n_star']:.0f}")
        axes[1].plot(x, p95 / 1000, "o-", color=COLORS[k], label=LABEL[k])
        axes[2].plot(x, err, "o-", color=COLORS[k], label=LABEL[k])
    axes[0].set(title="Throughput vs users (all routes)", xlabel="users", ylabel="req/s")
    axes[1].set(title="p95 time to first byte (all routes)", xlabel="users", ylabel="seconds",
                yscale="log")
    axes[2].set(title="5xx errors", xlabel="users", ylabel="% of requests")
    for ax in axes:
        ax.set_xscale("log", base=2)
        ax.set_xticks(STEPS, [str(s) for s in STEPS])
        ax.grid(alpha=.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F2_throughput_usl.png", dpi=140)
    plt.close(fig)

    # ---- F1: p95 vs users per route group, with target ---------------------------------------
    groups = [g for g in TARGET_P95_MS if g != "health"
              and not df[(df.group == g) & (df.metric == "p95")].empty]
    cols = 4
    rows = int(np.ceil(len(groups) / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(16, 3.3 * rows), squeeze=False)
    for ax, g in zip(axes.flat, groups, strict=False):
        summary["groups"][g] = {"target_p95_ms": TARGET_P95_MS[g]}
        for k in runs:
            p95 = metric(df, k, g, "p95")
            err = metric(df, k, g, "errors_5xx_pct")
            if p95.notna().any():
                ax.plot(x, p95, "o-", color=COLORS[k], label=LABEL[k], ms=4)
            info = {"capacity_users": capacity(p95, err, TARGET_P95_MS[g])}
            for n in (1, 8, 32):
                info[f"u{n}"] = {
                    "p50_ms": metric(df, k, g, "p50").get(n), "p95_ms": p95.get(n),
                    "p99_ms": metric(df, k, g, "p99").get(n), "rps": metric(df, k, g, "rps").get(n),
                    "sql_per_request": metric(df, k, g, "sql_per_request").get(n),
                    "sql_ms_per_request": metric(df, k, g, "sql_ms_per_request").get(n),
                    "errors_5xx_pct": err.get(n),
                    "threads_busy_mean": metric(df, k, g, "threads_busy_mean").get(n)}
            summary["groups"][g][k] = info
        ax.axhline(TARGET_P95_MS[g], color="#555", ls="--", lw=1, label="target p95")
        ax.set(title=g, yscale="log", xscale="log")
        ax.set_xticks(STEPS, [str(s) for s in STEPS])
        ax.grid(alpha=.3)
    for ax in list(axes.flat)[len(groups):]:
        ax.axis("off")
    axes[0][0].legend(fontsize=7)
    fig.supxlabel("users")
    fig.supylabel("p95 time to first byte (ms, log)")
    fig.tight_layout()
    fig.savefig(out / "figures" / "F1_p95_by_group.png", dpi=140)
    plt.close(fig)

    # ---- F6: SQL statements per request by group at 8 users ----------------------------------
    fig, ax = plt.subplots(figsize=(11, 4))
    w = .38
    idx = np.arange(len(groups))
    for i, k in enumerate(runs):
        vals = [metric(df, k, g, "sql_per_request").get(8) for g in groups]
        ax.bar(idx + (i - .5) * w, vals, w, color=COLORS[k], label=LABEL[k])
    ax.set_xticks(idx, groups, rotation=30, ha="right")
    ax.set(title="SQL statements per request at 8 users", ylabel="statements / request")
    ax.grid(axis="y", alpha=.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "figures" / "F6_sql_per_request.png", dpi=140)
    plt.close(fig)

    # ---- F7: process CPU, threads busy, RSS ---------------------------------------------------
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for k in runs:
        cpu = metric(df, k, "process", "cpu_pct_mean")
        cpu_max = metric(df, k, "process", "cpu_pct_max")
        rss = metric(df, k, "process", "rss_mb_max")
        busy = metric(df, k, "*", "threads_busy_mean")
        ctx = metric(df, k, "process", "ctx_voluntary_per_s")
        summary["process"][k] = {str(n): {"cpu_pct_mean": cpu[n], "cpu_pct_max": cpu_max[n],
                                          "rss_mb_max": rss[n], "threads_busy_mean": busy[n],
                                          "ctx_voluntary_per_s": ctx[n]} for n in STEPS}
        axes[0].plot(x, cpu, "o-", color=COLORS[k], label=f"{LABEL[k]} mean")
        axes[0].plot(x, cpu_max, "x--", color=COLORS[k], alpha=.6, label=f"{LABEL[k]} max")
        axes[1].plot(x, busy, "o-", color=COLORS[k], label=LABEL[k])
        axes[2].plot(x, rss, "o-", color=COLORS[k], label=LABEL[k])
    axes[0].axhline(100, color="#555", ls="--", lw=1, label="one core")
    axes[0].set(title="API process CPU (% of one core)", ylabel="%")
    axes[1].axhline(40, color="#555", ls="--", lw=1, label="threadpool size")
    axes[1].axhline(15, color="#999", ls=":", lw=1, label="DB pool 5 + overflow 10")
    axes[1].set(title="Worker threads busy (mean)", ylabel="threads")
    axes[2].axhline(1750, color="#555", ls="--", lw=1, label="Azure B1 1.75 GB")
    axes[2].set(title="Peak RSS", ylabel="MB")
    for ax in axes:
        ax.set_xscale("log", base=2)
        ax.set_xticks(STEPS, [str(s) for s in STEPS])
        ax.set_xlabel("users")
        ax.grid(alpha=.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F7_process.png", dpi=140)
    plt.close(fig)

    (out / "summary.json").write_text(json.dumps(_clean(summary), indent=1, allow_nan=False))
    print(f"wrote {out}/summary.json and {len(list((out / 'figures').glob('*.png')))} figures")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
