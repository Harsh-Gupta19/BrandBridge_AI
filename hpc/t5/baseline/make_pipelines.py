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


def load():
    s = cp.j(DATA / "compare_baseline_vs_after_p2a_search.json")
    i = cp.j(DATA / "compare_baseline_vs_after_ingest_ingest.json")
    f = cp.j(DATA / "compare_baseline_vs_after_worker_flows.json")
    return s, i, f


def items(s, i, f):
    search_after = statistics.mean(x["rebuild_s"] for x in s["after"])
    ingest_after = statistics.mean(x["work_s"] for x in i["after"])
    return [("search rebuild, 1,924 docs (P2a + P2b)", s["base"]["rebuild_s"], search_after, ""),
            ("ingestion, 200 PDFs (P13)", i["base"]["work_s"], ingest_after, ""),
            ("flow B new creator, fully matchable (P14 W1)", f["creator"]["base"]["fully_p50_s"],
             f["creator"]["after"]["fully_p50_s"], "warm worker"),
            ("flow C new brand, fully matchable (P14 W1)", f["brand"]["base"]["fully_p50_s"],
             f["brand"]["after"]["fully_p50_s"], "warm worker")]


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


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rows", action="store_true")
    p.add_argument("--git", default="")
    a = p.parse_args()
    s, i, f = load()
    its = items(s, i, f)
    cp.pipelines(its)
    for name, b, after, _ in its:
        print(f"{name}: {b:.2f} -> {after:.2f} s ({b / after:.2f}x)")
    if a.rows:
        print(f"added {add_rows(s, i, f, a.git)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
