"""Speed-up analysis for T5_WORKERS (M2): tables (markdown), summary JSON and figures.

    hpc/t5/.venv/Scripts/python hpc/t5/m2/make_m2_report.py --prefix smoke_m2_prefetch \
        [--prefix smoke_m2_engine] [--serial-tag after_m1c] [--out m2_smoke]

Reads reports/data/<prefix>_p<p>_r<r>.json (run_generate.py with --proc-sample) for every p and
repeat found; the serial reference is the <serial-tag> idle run (<tag>_a_dry_r1..3.json).
Per p (median over repeats): wall, S(p) vs p=1 and vs the serial reference, efficiency S/p,
Karp-Flatt e = (1/S - 1/p) / (1 - 1/p), worker start-up (spawn, import, waiting for the
broadcast, unpickle), load imbalance (max/mean worker busy), core-seconds per campaign (main,
workers, Docker VM = Postgres, rest of the machine) and peak RSS per worker and in total. Fits
Amdahl T(p) = T1 (s + (1 - s)/p) and the Universal Scalability Law
S(p) = p / (1 + a (p - 1) + b p (p - 1)) by least squares over p = 1..4. Writes
reports/data/<out>_summary.json and figures/<out>_{speedup,cores,timeline,startup}.png.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA, FIG = T5 / "reports" / "data", T5 / "figures"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = ["#2a9d8f", "#7b61ff", "#f47230", "#264653"]


def runs(prefix: str) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for f in sorted(DATA.glob(f"{prefix}_p*_r*.json")):
        m = re.search(r"_p(\d+)_r(\d+)\.json$", f.name)
        if m and f.name.startswith(prefix + "_p"):
            out.setdefault(int(m.group(1)), []).append(json.loads(f.read_text(encoding="utf-8")))
    return dict(sorted(out.items()))


def serial_ref(tag: str) -> float | None:
    walls = [json.loads(f.read_text(encoding="utf-8"))["wall_s"]
             for f in sorted(DATA.glob(f"{tag}_a_dry_r*.json"))
             if re.search(r"_a_dry_r\d+\.json$", f.name)]
    return statistics.median(walls) if walls else None


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def fit_amdahl(ps, ts):
    """T(p) = T1 (s + (1 - s)/p), T1 = T(1): least squares for s (closed form)."""
    t1 = ts[ps.index(1)]
    xs = [1 - 1 / p for p in ps]
    ys = [1 - t / t1 for t in ts]  # = (1 - s)(1 - 1/p)
    num = sum(x * y for x, y in zip(xs, ys, strict=True))
    den = sum(x * x for x in xs)
    return 1 - (num / den if den else 0.0)


def fit_usl(ps, ss):
    """S(p) = p / (1 + a (p-1) + b p (p-1)), a, b >= 0: grid search, least squares."""
    best = (float("inf"), 0.0, 0.0)
    for i in range(0, 1001):
        a = i / 1000
        for j in range(0, 501):
            b = j / 1000
            err = sum((p / (1 + a * (p - 1) + b * p * (p - 1)) - s) ** 2
                      for p, s in zip(ps, ss, strict=True))
            if err < best[0]:
                best = (err, a, b)
    return best[1], best[2], best[0]


def summarise(prefix: str, serial: float | None, p1_from: str | None = None) -> dict:
    """p1_from: a prefix whose p = 1 runs stand in when this one has none (p = 1 is the serial
    path, the same for every fetch mode)."""
    data = runs(prefix)
    if 1 not in data and p1_from:
        data = dict(sorted({1: runs(p1_from).get(1, []), **data}.items()))
    rows = []
    for p, reps in data.items():
        walls = [r["wall_s"] for r in reps]
        par = [r["run"].get("parallel") or {} for r in reps]
        proc = [r.get("proc") or {} for r in reps]
        starts = [w for x in par for w in x.get("worker_starts", [])]
        n = reps[0]["campaigns"]
        rows.append({
            "p": p, "repeats": len(reps), "wall_s": med(walls), "wall_min_s": min(walls),
            "wall_max_s": max(walls),
            "broadcast_build_s": med([x.get("broadcast_build_s") for x in par]),
            "broadcast_mb": med([x.get("broadcast_mb") for x in par]),
            "prefetch_s": med([x.get("prefetch_s") for x in par]),
            "main_write_s": med([x.get("main_write_s") for x in par]),
            "main_wait_s": med([x.get("main_wait_s") for x in par]),
            "full_results": med([x.get("full_results") for x in par]),
            "tops_items": med([x.get("tops_items") for x in par]),
            "final_tops_s": med([x.get("final_tops_s") for x in par]),
            "setup_s": med([w.get("setup_s") for w in starts]),
            "hook_s": med([w.get("hook_s") for w in starts]),
            "imbalance": med([(x.get("imbalance") or {}).get("max_over_mean") for x in par]),
            "spawn_s": med([w["spawn_s"] for w in starts]),
            "import_s": med([w["import_s"] for w in starts]),
            "wait_broadcast_s": med([w["wait_broadcast_s"] for w in starts]),
            "unpickle_s": med([w["unpickle_s"] for w in starts]),
            "ready_after_s": med([w["ready_after_s"] for w in starts]),
            "main_cpu_s": med([x.get("main_cpu_s") for x in proc]),
            "workers_cpu_s": med([x.get("workers_cpu_s") for x in proc]),
            "python_cpu_s": med([x.get("python_cpu_s") for x in proc]),
            "vm_cpu_s": med([x.get("vm_cpu_s") for x in proc]),
            "machine_core_s": med([x.get("machine_core_s") for x in proc]),
            "machine_cpu_mean_pct": med([x.get("machine_cpu_mean_pct") for x in proc]),
            "peak_rss_main_mb": med([x.get("peak_rss_main_mb") for x in proc]),
            "peak_rss_worker_mb": med([x.get("peak_rss_worker_mb") for x in proc]),
            "peak_rss_total_mb": med([x.get("peak_rss_total_mb") for x in proc]),
            "campaigns": n,
            "tasks": par[0].get("tasks") if par else None,
        })
    base = next((r for r in rows if r["p"] == 1), None)
    for r in rows:
        p = r["p"]
        r["speedup"] = base["wall_s"] / r["wall_s"] if base else None
        r["speedup_vs_serial_ref"] = serial / r["wall_s"] if serial else None
        r["efficiency"] = r["speedup"] / p if r["speedup"] else None
        s = r["speedup"]
        r["karp_flatt"] = ((1 / s - 1 / p) / (1 - 1 / p)) if s and p > 1 else None
        n = r["campaigns"]
        for k in ("python_cpu_s", "vm_cpu_s", "machine_core_s", "main_cpu_s", "workers_cpu_s"):
            r[f"{k}_per_campaign"] = r[k] / n if r[k] is not None else None
        if r["machine_core_s"] and r["vm_cpu_s"] is not None:
            r["postgres_vm_share"] = r["vm_cpu_s"] / r["machine_core_s"]
        else:
            r["postgres_vm_share"] = None
    out = {"prefix": prefix, "serial_ref_s": serial, "rows": rows}
    ps = [r["p"] for r in rows]
    if base and len(ps) >= 3:
        ts = [r["wall_s"] for r in rows]
        out["amdahl_serial_fraction"] = fit_amdahl(ps, ts)
        a, b, err = fit_usl(ps, [r["speedup"] for r in rows])
        out["usl"] = {"alpha": a, "beta": b, "sse": err,
                      "peak_p": ((1 - a) / b) ** 0.5 if b > 0 else None}
    return out


def table(s: dict) -> str:
    lines = ["| p | wall p50 (s) | min–max (s) | S(p) vs p=1 | S vs serial after_m1c | "
             "efficiency S/p | Karp-Flatt e | imbalance max/mean | tops items sent | "
             "full results (phase 2) |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in s["rows"]:
        kf = f"{r['karp_flatt']:.3f}" if r["karp_flatt"] is not None else "–"
        im = f"{r['imbalance']:.3f}" if r["imbalance"] is not None else "–"
        sr = (f"{r['speedup_vs_serial_ref']:.2f}×"
              if r["speedup_vs_serial_ref"] is not None else "–")
        lines.append(f"| {r['p']} | {r['wall_s']:.2f} | {r['wall_min_s']:.2f}–{r['wall_max_s']:.2f}"
                     f" | {r['speedup']:.2f}× | {sr} | {r['efficiency']:.2f} | {kf} | {im} | "
                     f"{r['tops_items'] if r['tops_items'] is not None else '–'} | "
                     f"{r['full_results'] if r['full_results'] is not None else '–'} |")
    return "\n".join(lines)


def table_costs(s: dict) -> str:
    lines = ["| p | main CPU (s) | workers CPU (s) | Docker VM CPU (s) | machine core-s | "
             "core-s per campaign | Python core-s per campaign | VM share (%) | "
             "peak RSS main (MB) | peak RSS per worker (MB) | peak RSS total (MB) |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def f(x, d=2):
        return "–" if x is None else f"{x:.{d}f}"
    for r in s["rows"]:
        lines.append(f"| {r['p']} | {f(r['main_cpu_s'])} | {f(r['workers_cpu_s'])} | "
                     f"{f(r['vm_cpu_s'])} | {f(r['machine_core_s'])} | "
                     f"{f(r['machine_core_s_per_campaign'], 3)} | "
                     f"{f(r['python_cpu_s_per_campaign'], 3)} | "
                     f"{f(100 * r['postgres_vm_share'] if r['postgres_vm_share'] else None, 1)} |"
                     f" {f(r['peak_rss_main_mb'], 0)} | {f(r['peak_rss_worker_mb'], 0)} | "
                     f"{f(r['peak_rss_total_mb'], 0)} |")
    return "\n".join(lines)


def table_startup(s: dict) -> str:
    lines = ["| p | broadcast build (s) | broadcast (MB) | worker spawn (s) | worker import (s) | "
             "wait for broadcast (s) | unpickle (s) | services (s) | harness hook (s) | "
             "worker ready after (s) | main prefetch (s) | main write (s) | main waiting (s) | "
             "final tops, phase 2 (s) |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def f(x, d=2):
        return "–" if x is None else f"{x:.{d}f}"
    for r in s["rows"]:
        lines.append(f"| {r['p']} | {f(r['broadcast_build_s'])} | {f(r['broadcast_mb'], 1)} | "
                     f"{f(r['spawn_s'])} | {f(r['import_s'])} | {f(r['wait_broadcast_s'])} | "
                     f"{f(r['unpickle_s'])} | {f(r['setup_s'])} | {f(r['hook_s'])} | "
                     f"{f(r['ready_after_s'])} | {f(r['prefetch_s'])} | "
                     f"{f(r['main_write_s'])} | {f(r['main_wait_s'])} | {f(r['final_tops_s'])} |")
    return "\n".join(lines)


def figures(summaries: list[dict], out: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def style(ax):
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)

    # speed-up and efficiency
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8), dpi=150)
    ps_all = sorted({r["p"] for s in summaries for r in s["rows"]})
    a1.plot(ps_all, ps_all, color=MUTED, linestyle="--", linewidth=1, label="ideal S = p")
    a1.axhline(1.6, color="#c0392b", linewidth=0.8, linestyle=":", label="target S(2) ≥ 1.6")
    for k, s in enumerate(summaries):
        ps = [r["p"] for r in s["rows"]]
        a1.plot(ps, [r["speedup"] for r in s["rows"]], marker="o", markersize=5, linewidth=2,
                color=SERIES[k], label=f"{s['prefix']} measured")
        a2.plot(ps, [r["efficiency"] for r in s["rows"]], marker="o", markersize=5, linewidth=2,
                color=SERIES[k], label=s["prefix"])
        if "amdahl_serial_fraction" in s:
            f = s["amdahl_serial_fraction"]
            grid = [1 + i / 10 for i in range(0, 31)]
            a1.plot(grid, [1 / (f + (1 - f) / p) for p in grid], color=SERIES[k], linewidth=1,
                    alpha=0.6, linestyle="-.", label=f"Amdahl fit, serial {f:.1%}")
    a1.axvspan(2.5, max(ps_all) + 0.3, color="#f2f2f2", zorder=0)
    a1.text(2.55, 3.55, "Hyper-Threading\n(3–4 logical on 2 cores)", fontsize=6.5, color=MUTED)
    a1.set_xlabel("worker processes p", fontsize=8, color=INK)
    a1.set_ylabel("speed-up S(p) vs p = 1", fontsize=8, color=INK)
    a1.set_title("Speed-up, generate-all dry run (46 campaigns)", fontsize=9, loc="left",
                 color=INK)
    a1.legend(frameon=False, fontsize=6.5, loc="upper left")
    a2.axhline(1.0, color=MUTED, linestyle="--", linewidth=1)
    a2.set_ylim(0, 1.1)
    a2.set_xlabel("worker processes p", fontsize=8, color=INK)
    a2.set_ylabel("efficiency S(p) / p", fontsize=8, color=INK)
    a2.set_title("Parallel efficiency", fontsize=9, loc="left", color=INK)
    a2.legend(frameon=False, fontsize=6.5)
    for ax in (a1, a2):
        style(ax)
        ax.set_xticks(ps_all)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{out}_speedup.png")
    plt.close(fig)

    s = summaries[0]
    # core-seconds per campaign, stacked
    fig, ax = plt.subplots(figsize=(7.5, 3.6), dpi=150)
    parts = [("main_cpu_s", "main process", "#264653"), ("workers_cpu_s", "workers", "#7b61ff"),
             ("vm_cpu_s", "Docker VM (Postgres)", "#2a9d8f")]
    xs = [r["p"] for r in s["rows"]]
    bottom = [0.0] * len(xs)
    for key, label, color in parts:
        vals = [(r[key] or 0.0) / r["campaigns"] for r in s["rows"]]
        ax.bar(xs, vals, bottom=bottom, color=color, width=0.55, label=label,
               edgecolor="white", linewidth=2)
        bottom = [b + v for b, v in zip(bottom, vals, strict=True)]
    rest = [max(0.0, (r["machine_core_s"] or 0.0) / r["campaigns"] - b)
            for r, b in zip(s["rows"], bottom, strict=True)]
    ax.bar(xs, rest, bottom=bottom, color="#cccccc", width=0.55, label="rest of the machine",
           edgecolor="white", linewidth=2)
    for x, r in zip(xs, s["rows"], strict=True):
        tot = (r["machine_core_s"] or 0.0) / r["campaigns"]
        ax.text(x, tot + 0.02, f"{tot:.2f}", ha="center", fontsize=7, color=INK)
    ax.set_xticks(xs)
    ax.set_xlabel("worker processes p", fontsize=8, color=INK)
    ax.set_ylabel("core-seconds per campaign (s)", fontsize=8, color=INK)
    ax.set_title(f"CPU cost per campaign vs p ({s['prefix']})", fontsize=9, loc="left",
                 color=INK)
    ax.legend(frameon=False, fontsize=6.5, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{out}_cores.png")
    plt.close(fig)

    # task timeline at the largest p
    r = s["rows"][-1]
    tasks = r["tasks"] or []
    pids = sorted({t["pid"] for t in tasks})
    fig, ax = plt.subplots(figsize=(9.5, 0.45 * len(pids) + 1.6), dpi=150)
    for t in tasks:
        y = pids.index(t["pid"])
        ax.barh(y, t["end"] - t["start"], left=t["start"], height=0.6, color="#7b61ff",
                edgecolor="white", linewidth=1)
    ax.set_yticks(range(len(pids)), [f"worker {i + 1}" for i in range(len(pids))])
    ax.invert_yaxis()
    ax.set_xlabel("seconds since the pool was created (s)", fontsize=8, color=INK)
    ax.set_title(f"Campaign tasks per worker, p = {r['p']}, slowest first (LPT); imbalance "
                 f"{r['imbalance']:.3f}", fontsize=9, loc="left", color=INK)
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(FIG / f"{out}_timeline.png")
    plt.close(fig)

    # start-up per p
    fig, ax = plt.subplots(figsize=(7.5, 3.2), dpi=150)
    parts = [("spawn_s", "spawn + interpreter", "#264653"), ("import_s", "import the app", "#2a9d8f"),
             ("wait_broadcast_s", "wait for the broadcast", "#cccccc"),
             ("unpickle_s", "unpickle", "#f47230"), ("setup_s", "services", "#7b61ff"),
             ("hook_s", "harness hook (timers, clock)", "#e9c46a")]
    xs = [r["p"] for r in s["rows"] if r["p"] > 1]
    rows = [r for r in s["rows"] if r["p"] > 1]
    left = [0.0] * len(xs)
    for key, label, color in parts:
        vals = [r[key] or 0.0 for r in rows]
        ax.barh(xs, vals, left=left, color=color, height=0.55, label=label,
                edgecolor="white", linewidth=2)
        left = [a + b for a, b in zip(left, vals, strict=True)]
    ax.set_yticks(xs, [f"p = {x}" for x in xs])
    ax.invert_yaxis()
    ax.set_xlabel("seconds per worker, median (s)", fontsize=8, color=INK)
    ax.set_title("Worker start-up (overlaps the main process building the broadcast)",
                 fontsize=9, loc="left", color=INK)
    ax.legend(frameon=False, fontsize=6.5, loc="lower right")
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / f"{out}_startup.png")
    plt.close(fig)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", action="append", required=True)
    p.add_argument("--serial-tag", default="after_m1c")
    p.add_argument("--out", default="m2_smoke")
    a = p.parse_args()
    serial = serial_ref(a.serial_tag)
    summaries = [summarise(x, serial, a.prefix[0]) for x in a.prefix]
    for s in summaries:
        print(f"### {s['prefix']} (serial reference {s['serial_ref_s']} s)\n")
        print(table(s), "\n")
        print(table_costs(s), "\n")
        print(table_startup(s), "\n")
        if "amdahl_serial_fraction" in s:
            u = s["usl"]
            print(f"Amdahl serial fraction {s['amdahl_serial_fraction']:.4f}; USL alpha "
                  f"{u['alpha']:.4f} beta {u['beta']:.5f} sse {u['sse']:.5f} peak p "
                  f"{u['peak_p']}\n")
    slim = [{**s, "rows": [{k: v for k, v in r.items() if k != "tasks"} for r in s["rows"]],
             "timeline_p_max": s["rows"][-1]["tasks"] if s["rows"] else None}
            for s in summaries]
    (DATA / f"{a.out}_summary.json").write_text(json.dumps(slim, indent=1) + "\n",
                                                encoding="utf-8")
    figures(summaries, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
