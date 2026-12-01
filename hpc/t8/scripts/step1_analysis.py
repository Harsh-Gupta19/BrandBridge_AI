"""Step 1 analysis: repeats, ramps, soak and profiling evidence -> figures + step1_summary.json.

    hpc/t8/.venv/bin/python hpc/t8/scripts/step1_analysis.py [--out reports/E0_baseline]

Reads only valid runs (scripts/check_run.py) from hpc/t8/runs/ and their rows in results.csv,
plus each run's process.csv, requests.jsonl, profiles/ and pg_stat_statements.csv /
auto_explain.log. Figures:
  F2b_repeats.png       throughput and p95 vs users, mean of r1-r3 with min-max bars
  F8_ramps.png          single-route ramps: p95 and req/s vs users, flag off/on
  F9_soak.png           20-min soak: RSS, CPU and p95 per minute, flag off/on
  F10_cpu_profile.png   yappi CPU: top app functions (share of profiled CPU)
  F11_wall_breakdown.png  yappi wall: where request time goes
  F12_sql_top.png       pg_stat_statements: top statements by total time
"""

from __future__ import annotations

import argparse
import collections
import csv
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

from report import TARGET_P95_MS, fit_usl, usl

STEPS = [1, 2, 4, 8, 16, 32, 64]
COL = {"false": "#2a6fb0", "true": "#d1495b"}
LAB = {"false": "MATCHING_V2 off", "true": "MATCHING_V2 on"}
RAMP_GROUP = {"search": ("search", "*"), "opportunities": ("opportunities", "*"),
              "refresh": ("opportunities", "/creators/me/opportunities/refresh"),
              "auth": ("auth", "*"), "exclusions": ("exclusions", "*"),
              "generate": ("generate", "*")}
RAMP_TARGET = {"refresh": 3000}


def runs() -> dict[str, dict]:
    out = {}
    for d in sorted((HERE / "runs").glob("2026*")):
        ok, _ = check(d)
        if ok:
            meta = json.loads((d / "meta.json").read_text())
            if meta.get("experiment") == "E0":  # baseline only; E1/E2: scripts/compare_e1e2.py
                out[d.name] = meta
    return out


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


def series(df, run_id, group, route, metric):
    s = df[(df.run_id == run_id) & (df.group == group) & (df.route == route)
           & (df.metric == metric)]
    return s.groupby("users")["value"].mean().reindex(STEPS)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/E0_baseline")
    a = ap.parse_args()
    out = HERE / a.out
    (out / "figures").mkdir(parents=True, exist_ok=True)
    R = runs()
    df = pd.read_csv(HERE / "results.csv")
    df = df[df.run_id.isin(R) & df.step.astype(str).str.match(r"^u\d+$")].copy()
    df["users"] = df.step.str[1:].astype(int)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    S: dict = {"valid_runs": sorted(R)}

    # ------------------------------------------------------------------ repeats (mixed r1-r3)
    mixed = {v: sorted(r for r, m in R.items() if m["shape"] == "mixed"
                       and m["flags"].get("MATCHING_V2_ENABLED") == v) for v in ("false", "true")}
    S["repeats"] = {}
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.3))
    x = np.array(STEPS, float)
    for v, ids in mixed.items():
        rps = np.array([series(df, r, "*", "*", "rps").to_numpy() for r in ids])
        p95 = np.array([series(df, r, "*", "*", "p95").to_numpy() for r in ids])
        err = np.array([series(df, r, "*", "*", "errors_5xx_pct").to_numpy() for r in ids])
        m_rps, m_p95 = np.nanmean(rps, 0), np.nanmean(p95, 0)
        fit = fit_usl(x, m_rps)
        cv = np.nanstd(rps, 0) / np.where(m_rps > 0, m_rps, np.nan)
        S["repeats"][v] = {
            "runs": ids, "n": len(ids), "usl": fit,
            "per_users": {str(n): {
                "rps_mean": m_rps[i], "rps_min": np.nanmin(rps[:, i]), "rps_max": np.nanmax(rps[:, i]),
                "p95_mean_ms": m_p95[i], "p95_min_ms": np.nanmin(p95[:, i]),
                "p95_max_ms": np.nanmax(p95[:, i]), "err_mean_pct": np.nanmean(err[:, i]),
                "rps_cv": cv[i]} for i, n in enumerate(STEPS)},
            "rps_cv_median": float(np.nanmedian(cv)),
        }
        ax[0].errorbar(x, m_rps, yerr=[m_rps - np.nanmin(rps, 0), np.nanmax(rps, 0) - m_rps],
                       fmt="o", color=COL[v], capsize=3, label=f"{LAB[v]} (mean, min-max, n={len(ids)})")
        if fit:
            xs = np.linspace(1, 64, 200)
            ax[0].plot(xs, usl(xs, fit["lambda"], fit["sigma"], fit["kappa"]), color=COL[v],
                       alpha=.55, label=f"USL N*={fit['n_star']:.0f}, peak {fit['peak_rps']:.1f}")
        ax[1].errorbar(x, m_p95 / 1000, yerr=[(m_p95 - np.nanmin(p95, 0)) / 1000,
                                              (np.nanmax(p95, 0) - m_p95) / 1000],
                       fmt="o-", color=COL[v], capsize=3, label=LAB[v])
    ax[0].set(title="Throughput vs users, 3 repeats", xlabel="users", ylabel="req/s")
    ax[1].set(title="p95 time to first byte, 3 repeats", xlabel="users", ylabel="s",
              yscale="log")
    for a_ in ax:
        a_.set_xscale("log", base=2)
        a_.set_xticks(STEPS, [str(s) for s in STEPS])
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F2b_repeats.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------------ ramps
    S["ramps"] = {}
    tags = list(RAMP_GROUP)
    fig, axes = plt.subplots(2, len(tags), figsize=(3.2 * len(tags), 6.4), squeeze=False)
    for j, tag in enumerate(tags):
        group, route = RAMP_GROUP[tag]
        target = RAMP_TARGET.get(tag, TARGET_P95_MS[group])
        S["ramps"][tag] = {"target_p95_ms": target}
        for v in ("false", "true"):
            ids = [r for r, m in R.items() if m["shape"] == "ramp" and m.get("tags") == tag
                   and m["flags"].get("MATCHING_V2_ENABLED") == v]
            if not ids:
                continue
            rid = ids[-1]
            p95 = series(df, rid, group, route, "p95")
            rps = series(df, rid, group, route, "rps")
            err = series(df, rid, group, route, "errors_5xx_pct")
            st = collections.Counter()
            f = HERE / "runs" / rid / "requests.jsonl"
            for line in f.open():
                try:
                    q = json.loads(line)
                except ValueError:
                    continue
                if (route == "*" and q.get("route", "").startswith(
                        {"search": "/search", "opportunities": "/creators/me/opportunities",
                         "auth": "/auth", "exclusions": "/campaigns/{campaign_id}/exclusions",
                         "generate": "/campaigns/{campaign_id}/recommendations/generate"}[tag])) \
                        or q.get("route") == route:
                    st[f"{str(q.get('status'))[0]}xx"] += 1
            cap = max([n for n in STEPS if pd.notna(p95.get(n)) and p95[n] < target
                       and (pd.isna(err.get(n)) or err[n] < 1)], default=0)
            S["ramps"][tag][v] = {"run": rid, "capacity_users": cap,
                                  "peak_rps": float(np.nanmax(rps.to_numpy())) if rps.notna().any() else None,
                                  "peak_rps_users": int(rps.idxmax()) if rps.notna().any() else None,
                                  "status": dict(st),
                                  "p95_ms": {str(n): p95.get(n) for n in STEPS},
                                  "rps": {str(n): rps.get(n) for n in STEPS}}
            axes[0][j].plot(x, p95, "o-", color=COL[v], ms=4, label=LAB[v])
            axes[1][j].plot(x, rps, "o-", color=COL[v], ms=4, label=LAB[v])
        axes[0][j].axhline(target, color="#555", ls="--", lw=1)
        axes[0][j].set(title=tag, yscale="log")
        for i in (0, 1):
            axes[i][j].set_xscale("log", base=2)
            axes[i][j].set_xticks(STEPS, [str(s) for s in STEPS], fontsize=7)
            axes[i][j].grid(alpha=.3)
    axes[0][0].set_ylabel("p95 (ms, log)")
    axes[1][0].set_ylabel("req/s")
    axes[0][0].legend(fontsize=7)
    fig.supxlabel("users")
    fig.tight_layout()
    fig.savefig(out / "figures" / "F8_ramps.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------------ soak
    S["soak"] = {}
    fig, ax = plt.subplots(1, 3, figsize=(15, 4))
    for v in ("false", "true"):
        ids = [r for r, m in R.items() if m["shape"] == "soak" and m["variant"].startswith("soak")
               and m["flags"].get("MATCHING_V2_ENABLED") == v]
        if not ids:
            continue
        rid = ids[-1]
        d = HERE / "runs" / rid
        meta = R[rid]
        pc = pd.read_csv(d / "process.csv")
        t0 = meta["load_started_epoch"] - meta["sampler_started_epoch"]
        pc["min"] = (pc.t - t0) / 60
        pc = pc[(pc["min"] >= 0) & (pc["min"] <= 20.5)]
        reqs = [json.loads(line) for line in (d / "requests.jsonl").open() if line.strip()]
        rq = pd.DataFrame(reqs)
        rq["min"] = ((rq.ts - meta["load_started_epoch"]) // 60).astype(int)
        p95m = rq[rq["min"].between(0, 19)].groupby("min").ttfb_ms.quantile(.95)
        first = pc[pc["min"].between(1, 5)].rss_mb.mean()
        last = pc[pc["min"].between(15, 20)].rss_mb.mean()
        S["soak"][v] = {"run": rid, "rss_first_mb": first, "rss_last_mb": last,
                        "rss_growth_mb": last - first, "rss_max_mb": pc.rss_mb.max(),
                        "rss_growth_mb_per_hour": (last - first) / (17 / 60),
                        "cpu_mean_pct": pc.cpu_pct.mean(), "threads_max": int(pc.threads.max()),
                        "p95_first5_ms": float(p95m.loc[0:4].mean()),
                        "p95_last5_ms": float(p95m.loc[15:19].mean()),
                        "requests": len(rq), "errors_5xx": int((rq.status >= 500).sum())}
        roll = pc.rss_mb.rolling(10, min_periods=1).mean()
        ax[0].plot(pc["min"], roll, color=COL[v], label=LAB[v])
        ax[1].plot(pc["min"], pc.cpu_pct.rolling(30, min_periods=1).mean(), color=COL[v],
                   label=LAB[v])
        ax[2].plot(p95m.index, p95m.values / 1000, "o-", color=COL[v], ms=3, label=LAB[v])
    ax[0].axhline(1750, color="#555", ls="--", lw=1, label="Azure B1 1.75 GB")
    ax[0].set(title="Resident memory over the soak (10 s mean)", xlabel="minutes", ylabel="MB")
    ax[1].set(title="CPU, % of one core (30 s mean)", xlabel="minutes", ylabel="%")
    ax[2].set(title="p95 per minute", xlabel="minutes", ylabel="s")
    for a_ in ax:
        a_.grid(alpha=.3)
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F9_soak.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------------ profiling
    def top(run_glob, clock, section):
        d = sorted((HERE / "runs").glob(run_glob))
        d = [x for x in d if x.name in R]
        if not d:
            return []
        txt = (d[-1] / "profiles" / f"yappi_{clock}_top.txt").read_text().split("\n\n")
        block = next(b for b in txt if b.startswith(section))
        rows = []
        for line in block.splitlines()[2:]:
            m = re.match(r"\s*([\d.]+)\s+([\d.]+)\s+(\d+)\s+([\d.]+)%\s+(.*)", line)
            if m:
                rows.append({"ttot": float(m[1]), "tsub": float(m[2]), "ncall": int(m[3]),
                             "share": float(m[4]), "name": m[5]})
        return rows

    cpu_on = top("*prof_cpu_v2_true*", "cpu", "Top 40 by total time, app code only")
    cpu_off = top("*prof_cpu_v2_false*", "cpu", "Top 40 by total time, app code only")
    wall_app = top("*prof_wall_v2_true*", "wall", "Top 40 by total time, app code only")
    wall_all = top("*prof_wall_v2_true*", "wall", "Top 40 by own time (excl. callees), all code")
    S["profile"] = {"cpu_on": cpu_on[:15], "cpu_off": cpu_off[:15], "wall_app": wall_app[:20]}

    keep = ("SearchService.search", "SearchRepository.documents", "score_campaign",
            "campaign_inputs", "pool_for", "_discoverable_accounts", "DiscoveryService.exclusions",
            "recovery_suggestions", "creator_facts", "read_partial", "opportunities_for_user")
    sel = [r for r in cpu_on if any(k in r["name"] for k in keep)]
    seen, bars = set(), []
    for r in sel:
        k = r["name"].split(" ")[-1]
        if k not in seen:
            seen.add(k)
            bars.append((k, r["share"]))
    fig, axc = plt.subplots(figsize=(9, 4.2))
    axc.barh([b[0] for b in bars][::-1], [b[1] for b in bars][::-1], color="#d1495b")
    axc.set(title="CPU profile (yappi, MATCHING_V2 on, 8 users, 240 s): share of profiled CPU "
                  "incl. callees", xlabel="% of profiled CPU time")
    axc.grid(axis="x", alpha=.3)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F10_cpu_profile.png", dpi=140)
    plt.close(fig)

    def find(rows, key, field):
        r = next((x for x in rows if key in x["name"]), None)
        return r[field] if r else 0.0

    total = find(wall_app, "PerfMiddleware.__call__", "ttot")
    delay = find(wall_app, "core/perf.py:80 _before", "ttot")
    dbwait = find(wall_all, "Connection.wait", "tsub")
    prep = find(wall_all, "_maybe_prepare_gen", "tsub")
    other = max(total - delay - dbwait - prep, 0)
    S["wall"] = {"request_wall_s": total, "db_delay_s": delay, "db_wait_s": dbwait,
                 "db_prepare_s": prep, "other_s": other,
                 "requests": int(find(wall_app, "PerfMiddleware.__call__", "ncall")),
                 "opp_requests": int(find(wall_app, "opportunities_for_user", "ncall")),
                 "get_requirements_calls": int(find(wall_app, "get_requirements", "ncall")),
                 "brand_get_calls": int(find(wall_app, "BrandRepository.get", "ncall"))}
    fig, axw = plt.subplots(figsize=(9, 2.6))
    parts = [("emulated DB round trips (30 ms/statement)", delay, "#f0a202"),
             ("waiting on Postgres", dbwait, "#2a6fb0"),
             ("psycopg statement prep", prep, "#7aa6d6"),
             ("everything else (Python, LLM mock, queueing in threads)", other, "#9aa5b1")]
    left = 0
    for name, val, c in parts:
        axw.barh(["request time"], [val], left=left, color=c,
                 label=f"{name}: {100 * val / total:.0f} %" if total else name)
        left += val
    axw.set(title=f"Where request wall time goes (yappi wall clock, MATCHING_V2 on, 8 users; "
                  f"{total:.0f} s over {S['wall']['requests']} requests)", xlabel="seconds")
    axw.legend(fontsize=7.5, loc="upper center", bbox_to_anchor=(.5, -.35), ncol=2)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F11_wall_breakdown.png", dpi=140, bbox_inches="tight")
    plt.close(fig)

    # ------------------------------------------------------------------ SQL
    S["sql"] = {}
    fig, axs = plt.subplots(1, 2, figsize=(14, 4.3))
    for i, v in enumerate(("true", "false")):
        ids = [r for r, m in R.items() if m.get("pg_stats") and m["flags"].get("MATCHING_V2_ENABLED") == v]
        if not ids:
            continue
        d = HERE / "runs" / ids[-1]
        rows = list(csv.DictReader((d / "pg_stat_statements.csv").open()))
        tops = []
        for r in rows[:8]:
            m = re.search(r"\bFROM (\w+)", r["query"])
            tops.append({"table": m[1] if m else "?", "total_ms": float(r["total_ms"]),
                         "calls": int(r["calls"]), "mean_ms": float(r["mean_ms"]),
                         "blks_read": int(r["shared_blks_read"]), "rows": int(r["rows"])})
        seq = seqscans(d / "auto_explain.log")
        S["sql"][v] = {"run": ids[-1], "top": tops, "seqscan": seq}
        axs[i].barh([f"{t['table']} ({t['calls']}x, {t['mean_ms']:.0f} ms)" for t in tops][::-1],
                    [t["total_ms"] / 1000 for t in tops][::-1], color=COL[v])
        axs[i].set(title=f"Top statements by total time inside Postgres - {LAB[v]}",
                   xlabel="seconds over 240 s at 8 users")
        axs[i].grid(axis="x", alpha=.3)
    fig.tight_layout()
    fig.savefig(out / "figures" / "F12_sql_top.png", dpi=140)
    plt.close(fig)

    # ------------------------------------------------------------------ flame graph (F4)
    st_runs = [r for r, m in R.items() if m.get("profile") == "stacks"]
    if st_runs:
        d = HERE / "runs" / st_runs[-1] / "profiles"
        S["stacks"] = flame_png(d / "stacks_busy.folded", out / "figures" / "F4_flame.png",
                                (d / "stacks_info.txt").read_text())
        S["stacks"]["run"] = st_runs[-1]

    (out / "step1_summary.json").write_text(json.dumps(clean(S), indent=1, default=str))
    print(f"{len(R)} valid runs; wrote {out}/step1_summary.json and figures F2b, F8-F12")
    return 0


def _trim(stack: list[str]) -> list[str]:
    """From the endpoint down; runs of DB-library frames collapse into one block."""
    start = next((i for i, f in enumerate(stack) if f.startswith("app/api/")), None)
    if start is None:
        return []
    out: list[str] = []
    for f in stack[start:]:
        lib = f.split("/", 1)[0] if not f.startswith("app/") else None
        label = {"sqlalchemy": "SQLAlchemy", "psycopg": "psycopg", "anyio": "anyio",
                 "httpx": "httpx", "httpcore": "httpcore", "openai": "openai client",
                 "langchain_core": "langchain", "langchain_openai": "langchain",
                 "torch": "torch", "sentence_transformers": "encoder",
                 "transformers": "encoder"}.get(lib) if lib else None
        name = label or f.replace("app/", "").replace(".py:", ":")
        if out and label and out[-1] == label:
            continue
        out.append(name)
    return out


def flame_png(folded: Path, png: Path, info: str) -> dict:
    tree: dict = {"n": 0, "c": {}}
    total_busy = 0
    leaf = collections.Counter()
    for line in folded.read_text().splitlines():
        stack, n = line.rsplit(" ", 1)
        n = int(n)
        total_busy += n
        frames = _trim(stack.split(";"))
        if not frames:
            continue
        leaf[frames[-1]] += n
        node = tree
        node["n"] += n
        for f in frames:
            node = node["c"].setdefault(f, {"n": 0, "c": {}})
            node["n"] += n
    total = tree["n"] or 1

    def colour(f):
        if f.startswith(("api/", "services/", "repositories/", "core/", "ai/")):
            return "#f08a5d" if not f.startswith("core/perf") else "#f6c85f"
        if f in ("SQLAlchemy", "psycopg"):
            return "#5b8fd6"
        if f in ("encoder", "torch"):
            return "#8e6cc8"
        return "#c3cbd5"

    fig, ax = plt.subplots(figsize=(16, 7.5))
    maxd = [0]

    def draw(node, x, depth):
        for f, ch in sorted(node["c"].items(), key=lambda t: -t[1]["n"]):
            w = ch["n"] / total
            if w > 0.002:
                ax.add_patch(plt.Rectangle((x, depth), w, 0.95, color=colour(f), lw=0.3,
                                           ec="white"))
                if w > 0.035:
                    lab = f.split(":")[-1] if len(f) * 0.0042 > w else f
                    ax.text(x + 0.002, depth + 0.45, lab[: int(w / 0.0042)], va="center",
                            fontsize=6.5)
                maxd[0] = max(maxd[0], depth + 1)
                draw(ch, x, depth + 1)
            x += w

    draw(tree, 0.0, 0)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, maxd[0])
    ax.set_yticks([])
    ax.set_xlabel("share of in-progress request samples")
    ax.set_title("Flame graph (in-process stack sampler, MATCHING_V2 on, 8 users, 240 s): "
                 "endpoint at the bottom, callee above; width = share of time", fontsize=10)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in
               ("#f08a5d", "#f6c85f", "#5b8fd6", "#8e6cc8", "#c3cbd5")]
    ax.legend(handles, ["app code", "emulated DB round trip (perf._before)",
                        "SQLAlchemy / psycopg", "encoder", "other libraries"],
              fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(png, dpi=150)
    plt.close(fig)
    endpoints = {f: ch["n"] / total for f, ch in tree["c"].items()}
    return {"info": info.strip(), "busy_samples": total_busy,
            "endpoints": dict(sorted(endpoints.items(), key=lambda t: -t[1])[:8]),
            "leaf_top": {f: n / total for f, n in leaf.most_common(8)}}


def seqscans(log: Path) -> dict:
    lines = log.read_text(errors="ignore").splitlines()
    plans, cur = [], None
    for line in lines:
        m = re.search(r"LOG:\s+duration: ([\d.]+) ms\s+plan:", line)
        if m:
            if cur:
                plans.append(cur)
            cur = [float(m[1]), []]
        elif cur is not None and line.startswith("\t"):
            cur[1].append(line[1:])
        elif cur is not None and re.match(r"^\d{4}-", line):
            plans.append(cur)
            cur = None
    if cur:
        plans.append(cur)

    def walk(n, acc):
        acc.append(n)
        for c in n.get("Plans", []):
            walk(c, acc)
        return acc

    by_table = collections.defaultdict(lambda: [0, 0.0])
    content = []
    for dur, body in plans:
        try:
            p = json.loads("\n".join(body))
        except ValueError:
            continue
        nodes = walk(p["Plan"], [])
        for n in nodes:
            if n["Node Type"] == "Seq Scan":
                by_table[n.get("Relation Name")][0] += 1
                by_table[n.get("Relation Name")][1] += dur
        if "FROM creator_content_items" in p.get("Query Text", ""):
            s = [n for n in nodes if n["Node Type"] == "Seq Scan"
                 and n.get("Relation Name") == "creator_content_items"]
            if s:
                content.append({"ms": dur, "rows": s[0].get("Actual Rows"),
                                "removed": s[0].get("Rows Removed by Filter"),
                                "read": s[0].get("Shared Read Blocks"),
                                "hit": s[0].get("Shared Hit Blocks")})
    top = sorted(by_table.items(), key=lambda t: -t[1][1])[:8]
    return {"plans": len(plans),
            "by_table": [{"table": k, "count": c, "statement_ms": d} for k, (c, d) in top],
            "creator_content_items": {"statements": len(content),
                                      "max_ms": max((c["ms"] for c in content), default=None),
                                      "rows_per_scan": content[0]["rows"] if content else None,
                                      "blocks_read_max": max((c["read"] or 0 for c in content),
                                                             default=None)}}


if __name__ == "__main__":
    raise SystemExit(main())
