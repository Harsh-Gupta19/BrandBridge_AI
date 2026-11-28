"""Baseline "Parameters" and "Computational cost" from the frozen run outputs (no new runs).

    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_parameters.py [--tag baseline]

Reads <tag>_summary.json, <tag>_steps.tsv, the step JSONs, pg_stat_statements dumps and the spans;
writes hpc/t5/reports/data/<tag>_parameters.json and prints the markdown tables used in
BASELINE.md. Anything the run did not record is written as "not recorded" (never estimated
silently); derived values say "derived".

Definitions (hardware: Intel i5-6300U, 2 physical cores / 4 logical threads):
- process CPU s: time.process_time() of the Python process (and its worker-venv child processes
  for flow ML steps); low precision on Windows (ticks of ~15.6 ms), flagged;
- core-seconds = wall s x mean system CPU % of the step (1 s samples, whole machine) / 100 x 4
  logical threads; core-hours = core-seconds / 3600;
- SQL: client-side span counters (statements, ms incl. round trip) and pg_stat_statements
  (server-side calls and execution ms, reset before each step);
- peak RSS: largest span end-RSS of the process (psutil); the worker venv has no psutil, so its
  processes' RSS is not recorded.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA = T5 / "reports" / "data"
sys.path.insert(0, str(T5 / "flows"))
from harness import load_spans  # noqa: E402

NR = "not recorded"
THREADS = 4
E5_BATCH, OUTPUT01_BATCH = 32, 64
DEADLINE_S = 10.0
TAG = "baseline"


def j(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def spans(run_id: str) -> list[dict]:
    return [s for s in load_spans(run_id) if s.get("type") == "span"]


def steps_tsv() -> dict[str, dict]:
    lines = (DATA / f"{TAG}_steps.tsv").read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    out = {}
    for line in lines[1:]:
        rec = dict(zip(head, line.split("\t"), strict=False))
        if rec["status"] == "ok":
            out[rec["step"]] = rec
    return out


def pgss(label: str) -> dict:
    p = DATA / f"{TAG}_{label}_pgss.json"
    return j(p.name)["totals"] if p.is_file() else {}


def core_s(wall: float, cpu_pct: float) -> float:
    return wall * cpu_pct / 100.0 * THREADS


def peak_rss(sp: list[dict]) -> float | str:
    vals = [s["rss_mb"] for s in sp if s.get("rss_mb") is not None]
    return round(max(vals), 1) if vals else NR


def r(x, n=3):
    return round(x, n) if isinstance(x, (int, float)) else x


# ---------------------------------------------------------------- generate-all (a, b)

def generate(label: str, steps: dict) -> dict:
    meta = j(f"{TAG}_{label}.json")
    sp = spans(meta["run_id"])
    root = next(s for s in sp if s["span"] == "discovery.generate_all")
    step = steps[label]
    cpu_pct = float(step["cpu_mean_pct"])
    camp = meta["campaigns"]
    pg = pgss(label)
    stage_rss = {}
    for name in ("match.load_facts", "match.rules", "match.features", "match.score",
                 "match.write", "match.write_creator_tops"):
        stage_rss[name] = peak_rss([s for s in sp if s["span"] == name])
    return {
        "run_id": meta["run_id"], "campaigns": camp, "wall_s": root["wall_s"],
        "process_cpu_s": root["cpu_s"], "step_cpu_mean_pct": cpu_pct,
        "core_s": core_s(root["wall_s"], cpu_pct), "sql_n": root["sql_n"], "sql_ms": root["sql_ms"],
        "pgss_calls": pg.get("calls", NR), "pgss_ms": pg.get("total_ms", NR),
        "peak_rss_mb": peak_rss(sp), "stage_peak_rss_mb": stage_rss,
        "per_campaign_s": [s["wall_s"] for s in sp if s["span"] == "match.generate"],
        "per_campaign_sql_n": [s["sql_n"] for s in sp if s["span"] == "match.generate"],
        "per_campaign_sql_ms": [s["sql_ms"] for s in sp if s["span"] == "match.generate"],
    }


# ---------------------------------------------------------------- flows (e)

def flow_events(flow: str, steps: dict) -> dict:
    events = []
    for path in sorted(DATA.glob(f"flows_{flow}_flow-{flow}-*.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        label = str(summary.get("label", ""))
        if not label.startswith(f"{TAG}_e_"):
            continue
        sp = spans(summary["run_id"])
        step_name = label[len(TAG) + 1:]
        cpu_pct = float(steps[step_name]["cpu_mean_pct"])
        pg = pgss(step_name)
        flow_steps = {s["span_id"]: s for s in sp if s["span"] == "flow.step"
                      and s["attrs"].get("kind") != "prep"}
        kids = defaultdict(list)
        for s in sp:
            if s.get("parent_id"):
                kids[s["parent_id"]].append(s)

        def desc(sid, kids=kids):
            out, stack = [], list(kids.get(sid, ()))
            while stack:
                x = stack.pop()
                out.append(x)
                stack.extend(kids.get(x["span_id"], ()))
            return out

        per_event = defaultdict(lambda: defaultdict(float))
        rss = defaultdict(list)
        for sid, s in flow_steps.items():
            e = s["attrs"]["event"]
            d = desc(sid)
            child_roots = [x for x in d if x["span"] == "flow.ml_process"]
            pe = per_event[e]
            pe["wall_s"] += s["wall_s"]
            pe["process_cpu_s"] += s["cpu_s"] + sum(x["cpu_s"] for x in child_roots)
            pe["sql_n"] += s["sql_n"] + sum(x["sql_n"] for x in child_roots)
            pe["sql_ms"] += s["sql_ms"] + sum(x["sql_ms"] for x in child_roots)
            pe["llm_n"] += s["llm_n"] + sum(x["llm_n"] for x in child_roots)
            pe["enc_n"] += s["enc_n"] + sum(x["enc_n"] for x in d)
            pe["enc_texts"] += s["enc_texts"] + sum(x["enc_texts"] for x in d)
            pe["rows"] += s["rows"] + sum(x["rows"] for x in d)
            if s.get("rss_mb") is not None:
                rss[e].append(s["rss_mb"])
        for e, pe in per_event.items():
            pe["core_s"] = core_s(pe["wall_s"], cpu_pct)
            events.append({**pe, "event": e, "run": summary["run_id"],
                           "peak_rss_mb_api": max(rss[e]) if rss[e] else NR,
                           # the flow's clone is dropped before the dump, so its statements
                           # no longer join pg_database: 0 calls means "not recorded"
                           "pgss_calls_per_event": (pg["calls"] / len(per_event))
                           if pg.get("calls") else NR,
                           "pgss_ms_per_event": (pg["total_ms"] / len(per_event))
                           if pg.get("calls") else NR})
    keys = ("wall_s", "process_cpu_s", "core_s", "sql_n", "sql_ms", "llm_n", "enc_n",
            "enc_texts", "rows")
    out = {"events": len(events)}
    for k in keys:
        vals = [e[k] for e in events]
        out[k] = {"mean": statistics.mean(vals), "p50": float(np.percentile(vals, 50)),
                  "p95": float(np.percentile(vals, 95))}
    for k in ("pgss_calls_per_event", "pgss_ms_per_event"):
        vals = [e[k] for e in events if not isinstance(e[k], str)]
        out[k] = statistics.mean(vals) if vals else NR
    rss = [e["peak_rss_mb_api"] for e in events if not isinstance(e["peak_rss_mb_api"], str)]
    out["peak_rss_mb_api"] = max(rss) if rss else NR
    out["peak_rss_mb_worker"] = NR if flow != "campaign" else "n/a (no worker step)"
    return out


def fig_cost(cost: dict) -> str:
    """Core-seconds and wall seconds per unit of work (horizontal bars, log scale)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    units = [("generate_dry_per_campaign", "generate-all, per campaign"),
             ("generate_apply_per_campaign", "generate-all with writes, per campaign"),
             ("flow_campaign_per_event", "flow A, per new campaign"),
             ("flow_brand_per_event", "flow C, per new brand"),
             ("flow_creator_per_event", "flow B, per new creator"),
             ("search_rebuild_per_1000_docs", "search rebuild, per 1,000 docs"),
             ("ingestion_b0_per_1000_pdfs", "ingestion, per 1,000 PDFs")]
    fig, ax = plt.subplots(figsize=(9.5, 4.3), dpi=150)
    ys = np.arange(len(units))
    cs = [cost[k]["core_s"] for k, _ in units]
    wall = [cost[k]["wall_s"] for k, _ in units]
    ax.barh(ys - 0.18, cs, height=0.34, color="#257de0", label="core-seconds (4 logical threads)")
    ax.barh(ys + 0.18, wall, height=0.34, color="#bdbdbd", label="wall seconds")
    for y, c in zip(ys, cs, strict=True):
        ax.text(c * 1.08, y - 0.18, f"{c:,.1f}", va="center", fontsize=7, color="#191919")
    ax.set_yticks(ys, [n for _, n in units], fontsize=8)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlabel("seconds per unit (log scale)", color="#191919")
    ax.set_title("Computational cost per unit of work (idle baseline)", color="#191919",
                 fontsize=10, loc="left")
    ax.set_xlim(right=max(cs) * 2.2)
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, "Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10 · "
             "core-s = wall x mean system CPU% x 4", fontsize=6.5, color="#666666")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    out = T5 / "figures" / f"{TAG}_cost_per_unit.png"
    fig.savefig(out)
    plt.close(fig)
    return str(out.relative_to(REPO)).replace("\\", "/")


def main() -> int:
    global TAG
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", default="baseline")
    a = p.parse_args()
    TAG = a.tag
    steps = steps_tsv()
    summ = j(f"{TAG}_summary.json")
    low = True  # cpu_low_precision in every span meta of this machine
    gen = [generate(f"a_dry_r{i}", steps) for i in (1, 2, 3)]
    app = generate("b_apply", steps)
    pc = [x for g in gen for x in g["per_campaign_s"]]
    a_conf = 0
    for path in DATA.glob("flows_campaign_flow-campaign-*.json"):
        s = json.loads(path.read_text(encoding="utf-8"))
        if str(s.get("label", "")).startswith(f"{TAG}_e_"):
            a_conf += sum(1 for st in s["steps"] if st["step"] == "A3")
    flows = {f: flow_events(f, steps) for f in ("campaign", "creator", "brand")}
    search = summ["search"]
    srch_sp = spans(search["run_id"])
    srch_root = next(s for s in srch_sp if s["span"] == "search.rebuild")
    ing = summ["ingest"]
    ing_sp = spans(ing["run_id"])
    ing_root = next(s for s in ing_sp if s["span"] == "baseline.ingest_b0")
    db = summ["apply_db"]

    params = {
        "hardware": "Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), "
                    "15.9 GiB RAM, Windows 10, plugged in, High performance",
        "process_cpu_low_precision": low,
        "per_campaign_latency_s": {
            "samples": len(pc), "p50": float(np.percentile(pc, 50)),
            "p95": float(np.percentile(pc, 95)), "p99": float(np.percentile(pc, 99)),
            "max": max(pc), "over_10s": sum(1 for x in pc if x > DEADLINE_S),
            "miss_rate": sum(1 for x in pc if x > DEADLINE_S) / len(pc)},
        "flow_a_confirm_deadline": {"confirms": a_conf, "misses": None},  # filled below
        "peak_rss_mb": {
            "generate_dry": max(g["peak_rss_mb"] for g in gen), "generate_apply": app["peak_rss_mb"],
            "generate_stage": {k: max(g["stage_peak_rss_mb"][k] for g in gen)
                               for k in gen[0]["stage_peak_rss_mb"]},
            "search_rebuild": peak_rss(srch_sp), "ingestion_b0": peak_rss(ing_sp),
            "flow_api_process": {f: v["peak_rss_mb_api"] for f, v in flows.items()},
            "flow_worker_processes": "not recorded (worker venv has no psutil)"},
        "sql_per_campaign": {
            "span_statements_p50": float(np.percentile([x for g in gen for x in g["per_campaign_sql_n"]], 50)),
            "span_ms_p50": float(np.percentile([x for g in gen for x in g["per_campaign_sql_ms"]], 50)),
            "span_statements_run_mean": statistics.mean(g["sql_n"] / g["campaigns"] for g in gen),
            "span_ms_run_mean": statistics.mean(g["sql_ms"] / g["campaigns"] for g in gen),
            "pgss_calls_mean": statistics.mean(g["pgss_calls"] / g["campaigns"] for g in gen),
            "pgss_exec_ms_mean": statistics.mean(g["pgss_ms"] / g["campaigns"] for g in gen)},
        "sql_per_flow_event": {f: {"span_statements_mean": v["sql_n"]["mean"],
                                   "span_ms_mean": v["sql_ms"]["mean"],
                                   "pgss_calls_mean": v["pgss_calls_per_event"],
                                   "pgss_exec_ms_mean": v["pgss_ms_per_event"]}
                               for f, v in flows.items()},
        "encoder": {
            "search_rebuild": {"calls": srch_root["enc_n"], "texts": srch_root["enc_texts"],
                               "texts_per_call": srch_root["enc_texts"] / srch_root["enc_n"],
                               "batch_size": E5_BATCH,
                               "batch_fill_pct": "not recorded (one document per call; the "
                                                 "document's token chunks are not counted)"},
            "ingestion_b0": {"calls": ing_root["enc_n"], "texts": ing_root["enc_texts"],
                             "texts_per_call": ing_root["enc_texts"] / ing_root["enc_n"],
                             "batch_size": E5_BATCH,
                             "batch_fill_pct": 100 * ing_root["enc_texts"] / ing_root["enc_n"] / E5_BATCH},
            "flows": {f: {"calls_per_event": v["enc_n"]["mean"],
                          "texts_per_event": v["enc_texts"]["mean"]} for f, v in flows.items()},
        },
        "commits_per_run": {"search_rebuild": search["commits"], "generate_apply": NR,
                            "ingestion_b0": NR, "flows": NR,
                            "note": "pg_stat_statements kept the top 25 statements only; COMMIT "
                                    "counts were not saved"},
        "cpu_split_python_vs_postgres": {
            "generate_dry": {"core_s_total": statistics.mean(g["core_s"] for g in gen),
                             "python_process_cpu_s": statistics.mean(g["process_cpu_s"] for g in gen),
                             "postgres_and_other_core_s_derived": statistics.mean(
                                 g["core_s"] - g["process_cpu_s"] for g in gen),
                             "pgss_exec_s": statistics.mean(g["pgss_ms"] for g in gen) / 1000},
            "note": "system CPU was sampled machine-wide, not per process: Postgres CPU is "
                    "derived (total core-s minus the Python process CPU) and includes Docker "
                    "and Windows background; pg_stat_statements execution time is a lower "
                    "bound for Postgres work"},
    }
    # flow A confirm outcomes (campaign.confirm spans)
    misses = 0
    for path in DATA.glob("flows_campaign_flow-campaign-*.json"):
        s = json.loads(path.read_text(encoding="utf-8"))
        if str(s.get("label", "")).startswith(f"{TAG}_e_"):
            for x in spans(s["run_id"]):
                if x["span"] == "campaign.confirm" and x["attrs"].get("outcome") != "generated":
                    misses += 1
    params["flow_a_confirm_deadline"]["misses"] = misses

    def unit(wall, cpu, cs, sql_n, sql_ms, rows, mb, wal, llm, enc, rss, n=1):
        return {"wall_s": wall / n, "process_cpu_s": cpu / n, "core_s": cs / n,
                "core_h": cs / n / 3600, "sql_statements": sql_n / n, "sql_ms": sql_ms / n,
                "rows": rows if isinstance(rows, str) else rows / n,
                "mb": mb if isinstance(mb, str) else mb / n,
                "wal_mb": wal if isinstance(wal, str) else wal / n,
                "llm_calls": llm / n, "encoder_texts": enc / n, "peak_rss_mb": rss}

    gm = {k: statistics.mean(g[k] for g in gen) for k in ("wall_s", "process_cpu_s", "core_s",
                                                         "sql_n", "sql_ms")}
    ingest_step = steps["g_ingest"]
    search_step = steps["d_search"]
    cost = {
        "generate_dry_run_46": unit(gm["wall_s"], gm["process_cpu_s"], gm["core_s"], gm["sql_n"],
                                    gm["sql_ms"], 0, 0, NR, 0, 0, params["peak_rss_mb"]["generate_dry"]),
        "generate_dry_per_campaign": unit(gm["wall_s"], gm["process_cpu_s"], gm["core_s"],
                                          gm["sql_n"], gm["sql_ms"], 0, 0, NR, 0, 0,
                                          params["peak_rss_mb"]["generate_dry"], n=46),
        "generate_apply_run_46": unit(app["wall_s"], app["process_cpu_s"], app["core_s"],
                                      app["sql_n"], app["sql_ms"], db["rows_written"],
                                      db["mb_written"], db["wal_mb"], 0, 0, app["peak_rss_mb"]),
        "generate_apply_per_campaign": unit(app["wall_s"], app["process_cpu_s"], app["core_s"],
                                            app["sql_n"], app["sql_ms"], db["rows_written"],
                                            db["mb_written"], db["wal_mb"], 0, 0,
                                            app["peak_rss_mb"], n=46),
        "search_rebuild_run": unit(srch_root["wall_s"], srch_root["cpu_s"],
                                   core_s(srch_root["wall_s"], float(search_step["cpu_mean_pct"])),
                                   srch_root["sql_n"], srch_root["sql_ms"],
                                   search["result"]["written"], NR, NR, 0, srch_root["enc_texts"],
                                   NR),
        "search_rebuild_per_1000_docs": unit(srch_root["wall_s"], srch_root["cpu_s"],
                                             core_s(srch_root["wall_s"], float(search_step["cpu_mean_pct"])),
                                             srch_root["sql_n"], srch_root["sql_ms"],
                                             search["result"]["written"], NR, NR, 0,
                                             srch_root["enc_texts"], NR,
                                             n=search["documents_encoded"] / 1000),
        "ingestion_b0_run_200": unit(ing_root["wall_s"], ing_root["cpu_s"],
                                     core_s(ing_root["wall_s"], float(ingest_step["cpu_mean_pct"])),
                                     ing_root["sql_n"], ing_root["sql_ms"],
                                     ing["pdfs_found"] + ing["chunks"],
                                     "36 MB document_chunks table after (delta not recorded)", NR,
                                     0, ing_root["enc_texts"], NR),
        "ingestion_b0_per_1000_pdfs": unit(ing_root["wall_s"], ing_root["cpu_s"],
                                           core_s(ing_root["wall_s"], float(ingest_step["cpu_mean_pct"])),
                                           ing_root["sql_n"], ing_root["sql_ms"],
                                           ing["pdfs_found"] + ing["chunks"], NR, NR, 0,
                                           ing_root["enc_texts"], NR, n=ing["pdfs_found"] / 1000),
    }
    for f, v in flows.items():
        m = {k: v[k]["mean"] for k in ("wall_s", "process_cpu_s", "core_s", "sql_n", "sql_ms",
                                         "rows", "llm_n", "enc_texts")}
        rss = v["peak_rss_mb_api"]
        cost[f"flow_{f}_per_event"] = unit(m["wall_s"], m["process_cpu_s"], m["core_s"],
                                           m["sql_n"], m["sql_ms"], m["rows"], NR, NR, m["llm_n"],
                                           m["enc_texts"], rss)
        cost[f"flow_{f}_per_100_events"] = unit(m["wall_s"], m["process_cpu_s"], m["core_s"],
                                                m["sql_n"], m["sql_ms"], m["rows"], NR, NR,
                                                m["llm_n"], m["enc_texts"], rss, n=0.01)
    out = {"tag": TAG, "parameters": params, "cost": cost,
           "flows": {f: {k: v[k] for k in v} for f, v in flows.items()},
           "generate_runs": [{k: g[k] for k in g if not k.startswith("per_campaign")} for g in gen],
           "apply_run": {k: app[k] for k in app if not k.startswith("per_campaign")}}
    out["figure"] = fig_cost(cost)
    (DATA / f"{TAG}_parameters.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                                 encoding="utf-8")
    print(json.dumps({"parameters": params}, indent=1, default=lambda x: r(x)))
    for k, v in cost.items():
        print(k, {a: r(b, 4) for a, b in v.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
