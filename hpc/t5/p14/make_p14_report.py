"""P14 (worker freshness): tables, figures and results rows from the flow smokes.

    hpc/t5/.venv/Scripts/python hpc/t5/p14/make_p14_report.py [--rows]

Reads reports/data/flows_<flow>_*.json whose label is p14_smoke_{b_base1,b_base2,b_warm,c_base,
c_warm} (and the idle baseline's baseline_e_creator_r* / baseline_e_brand_r* for reference), each
run's span files (profiles/spans/<run_id>*.jsonl: flow.ml_process / flow.ml_import per ML step),
and the import-time files p14_import_*.txt. Writes reports/data/p14_smoke_tables.md and
p14_smoke_summary.json, figures/p14_startup_work.png and p14_freshness.png, and with --rows
appends the measurements to results.csv (C1 columns).
"""

from __future__ import annotations

import argparse
import csv
import glob
import io
import json
import re
import statistics
import subprocess
from collections import defaultdict
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA, FIG, CSV = T5 / "reports" / "data", T5 / "figures", T5 / "results.csv"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
FULLY = {"creator": ("B1", "B5b"), "brand": ("C1", "C4")}
ML_STEPS = {"B4": "worker_tick", "B6": "search_creator", "B7": "clusters",
            "C3b": "embed_pending", "C4": "search_rebuild"}
WAITS = (0, 150, 300)


def runs_by_label() -> dict[str, dict]:
    out = {}
    for f in glob.glob(str(DATA / "flows_*_flow-*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        lab = d.get("label")
        if lab and (lab not in out or d["run_id"] > out[lab]["run_id"]):
            out[lab] = d  # the newest run of a label (run ids sort by their UTC stamp)
    return out


def spans_of(run_id: str) -> list[dict]:
    out = []
    for p in glob.glob(str(REPO / "profiles" / "spans" / f"{run_id}*.jsonl")):
        out += [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines()
                if x.strip()]
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def summarise(d: dict) -> dict:
    """Per step: median wall; per ML step (cold): process, imports, work, spawn + exit; per event:
    fully matchable seconds (first step start .. end of the fully-matchable step, summed walls)."""
    steps = defaultdict(list)
    events = defaultdict(list)
    for s in d["steps"]:
        steps[s["step"]].append(float(s["wall_s"]))
        events[s["event"]].append(s)
    first, last = FULLY[d["flow"]]
    fully = []
    for rows in events.values():
        names = [r["step"] for r in rows]
        if last in names:
            fully.append(sum(float(r["wall_s"]) for r in rows[:names.index(last) + 1]))
    sp = spans_of(d["run_id"])
    imports = {s["parent_id"]: s["wall_s"] for s in sp if s.get("span") == "flow.ml_import"}
    ml = defaultdict(list)
    for s in sp:
        if s.get("span") == "flow.ml_process":
            step = (s.get("attrs") or {}).get("step")
            imp = imports.get(s["span_id"])
            ml[step].append((s["wall_s"], imp))
    split = {}
    for code, step in ML_STEPS.items():
        vals = ml.get(step)
        wall = med(steps.get(code, []))
        if vals and wall is not None:
            proc, imp = med([v[0] for v in vals]), med([v[1] for v in vals])
            split[code] = {"step_s": wall, "process_s": proc, "imports_s": imp,
                           "work_s": proc - (imp or 0), "spawn_exit_s": wall - proc}
        elif wall is not None:
            split[code] = {"step_s": wall, "process_s": None, "imports_s": 0.0,
                           "work_s": wall, "spawn_exit_s": 0.0}
    warm = d.get("worker_warm") or {}
    if warm:
        for code in ("B4", "C3b", "C4"):
            if code in split:  # warm: no spawn, no import inside the step
                split[code].update(imports_s=0.0, spawn_exit_s=0.0, work_s=split[code]["step_s"])
    return {"label": d["label"], "flow": d["flow"], "run_id": d["run_id"],
            "events": len(events), "steps_p50": {k: med(v) for k, v in steps.items()},
            "fully_matchable_s": fully, "fully_matchable_p50": med(fully),
            "ml_split": split, "warm": warm or None, "flags": d.get("flags") or {}}


def import_top(name: str, n: int = 10) -> tuple[float, list[tuple[float, str]]]:
    f = DATA / name
    if not f.exists():
        return 0.0, []
    rows = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"import time:\s+(\d+) \|\s+(\d+) \|( *)(\S+)", line)
        if m:
            rows.append((int(m.group(2)) / 1e6, len(m.group(3)), m.group(4)))
    total = sum(r[0] for r in rows if r[1] <= 1)
    return total, [(c, nm) for c, d, nm in sorted([r for r in rows if r[1] <= 3],
                                                  key=lambda r: -r[0])[:n]]


def md(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join("---" if i == 0 else "---:" for i in range(len(head))) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def f(x, d=2):
    return "–" if x is None else f"{x:,.{d}f}"


def figures(sums: dict[str, dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def style(ax):
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)

    show = {"baseline_e_creator_r1": "idle baseline (5 events)", "p14_ref_b": "cold, smoke (5 events)",
            "p14_smoke_b_warm5": "warm worker, smoke (5 events)"}
    rows = [(show[lab], s) for lab, s in sums.items() if lab in show]
    if rows:
        fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
        parts = [("spawn_exit_s", "process spawn + exit", "#bdbdbd"),
                 ("imports_s", "imports (fresh ML step process)", "#f47230"),
                 ("work_s", "real work", "#7b61ff")]
        ticks, names, y = [], [], 0.0
        for title, s in rows:
            for code in ("B4", "B6", "B7"):
                sp = s["ml_split"].get(code) or {}
                left = 0.0
                for key, name, color in parts:
                    v = sp.get(key) or 0.0
                    ax.barh(y, v, left=left, color=color, height=0.6, edgecolor="white",
                            linewidth=2, label=name if not ticks else None)
                    left += v
                warm = bool(s["warm"]) and code in ("B6", "B7")
                ax.text(left + 0.4, y, "inside the warm B4 tick" if warm else f"{left:.1f} s",
                        va="center", fontsize=7, color=MUTED if warm else INK)
                ticks.append(y)
                names.append(f"{title} · {code}")
                y += 1
            y += 0.6
        ax.set_yticks(ticks, names, fontsize=7.5)
        ax.invert_yaxis()
        ax.set_xlabel("seconds per step, median of the run's events (s)", fontsize=8, color=INK)
        ax.set_title("Flow B ML steps: start-up vs real work (fresh processes vs one warm worker)",
                     fontsize=9, loc="left", color=INK)
        ax.legend(frameon=False, fontsize=7, loc="lower right")
        style(ax)
        fig.text(0.01, 0.01, f"{HW} · smoke runs not idle-gated", fontsize=6.5, color=MUTED)
        fig.tight_layout(rect=(0, 0.04, 1, 1))
        fig.savefig(FIG / "p14_startup_work.png")
        plt.close(fig)

    cands = [(show[lab], s) for lab, s in sums.items() if lab in show
             and s["fully_matchable_p50"] is not None]
    if cands:
        fig, ax = plt.subplots(figsize=(8.5, 3.4), dpi=150)
        xs = range(len(WAITS))
        width = 0.8 / len(cands)
        colors = ["#bdbdbd", "#8d8d8d", "#2a9d8f"]
        for k, (title, s) in enumerate(cands):
            vals = [s["fully_matchable_p50"] + w for w in WAITS]
            ax.bar([x + k * width for x in xs], vals, width=width, color=colors[k % 3],
                   edgecolor="white", linewidth=2, label=title)
            for x, v in zip(xs, vals, strict=True):
                ax.text(x + k * width, v + 4, f"{v:.0f}", ha="center", fontsize=6.5)
        ax.set_xticks([x + width * (len(cands) - 1) / 2 for x in xs],
                      [f"tick wait {w} s" for w in WAITS], fontsize=8)
        ax.set_ylabel("new creator fully matchable (s)", fontsize=8, color=INK)
        ax.set_title("Flow B freshness: measured + modelled 5-minute tick wait", fontsize=9,
                     loc="left", color=INK)
        ax.legend(frameon=False, fontsize=7, loc="upper left")
        style(ax)
        fig.text(0.01, 0.01, f"{HW} · warm: the worker's one-off start (≈ 19-29 s) excluded",
                 fontsize=6.5, color=MUTED)
        fig.tight_layout(rect=(0, 0.05, 1, 1))
        fig.savefig(FIG / "p14_freshness.png")
        plt.close(fig)


def add_rows(sums: dict[str, dict], git: str) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []

    def add(item, setting, value, flags, run_id, peak=None):
        if value is None or f"{item}," in existing:
            return
        ts = run_id.split("-")[2] if run_id.count("-") >= 2 else ""
        rows.append([item, setting, 1, f"{float(value):.6f}", "", peak or "",
                     f"{float(value):.6f}", "", git, MAN, "", "", CPU, 2, LIM, flags, run_id, ts])

    for lab, s in sums.items():
        if not lab.startswith("p14_"):
            continue
        fl = ("smoke(not idle-gated);flow " + s["flow"] + f", {s['events']} events;"
              + ("+".join(f"{k}={v}" for k, v in s["flags"].items()) or "flags off"))
        peak = (s["warm"] or {}).get("peak_rss_tree_mb")
        add(f"{lab}_fully_matchable_p50", f"flow {s['flow']}: fully matchable p50 (s)",
            s["fully_matchable_p50"], fl, s["run_id"], peak)
        for code, sp in s["ml_split"].items():
            for key in ("step_s", "imports_s", "work_s", "spawn_exit_s"):
                add(f"{lab}_{code}_{key}", f"flow {s['flow']} step {code}: {key} p50",
                    sp.get(key), fl, s["run_id"], peak)
        if s["warm"]:
            add(f"{lab}_warm_start_s", "warm worker start (import + runtimes), once per run",
                s["warm"].get("start_s"), fl, s["run_id"], peak)
            add(f"{lab}_warm_peak_rss_tree", "warm worker peak RSS incl. children (MB)",
                peak, fl, s["run_id"], peak)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rows", action="store_true")
    p.add_argument("--git", default="")
    a = p.parse_args()
    by = runs_by_label()
    order = ["baseline_e_creator_r1", "p14_smoke_b_base1", "p14_smoke_b_base2", "p14_smoke_b_warm",
             "p14_ref_b", "p14_smoke_b_warm5",
             "baseline_e_brand_r1", "p14_smoke_c_base", "p14_smoke_c_warm"]
    sums = {lab: summarise(by[lab]) for lab in order if lab in by}
    out = []
    for flow, codes in (("creator", ("B4", "B6", "B7")), ("brand", ("C3b", "C4"))):
        rows = []
        for lab, s in sums.items():
            if s["flow"] != flow:
                continue
            for code in codes:
                sp = s["ml_split"].get(code)
                if sp:
                    rows.append([lab, code, f(sp["step_s"]), f(sp["spawn_exit_s"]),
                                 f(sp["imports_s"]), f(sp["work_s"])])
        out.append(md(["run", "step", "step wall p50 (s)", "spawn + exit (s)", "imports (s)",
                       "real work (s)"], rows))
        out.append(md(["run", "events", "fully matchable p50 (s)"]
                      + [f"+ {w} s tick wait (s)" for w in WAITS[1:]]
                      + ["warm start, once (s)", "warm peak RSS incl. children (MB)"],
                      [[lab, s["events"], f(s["fully_matchable_p50"])]
                       + [f((s["fully_matchable_p50"] or 0) + w) for w in WAITS[1:]]
                       + [f((s["warm"] or {}).get("start_s")),
                          f((s["warm"] or {}).get("peak_rss_tree_mb"), 0)]
                       for lab, s in sums.items() if s["flow"] == flow]))
    imp_rows = []
    for name, title in (("p14_import_worker_cli_before.txt", "worker CLI"),
                        ("p14_import_worker_tick_before.txt", "worker tick path"),
                        ("p14_import_app_main.txt", "API app (app.main)"),
                        ("p14_import_torch_st.txt", "torch + sentence_transformers")):
        total, top = import_top(name)
        imp_rows.append((title, total, top))
        out.append(f"**{title}** (`{name}`): total {total:.2f} s\n\n" + md(
            ["module", "cumulative (s)"], [[nm, f(c)] for c, nm in top]))
    (DATA / "p14_smoke_tables.md").write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print("\n\n".join(out))
    (DATA / "p14_smoke_summary.json").write_text(json.dumps(
        {"runs": sums, "imports": [{"what": t, "total_s": tot, "top": top}
                                   for t, tot, top in imp_rows]}, indent=1, default=str)
        + "\n", encoding="utf-8")
    figures(sums)
    if a.rows:
        git = a.git or subprocess.run(["git", "rev-parse", "HEAD"], cwd=T5, capture_output=True,
                                      text=True, check=True).stdout.strip() + "+dirty(P14)"
        print(f"added {add_rows(sums, git)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
