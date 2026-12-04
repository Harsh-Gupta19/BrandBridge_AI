"""The pipelines summary chart and the results rows of the after_ingest, after_worker and after_p2a
idle runs (from the compare_*.json files that make_compare.py --ingest / --flows / --search wrote).

    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_pipelines.py [--rows --git SHA]

figures/t5_pipelines.png: search rebuild (search.rebuild span), ingestion (ingest work), flow B and
flow C (fully matchable p50), baseline vs after, idle runs only. Separate from the generate-all
cumulative chart (t5_cumulative.png).
"""

from __future__ import annotations

import argparse
import csv
import io
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_pipelines as cp  # noqa: E402

DATA, CSV = cp.DATA, cp.T5 / "results.csv"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"


def load(tag: str = None):
    """The after-step compare files, or with tag (e.g. "final") that run's."""
    names = ([f"compare_baseline_vs_{tag}_{k}.json" for k in ("search", "ingest", "flows")] if tag
             else ["compare_baseline_vs_after_p2a_search.json",
                   "compare_baseline_vs_after_ingest_ingest.json",
                   "compare_baseline_vs_after_worker_flows.json"])
    if tag and not all((DATA / n).is_file() for n in names):
        return None
    return tuple(cp.j(DATA / n) for n in names)


# Harness-only start-up per fresh ML process: the API-app import, about 24 % of the in-run import
# (P14_worker.md section 0: 10.8 s over flow B's three ML processes, 3.6 s each).
HARNESS_ONLY_PER_PROCESS_S = 3.6


def add_final(groups: list[dict], fin) -> None:
    """One more bar per group: the final run (t5-final, every flag on together)."""
    s, i, f = fin
    search_b, ingest_b = s["base"]["rebuild_s"], i["base"]["work_s"]
    search_a = statistics.mean(x["rebuild_s"] for x in s["after"])
    ingest_a = statistics.mean(x["work_s"] for x in i["after"])
    b_before = f["headline"]["a_like_for_like_before_s"]
    c_before = f["brand"]["base"]["fully_p50_s"] - 2 * HARNESS_ONLY_PER_PROCESS_S
    b_warm, c_warm = f["creator"]["after"]["fully_p50_s"], f["brand"]["after"]["fully_p50_s"]
    for g, label, value, before in (
            (groups[0], "final run: all flags", search_a, search_b),
            (groups[1], "final run: all flags", ingest_a, ingest_b),
            (groups[2], "final run: all flags, long-lived warm worker", b_warm, b_before),
            (groups[3], "final run: all flags, warm worker", c_warm, c_before)):
        g["bars"].append((label, value, "final", f"{before / value:.2f}×"))


def items(s, i, f) -> list[dict]:
    """The chart's groups. Flows in the like-for-like framing: the harness-only start-up is
    removed from "before" (flow B: 3 ML processes, flow C: 2)."""
    search_b, search_a = s["base"]["rebuild_s"], statistics.mean(x["rebuild_s"]
                                                                  for x in s["after"])
    ingest_b, ingest_a = i["base"]["work_s"], statistics.mean(x["work_s"] for x in i["after"])
    h = f["headline"]
    b_before, b_deploy = h["a_like_for_like_before_s"], h["b_deployable_today_s"]
    b_warm = f["creator"]["after"]["fully_p50_s"]
    c_before = f["brand"]["base"]["fully_p50_s"] - 2 * HARNESS_ONLY_PER_PROCESS_S
    c_warm = f["brand"]["after"]["fully_p50_s"]
    return [
        {"name": "search rebuild", "bars": [
            ("before: 1,924 docs", search_b, "before", ""),
            ("after: P2a + P2b", search_a, "after", f"{search_b / search_a:.2f}×")]},
        {"name": "ingestion", "bars": [
            ("before: 200 PDFs", ingest_b, "before", ""),
            ("after: P13", ingest_a, "after", f"{ingest_b / ingest_a:.2f}×")]},
        {"name": "flow B, new creator", "bars": [
            ("before, like-for-like (harness-only start-up removed)", b_before, "before", ""),
            ("deployable today: fresh process per 5-min tick", b_deploy, "deployable",
             f"{b_before / b_deploy:.1f}×"),
            ("needs a deployment change: long-lived warm worker", b_warm, "deploy_change",
             f"{b_before / b_warm:.1f}×")],
         "note": (f"worst case (300 s tick wait): {b_before + 300:,.1f} → ≈ {b_deploy + 300:,.1f}"
                  f" → ≈ {b_warm + 10:,.1f} s (warm worker polling every 10 s)")},
        {"name": "flow C, new brand", "bars": [
            ("before, like-for-like: operator runs fresh processes", c_before, "before", ""),
            ("operator uses the warm worker (operator-only steps)", c_warm, "deploy_change",
             f"{c_before / c_warm:.1f}×")],
         "note": "C3b and C4 are operator-only in production: the gain applies only when the "
                 "operator uses the warm worker"},
    ]


def add_rows(s, i, f, git: str) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []

    def add(item, setting, value, flags, run_id, peak=None, repeat=1):
        if value is None or f"{item}," in existing:
            return
        ts = run_id.split("-")[-2] if run_id and run_id.count("-") > 2 else ""
        rows.append([item, setting, repeat, f"{float(value):.6f}", "", peak or "",
                     f"{float(value):.6f}", "", git, MAN, "", "", CPU, 2, LIM, flags, run_id, ts])

    def fl(tag, env):
        p = cp.preflight(tag)
        return (f"{tag};profile=idle;cpu_gate<=20.0%;preflight_cpu_mean={p.get('mean_pct')}%;"
                f"preflight_cpu_max={p.get('max_pct')}%;env={env}")

    flags = fl("after_p2a", "T5_SEARCH_BATCH=1+T5_SEARCH_BULKWRITE=1")
    for x in s["after"]:
        for key in ("rebuild_s", "encode_s", "write_s", "commits", "texts_per_s", "core_s",
                    "process_cpu_s"):
            add(f"{x['label']}_{key}", f"search rebuild, 1,924 docs: {key}", x.get(key), flags,
                x["run_id"], x.get("peak_rss_mb"))
    flags = fl("after_ingest", "T5_INGEST_LINEAR_CHUNK=1+T5_INGEST_BATCH=1+T5_INGEST_BULKWRITE=1")
    for x in i["after"]:
        lab = f"after_ingest_g_ingest_{x['label']}"
        for key in ("work_s", "docs_per_s", "chunks_per_s", "commits", "encode_calls",
                    "batch_fill_pct", "padding_waste_pct", "core_s", "process_cpu_s"):
            add(f"{lab}_{key}", f"ingest 200 PDFs: {key}", x.get(key), flags, x["run_id"],
                x.get("peak_rss_mb"))
        for k in cp.INGEST_STAGES:
            add(f"{lab}_stage_{k}", f"ingest 200 PDFs: stage {k} (s)", x["stages"][k], flags,
                x["run_id"], x.get("peak_rss_mb"))
    flags = fl("after_worker", "T5_WORKER_WARM=1")
    for flow in ("creator", "brand"):
        a = f[flow]["after"]
        for key in ("fully_p50_s", "fully_p95_s", "fully_p99_s", "core_s_per_event"):
            add(f"after_worker_e_{flow}_{key}", f"flow {flow}, 15 events: {key}", a[key], flags,
                a["runs"][0]["run_id"], a["runs"][0].get("peak_rss_tree_mb"), repeat=3)
        for r in a["runs"]:
            for key in ("fully_p50_s", "core_s", "warm_start_s", "first_request_s",
                        "peak_rss_tree_mb"):
                add(f"after_worker_{r['label']}_{key}", f"flow {flow} run: {key}", r.get(key),
                    flags, r["run_id"], r.get("peak_rss_tree_mb"))
    for key, value in f["headline"].items():
        if isinstance(value, (int, float)):
            add(f"after_worker_headline_{key}", "flow B headline (derived from spans, s)", value,
                flags, f["creator"]["after"]["runs"][0]["run_id"])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


FINAL_ENV = ("T5_BRIEF_ONCE=1+T5_FACTS_ONCE=1+T5_KEYWORD_ONCE=1+T5_EVIDENCE_LAZY=1+T5_INPUTS_ONCE=1"
             "+T5_RULES_VEC=1+T5_WORKERS=3+T5_SEARCH_BATCH=1+T5_SEARCH_BULKWRITE=1"
             "+T5_INGEST_LINEAR_CHUNK=1+T5_INGEST_BATCH=1+T5_INGEST_BULKWRITE=1+T5_WORKER_WARM=1")


def add_final_rows(fin, git: str) -> int:
    """The final run's search, ingest and flow rows; flags carry bg_cpu=<pre-flight mean %>."""
    s, i, f = fin
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    p = cp.preflight("final")
    flags = (f"final;profile=idle;cpu_gate<=20.0%;preflight_cpu_mean={p.get('mean_pct')}%;"
             f"preflight_cpu_max={p.get('max_pct')}%;bg_cpu={p.get('mean_pct')};"
             f"preflight_warning=background CPU mean {p.get('mean_pct')} % > 5 % (short burst "
             f"before the run; top-5 processes all <= 1.2 %);frozen_base=9ec2b6d;env={FINAL_ENV}")

    def add(item, setting, value, run_id, peak=None, repeat=1):
        if value is None or f"{item}," in existing:
            return
        ts = run_id.split("-")[-2] if run_id and run_id.count("-") > 2 else ""
        rows.append([item, setting, repeat, f"{float(value):.6f}", "", peak or "",
                     f"{float(value):.6f}", "", git, MAN, "", "", CPU, 2, LIM, flags, run_id, ts])

    for x in s["after"]:
        for key in ("rebuild_s", "encode_s", "write_s", "commits", "texts_per_s", "core_s",
                    "process_cpu_s", "import_s"):
            add(f"{x['label']}_{key}", f"search rebuild, 1,924 docs: {key}", x.get(key),
                x["run_id"], x.get("peak_rss_mb"))
    for x in i["after"]:
        lab = f"final_g_ingest_{x['label']}"
        for key in ("work_s", "docs_per_s", "chunks_per_s", "commits", "encode_calls",
                    "batch_fill_pct", "padding_waste_pct", "core_s", "process_cpu_s"):
            add(f"{lab}_{key}", f"ingest 200 PDFs: {key}", x.get(key), x["run_id"],
                x.get("peak_rss_mb"))
        for k in cp.INGEST_STAGES:
            add(f"{lab}_stage_{k}", f"ingest 200 PDFs: stage {k} (s)", x["stages"][k],
                x["run_id"], x.get("peak_rss_mb"))
    for flow in ("creator", "brand"):
        a = f[flow]["after"]
        for key in ("fully_p50_s", "fully_p95_s", "fully_p99_s", "core_s_per_event"):
            add(f"final_e_{flow}_{key}", f"flow {flow}, 15 events: {key}", a[key],
                a["runs"][0]["run_id"], a["runs"][0].get("peak_rss_tree_mb"), repeat=3)
        for r in a["runs"]:
            for key in ("fully_p50_s", "core_s", "warm_start_s", "first_request_s",
                        "peak_rss_tree_mb"):
                add(f"final_{r['label']}_{key}", f"flow {flow} run: {key}", r.get(key),
                    r["run_id"], r.get("peak_rss_tree_mb"))
    for key, value in f["headline"].items():
        if isinstance(value, (int, float)):
            add(f"final_headline_{key}", "flow B headline (derived from spans, s)", value,
                f["creator"]["after"]["runs"][0]["run_id"])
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
    p.add_argument("--final-rows", action="store_true",
                   help="append the final run's search, ingest and flow rows (tag final)")
    a = p.parse_args()
    s, i, f = load()
    groups = items(s, i, f)
    fin = load("final")
    if fin:
        add_final(groups, fin)
    cp.pipelines(groups)
    for g in groups:
        print(g["name"], [(label, round(v, 2), speed) for label, v, _, speed in g["bars"]])
    if a.rows:
        print(f"added {add_rows(s, i, f, a.git)} rows")
    if a.final_rows and fin:
        print(f"added {add_final_rows(fin, a.git)} final rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
