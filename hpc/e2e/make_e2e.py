"""Off-vs-on tables, results rows and the figure of the e2e timing run (hpc/e2e/timings).

    hpc/t5/.venv/Scripts/python hpc/e2e/make_e2e.py

Work time comes from the spans with Topic 5's own functions (make_baseline.generate,
flows_report, compare_pipelines), so every measure means what it means in FINAL.md. Step time
(the whole process, timings/steps.tsv) is the second column. Core-seconds = step wall x mean
system CPU % x 4 logical threads (proc_sampler.py, 1 s samples). Peak RSS = the largest sum of
the step's python processes (Postgres in Docker not included).
Writes hpc/e2e/e2e_summary.json, hpc/e2e/e2e_tables.md, hpc/e2e/results.csv, hpc/e2e/e2e_off_vs_on.png.
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

E2E = Path(__file__).resolve().parent
REPO = E2E.parents[1]
T5 = REPO / "hpc" / "t5"
sys.path[:0] = [str(T5 / "baseline"), str(T5 / "flows")]
import compare_pipelines as cp  # noqa: E402
import flows_report as FR  # noqa: E402
import make_baseline as MB  # noqa: E402

DATA, TIM = T5 / "reports" / "data", E2E / "timings"
RUNS = ("off_r1", "on_r1", "on_r2", "on_r3")
DEADLINE_S = 10.0
HARNESS_ONLY_PER_PROCESS_S = 3.6  # make_pipelines.py: harness-only API import per fresh ML process
ML_PROCS = {"creator": 3, "brand": 2}
HW = "i5-6300U, 2 physical / 4 logical, 15.9 GiB, Windows 10"


def j(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def step_info() -> dict[str, dict]:
    out = {}
    for line in (TIM / "steps.tsv").read_text(encoding="utf-8").splitlines():
        label, rc, secs = line.split("\t")
        p = j(TIM / f"{label}.proc.json")
        s = float(secs)
        out[label] = {"rc": int(rc), "step_s": s, "cpu_mean_pct": p["cpu_mean_pct"],
                      "core_s": s * p["cpu_mean_pct"] / 100 * 4,
                      "peak_rss_mb": p["peak_rss_sum_mb"]}
    return out


def pct(v, q):
    return cp.pct(list(v), q)


def p50(v):
    return statistics.median(v)


def cv(v):
    v = list(v)
    return statistics.stdev(v) / statistics.mean(v) if len(v) > 1 else None


def generate(kind: str) -> dict:
    MB.t = lambda label: f"{label}.json"  # e2e labels are the full file names
    out = {}
    for r in RUNS:
        g = MB.generate([f"e2et_{r}_{kind}"])["runs"][0]
        pc = g["per_campaign_s"]
        out[r] = {"work_s": g["total_s"], "run_id": g["run_id"],
                  "stages": {k: v["wall_s"] for k, v in g["stage"].items()},
                  "sql_n": sum(v["sql_n"] for v in g["stage"].values()),
                  "per_campaign": pc, "pc_p50": pct(pc, 50), "pc_p95": pct(pc, 95),
                  "pc_p99": pct(pc, 99), "deadline_misses": g["deadline_hits"],
                  "campaigns": len(pc)}
    return out


def baseline_generate() -> dict:
    MB.t = lambda label: f"baseline_{label}.json"
    runs = MB.generate([f"a_dry_r{n}" for n in (1, 2, 3)])["runs"]
    mid = sorted(runs, key=lambda g: g["total_s"])[1]
    return {"work_s": [g["total_s"] for g in runs], "p50_run": mid["label"],
            "stages": {k: v["wall_s"] for k, v in mid["stage"].items()},
            "sql_n": sum(v["sql_n"] for v in mid["stage"].values())}


def search() -> dict:
    out = {}
    for r in RUNS:
        d = j(DATA / f"e2et_{r}_search.json")
        root = [s for s in cp.spans(d["run_id"]) if s["span"] == "search.rebuild"]
        out[r] = {"work_s": root[0]["wall_s"] if root else d["wall_s"], "encode_s": d["encode_s"],
                  "write_s": (d.get("save_s") or 0) + (d.get("commit_s") or 0),
                  "commits": d["commits"], "import_s": d["import_s"],
                  "texts_per_s": d["texts_per_s"], "process_cpu_s": d["process_cpu_s"],
                  "peak_rss_proc_mb": d["peak_rss_mb"], "documents": d["documents_encoded"]}
    return out


def ingest() -> dict:
    out = {}
    for r in RUNS:
        d = j(DATA / f"e2et_{r}_ingest.json")
        st = d.get("stages") or cp.ingest_stages_from_spans(d["run_id"])
        out[r] = {"work_s": d["wall_s"], "stages": {k: st[k] for k in cp.INGEST_STAGES},
                  "commits": d.get("commits"), "encode_calls": st.get("encode_calls"),
                  "process_cpu_s": d.get("process_cpu_s"), "peak_rss_proc_mb": d.get("peak_rss_mb"),
                  "chunks": d.get("chunks")}
    return out


def flows() -> dict:
    files = {}
    for p in DATA.glob("flows_*_flow-*.json"):
        d = j(p)
        if str(d.get("label", "")).startswith("e2et_"):
            files[d["label"]] = d
    out = {}
    for flow in ("campaign", "creator", "brand"):
        per = {}
        for r in RUNS:
            d = files[f"e2et_{r}_flow_{flow}"]
            rows = FR.analyse(d, MB.spans_of(d["run_id"]))
            ev, fresh = FR.per_event(rows), FR.freshness(flow, rows)
            per[r] = {"run_id": d["run_id"], "total_s": d["total_s"],
                      "fully": [fresh[e] for e in sorted(fresh)],
                      "user_waits": [v.get("in_request_s", 0.0) for _, v in sorted(ev.items())],
                      "steps": {t["step"]: {"label": t["label"], "kind": t["kind"],
                                            "p50_s": pct(t["per_event_s"], 50)}
                                for t in FR.step_table(rows) if t["kind"] != "prep"},
                      "warm": bool(d.get("worker_warm"))}
        out[flow] = per
    return out


def main() -> int:
    steps = step_info()
    S = {"hardware": HW, "steps": steps, "generate_dry": generate("dry"),
         "generate_apply": generate("apply"), "baseline_dry": baseline_generate(),
         "search": search(), "ingest": ingest(), "flows": flows(),
         "preflight": {k: v for k, v in j(TIM / "preflight.json").items()
                       if k in ("cpu_load", "top_processes", "profile", "power", "git")}}
    (E2E / "e2e_summary.json").write_text(json.dumps(S, indent=1, default=str) + "\n",
                                          encoding="utf-8")
    print(json.dumps({k: S[k] for k in ("baseline_dry",)}, default=str)[:600])
    return 0


if __name__ == "__main__" and len(sys.argv) == 1:
    raise SystemExit(main())


# ---------------------------------------------------------------- tables, results rows, figure
FINAL = {  # hpc/t5/reports/FINAL.md (t5-final 4299bae8c375, frozen base 9ec2b6d)
    "dry": 49.94, "apply": 58.94, "search": 1078.40, "ingest": 158.8, "flow_campaign": 5.35,
    "flow_creator": 8.26, "flow_brand": 3.30, "pc_p50": 1.79, "pc_p95": 2.67, "pc_p99": 2.97}
BASELINE = {"dry": 368.46, "apply": 380.70, "search": 1227.7, "ingest": 216.8,
            "flow_campaign": 6.17, "flow_creator": 63.6, "flow_brand": 37.0}
ON = ("on_r1", "on_r2", "on_r3")


def flow_b_headline(S) -> dict:
    """FINAL's flow B "deployable today" with compare_pipelines' own formula."""
    files = {}
    for p in DATA.glob("flows_creator_flow-*.json"):
        d = j(p)
        if str(d.get("label", "")).startswith("e2et_"):
            files[d["label"]] = d
    off = cp.flow_side([files["e2et_off_r1_flow_creator"]], "e2et", "creator")
    on = cp.flow_side([files[f"e2et_{r}_flow_creator"] for r in ON], "e2et", "creator")
    ml_b = sum(off["ml_split"][c]["step_s"] for c in cp.ML_STEPS["creator"])
    in_request = off["fully_p50_s"] - ml_b
    r23 = [r for r in on["runs"] if not r["label"].endswith("on_r1_flow_creator")] or on["runs"]
    load = statistics.median([r["first_request_s"] - r["later_requests_p50_s"] for r in r23])
    b4 = off["ml_split"]["B4"]
    deploy = (in_request + b4["spawn_exit_s"] + b4["imports_s"] * 15.0 / 19.8 + load
              + on["ml_split"]["B4"]["step_s"])
    return {"like_for_like_before_s": off["fully_p50_s"] - cp.HARNESS_ONLY_S,
            "deployable_today_s": deploy, "warm_p50_s": on["fully_p50_s"],
            "warm_p95_s": on["fully_p95_s"], "warm_p99_s": on["fully_p99_s"]}


def rows(S) -> list[dict]:
    """One row per pipeline: off (1 run) and on (p50 of 3, CV)."""
    st_, out = S["steps"], []

    def step(kind, r):
        return st_[f"e2et_{r}_{kind}"]

    def add(name, kind, work_off, work_on, unit_note, rss_off=None, rss_on=None, extra=None):
        on_p50 = p50(work_on)
        so, sn = step(kind, "off_r1"), [step(kind, r) for r in ON]
        out.append({"pipeline": name, "kind": kind, "measure": unit_note,
                    "off_s": work_off, "on_p50_s": on_p50, "on_runs_s": work_on,
                    "on_cv": cv(work_on), "speedup": work_off / on_p50,
                    "step_off_s": so["step_s"], "step_on_p50_s": p50(x["step_s"] for x in sn),
                    "core_s_off": so["core_s"], "core_s_on_p50": p50(x["core_s"] for x in sn),
                    "cpu_off_pct": so["cpu_mean_pct"],
                    "cpu_on_pct": p50(x["cpu_mean_pct"] for x in sn),
                    "rss_off_mb": rss_off, "rss_on_mb": rss_on,
                    "final_s": FINAL.get(kind), "baseline_s": BASELINE.get(kind), **(extra or {})})

    for kind, name in (("dry", "generate-all dry, 46 campaigns"),
                       ("apply", "generate-all --apply, 46 campaigns")):
        g = S[f"generate_{kind}"]
        add(name, kind, g["off_r1"]["work_s"], [g[r]["work_s"] for r in ON],
            "discovery.generate_all span",
            rss_off=None, rss_on=p50(step(kind, r)["peak_rss_mb"] for r in ON),
            extra={f"pc_{q}_{m}": (g["off_r1"][f"pc_{q}"] if m == "off" else
                                    p50(g[r][f"pc_{q}"] for r in ON))
                   for q in ("p50", "p95", "p99") for m in ("off", "on")}
            | {"miss_off": f"{g['off_r1']['deadline_misses']}/{g['off_r1']['campaigns']}",
               "miss_on": f"{sum(g[r]['deadline_misses'] for r in ON)}/"
                          f"{sum(g[r]['campaigns'] for r in ON)}"})
    s = S["search"]
    add("search rebuild, 1,924 documents", "search", s["off_r1"]["work_s"],
        [s[r]["work_s"] for r in ON], "search.rebuild span",
        s["off_r1"]["peak_rss_proc_mb"], p50(s[r]["peak_rss_proc_mb"] for r in ON))
    i = S["ingest"]
    add("ingestion, 200 PDFs", "ingest", i["off_r1"]["work_s"], [i[r]["work_s"] for r in ON],
        "ingest work (spans)", i["off_r1"]["peak_rss_proc_mb"],
        p50(i[r]["peak_rss_proc_mb"] for r in ON))
    f = S["flows"]
    hb = S["flow_b"]
    for flow, name in (("campaign", "flow A, new campaign"), ("creator", "flow B, new creator"),
                       ("brand", "flow C, new brand")):
        off_fully = p50(f[flow]["off_r1"]["fully"])
        on_fully = [p50(f[flow][r]["fully"]) for r in ON]
        if flow in ML_PROCS:  # like-for-like: the harness-only start-up removed from "off"
            off_fully -= HARNESS_ONLY_PER_PROCESS_S * ML_PROCS[flow]
        add(name + " (fully matchable p50)", f"flow_{flow}", off_fully, on_fully,
            "flow spans" + (", like-for-like" if flow in ML_PROCS else ""),
            step(f"flow_{flow}", "off_r1")["peak_rss_mb"] or None,
            p50(step(f"flow_{flow}", r)["peak_rss_mb"] for r in ON) or None)
    return out


def flow_steps(S) -> dict:
    out = {}
    for flow, per in S["flows"].items():
        off = per["off_r1"]["steps"]
        on = defaultdict(list)
        for r in ON:
            for k, v in per[r]["steps"].items():
                on[k].append(v["p50_s"])
        out[flow] = [{"step": k, "label": v["label"], "kind": v["kind"], "off_p50_s": v["p50_s"],
                      "on_p50_s": p50(on[k])} for k, v in off.items() if k in on]
    return out


def f2(x, nd=2):
    return "–" if x is None else f"{x:,.{nd}f}"


def tables(S, R, FS) -> str:
    L = ["| Pipeline | Measure | Off (s) | On p50 (s) | On runs (s) | CV on | Speed-up | "
         "Step off / on p50 (s) | Core-s off / on | Mean system CPU off / on (%) | "
         "Peak RSS off / on (MB) |", "|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|"]
    for r in R:
        L.append(f"| {r['pipeline']} | {r['measure']} | {f2(r['off_s'])} | **{f2(r['on_p50_s'])}**"
                 f" | {', '.join(f2(x) for x in r['on_runs_s'])} | {f2(100 * r['on_cv'], 1)} % |"
                 f" **{r['speedup']:.2f}×** | {f2(r['step_off_s'], 1)} / {f2(r['step_on_p50_s'], 1)}"
                 f" | {f2(r['core_s_off'], 0)} / {f2(r['core_s_on_p50'], 0)} | "
                 f"{f2(r['cpu_off_pct'], 1)} / {f2(r['cpu_on_pct'], 1)} | "
                 f"{f2(r['rss_off_mb'], 0)} / {f2(r['rss_on_mb'], 0)} |")
    g = [r for r in R if r["kind"] in ("dry", "apply")]
    L += ["", "| generate-all | per-campaign p50 / p95 / p99 off (s) | p50 / p95 / p99 on, "
          "p50 of 3 (s) | campaigns over 10 s, off | over 10 s, on (3 runs) |",
          "|---|---:|---:|---:|---:|"]
    for r in g:
        L.append(f"| {r['kind']} | {f2(r['pc_p50_off'])} / {f2(r['pc_p95_off'])} / "
                 f"{f2(r['pc_p99_off'])} | {f2(r['pc_p50_on'])} / {f2(r['pc_p95_on'])} / "
                 f"{f2(r['pc_p99_on'])} | {r['miss_off']} | {r['miss_on']} |")
    for flow, name in (("campaign", "A"), ("creator", "B"), ("brand", "C")):
        L += ["", f"Flow {name}, every step present in both runs (like-for-like rows), "
              "p50 per event:", "",
              "| Step | What | Kind | Off p50 (s) | On p50 of 3 runs (s) |",
              "|---|---|---|---:|---:|"]
        for x in FS[flow]:
            L.append(f"| {x['step']} | {x['label']} | {x['kind']} | {f2(x['off_p50_s'])} | "
                     f"{f2(x['on_p50_s'])} |")
    return "\n".join(L) + "\n"


def results_csv(S, R) -> int:
    head = ("item,setting,repeat,wall_s,cpu_s,max_rss_mb,p50_s,p95_s,git_sha,manifest_sha,"
            "lock_hash,image_digest,cpu_model,cores,limits,flags,run_id,ts_utc").split(",")
    sha = S["preflight"]["git"]["head"]
    pf = S["preflight"]["cpu_load"]
    rows_ = []
    for label, st_ in S["steps"].items():
        mode = "flags_on" if "_on_" in label else "flags_off"
        rows_.append([label, "e2e step (whole process)", label.split("_")[2][1:], st_["step_s"],
                      round(st_["core_s"], 1), st_["peak_rss_mb"] or "", "", "", sha,
                      "e2e-copy-0022 (bb_e2e_throwaway from 49291dad + 0022)", "", "",
                      "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz", 2,
                      "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB",
                      f"{mode};profile=idle;cpu_gate<=20%;preflight_cpu_mean={pf['mean_pct']}%;"
                      f"cpu_mean={st_['cpu_mean_pct']}%;core_s=wall*cpu%*4", label, ""])
    for r in R:
        rows_.append([f"e2e_{r['kind']}_work", f"{r['pipeline']}: {r['measure']}", 3,
                      round(r["on_p50_s"], 3), round(r["core_s_on_p50"], 1),
                      r["rss_on_mb"] or "", round(r["on_p50_s"], 3), "", sha, "", "", "", "", 2,
                      "", f"flags_on p50 of 3; off={r['off_s']:.3f}s; speedup={r['speedup']:.2f}x;"
                      f" cv={100 * r['on_cv']:.2f}%", "", ""])
    with (E2E / "results.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(head)
        w.writerows(rows_)
    return len(rows_)


def figure(R) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OFF_C, ON_C, FIN_C, INK = "#8c8c8c", "#257de0", "#f2a600", "#333333"
    fig, axes = plt.subplots(len(R), 1, figsize=(8.6, 1.05 * len(R) + 1.2))
    for ax, r in zip(axes, R):
        bars = [("flags off", r["off_s"], OFF_C), ("flags on (p50 of 3)", r["on_p50_s"], ON_C),
                ("Topic 5 FINAL (frozen base)", r["final_s"], FIN_C)]
        bars = [b for b in bars if b[1] is not None]
        ys = range(len(bars))[::-1]
        ax.barh(list(ys), [b[1] for b in bars], color=[b[2] for b in bars], height=0.62,
                edgecolor="white", linewidth=2)
        top = max(b[1] for b in bars)
        for y, b in zip(ys, bars):
            ax.text(b[1] + top * 0.01, y, f"{b[1]:,.1f} s", va="center", fontsize=7, color=INK)
        ax.set_yticks([])
        ax.set_xlim(0, top * 1.18)
        ax.set_title(f"{r['pipeline']}  ·  {r['speedup']:.2f}× off → on", fontsize=8,
                     loc="left", color=INK)
        ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(color=c, label=l) for l, c in
                        (("flags off (1 run)", OFF_C), ("flags on, p50 of 3 runs", ON_C),
                         ("Topic 5 FINAL.md, frozen base 9ec2b6d", FIN_C))],
               loc="upper center", bbox_to_anchor=(0.5, 0.962), ncol=3, fontsize=7, frameon=False)
    fig.suptitle("Merged releaseHPC (9319ddad): every flag off vs every flag on, work time "
                 "from spans\n" + HW + "; idle profile, pre-flight CPU 2.91 %",
                 fontsize=8.5, y=0.998, color=INK)
    axes[-1].set_xlabel("seconds (each panel has its own scale)", fontsize=7, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.945))
    out = E2E / "e2e_off_vs_on.png"
    fig.savefig(out, dpi=150)
    return out


def report() -> int:
    S = j(E2E / "e2e_summary.json")
    S["flow_b"] = flow_b_headline(S)
    R = rows(S)
    FS = flow_steps(S)
    S["rows"], S["flow_steps"] = R, FS
    (E2E / "e2e_summary.json").write_text(json.dumps(S, indent=1, default=str) + "\n",
                                          encoding="utf-8")
    (E2E / "e2e_tables.md").write_text(tables(S, R, FS), encoding="utf-8")
    n = results_csv(S, R)
    fig = figure(R)
    print(f"{len(R)} pipelines, {n} results rows, {fig.name}; flow B headline {S['flow_b']}")
    return 0


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--report":
    raise SystemExit(report())
