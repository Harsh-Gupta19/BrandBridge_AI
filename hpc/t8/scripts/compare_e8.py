"""E8 (E03 recovery suggestions in one score_campaign call per campaign, PERF_EXCL_ONCE) and the
final before/after of Topic 8 on the same code.

    hpc/t8/.venv/bin/python hpc/t8/scripts/compare_e8.py [--out reports/E8]

Reads only valid runs, results.csv, requests.jsonl and parameters.json, plus the probe files
reports/E8/probe_{before,after}.json (scripts/probe_exclusions.py). Writes <out>/e8_summary.json and
figures:
  L1_exclusions_ramp.png  exclusions-only ramp, suggestion cache off: p95 and req/s, E8 off vs on
  L2_suggestion_time.png  one cold suggestion computation: where the time goes, off vs on (probe)
  L3_mixed.png            mixed load, 3 repeats: none / everything before E8 / everything + E8
  L4_groups.png           p95 per route group at 8 and 32 users: none vs everything + E8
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
from compare_e1e2 import (STEPS, clean, goodput, parameter_changes, pick,  # noqa: E402
                          series, valid_runs)
from compare_e5 import time_share  # noqa: E402

from report import TARGET_P95_MS, fit_usl, usl  # noqa: E402

# key: (experiment, variant prefix, label, colour, marker)
MIX = {"none": ("E8", "none_", "No Topic 8 change (same code)", "#7a7a7a", "o"),
       "c40": ("E4", "c40_", "E1 + E2 + E5 + E4c (before E8)", "#d1495b", "D"),
       "all": ("E8", "all_", "E1 + E2 + E5 + E4c + E8", "#264653", "s")}
RAMP = {"x0": ("PERF_EXCL_ONCE off", "#d1495b", "D"), "x1": ("PERF_EXCL_ONCE on (E8)", "#264653", "s")}
# Azure App Service B1 Linux (1 vCPU, 1.75 GB), East US pay-as-you-go: about $13.14 a month /
# 730 h (Microsoft Q&A and third-party listings, Dec 2026; region-dependent).
B1_USD_PER_HOUR = 0.018


def profile_parts(path: Path) -> dict[str, float]:
    """Cumulative seconds of the named functions in a probe's cProfile text."""
    want = {"creator_facts": "creator_facts", "pool_for": "pool_for", "score": "pair_engine.py",
            "sleep": "time.sleep", "campaign_inputs": "campaign_inputs",
            "score_campaign": "(score_campaign)", "total": "(recovery_suggestions)"}
    out: dict[str, float] = {}
    for line in path.read_text().splitlines():
        m = re.match(r"\s*([\d/]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(.*)", line)
        if not m:
            continue
        name = m[6]
        for key, frag in want.items():
            if key in out:
                continue
            if key == "score" and not name.endswith("(score)"):
                continue
            if frag in name:
                out[key] = float(m[4])
    return out


def mixed_block(df, R, ids):
    x = np.array(STEPS, float)
    rps = np.array([series(df, r, "*", "rps").to_numpy() for r in ids])
    p95 = np.array([series(df, r, "*", "p95").to_numpy() for r in ids])
    p99 = np.array([series(df, r, "*", "p99").to_numpy() for r in ids])
    err = np.array([series(df, r, "*", "errors_5xx_pct").to_numpy() for r in ids])
    m_rps, m_p95 = np.nanmean(rps, 0), np.nanmean(p95, 0)
    gp = [goodput(HERE / "runs" / r, R[r]) for r in ids]
    good = {str(n): {k: float(np.mean([g[n][k] for g in gp if g.get(n) and g[n][k] is not None]))
                     for k in ("rps", "goodput_rps", "good_pct", "p99_ms")} for n in STEPS}
    return {
        "runs": ids, "n": len(ids), "usl": fit_usl(x, m_rps), "goodput": good,
        "peak_rps": float(np.nanmax(m_rps)), "peak_users": STEPS[int(np.nanargmax(m_rps))],
        "peak_goodput": max(v["goodput_rps"] for v in good.values()),
        "per_users": {str(n): {"rps_mean": m_rps[i], "rps_min": np.nanmin(rps[:, i]),
                               "rps_max": np.nanmax(rps[:, i]), "p95_mean_ms": m_p95[i],
                               "p95_min_ms": np.nanmin(p95[:, i]),
                               "p95_max_ms": np.nanmax(p95[:, i]),
                               "p99_mean_ms": np.nanmean(p99[:, i]),
                               "err_mean_pct": np.nanmean(err[:, i])}
                      for i, n in enumerate(STEPS)},
    }, rps, p95


def style(ax):
    for a_ in ax:
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.set(xlabel="users")
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/E8")
    a = ap.parse_args()
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    R = valid_runs()
    df = pd.read_csv(HERE / "results.csv", low_memory=False)
    df = df[df.run_id.isin(R) & df.step.astype(str).str.match(r"^u\d+$")].copy()
    df["users"] = df.step.str[1:].astype(int)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    x = np.array(STEPS, float)
    S: dict = {}

    # ------------------------------------------------------------- gate + L2 (probe)
    pb, pa = out / "probe_before.json", out / "probe_after.json"
    if pb.exists() and pa.exists():
        b, f = json.loads(pb.read_text()), json.loads(pa.read_text())
        sb = json.loads(pb.with_suffix(".suggestions.json").read_text())
        sa = json.loads(pa.with_suffix(".suggestions.json").read_text())
        same = sum(1 for k in sb if sb[k] == sa.get(k))
        S["gate"] = {"campaigns": len(sb), "identical": same, "passed": same == len(sb),
                     "with_suggestions": b["with_suggestions"],
                     "suggestions": sum(len(v) for v in sb.values()),
                     "ms_median_before": b["ms_median"], "ms_median_after": f["ms_median"],
                     "ms_p95_before": b["ms_p95_over_campaigns"],
                     "ms_p95_after": f["ms_p95_over_campaigns"],
                     "statements_before": b["statements_mean"],
                     "statements_after": f["statements_mean"],
                     "calls_before": b["score_campaign_calls_total"],
                     "calls_after": f["score_campaign_calls_total"],
                     "db_delay_ms": b["db_delay_ms"]}
        parts = {k: profile_parts(p.with_suffix(".profile.txt")) for k, p in
                 (("before", pb), ("after", pa))}
        n = len(sb)
        S["probe_parts_s_per_campaign"] = {k: {kk: vv / n for kk, vv in v.items()}
                                           for k, v in parts.items()}
        P = S["probe_parts_s_per_campaign"]
        comps = (("total", "whole computation"), ("score_campaign", "score_campaign calls"),
                 ("creator_facts", "creator facts"), ("pool_for", "pool percentiles"),
                 ("score", "pair scoring"), ("sleep", "30 ms round trips"))
        fig, axb = plt.subplots(figsize=(9, 3.6))
        pos = np.arange(len(comps))[::-1]
        for i, (k, lab, col) in enumerate((("before", "PERF_EXCL_ONCE off", "#d1495b"),
                                           ("after", "PERF_EXCL_ONCE on (E8)", "#264653"))):
            axb.barh(pos + (0.2 if i == 0 else -0.2), [P[k].get(c, 0.0) for c, _ in comps],
                     0.4, color=col, label=lab)
        axb.set_yticks(pos, [lab for _, lab in comps], fontsize=8)
        axb.set(title="One cold suggestion computation (s per campaign; cProfile, parts overlap)",
                xlabel="s")
        axb.grid(axis="x", alpha=.3)
        axb.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "L2_suggestion_time.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- L1 exclusions ramp
    S["ramp"] = {}
    target = TARGET_P95_MS["exclusions"]
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    for key, (name, col, mk) in RAMP.items():
        ids = sorted(pick(R, "E8", "ramp", "true", tags="exclusions", variant=key + "_"))
        if not ids:
            continue
        p95 = np.array([series(df, r, "exclusions", "p95").to_numpy() for r in ids])
        p50 = np.array([series(df, r, "exclusions", "p50").to_numpy() for r in ids])
        rps = np.array([series(df, r, "exclusions", "rps").to_numpy() for r in ids])
        sql = np.array([series(df, r, "exclusions", "sql_per_request").to_numpy() for r in ids])
        err = np.array([series(df, r, "exclusions", "errors_5xx_pct").to_numpy() for r in ids])
        m95, mr = np.nanmean(p95, 0), np.nanmean(rps, 0)
        S["ramp"][key] = {"runs": ids, "n": len(ids),
                          "peak_rps": float(np.nanmax(mr)), "peak_users": STEPS[int(np.nanargmax(mr))],
                          "per_users": {str(n): {
                              "p50_mean_ms": np.nanmean(p50[:, i]), "p95_mean_ms": m95[i],
                              "p95_min_ms": np.nanmin(p95[:, i]), "p95_max_ms": np.nanmax(p95[:, i]),
                              "rps_mean": mr[i], "rps_min": np.nanmin(rps[:, i]),
                              "rps_max": np.nanmax(rps[:, i]), "sql_per_request": np.nanmean(sql[:, i]),
                              "err_mean_pct": np.nanmean(err[:, i])} for i, n in enumerate(STEPS)}}
        lab = f"{name} (n={len(ids)})"
        ax[0].errorbar(x, m95 / 1000, yerr=[(m95 - np.nanmin(p95, 0)) / 1000,
                                            (np.nanmax(p95, 0) - m95) / 1000],
                       fmt=mk, ls="-", color=col, capsize=3, label=lab)
        ax[1].errorbar(x, mr, yerr=[mr - np.nanmin(rps, 0), np.nanmax(rps, 0) - mr],
                       fmt=mk, ls="-", color=col, capsize=3, label=lab)
    ax[0].axhline(target / 1000, color="#555", ls="--", lw=1, label=f"target {target} ms")
    ax[0].set(title="Exclusions ramp, suggestion cache off: p95",
              ylabel="s (log)", yscale="log")
    ax[1].set(title="Exclusions ramp, suggestion cache off: throughput",
              ylabel="req/s")
    style(ax)
    fig.tight_layout()
    fig.savefig(out / "figures" / "L1_exclusions_ramp.png", dpi=140)
    plt.close(fig)
    if {"x0", "x1"} <= set(S["ramp"]):
        r0, r1 = S["ramp"]["x0"]["per_users"], S["ramp"]["x1"]["per_users"]
        S["ramp_ratio"] = {n: {"p95": r0[n]["p95_mean_ms"] / r1[n]["p95_mean_ms"],
                               "p50": r0[n]["p50_mean_ms"] / r1[n]["p50_mean_ms"],
                               "rps": r1[n]["rps_mean"] / r0[n]["rps_mean"],
                               "beats_spread_p95": bool(r1[n]["p95_max_ms"] < r0[n]["p95_min_ms"])}
                           for n in r0}
        S["ramp_ratio"]["peak_rps"] = S["ramp"]["x1"]["peak_rps"] / S["ramp"]["x0"]["peak_rps"]

    # ------------------------------------------------------------- L3 mixed
    S["mixed"] = {}
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.6))
    for key, (exp, var, name, col, mk) in MIX.items():
        ids = sorted(pick(R, exp, "mixed", "true", variant=var))
        if not ids:
            continue
        block, rps, p95 = mixed_block(df, R, ids)
        block["exclusions_time_share"] = {str(n): float(np.mean(
            [s for s in (time_share(HERE / "runs" / r, R[r], n, "exclusions") for r in ids)
             if s is not None] or [np.nan])) for n in (8, 32, 64)}
        ex95 = [series(df, r, "exclusions", "p95") for r in ids]
        block["exclusions_p95_ms"] = {str(n): float(np.nanmean([s.get(n) for s in ex95]))
                                      for n in STEPS}
        cpu = df[df.run_id.isin(ids) & (df.group == "process") & (df.metric == "cpu_pct_mean")]
        block["cpu_pct"] = cpu.groupby("users").value.mean().to_dict()
        S["mixed"][key] = block
        m_rps, m_p95 = np.nanmean(rps, 0), np.nanmean(p95, 0)
        lab = f"{name} (n={len(ids)})"
        ax[0].errorbar(x, m_rps, yerr=[m_rps - np.nanmin(rps, 0), np.nanmax(rps, 0) - m_rps],
                       fmt=mk, color=col, capsize=3, label=lab)
        fit = block["usl"]
        if fit:
            xs = np.linspace(1, 64, 200)
            ax[0].plot(xs, usl(xs, fit["lambda"], fit["sigma"], fit["kappa"]), color=col, alpha=.6)
        ax[1].errorbar(x, m_p95 / 1000, yerr=[(m_p95 - np.nanmin(p95, 0)) / 1000,
                                              (np.nanmax(p95, 0) - m_p95) / 1000],
                       fmt=mk, ls="-", color=col, capsize=3, label=lab)
    ax[0].set(title="Mixed load, MATCHING_V2 on: throughput (mean, min-max; lines = USL)",
              ylabel="req/s")
    ax[1].set(title="Mixed load, MATCHING_V2 on: p95, all routes", ylabel="s (log)",
              yscale="log")
    style(ax)
    fig.tight_layout()
    fig.savefig(out / "figures" / "L3_mixed.png", dpi=140)
    plt.close(fig)

    # Amdahl for E8 inside the mix: exclusions' share of request time before E8 and the
    # speed-up of its own requests on the ramp bound what the whole mix can gain.
    if "c40" in S["mixed"] and "ramp_ratio" in S:
        p = S["mixed"]["c40"]["exclusions_time_share"]["8"]
        s_local = S["ramp_ratio"]["8"]["p95"]
        S["amdahl"] = {"p_time_share_u8": p, "s_exclusions_ramp_u8": s_local,
                       "bound_infinite": 1 / (1 - p) if p < 1 else None,
                       "bound_measured_s": 1 / ((1 - p) + p / s_local) if s_local else None}

    # final before/after and cost per million requests at the goodput peak on B1
    if {"none", "all"} <= set(S["mixed"]):
        n0, n1 = S["mixed"]["none"], S["mixed"]["all"]
        S["final"] = {
            "peak_rps_ratio": n1["peak_rps"] / n0["peak_rps"],
            "peak_goodput_ratio": n1["peak_goodput"] / n0["peak_goodput"]
            if n0["peak_goodput"] else None,
            "per_users": {str(n): {
                "rps_ratio": n1["per_users"][str(n)]["rps_mean"] / n0["per_users"][str(n)]["rps_mean"],
                "p95_ratio": n0["per_users"][str(n)]["p95_mean_ms"] / n1["per_users"][str(n)]["p95_mean_ms"],
                "beats_spread_rps": bool(n1["per_users"][str(n)]["rps_min"] > n0["per_users"][str(n)]["rps_max"])}
                for n in STEPS},
            "cost_per_million_usd": {k: (B1_USD_PER_HOUR / (S["mixed"][k]["peak_goodput"] * 3600)
                                         * 1e6) if S["mixed"][k]["peak_goodput"] else None
                                     for k in S["mixed"]},
            "b1_usd_per_hour": B1_USD_PER_HOUR}

    # ------------------------------------------------------------- L4 groups
    S["groups"] = {}
    groups = [g for g in TARGET_P95_MS if g not in ("health", "other")]
    for key in ("none", "all"):
        ids = S["mixed"].get(key, {}).get("runs", [])
        for g in groups:
            for n in (8, 32):
                vals = [v for v in (series(df, r, g, "p95").get(n) for r in ids) if pd.notna(v)]
                if vals:
                    S["groups"].setdefault(g, {}).setdefault(key, {})[f"u{n}"] = {
                        "p95_ms": float(np.mean(vals)), "p95_min_ms": float(min(vals)),
                        "p95_max_ms": float(max(vals))}
    shown = [g for g in groups if {"none", "all"} <= set(S["groups"].get(g, {}))]
    if shown:
        fig, axg = plt.subplots(1, 2, figsize=(13, 4.4), sharey=True)
        w = 0.38
        for k, n in enumerate((8, 32)):
            pos = np.arange(len(shown))
            for i, key in enumerate(("none", "all")):
                vals = [S["groups"][g][key].get(f"u{n}", {}).get("p95_ms", np.nan) / 1000
                        for g in shown]
                axg[k].bar(pos + (i - .5) * w, vals, w, color=MIX[key][3], label=MIX[key][2])
            axg[k].scatter(pos, [TARGET_P95_MS[g] / 1000 for g in shown], marker="_", s=300,
                           color="black", label="target p95", zorder=3)
            axg[k].set_xticks(pos, shown, rotation=30, fontsize=8)
            axg[k].set(title=f"p95 by route group at {n} users (mean of 3)", yscale="log")
            axg[k].grid(axis="y", alpha=.3)
        axg[0].set_ylabel("s (log)")
        axg[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out / "figures" / "L4_groups.png", dpi=140)
        plt.close(fig)

    # ------------------------------------------------------------- parameters
    S["parameters"] = {}
    for name, (ka, kb) in {"ramp_x1_vs_x0": ("x0", "x1"), "mixed_all_vs_c40": ("c40", "all"),
                           "mixed_all_vs_none": ("none", "all")}.items():
        src = S["ramp"] if name.startswith("ramp") else S["mixed"]
        if ka in src and kb in src:
            before, after = src[ka]["runs"][-1], src[kb]["runs"][-1]
            S["parameters"][name] = {"before_run": before, "after_run": after,
                                     "changes": parameter_changes(before, after)}
    S["runs_used"] = sorted({r for blk in (*S["ramp"].values(), *S["mixed"].values())
                             for r in blk["runs"]})
    (out / "e8_summary.json").write_text(json.dumps(clean(S), indent=2, default=str))
    print(f"wrote {out / 'e8_summary.json'}; {len(S['runs_used'])} runs used")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
