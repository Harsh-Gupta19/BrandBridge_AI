"""Cumulative chart: baseline -> M1 -> M1c -> M2 (p = 3), measured vs the reports' projections.

    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_cumulative.py [--rows]

Measured (all idle profile, CPU gate 20%): the generate-all dry run over the 46 pinned campaigns,
the discovery.generate_all span, p50 of 3 repeats:
  baseline, after_m1, after_m1c  reports/data/<tag>_summary.json (generate.runs[].total_s)
  M2, p = 3                      reports/data/after_m2_serial.json (row p = 3, wall_s)
Projections, written before each run:
  M1   data/m1_amdahl.json projected_total_s (M1_brief_facts.md section 5, ~2x)
  M1c  data/m1c_amdahl.json generate_all conservative / optimistic total_s (M1c_vectorise.md)
  M2   the design target S(2) >= 1.6, applied to the measured after_m1c wall
Writes figures/t5_cumulative.png, reports/data/t5_cumulative.json, and with --rows appends the
after_m1c stage rows (as after_m1's) and the cumulative rows to results.csv.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import statistics
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA, FIG, CSV = T5 / "reports" / "data", T5 / "figures", T5 / "results.csv"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
MEAS, PROJ = "#257de0", "#f47230"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
M1C_ENV = ("T5_BRIEF_ONCE=1+T5_FACTS_ONCE=1+T5_KEYWORD_ONCE=1+T5_EVIDENCE_LAZY=1"
           "+T5_INPUTS_ONCE=1+T5_RULES_VEC=1")
M2_TARGET = 1.6


def j(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def measured_tag(tag: str) -> dict:
    s = j(f"{tag}_summary.json")
    runs = s["generate"]["runs"]
    return {"wall_s": statistics.median(r["total_s"] for r in runs),
            "run_ids": [r["run_id"] for r in runs], "summary": s}


def build() -> dict:
    base, m1, m1c = (measured_tag(t) for t in ("baseline", "after_m1", "after_m1c"))
    m2row = next(r for r in j("after_m2_serial.json")["rows"] if r["p"] == 3)
    m1p = j("m1_amdahl.json")["projected_total_s"]
    m1cp = j("m1c_amdahl.json")["generate_all"]
    m2p = m1c["wall_s"] / M2_TARGET
    steps = [
        {"step": "baseline", "tag": "baseline", "measured_s": base["wall_s"],
         "proj_lo_s": None, "proj_hi_s": None, "proj_basis": "–", "run_ids": base["run_ids"]},
        {"step": "M1 (M1a + M1b)", "tag": "after_m1", "measured_s": m1["wall_s"],
         "proj_lo_s": m1p, "proj_hi_s": m1p,
         "proj_basis": "Amdahl from baseline stages (M1_brief_facts.md §5)",
         "run_ids": m1["run_ids"]},
        {"step": "M1c (all M1c flags)", "tag": "after_m1c", "measured_s": m1c["wall_s"],
         "proj_lo_s": m1cp["optimistic"]["total_s"], "proj_hi_s": m1cp["conservative"]["total_s"],
         "proj_basis": "bench + smoke factors on after_m1 stages (M1c_vectorise.md)",
         "run_ids": m1c["run_ids"]},
        {"step": "M2, p = 3", "tag": "after_m2", "measured_s": m2row["wall_s"],
         "proj_lo_s": m2p, "proj_hi_s": m2p,
         "proj_basis": "target S(2) ≥ 1.6 on the measured after_m1c wall",
         "run_ids": [r["run_id"] for r in m2row["runs"]]},
    ]
    if (DATA / "final_summary.json").is_file():
        fin = measured_tag("final")
        steps.append({"step": "final\n(all flags)", "tag": "final",
                      "measured_s": fin["wall_s"], "proj_lo_s": m2row["wall_s"],
                      "proj_hi_s": m2row["wall_s"],
                      "proj_basis": "sum of parts: the after_m2 wall (the same matching flags; "
                                    "the search, ingest and worker flags don't run in "
                                    "generate-all)", "run_ids": fin["run_ids"]})
    b = base["wall_s"]
    prev = None
    for s in steps:
        s["cum_speedup"] = b / s["measured_s"]
        s["step_speedup"] = prev / s["measured_s"] if prev else None
        s["proj_cum_lo"] = b / s["proj_hi_s"] if s["proj_hi_s"] else None
        s["proj_cum_hi"] = b / s["proj_lo_s"] if s["proj_lo_s"] else None
        prev = s["measured_s"]
    return {"steps": steps, "m1c_summary": m1c["summary"]}


def table(steps: list[dict]) -> str:
    lines = [("| Step | Measured wall p50 (s) | Step speed-up | Cumulative vs baseline | "
              "Projected wall (s) | Projected cumulative | Projection basis |"),
             "|---|---:|---:|---:|---:|---:|---|"]
    for s in steps:
        if s["proj_lo_s"] is None:
            pw = pc = "–"
        elif s["proj_lo_s"] == s["proj_hi_s"]:
            pw, pc = f"{s['proj_lo_s']:.2f}", f"{s['proj_cum_hi']:.2f}×"
        else:
            pw = f"{s['proj_lo_s']:.2f}–{s['proj_hi_s']:.2f}"
            pc = f"{s['proj_cum_lo']:.2f}–{s['proj_cum_hi']:.2f}×"
        st = f"{s['step_speedup']:.2f}×" if s["step_speedup"] else "–"
        lines.append(f"| {s['step'].replace(chr(10), ' ')} | **{s['measured_s']:.2f}** | {st} | "
                     f"**{s['cum_speedup']:.2f}×** | {pw} | {pc} | {s['proj_basis']} |")
    return "\n".join(lines)


def figure(steps: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    xs = list(range(len(steps)))
    labels = [s["step"] for s in steps]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.4), dpi=150)
    for ax, key, pk_lo, pk_hi, ylab, title in (
            (a1, "measured_s", "proj_lo_s", "proj_hi_s", "generate-all wall, p50 (s)",
             "Wall time per step (log scale)"),
            (a2, "cum_speedup", "proj_cum_lo", "proj_cum_hi", "speed-up vs baseline (×)",
             "Cumulative speed-up vs baseline")):
        ys = [s[key] for s in steps]
        ax.plot(xs, ys, marker="o", markersize=6, linewidth=2, color=MEAS, label="measured (idle)")
        for x, y in zip(xs, ys, strict=True):
            ax.annotate(f"{y:.1f} s" if key == "measured_s" else f"{y:.2f}×", (x, y),
                        textcoords="offset points",
                        xytext=(-9, -3) if key == "measured_s" else (0, 9),
                        ha="right" if key == "measured_s" else "center", fontsize=7.5,
                        color=INK)
        px = [x for x, s in zip(xs, steps, strict=True) if s[pk_lo] is not None]
        lo = [s[pk_lo] for s in steps if s[pk_lo] is not None]
        hi = [s[pk_hi] for s in steps if s[pk_hi] is not None]
        mid = [(a + b) / 2 for a, b in zip(lo, hi, strict=True)]
        ax.errorbar(px, mid, yerr=[[m - a for m, a in zip(mid, lo, strict=True)],
                                   [b - m for m, b in zip(mid, hi, strict=True)]],
                    fmt="D", markersize=5, color=PROJ, ecolor=PROJ, elinewidth=2, capsize=4,
                    linestyle="none", label="projection (range where one was given)")
        ax.set_xticks(xs, labels, fontsize=7.5)
        ax.set_ylabel(ylab, fontsize=8, color=INK)
        ax.set_title(title, fontsize=9, loc="left", color=INK)
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)
        ax.legend(frameon=False, fontsize=7, loc="upper left" if key == "cum_speedup"
                  else "upper right")
    a1.set_yscale("log")
    a1.set_ylim(30, 600)
    a1.set_yticks([40, 50, 75, 100, 200, 400], ["40", "50", "75", "100", "200", "400"])
    a1.minorticks_off()
    a1.set_xlim(-0.75, len(steps) - 0.7)
    a2.set_ylim(0, 10)
    fig.text(0.01, 0.01, f"{HW} · 46 campaigns × 1,382 creators · discovery.generate_all span, "
             "p50 of 3 idle runs · M2 and final at p = 3\nfinal = t5-final (4299bae8), every "
             "flag on; pre-flight 6.67 % (> 5 %, short burst before the run)", fontsize=6.5,
             color=MUTED)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(FIG / "t5_cumulative.png")
    plt.close(fig)


def m1c_flags(s: dict) -> str:
    cpu = s.get("cpu_load") or {}
    st = s["steps"]
    means = [float(v["cpu_mean_pct"]) for k, v in st.items() if k.startswith("a_dry")]
    maxs = [float(v["cpu_max_pct"]) for k, v in st.items() if k.startswith("a_dry")]
    return (f"after_m1c;profile=idle;cpu_gate<=20.0%;preflight_cpu_mean={cpu.get('mean_pct')}%;"
            f"preflight_cpu_max={cpu.get('max_pct')}%;power=High performance;"
            f"frozen_date=2026-11-28;env={M1C_ENV};step_cpu_mean={statistics.mean(means):.1f}%;"
            f"step_cpu_max={max(maxs):.1f}%")


def add_rows(out: dict) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    s = out["m1c_summary"]
    m1c = next(x for x in out["steps"] if x["tag"] == "after_m1c")
    flags = m1c_flags(s)
    ids = ";".join(m1c["run_ids"])
    ts = s["steps"]["a_dry_r1"]["start_utc"]
    git = "57e975f0e6bf30286ec8e703fbb204d61bcc19e6"
    for st in s["generate_stage_table"]:
        name = st["stage"].strip("*")
        item = f"after_m1c_generate_{name}" if name.startswith("match.") else None
        if item is None or f"{item}," in existing:
            continue
        rows.append([item, (f"generate-all dry run, 46 pinned campaigns; stage {name} (sum over "
                      "campaigns)"), 3, f"{st['p50_s']:.6f}", "", "", f"{st['p50_s']:.6f}",
                     f"{st['p95_s']:.6f}", git, MAN, "", "", CPU, 2, LIM, flags, ids, ts])
    for x in out["steps"]:
        item = f"t5_cumulative_{x['tag']}_wall"
        if f"{item}," in existing:
            continue
        rows.append([item, (f"generate-all dry run, 46 campaigns, {x['step'].replace(chr(10), ' ')}: wall p50 (s); "
                      f"cumulative {x['cum_speedup']:.4f}x vs baseline"), len(x["run_ids"]),
                     f"{x['measured_s']:.6f}", "", "", f"{x['measured_s']:.6f}", "", "", MAN, "",
                     "", CPU, 2, LIM,
                     f"cumulative;profile=idle;from {x['tag']} (make_cumulative.py)",
                     ";".join(x["run_ids"]), ""])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--rows", action="store_true")
    args = a.parse_args()
    out = build()
    print(table(out["steps"]))
    (DATA / "t5_cumulative.json").write_text(
        json.dumps({"steps": out["steps"]}, indent=1) + "\n", encoding="utf-8")
    figure(out["steps"])
    if args.rows:
        print(f"added {add_rows(out)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
