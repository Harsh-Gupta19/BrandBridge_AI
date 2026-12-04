"""Baseline vs an after-run for the ingest step (g) and the flow steps (e), and the pipelines chart.

Called by make_compare.py (--ingest / --flows / --pipelines); writes
reports/data/compare_<base>_vs_<after>_{ingest,flows}.{json,md}, figures/compare_<after>_ingest.png,
compare_<after>_flows.png and t5_pipelines.png.

Work is measured from the spans (ingest: the product_docs load; flows: per event, the seconds from
the first step to the end of the fully-matchable step), with the runner's step time (which also
holds the clone, imports and process exit) as a secondary column. Core-seconds = step wall x mean
system CPU % (the step sampler, whole machine) x 4 logical threads.
"""

from __future__ import annotations

import glob
import json
import statistics
from collections import defaultdict
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA, FIG = T5 / "reports" / "data", T5 / "figures"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BASE_C, AFTER_C = "#bdbdbd", "#257de0"
INGEST_STAGES = ("extract", "chunk", "embed", "write", "other")
FULLY = {"creator": "B5b", "brand": "C4"}
ML_STEPS = {"creator": ("B4", "B6", "B7"), "brand": ("C3b", "C4")}
ML_NAMES = {"B4": "worker_tick", "B6": "search_creator", "B7": "clusters",
            "C3b": "embed_pending", "C4": "search_rebuild"}
HARNESS_ONLY_S = 10.8  # P14_worker.md section 0: the API-app import in three ML processes


def j(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def steps_tsv(tag: str) -> dict[str, tuple[float, float]]:
    out = {}
    f = DATA / f"{tag}_steps.tsv"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines()[1:]:
            c = line.split("\t")
            out[c[0]] = (float(c[3]), float(c[5]))
    return out


def core_s(step: tuple[float, float] | None) -> float | None:
    return step[0] * step[1] / 100 * 4 if step else None


def spans(run_id: str) -> list[dict]:
    out = []
    for p in glob.glob(str(REPO / "profiles" / "spans" / f"{run_id}*.jsonl")):
        out += [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines()
                if x.strip()]
    return [s for s in out if s.get("type") == "span"]


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def cv(values: list[float]) -> float | None:
    return statistics.stdev(values) / statistics.mean(values) if len(values) > 1 else None


def preflight(tag: str) -> dict:
    f = DATA / f"{tag}_preflight.json"
    if not f.exists():
        return {}
    d = j(f)
    return {"mean_pct": d["cpu_load"]["mean_pct"], "max_pct": d["cpu_load"]["max_pct"],
            "warning": (d.get("profile") or {}).get("warning"),
            "top_processes": d.get("top_processes") or []}


def fmt(x, nd=2):
    if x is None:
        return "–"
    return f"{x:,.{nd}f}" if isinstance(x, float) else f"{x:,}" if isinstance(x, int) else str(x)


def md(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join("---" if i == 0 else "---:" for i in range(len(head))) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def _style(ax):
    ax.grid(color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=INK, labelsize=7)


# ---------------------------------------------------------------- ingest (step g)

def ingest_stages_from_spans(run_id: str) -> dict:
    tot = defaultdict(float)
    enc_n = enc_texts = 0
    for s in spans(run_id):
        if s["span"] in ("ingest.document", "ingest.group"):
            tot["document"] += s["wall_s"]
            enc_n += s.get("enc_n", 0)
            enc_texts += s.get("enc_texts", 0)
        elif s["span"].startswith("ingest.") and s["span"][7:] in INGEST_STAGES:
            tot[s["span"][7:]] += s["wall_s"]
    out = {k: round(tot[k], 3) for k in ("document", *INGEST_STAGES[:-1])}
    out["other"] = round(tot["document"] - sum(tot[k] for k in INGEST_STAGES[:-1]), 3)
    out.update(encode_calls=enc_n, encode_texts=enc_texts,
               texts_per_call=round(enc_texts / enc_n, 3) if enc_n else None)
    return out


def ingest_side(d: dict, step: tuple | None, label: str) -> dict:
    st = d.get("stages") or ingest_stages_from_spans(d["run_id"])
    b = d.get("batching") or {}
    docs, chunks = d.get("pdfs_found", 200), d.get("chunks", 926)
    side = {"label": label, "run_id": d["run_id"], "work_s": d["wall_s"], "stages": st,
            "docs_per_s": docs / d["wall_s"], "chunks_per_s": chunks / d["wall_s"],
            "commits": d.get("commits", docs + 1), "encode_calls": st["encode_calls"],
            "texts_per_call": st["texts_per_call"],
            "batch_fill_pct": b.get("batch_fill_pct", round(100 * chunks / (64 * docs), 2)),
            "padding_waste_pct": b.get("padding_waste_pct"),
            "process_cpu_s": d.get("process_cpu_s"), "peak_rss_mb": d.get("peak_rss_mb"),
            "documents": docs, "chunks": chunks}
    if step:
        side.update(step_s=step[0], step_cpu_mean_pct=step[1], core_s=core_s(step),
                    core_s_per_1000_pdfs=core_s(step) / docs * 1000)
    return side


def ingest_compare(base: str, after: str) -> int:
    b_steps, a_steps = steps_tsv(base), steps_tsv(after)
    b = ingest_side(j(DATA / f"{base}_g_ingest.json"), b_steps.get("g_ingest"), "baseline")
    afters = [ingest_side(j(DATA / f"{after}_g_ingest{suf}.json"),
                          a_steps.get(f"g_ingest{suf}"), f"r{n}")
              for n, suf in ((1, ""), (2, "_r2")) if (DATA / f"{after}_g_ingest{suf}.json").exists()]
    smoke = {}
    for lab in ("p13_smoke_base3", "p13_smoke_all"):
        f = DATA / f"{lab}.json"
        if f.exists():
            smoke[lab] = j(f)["wall_s"]
    mean_work = statistics.mean(x["work_s"] for x in afters)
    out = {"base": b, "after": afters, "preflight": {base: preflight(base), after: preflight(after)},
           "measured_speedup_work": b["work_s"] / mean_work,
           "measured_speedup_per_run": [b["work_s"] / x["work_s"] for x in afters],
           "smoke_speedup": (smoke["p13_smoke_base3"] / smoke["p13_smoke_all"]
                             if len(smoke) == 2 else None),
           "estimated_speedup": {"before_building": "1.4-1.6x", "amdahl_from_smokes": 1.61},
           "cv_work": cv([x["work_s"] for x in afters]),
           "checks": {"same_chunks": _check(DATA / f"{after}_g_same_chunks.json")}}
    name = f"compare_{base}_vs_{after}_ingest"
    (DATA / f"{name}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                       encoding="utf-8")
    sides = [b, *afters]
    rows = [[s["label"], fmt(s["work_s"], 1), fmt(s.get("step_s"), 0),
             *(fmt(s["stages"][k], 1) for k in INGEST_STAGES), fmt(s["docs_per_s"], 3),
             fmt(s["chunks_per_s"], 2), s["encode_calls"], fmt(s["texts_per_call"], 2),
             fmt(s["batch_fill_pct"], 1), fmt(s["padding_waste_pct"], 1), s["commits"],
             fmt(s.get("step_cpu_mean_pct"), 1), fmt(s.get("core_s"), 0),
             fmt(s.get("core_s_per_1000_pdfs"), 0), fmt(s["process_cpu_s"], 0),
             fmt(s["peak_rss_mb"], 0)] for s in sides]
    text = md(["run", "ingest work (s)", "step (s)", *(f"{k} (s)" for k in INGEST_STAGES),
               "PDFs/s", "chunks/s", "encode calls", "texts/call", "batch fill (%)",
               "padding waste (%)", "commits", "step CPU mean (%)", "core-s",
               "core-s per 1,000 PDFs", "process CPU (s)", "peak RSS (MB)"], rows)
    (DATA / f"{name}.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(json.dumps({k: out[k] for k in ("measured_speedup_work", "measured_speedup_per_run",
                                          "smoke_speedup", "cv_work", "checks")}))
    _fig_ingest(b, afters, after)
    return 0


def _check(path: Path) -> str:
    if not path.exists():
        return "not run"
    return "PASS" if j(path).get("ok") else "FAIL"


def _fig_ingest(b, afters, after) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"extract": "#264653", "chunk": "#2a9d8f", "embed": "#7b61ff", "write": "#f47230",
              "other": "#bdbdbd"}
    runs = [("baseline (idle)", b)] + [(f"after_ingest {x['label']}", x) for x in afters]
    fig, ax = plt.subplots(figsize=(9.5, 2.9), dpi=150)
    for y, (_, s) in enumerate(runs):
        left = 0.0
        for k in INGEST_STAGES:
            v = s["stages"][k]
            ax.barh(y, v, left=left, color=colors[k], height=0.55, edgecolor="white",
                    linewidth=2, label=k if y == 0 else None)
            left += v
        ax.text(left + 3, y, f"{s['work_s']:.0f} s · {s['commits']} commits · "
                f"{s['encode_calls']} encode calls", va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(runs)), [n for n, _ in runs], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, b["work_s"] * 1.45)
    ax.set_xlabel("ingest work, 200 synthetic PDFs (s)", fontsize=8, color=INK)
    ax.set_title("Ingestion stages: baseline vs after_ingest (idle runs)", fontsize=9, loc="left",
                 color=INK)
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.24),
              ncol=5)
    _style(ax)
    fig.text(0.01, 0.01, f"{HW} · idle profile, gate 20 %", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / f"compare_{after}_ingest.png")
    plt.close(fig)


# ---------------------------------------------------------------- flows (step e)

def flow_runs(prefix: str, flow: str) -> list[dict]:
    best: dict[str, dict] = {}
    for f in glob.glob(str(DATA / f"flows_{flow}_flow-*.json")):
        d = j(Path(f))
        lab = d.get("label") or ""
        if lab.startswith(f"{prefix}_e_{flow}_r") and (lab not in best
                                                      or d["run_id"] > best[lab]["run_id"]):
            best[lab] = d
    return [best[k] for k in sorted(best)]


def flow_side(runs: list[dict], tag: str, flow: str) -> dict:
    steps_all = steps_tsv(tag)
    events, per_run, step_walls = [], [], defaultdict(list)
    ml = defaultdict(lambda: defaultdict(list))
    runs_out = []
    for d in runs:
        by_ev = defaultdict(list)
        for s in d["steps"]:
            by_ev[s["event"]].append(s)
            step_walls[s["step"]].append(float(s["wall_s"]))
        fresh = []
        for rows in by_ev.values():
            names = [r["step"] for r in rows]
            if FULLY[flow] in names:
                fresh.append(sum(float(r["wall_s"]) for r in rows[:names.index(FULLY[flow]) + 1]))
        events += fresh
        sp = spans(d["run_id"])
        imports = {s["parent_id"]: s["wall_s"] for s in sp if s["span"] == "flow.ml_import"}
        for s in sp:
            if s["span"] == "flow.ml_process":
                step = (s.get("attrs") or {}).get("step")
                ml[step]["process"].append(s["wall_s"])
                ml[step]["imports"].append(imports.get(s["span_id"]) or 0.0)
        label = d["label"].removeprefix(f"{tag}_")
        st = steps_all.get(label)
        w = d.get("worker_warm") or {}
        reqs = [r.get("round_trip_s") for r in w.get("requests", [])]
        runs_out.append({"label": label, "run_id": d["run_id"], "events": len(fresh),
                         "fully_p50_s": statistics.median(fresh) if fresh else None,
                         "run_total_s": d["total_s"], "step_s": st[0] if st else None,
                         "step_cpu_mean_pct": st[1] if st else None, "core_s": core_s(st),
                         "core_s_per_event": core_s(st) / len(fresh) if st and fresh else None,
                         "warm_start_s": w.get("start_s"), "warm_import_s": w.get("import_s"),
                         "first_request_s": reqs[0] if reqs else None,
                         "later_requests_p50_s": statistics.median(reqs[1:]) if len(reqs) > 1
                         else None,
                         "peak_rss_tree_mb": w.get("peak_rss_tree_mb"),
                         "peak_rss_process_mb": w.get("peak_rss_process_mb")})
        per_run.append(statistics.mean(fresh) if fresh else None)
    split = {}
    for code in ML_STEPS[flow]:
        wall = statistics.median(step_walls[code]) if step_walls.get(code) else None
        m = ml.get(ML_NAMES[code])
        if m and wall is not None:
            proc, imp = statistics.median(m["process"]), statistics.median(m["imports"])
            split[code] = {"step_s": wall, "spawn_exit_s": wall - proc, "imports_s": imp,
                           "work_s": proc - imp}
        elif wall is not None:
            split[code] = {"step_s": wall, "spawn_exit_s": 0.0, "imports_s": 0.0, "work_s": wall}
    return {"tag": tag, "flow": flow, "runs": runs_out, "events": len(events),
            "fully_p50_s": pct(events, 50), "fully_p95_s": pct(events, 95),
            "fully_p99_s": pct(events, 99), "fully_mean_s": statistics.mean(events),
            "cv_run_means": cv([x for x in per_run if x is not None]),
            "ml_split": split, "steps_p50": {k: statistics.median(v) for k, v in step_walls.items()},
            "core_s_per_event": statistics.mean([r["core_s_per_event"] for r in runs_out
                                                 if r["core_s_per_event"] is not None] or [0])}


def flows_compare(base: str, after: str) -> int:
    out = {"preflight": {base: preflight(base), after: preflight(after)}}
    for flow in ("creator", "brand"):
        b = flow_side(flow_runs(base, flow), base, flow)
        a = flow_side(flow_runs(after, flow), after, flow)
        out[flow] = {"base": b, "after": a, "measured_speedup_p50": b["fully_p50_s"] / a["fully_p50_s"]}
    b, a = out["creator"]["base"], out["creator"]["after"]
    ml_b = sum(b["ml_split"][c]["step_s"] for c in ML_STEPS["creator"])
    in_request = b["fully_p50_s"] - ml_b
    r23 = [r for r in a["runs"] if not r["label"].endswith("_r1")] or a["runs"]
    load = statistics.median([r["first_request_s"] - r["later_requests_p50_s"] for r in r23])
    warm_work = a["ml_split"]["B4"]["step_s"]
    spawn = b["ml_split"]["B4"]["spawn_exit_s"]
    prod_imports = b["ml_split"]["B4"]["imports_s"] * 15.0 / 19.8  # P14 section 0 ratio
    deploy = in_request + spawn + prod_imports + load + warm_work
    out["headline"] = {
        "a_like_for_like_before_s": b["fully_p50_s"] - HARNESS_ONLY_S,
        "b_deployable_today_s": deploy,
        "b_parts": {"in_request_s": in_request, "spawn_exit_s": spawn,
                    "production_imports_s": prod_imports, "model_load_s": load,
                    "work_s": warm_work},
        "c1_polling_10s_worst_s": a["fully_p50_s"] + 10.0,
        "c2_event_trigger_s": a["fully_p50_s"],
    }
    out["checks"] = {
        **{f"same_predictions_r{n}": _check(DATA / f"{after}_e_same_predictions_r{n}.json")
           for n in (1, 2, 3)},
        **{c: _check(DATA / f"{after}_check_{c}.json")
           for c in ("same_scores", "same_exclusions", "same_opportunities", "same_stored")}}
    name = f"compare_{base}_vs_{after}_flows"
    (DATA / f"{name}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                       encoding="utf-8")
    print(json.dumps({"creator": {k: out["creator"][k] for k in ("measured_speedup_p50",)},
                      "brand": {k: out["brand"][k] for k in ("measured_speedup_p50",)},
                      "headline": out["headline"], "checks": out["checks"]}, indent=1,
                     default=str))
    _fig_flows(out, after)
    return 0


def _fig_flows(out: dict, after: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6), dpi=150,
                             gridspec_kw={"width_ratios": [1.4, 1]})
    parts = [("spawn_exit_s", "process spawn + exit", "#bdbdbd"),
             ("imports_s", "imports (fresh process)", "#f47230"),
             ("work_s", "work", "#7b61ff")]
    for ax, flow in zip(axes, ("creator", "brand"), strict=True):
        rows = []
        for side in ("base", "after"):
            s = out[flow][side]
            for code in ML_STEPS[flow]:
                rows.append((f"{'baseline' if side == 'base' else 'after'} · {code}",
                             s["ml_split"].get(code, {})))
        for y, (row_name, sp) in enumerate(rows):
            left = 0.0
            for key, lab, color in parts:
                v = sp.get(key) or 0.0
                ax.barh(y, v, left=left, color=color, height=0.6, edgecolor="white",
                        linewidth=2, label=lab if y == 0 else None)
                left += v
            inside = (flow == "creator" and row_name.startswith("after")
                      and row_name[-2:] in ("B6", "B7"))
            ax.text(left + 0.3, y, "inside the warm B4 tick" if inside else f"{left:.1f} s",
                    va="center", fontsize=6.5, color=MUTED if inside else INK)
        ax.set_yticks(range(len(rows)), [n for n, _ in rows], fontsize=7.5)
        ax.invert_yaxis()
        ax.set_title(f"Flow {'B (new creator)' if flow == 'creator' else 'C (new brand)'}: "
                     "ML steps, harness baseline vs warm worker", fontsize=8.5, loc="left",
                     color=INK)
        ax.set_xlabel("seconds per step, p50 over 15 events (s)", fontsize=7.5, color=INK)
        _style(ax)
    axes[0].legend(frameon=False, fontsize=7, loc="lower right")
    fig.text(0.01, 0.01, f"{HW} · idle profile, gate 20 % · after: T5_WORKER_WARM=1",
             fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / f"compare_{after}_flows.png")
    plt.close(fig)


# ---------------------------------------------------------------- pipelines summary chart

PIPE_COLORS = {"before": BASE_C, "after": AFTER_C, "deployable": "#9fc5f8",
               "deploy_change": "#2a9d8f", "final": "#7b61ff"}


def pipelines(groups: list[dict]) -> None:
    """groups: {"name", "bars": [(label, seconds, kind, speed-up text)], "note"}; kind is
    before / after / deployable / deploy_change. One horizontal bar per entry, grouped."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    n_bars = sum(len(g["bars"]) for g in groups)
    fig, ax = plt.subplots(figsize=(11, 0.42 * n_bars + 0.55 * len(groups) + 1.9), dpi=150)
    y, ticks, labels, group_mid = 0.0, [], [], []
    for g in groups:
        start = y
        for label, value, kind, speed in g["bars"]:
            ax.barh(y, value, height=0.7, color=PIPE_COLORS[kind], edgecolor="white",
                    linewidth=1.5)
            ax.text(value * 1.1, y, f"{value:,.1f} s" + (f"  ({speed})" if speed else ""),
                    va="center", fontsize=7, color=INK)
            ticks.append(y)
            labels.append(label)
            y += 1
        group_mid.append((start + y - 1) / 2)
        if g.get("note"):
            ax.text(2.2, y - 0.25, g["note"], fontsize=6.3, color=MUTED, va="top")
            y += 0.45
        y += 0.55
    ax.set_xscale("log")
    ax.set_xlim(2, 9000)
    ax.set_yticks(ticks, labels, fontsize=7.3)
    for g, mid in zip(groups, group_mid, strict=True):
        ax.text(9000, mid, g["name"], fontsize=8, color=INK, ha="right", va="center",
                fontweight="bold")
    ax.set_ylim(y - 0.4, -0.7)  # top to bottom, notes included
    ax.set_xlabel("seconds, log scale (search, ingestion: work from the spans; flows: fully "
                  "matchable p50)", fontsize=8, color=INK)
    ax.set_title("Topic 5 pipelines: before vs after (separate from the generate-all chart)",
                 fontsize=9, loc="left", color=INK)
    ax.legend(handles=[Patch(color=PIPE_COLORS["before"], label="before (idle)"),
                       Patch(color=PIPE_COLORS["after"], label="after (idle)"),
                       Patch(color=PIPE_COLORS["deployable"],
                             label="deployable today (derived from spans)"),
                       Patch(color=PIPE_COLORS["deploy_change"],
                             label="needs a deployment change / operator uses the warm worker")]
              + ([Patch(color=PIPE_COLORS["final"], label="final run, all flags (t5-final)")]
                 if any(k == "final" for g in groups for _l, _v, k, _s in g["bars"]) else []),
              frameon=False, fontsize=6.8, loc="upper center", bbox_to_anchor=(0.5, -0.075),
              ncol=3)
    _style(ax)
    fig.text(0.01, 0.035, "smoke = busy machine; all values idle unless marked; flows: p50 of "
             "3 runs x 5 events", fontsize=7, color=INK)
    fig.text(0.01, 0.01, f"{HW} · idle profile, gate 20 %", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / "t5_pipelines.png")
    plt.close(fig)
