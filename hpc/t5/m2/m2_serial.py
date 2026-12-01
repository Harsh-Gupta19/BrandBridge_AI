"""Where the parallel generate-all spends its wall time: the serial part, from the spans.

    hpc/t5/.venv/Scripts/python hpc/t5/m2/m2_serial.py --prefix after_m2_m2 --out after_m2 [--rows]

For each run reports/data/<prefix>_p<p>_r<r>.json and its main-process span file
profiles/spans/<run id>.jsonl, the generate-all wall is split along the main process's critical
path (seconds from the start of discovery.generate_all):

  before pool  start -> pool created (session, campaign list)
  start-up     pool created -> first campaign task starts (workers spawn and import while main
               builds the broadcast: facts cache + creator table + run inputs, then unpickle)
  tasks        first task starts -> last task ends (the only parallel part)
  writer tail  last task ends -> final tops start (the single writer catching up)
  final tops   m2.final_tops (phase 2: full results of the final-top pairs)
  creator tops match.write_creator_tops (one writer)
  other        the rest (shutdown, report)

Task times are relative to the pool (time.perf_counter); the pool is created just before the
m2.broadcast span starts, which places them on the span clock. p = 1 (serial path) is split into
the first campaign's facts cache build, the campaigns, write_creator_tops and the rest.

Also, per p: the named serial pieces (facts cache build, main prefetch, creator-top build, worker
start-up, single writer), worker idle inside the task phase, the summed task time and CPU (the
Hyper-Threading effect), Karp-Flatt e and the Amdahl ceilings from the span serial fraction.
Writes reports/data/<out>_serial.json, figures/<out>_serial.png and <out>_karp_flatt.png, and with
--rows appends the medians to results.csv (C1 columns).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import statistics
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA, FIG, SPANS = T5 / "reports" / "data", T5 / "figures", REPO / "profiles" / "spans"
CSV = T5 / "results.csv"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
M1C = "T5_BRIEF_ONCE=1+T5_FACTS_ONCE=1+T5_KEYWORD_ONCE=1+T5_EVIDENCE_LAZY=1+T5_INPUTS_ONCE=1" \
      "+T5_RULES_VEC=1"
PARTS = [("before_pool_s", "before pool", "#bbbbbb"),
         ("startup_s", "worker start-up (broadcast build overlaps)", "#264653"),
         ("tasks_s", "campaign tasks (parallel)", "#7b61ff"),
         ("writer_tail_s", "single-writer tail", "#f47230"),
         ("final_tops_s", "final tops, phase 2", "#e9c46a"),
         ("creator_tops_s", "write_creator_tops", "#2a9d8f"),
         ("other_s", "other (shutdown, report)", "#dddddd")]
SERIAL_KEYS = [k for k, _, _ in PARTS if k != "tasks_s"]


def spans_of(run_id: str) -> list[dict]:
    f = SPANS / f"{run_id}.jsonl"
    return [d for d in map(json.loads, f.read_text(encoding="utf-8").splitlines())
            if d.get("type") == "span"]


def one(sp: list[dict], name: str) -> dict | None:
    return next((s for s in sp if s["span"] == name), None)


def total(sp: list[dict], name: str) -> float:
    return sum(s["wall_s"] for s in sp if s["span"] == name)


def split_run(d: dict) -> dict:
    sp = spans_of(d["run_id"])
    gen = one(sp, "discovery.generate_all")
    t0, wall = gen["ts_start"], gen["wall_s"]
    ct = one(sp, "match.write_creator_tops")
    creator = ct["wall_s"] if ct else 0.0
    par = d["run"].get("parallel")
    if not par:  # p = 1, the serial path
        facts = [s for s in sp if s["span"] == "match.load_facts"]
        first = facts[0]["wall_s"]
        rest = sum(s["wall_s"] for s in facts[1:]) / max(1, len(facts) - 1)
        gens = total(sp, "match.generate")
        return {"p": 1, "wall_s": wall, "facts_cache_s": first - rest,
                "serial_campaigns_s": gens, "creator_tops_s": creator,
                "other_s": wall - gens - creator, "single_writer_s": total(sp, "match.write"),
                "task_sum_s": gens - (first - rest) - total(sp, "match.write"),
                "task_cpu_s": None}
    pool = one(sp, "m2.broadcast")["ts_start"] - t0
    tasks = par["tasks"]
    first = min(t["start"] for t in tasks) + pool
    last = max(t["end"] for t in tasks) + pool
    ft = one(sp, "m2.final_tops")
    ft_start = ft["ts_start"] - t0
    p = par["workers"]
    busy = {}
    for t in tasks:
        busy[t["pid"]] = busy.get(t["pid"], 0.0) + t["busy_s"]
    phase = last - first
    pre = one(sp, "m2.prefetch")
    pre_last = max(s["ts_start"] + s["wall_s"] for s in sp if s["span"] == "m2.prefetch") - t0
    out = {"p": p, "wall_s": wall, "before_pool_s": pool, "startup_s": first - pool,
           "tasks_s": phase, "writer_tail_s": ft_start - last, "final_tops_s": ft["wall_s"],
           "creator_tops_s": creator,
           "broadcast_build_s": par["broadcast_build_s"],
           "broadcast_pickle_s": par["broadcast_pickle_s"],
           "prefetch_s": par["prefetch_s"], "prefetch_done_at_s": pre_last,
           "prefetch_first_at_s": pre["ts_start"] - t0,
           "single_writer_s": par["main_write_s"],
           "first_write_at_s": next(s["ts_start"] for s in sp if s["span"] == "match.write") - t0,
           "worker_ready_s": statistics.median(w["ready_after_s"] for w in par["worker_starts"]),
           "worker_idle_in_tasks_s": statistics.mean(phase - b for b in busy.values()),
           "task_sum_s": sum(t["busy_s"] for t in tasks),
           "task_cpu_s": sum(t["cpu_s"] for t in tasks),
           "phase2_busy_s": sum(x["busy_s"] for x in par["phase2"])}
    out["other_s"] = wall - sum(out[k] for k, _, _ in PARTS if k != "other_s")
    out["serial_s"] = sum(out[k] for k in SERIAL_KEYS)
    return out


def med(rows: list[dict], key: str):
    xs = [r[key] for r in rows if r.get(key) is not None]
    return statistics.median(xs) if xs else None


def summarise(prefix: str) -> dict:
    by_p: dict[int, list[dict]] = {}
    for f in sorted(DATA.glob(f"{prefix}_p*_r*.json")):
        m = re.search(r"_p(\d+)_r(\d+)\.json$", f.name)
        if m and f.name.startswith(prefix + "_p"):
            d = json.loads(f.read_text(encoding="utf-8"))
            by_p.setdefault(int(m.group(1)), []).append({**split_run(d), "run_id": d["run_id"],
                                                          "label": d["label"]})
    rows = []
    for p in sorted(by_p):
        runs = by_p[p]
        keys = {k for r in runs for k in r if k not in ("run_id", "label")}
        rows.append({"p": p, "repeats": len(runs), "runs": runs,
                     **{k: med(runs, k) for k in sorted(keys) if k != "p"}})
    t1 = rows[0]["wall_s"]
    for r in rows:
        p, s = r["p"], t1 / r["wall_s"]
        r["speedup"] = s
        r["karp_flatt"] = (1 / s - 1 / p) / (1 - 1 / p) if p > 1 else None
        if p > 1:
            f = r["serial_s"] / t1  # serial seconds measured at this p, as a share of T(1)
            r["span_serial_fraction"] = f
            r["amdahl_s2"] = 1 / (f + (1 - f) / 2)
            r["amdahl_max"] = 1 / f
            # what the parallel part achieved: T(1) minus the serial seconds, over the phase
            r["tasks_speedup"] = (t1 - r["serial_s"]) / r["tasks_s"]
    return {"prefix": prefix, "t1_s": t1, "rows": rows}


def table_split(s: dict) -> str:
    head = ("| p | wall p50 (s) | before pool (s) | worker start-up (s) | campaign tasks, "
            "parallel (s) | single-writer tail (s) | final tops, phase 2 (s) | "
            "write_creator_tops (s) | other (s) | **serial total (s)** | serial share of wall (%) |")
    lines = [head, "|---:|" + "---:|" * 10]
    for r in s["rows"]:
        if r["p"] == 1:
            lines.append(f"| 1 | {r['wall_s']:.2f} | – | – | {r['serial_campaigns_s']:.2f} "
                         f"(serial) | – | – | {r['creator_tops_s']:.2f} | {r['other_s']:.2f} | "
                         f"{r['wall_s']:.2f} | 100 |")
            continue
        lines.append(f"| {r['p']} | {r['wall_s']:.2f} | {r['before_pool_s']:.2f} | "
                     f"{r['startup_s']:.2f} | {r['tasks_s']:.2f} | {r['writer_tail_s']:.2f} | "
                     f"{r['final_tops_s']:.2f} | {r['creator_tops_s']:.2f} | {r['other_s']:.2f} |"
                     f" **{r['serial_s']:.2f}** | {100 * r['serial_s'] / r['wall_s']:.0f} |")
    return "\n".join(lines)


def table_pieces(s: dict) -> str:
    lines = [("| p | facts cache build (s) | broadcast build, all caches (s) | main prefetch, "
             "46 campaigns (s) | prefetch done at (s) | first write at (s) | worker ready after "
             "(s) | single writer, all campaigns (s) | creator-top build: phase 2 + write (s) |"),
             "|---:|" + "---:|" * 8]

    def f(x):
        return "–" if x is None else f"{x:.2f}"
    for r in s["rows"]:
        ctb = (r["final_tops_s"] or 0) + r["creator_tops_s"] if r["p"] > 1 else r["creator_tops_s"]
        lines.append(f"| {r['p']} | {f(r.get('facts_cache_s'))} | "
                     f"{f(r.get('broadcast_build_s'))} | {f(r.get('prefetch_s'))} | "
                     f"{f(r.get('prefetch_done_at_s'))} | {f(r.get('first_write_at_s'))} | "
                     f"{f(r.get('worker_ready_s'))} | {f(r.get('single_writer_s'))} | {f(ctb)} |")
    return "\n".join(lines)


def table_laws(s: dict) -> str:
    lines = [("| p | S(p) vs p = 1 | Karp-Flatt e | span serial fraction f | Amdahl S(2) ceiling "
             "for f | Amdahl ceiling 1/f (p → ∞) | campaign tasks, summed (s) | task CPU, summed "
             "(s) | worker idle inside the task phase (s) | speed-up of the task phase |"),
             "|---:|" + "---:|" * 9]

    def f(x, d=2):
        return "–" if x is None else f"{x:.{d}f}"
    for r in s["rows"]:
        lines.append(f"| {r['p']} | {r['speedup']:.2f}× | {f(r['karp_flatt'], 3)} | "
                     f"{f(r.get('span_serial_fraction'), 3)} | {f(r.get('amdahl_s2'))} | "
                     f"{f(r.get('amdahl_max'))} | {f(r['task_sum_s'])} | {f(r.get('task_cpu_s'))}"
                     f" | {f(r.get('worker_idle_in_tasks_s'))} | {f(r.get('tasks_speedup'))} |")
    return "\n".join(lines)


def figures(s: dict, out: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def style(ax):
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)

    rows = s["rows"]
    fig, ax = plt.subplots(figsize=(9, 3.4), dpi=150)
    ys = [r["p"] for r in rows]
    for r in rows:
        left = 0.0
        segs = ([("serial_campaigns_s", "#7b61ff"), ("creator_tops_s", "#2a9d8f"),
                 ("other_s", "#dddddd")] if r["p"] == 1 else [(k, c) for k, _, c in PARTS])
        for key, color in segs:
            v = r[key] or 0.0
            ax.barh(r["p"], v, left=left, color=color, height=0.6, edgecolor="white",
                    linewidth=2, hatch="///" if r["p"] == 1 and key == "serial_campaigns_s"
                    else None)
            left += v
        label = (f"{r['wall_s']:.1f} s" if r["p"] == 1 else
                 f"{r['wall_s']:.1f} s, serial {r['serial_s']:.1f} s "
                 f"({100 * r['serial_s'] / r['wall_s']:.0f}%)")
        ax.text(left + 0.6, r["p"], label, va="center", fontsize=7, color=INK)
    from matplotlib.patches import Patch

    handles = [Patch(facecolor=color, label=label) for _, label, color in PARTS]
    handles.append(Patch(facecolor="#7b61ff", hatch="///", edgecolor="white",
                         label="campaigns, serial path (p = 1)"))
    ax.set_yticks(ys, [f"p = {p}" for p in ys])
    ax.invert_yaxis()
    ax.set_xlim(0, max(r["wall_s"] for r in rows) * 1.32)
    ax.set_xlabel("seconds from the start of generate-all (median of 3 idle runs)", fontsize=8,
                  color=INK)
    ax.set_title("Where the wall time goes: only the purple part runs in parallel", fontsize=9,
                 loc="left", color=INK)
    ax.legend(handles=handles, frameon=False, fontsize=6.5, loc="upper left",
              bbox_to_anchor=(1.0, 1.0))
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / f"{out}_serial.png")
    plt.close(fig)

    par = [r for r in rows if r["p"] > 1]
    # S(p) and Karp-Flatt from the run walls (make_m2_report.py, M2_parallel.md section 3.1), so the
    # figure shows the same numbers as the report; the span walls differ by <= 0.005 in e.
    run_walls = {}
    summary = DATA / f"{out}_summary.json"
    if summary.exists():
        for r in json.loads(summary.read_text(encoding="utf-8"))[0]["rows"]:
            run_walls[r["p"]] = (r["speedup"], r["karp_flatt"])
    speed = {r["p"]: run_walls.get(r["p"], (r["speedup"], r.get("karp_flatt")))[0] for r in rows}
    kf = {r["p"]: run_walls.get(r["p"], (r["speedup"], r.get("karp_flatt")))[1] for r in par}
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), dpi=150)
    ps = [r["p"] for r in rows]
    a1.plot(ps, ps, color=MUTED, linestyle="--", linewidth=1, label="ideal S = p")
    a1.axhline(1.6, color="#c0392b", linestyle=":", linewidth=0.8, label="target S(2) ≥ 1.6")
    a1.plot(ps, [speed[p] for p in ps], marker="o", markersize=5, linewidth=2,
            color="#7b61ff", label="measured S(p), run walls")
    f2 = par[0]["span_serial_fraction"]
    grid = [1 + i / 10 for i in range(31)]
    a1.plot(grid, [1 / (f2 + (1 - f2) / p) for p in grid], color="#2a9d8f", linewidth=1.2,
            linestyle="-.", label=f"Amdahl, span serial f = {f2:.2f} (p = 2)")
    a1.axhline(1 / f2, color="#2a9d8f", linewidth=0.8, linestyle=":",
               label=f"Amdahl ceiling 1/f = {1 / f2:.1f}")
    a1.axvspan(2.5, 4.3, color="#f2f2f2", zorder=0)
    a1.text(2.55, 3.0, "Hyper-Threading\n(3–4 workers on 2 cores)", fontsize=6.5, color=MUTED)
    a1.set_xlabel("worker processes p", fontsize=8, color=INK)
    a1.set_ylabel("speed-up S(p) vs p = 1", fontsize=8, color=INK)
    a1.set_title("Speed-up against Amdahl (idle)", fontsize=9, loc="left", color=INK)
    a1.legend(frameon=False, fontsize=6.5, loc="upper left")
    a2.plot([r["p"] for r in par], [kf[r["p"]] for r in par], marker="o", markersize=5,
            linewidth=2, color="#f47230", label="Karp-Flatt e (from S, run walls)")
    a2.plot([r["p"] for r in par], [r["span_serial_fraction"] for r in par], marker="s",
            markersize=5, linewidth=2, color="#2a9d8f", label="serial seconds / T(1), from spans")
    for r in par:
        a2.text(r["p"], kf[r["p"]] + 0.02, f"{kf[r['p']]:.3f}", ha="center",
                fontsize=7, color=INK)
    a2.set_ylim(0, 0.8)
    a2.set_xlabel("worker processes p", fontsize=8, color=INK)
    a2.set_ylabel("serial fraction", fontsize=8, color=INK)
    a2.set_title("Karp-Flatt e rises with p: overhead grows, not only a fixed serial part",
                 fontsize=8.5, loc="left", color=INK)
    a2.legend(frameon=False, fontsize=6.5, loc="lower left")
    for ax in (a1, a2):
        style(ax)
        ax.set_xticks(ps if ax is a1 else [r["p"] for r in par])
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{out}_karp_flatt.png")
    plt.close(fig)


def add_rows(s: dict, git: str, flags_note: str) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    for r in s["rows"]:
        p = r["p"]
        keys = (["facts_cache_s", "serial_campaigns_s", "creator_tops_s", "single_writer_s"]
                if p == 1 else SERIAL_KEYS + ["tasks_s", "serial_s", "prefetch_s",
                                              "broadcast_build_s", "single_writer_s",
                                              "worker_idle_in_tasks_s", "task_sum_s",
                                              "task_cpu_s"])
        flags = (f"{flags_note};env={M1C}+T5_WORKERS={p}+T5_WORKER_FETCH=prefetch"
                 f"+T5_ORDER_HINT=lpt_after_m1c.json;frozen_date=2026-11-28;"
                 f"median of {r['repeats']} runs; from spans (m2_serial.py)")
        for k in keys:
            v = r.get(k)
            item = f"{s['prefix']}_p{p}_serial_{k.removesuffix('_s')}"
            if v is None or f"{item}," in existing:
                continue
            run_ids = "|".join(x["run_id"] for x in r["runs"])
            ts = r["runs"][0]["run_id"].split("-")[-2]
            rows.append([item, f"generate-all dry run, 46 campaigns: {k} (s), median",
                         r["repeats"], f"{v:.6f}", "", "", f"{v:.6f}", "", git, MAN, "", "",
                         CPU, 2, LIM, flags, run_ids, ts])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--prefix", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--rows", action="store_true")
    a.add_argument("--git", default="")
    a.add_argument("--flags", default="idle(cpu-max 20, 3 repeats)")
    args = a.parse_args()
    s = summarise(args.prefix)
    print(table_split(s), "\n")
    print(table_pieces(s), "\n")
    print(table_laws(s), "\n")
    (DATA / f"{args.out}_serial.json").write_text(json.dumps(s, indent=1) + "\n",
                                                   encoding="utf-8")
    figures(s, args.out)
    if args.rows:
        print(f"added {add_rows(s, args.git, args.flags)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
