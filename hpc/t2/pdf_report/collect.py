"""Collect the numbers the PDF report needs into ``data_snapshot.json`` (HPC Topic 2).

    python hpc/t2/pdf_report/collect.py

Reads the git-ignored step traces (``hpc/t2/traces/<label>/steps-*.jsonl``) and Kaggle run zips
(``hpc/t2/kaggle_runs/*.zip``), plus ``hpc/results.csv``. The snapshot is committed, so the PDF
can be rebuilt (``build_report.py``) on a machine that has none of the raw files. Standard
library only.
"""

from __future__ import annotations

import csv
import io
import json
import statistics
import zipfile
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
T2 = HERE.parent
TRACES = T2 / "traces"
RUNS = T2 / "kaggle_runs"
RESULTS = T2.parent / "results.csv"
OUT = HERE / "data_snapshot.json"

TRACE_LABELS = ["baseline-mock", "p9-O1-before", "p9-O1-after", "p9-O2-before", "p9-O2-after",
                "p9-O2-after-cap2", "p9-O3-before", "p9-O3-after", "p9-O7-before", "p9-O7-after",
                "p9-O7fc-before", "p9-O7fc-after", "o4-before", "o4-after", "o4-guided-auto",
                "o4-guided-fixed", "o5-before", "o5-after"]


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * q / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def trace_paths(label: str) -> dict[str, dict]:
    """Per path: request count, wall p50 / p95, CPU, LLM totals and derived ratios."""
    records = []
    for file in sorted((TRACES / label).glob("steps-*.jsonl")):
        records += [json.loads(line) for line in file.read_text().splitlines() if line]
    by_path: dict[str, list[dict]] = {}
    for r in records:
        by_path.setdefault(r["path"], []).append(r)
    out = {}
    for path, recs in by_path.items():
        walls = [r["total_wall_ms"] for r in recs]
        cpus = [r.get("process_cpu_ms") or 0 for r in recs]
        llm = [r["totals"].get("total_llm_ms", 0) for r in recs]
        calls = [r["totals"].get("llm_calls", 0) for r in recs]
        ttfts, decodes, tpots = [], [], []
        for r in recs:
            for s in r["steps"]:
                a = s.get("attrs") or {}
                if ".attempt[" in s["name"] and a.get("outcome") == "ok":
                    if a.get("ttft_ms") is not None:
                        ttfts.append(a["ttft_ms"])
                    if a.get("decode_ms") is not None:
                        decodes.append(a["decode_ms"])
                    if a.get("tpot_ms") is not None:
                        tpots.append(a["tpot_ms"])
        mean_wall = statistics.mean(walls)
        out[path] = {
            "n": len(recs), "p50_ms": pct(walls, 50), "p95_ms": pct(walls, 95),
            "p99_ms": pct(walls, 99), "mean_ms": mean_wall, "max_ms": max(walls),
            "cpu_ms_mean": statistics.mean(cpus),
            "cpu_over_wall": statistics.mean(cpus) / mean_wall if mean_wall else None,
            "llm_ms_mean": statistics.mean(llm), "llm_calls_mean": statistics.mean(calls),
            "llm_over_wall": statistics.mean(llm) / mean_wall if mean_wall else None,
            "ttft_p50_ms": pct(ttfts, 50), "decode_p50_ms": pct(decodes, 50),
            "tpot_p50_ms": pct(tpots, 50),
        }
    return out


def waterfall(label: str, max_depth: int = 2) -> list[dict]:
    """The steps (start, wall) of the median request of the label's first path."""
    records = []
    for file in sorted((TRACES / label).glob("steps-*.jsonl")):
        records += [json.loads(line) for line in file.read_text().splitlines() if line]
    records.sort(key=lambda r: r["total_wall_ms"])
    median = records[len(records) // 2]
    return [{"name": s["name"], "depth": s["depth"], "start_ms": s["start_ms"],
             "wall_ms": s["wall_ms"], "cpu_ms": s.get("cpu_ms", 0)}
            for s in median["steps"] if s["depth"] <= max_depth and s["wall_ms"] >= 0.5]


def kaggle(zip_path: Path) -> dict:
    z = zipfile.ZipFile(zip_path)
    names = z.namelist()

    def read(name: str) -> str:
        return z.read(name).decode()

    out: dict = {"zip": zip_path.name, "environment": json.loads(read("environment.json")),
                 "experiments": [json.loads(x) for x in read("experiments.jsonl").splitlines()]}
    for e in out["experiments"]:
        e.pop("cmd", None)
    results = list(csv.DictReader(io.StringIO(read("results.csv"))))
    out["results"] = results
    if "a7_summary.json" in names:
        out["a7_summary"] = json.loads(read("a7_summary.json"))
        out["a7_rows"] = [json.loads(x) for x in read("a7_guided_json.jsonl").splitlines()]
    if "a1_hf_baseline.json" in names:
        a1 = json.loads(read("a1_hf_baseline.json"))
        out["a1"] = {k: v for k, v in a1.items() if k != "samples"}
        out["a1_profiler_top"] = read("a1_hf_torch_profiler_top.txt")
    # GPU 0 utilisation / memory / power per results row (window: previous row → this row)
    smi = []
    for row in list(csv.reader(io.StringIO(read("nvidia_smi.csv"))))[1:]:
        try:
            t = datetime.strptime(row[0].strip(), "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=UTC)
            smi.append((t, int(row[1]), float(row[2].split()[0]), float(row[3].split()[0]),
                        float(row[5].split()[0])))
        except (ValueError, IndexError):
            continue
    gpu = []
    # the first level's window starts when the first server started (includes its start-up)
    starts = [float(e["started"]) for e in out["experiments"] if e.get("started")]
    previous = datetime.fromtimestamp(min(starts), UTC) if starts else None
    for r in results:
        t = datetime.fromisoformat(r["timestamp"])
        if previous is not None:
            w0 = [s for s in smi if previous < s[0] <= t and s[1] == 0]
            w1 = [s for s in smi if previous < s[0] <= t and s[1] == 1]
            if w0:
                gpu.append({"item": r["item"], "setting": r["setting"],
                            "concurrency": int(r["concurrency"]), "seconds": len(w0),
                            "util_pct": statistics.mean(s[2] for s in w0),
                            "mem_max_mib": max(s[3] for s in w0),
                            "power_w": statistics.mean(s[4] for s in w0),
                            "gpu1_util_pct": statistics.mean(s[2] for s in w1) if w1 else 0})
        previous = t
    out["gpu_windows"] = gpu
    # per-prompt outcomes of the chain sweep (which item, tokens out)
    chain = [n for n in names if "chain" in n and n.startswith("bench_runs/")]
    if chain:
        rows = [json.loads(x) for x in read(chain[0]).splitlines()]
        out["chain_samples"] = [{k: r[k] for k in ("index", "concurrency", "ok", "error",
                                                   "e2e_ms", "tokens_out")} for r in rows]
    return out


def main() -> None:
    snapshot = {
        "collected_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "results_csv": list(csv.DictReader(RESULTS.open())),
        "traces": {label: trace_paths(label) for label in TRACE_LABELS
                   if (TRACES / label).is_dir()},
        "waterfalls": {label: waterfall(label) for label in ("p9-O2-before", "p9-O2-after",
                                                             "p9-O2-after-cap2")
                       if (TRACES / label).is_dir()},
        "kaggle": {p.stem: kaggle(p) for p in sorted(RUNS.glob("t2_run_*.zip"))},
        "o5_tokens": json.loads((T2 / "plots" / "o5_tokens.json").read_text()),
    }
    OUT.write_text(json.dumps(snapshot, indent=1, default=str) + "\n")
    print(f"{OUT.relative_to(T2.parent.parent)}: {OUT.stat().st_size // 1024} KB, "
          f"{len(snapshot['traces'])} trace labels, {len(snapshot['kaggle'])} Kaggle runs")


if __name__ == "__main__":
    main()
