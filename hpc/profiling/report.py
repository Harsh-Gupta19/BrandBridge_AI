"""Span report: merge a run's JSONL files, print the span tree, append C1 rows, draw waterfalls.

    hpc/t5/.venv/Scripts/python hpc/profiling/report.py RUN_ID [--spans-dir profiles/spans]
        [--results hpc/t5/results.csv | --no-csv] [--figures hpc/t5/figures] [--no-figures]
        [--item NAME] [--setting TEXT] [--repeat N] [--manifest-sha SHA] [--image-digest D]
        [--limits TEXT] [--flags a;b] [--label SYNTHETIC]

Inputs: profiles/spans/<run_id>.jsonl plus <run_id>.<pid>.jsonl from child processes.
results.csv gets one row per flow of the run (C1 header, joined to the JSONL on run_id):
wall_s / cpu_s = sum over that flow's root spans, p50_s / p95_s over the same root spans,
max_rss_mb = max rss over all its spans. Per-span metrics stay in the JSONL only.
Printed times: ms under one second ("2.35 ms"), s otherwise; stored values keep 6 decimals.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT))

from hpc.profiling.spans import format_duration  # noqa: E402  (after sys.path insert)

C1_HEADER = ["item", "setting", "repeat", "wall_s", "cpu_s", "max_rss_mb", "p50_s", "p95_s",
             "git_sha", "manifest_sha", "lock_hash", "image_digest", "cpu_model", "cores",
             "limits", "flags", "run_id", "ts_utc"]


# ---------------------------------------------------------------- loading

def load_run(run_id: str, spans_dir: Path) -> tuple[list[dict], list[dict]]:
    """(meta records, span records) from <run_id>.jsonl and every <run_id>.<pid>.jsonl."""
    files = sorted(p for p in spans_dir.glob(f"{run_id}*.jsonl")
                   if p.name == f"{run_id}.jsonl" or p.name.startswith(f"{run_id}."))
    if not files:
        raise SystemExit(f"no span files for run {run_id} in {spans_dir}")
    metas, spans = [], []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            (metas if rec.get("type") == "meta" else spans).append(rec)
    spans.sort(key=lambda s: (s["ts_start"], s["depth"]))
    return metas, spans


# ---------------------------------------------------------------- tree and roll-up

def build_tree(spans: list[dict]) -> tuple[list[dict], dict[str, list[dict]]]:
    """(roots, children by parent span_id), each list in start order."""
    ids = {s["span_id"] for s in spans}
    children: dict[str, list[dict]] = defaultdict(list)
    roots = []
    for s in spans:
        if s.get("parent_id") in ids:
            children[s["parent_id"]].append(s)
        else:
            roots.append(s)
    return roots, children


def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolation percentile (q in 0..100, numpy's default), None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100.0
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def rollup(spans: list[dict]) -> list[dict]:
    """Per span name: calls, total wall/self/cpu, p50/p95 wall, sql/llm/enc totals, rows."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for s in spans:
        groups[s["span"]].append(s)
    out = []
    for name, items in groups.items():
        walls = [s["wall_s"] for s in items]
        out.append({
            "span": name, "flow": items[0]["flow"], "calls": len(items),
            "wall_s": round(sum(walls), 6), "self_s": round(sum(s["self_s"] for s in items), 6),
            "cpu_s": round(sum(s["cpu_s"] for s in items), 6),
            "p50_s": percentile(walls, 50), "p95_s": percentile(walls, 95),
            "sql_n": sum(s["sql_n"] for s in items),
            "sql_ms": round(sum(s["sql_ms"] for s in items), 6),
            "llm_n": sum(s["llm_n"] for s in items),
            "llm_ms": round(sum(s["llm_ms"] for s in items), 6),
            "enc_n": sum(s["enc_n"] for s in items),
            "enc_ms": round(sum(s["enc_ms"] for s in items), 6),
            "idle_s": round(sum(s["idle_s"] for s in items), 6),
            "rows": sum(s["rows"] for s in items),
        })
    out.sort(key=lambda r: -r["self_s"])
    return out


def _ms(value_ms: float) -> str:
    return format_duration(value_ms / 1000.0)


def format_tree(spans: list[dict], cpu_low_precision: bool = False) -> str:
    roots, children = build_tree(spans)
    cpu_head = "cpu*" if cpu_low_precision else "cpu"
    lines = [(f"{'span':<46} {'wall':>10} {'self':>10} {cpu_head:>10} {'sql':>14} "
             f"{'llm':>13} {'enc':>13} {'idle':>10} {'rows':>6}")]

    def walk(node: dict, prefix: str, last: bool, top: bool) -> None:
        branch = "" if top else ("`- " if last else "|- ")
        label = (prefix + branch + node["span"])[:46]
        lines.append(
            f"{label:<46} {format_duration(node['wall_s']):>10} "
            f"{format_duration(node['self_s']):>10} {format_duration(node['cpu_s']):>10} "
            f"{node['sql_n']:>4}/{_ms(node['sql_ms']):>9} "
            f"{node['llm_n']:>3}/{_ms(node['llm_ms']):>9} "
            f"{node['enc_n']:>3}/{_ms(node['enc_ms']):>9} "
            f"{format_duration(node['idle_s']):>10} {node['rows']:>6}")
        kids = children.get(node["span_id"], [])
        for i, kid in enumerate(kids):
            walk(kid, prefix + ("" if top else ("   " if last else "|  ")),
                 i == len(kids) - 1, False)

    for root in roots:
        walk(root, "", True, True)
    if cpu_low_precision:
        lines.append("* cpu: low precision (process_time() ticks above 1 ms on this machine)")
    return "\n".join(lines)


# ---------------------------------------------------------------- results.csv

def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _git_dirty() -> bool:
    """True when the working tree has uncommitted changes (the git_sha alone is then not enough)."""
    try:
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                             cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout
        return bool(out.strip())
    except (OSError, subprocess.CalledProcessError):
        return False


def c1_rows(run_id: str, metas: list[dict], spans: list[dict], *, item: str | None = None,
            setting: str = "", repeat: int = 1, manifest_sha: str = "", image_digest: str = "",
            limits: str = "", flags: str = "") -> list[dict[str, Any]]:
    """One C1 row per flow of the run."""
    meta = metas[0] if metas else {}
    roots, _ = build_tree(spans)
    by_flow: dict[str, list[dict]] = defaultdict(list)
    for r in roots:
        by_flow[r["flow"]].append(r)
    all_flags = [f for f in flags.split(";") if f]
    if _git_dirty():
        all_flags.append("git_dirty")
    if any(m.get("cpu_low_precision") for m in metas):
        tick = meta.get("process_time_tick_measured_s")
        all_flags.append(f"cpu_low_precision(tick={format_duration(tick)})" if tick
                         else "cpu_low_precision")
    if len({m.get("pid") for m in metas}) > 1:
        all_flags.append(f"processes={len({m.get('pid') for m in metas})}")
    rows = []
    for flow, flow_roots in sorted(by_flow.items()):
        walls = [r["wall_s"] for r in flow_roots]
        rss = [s["rss_mb"] for s in spans if s["flow"] == flow and s.get("rss_mb") is not None]
        p50, p95 = percentile(walls, 50), percentile(walls, 95)
        rows.append({
            "item": item if item and len(by_flow) == 1 else (f"{item}:{flow}" if item else flow),
            "setting": setting, "repeat": repeat,
            "wall_s": f"{sum(walls):.6f}",
            "cpu_s": f"{sum(r['cpu_s'] for r in flow_roots):.6f}",
            "max_rss_mb": f"{max(rss):.3f}" if rss else "",
            "p50_s": "" if p50 is None else f"{p50:.6f}",
            "p95_s": "" if p95 is None else f"{p95:.6f}",
            "git_sha": _git_sha(), "manifest_sha": manifest_sha,
            "lock_hash": meta.get("env_lock_hash", ""), "image_digest": image_digest,
            "cpu_model": meta.get("cpu_model", ""),
            "cores": meta.get("cores_physical") or meta.get("cores_logical") or "",
            "limits": limits, "flags": ";".join(all_flags), "run_id": run_id,
            "ts_utc": meta.get("started_utc")
            or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
    return rows


def append_results(path: Path, rows: list[dict[str, Any]]) -> None:
    new = not path.exists() or path.stat().st_size == 0
    if not new:
        with path.open(encoding="utf-8", newline="") as fh:
            header = next(csv.reader(fh))
        if header != C1_HEADER:
            raise SystemExit(f"{path} does not have the C1 header; nothing appended")
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=C1_HEADER, lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------- waterfall

def waterfall(spans: list[dict], flow: str, out: Path, *, meta: dict | None = None,
              label: str = "") -> Path:
    """Horizontal bars, one per span in start order: x = start offset, length = wall."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    items = [s for s in spans if s["flow"] == flow]
    t0 = min(s["ts_start"] for s in items)
    max_depth = max(s["depth"] for s in items)
    # One hue, light -> dark by depth (sequential); root darkest.
    shades = ["#0b4ea2", "#257de0", "#6fa8ec", "#a9cbf4", "#d3e4fa"]
    fig_h = 1.2 + 0.42 * len(items)
    fig, ax = plt.subplots(figsize=(10, fig_h), dpi=150)
    total = max(s["ts_start"] - t0 + s["wall_s"] for s in items)
    for i, s in enumerate(items):
        start = s["ts_start"] - t0
        ax.barh(i, s["wall_s"], left=start, height=0.62,
                color=shades[min(s["depth"], len(shades) - 1)], edgecolor="white", linewidth=1)
        note = format_duration(s["wall_s"])
        if s["sql_n"]:
            note += f"  · {s['sql_n']} SQL"
        if s["llm_n"]:
            note += f"  · {s['llm_n']} LLM"
        if s["enc_n"]:
            note += f"  · {s['enc_n']} enc"
        ax.text(start + s["wall_s"] + total * 0.01, i, note, va="center", fontsize=8,
                color="#191919")
    ax.set_yticks(range(len(items)))
    ax.set_yticklabels([s["span"] for s in items], fontsize=8,
                       color="#191919")
    ax.invert_yaxis()
    ax.set_xlim(0, total * 1.42)
    ax.set_xlabel("time since flow start (s)", color="#666666")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#999999")
    ax.tick_params(axis="x", colors="#666666")
    ax.tick_params(axis="y", length=0)
    title = f"{label + ' — ' if label else ''}span waterfall: {flow}"
    ax.set_title(title, loc="left", fontsize=11, color="#191919", fontweight="bold")
    if meta:
        sub = (f"run {meta.get('run_id')} · {meta.get('cpu_model')} · "
               f"{meta.get('cores_physical')}C/{meta.get('cores_logical')}T · {meta.get('os')}"
               f" · shade = nesting depth (0..{max_depth})")
        fig.text(0.01, 0.005, sub, fontsize=7, color="#666666")
    if label:
        fig.text(0.99, 0.985, label, ha="right", va="top", fontsize=16, color="#c62828",
                 fontweight="bold")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_id")
    p.add_argument("--spans-dir", type=Path, default=REPO_ROOT / "profiles" / "spans")
    p.add_argument("--results", type=Path, default=REPO_ROOT / "hpc" / "t5" / "results.csv")
    p.add_argument("--no-csv", action="store_true")
    p.add_argument("--figures", type=Path, default=REPO_ROOT / "hpc" / "t5" / "figures")
    p.add_argument("--no-figures", action="store_true")
    p.add_argument("--figure-prefix", default="", help="file name prefix, e.g. P2_")
    p.add_argument("--item")
    p.add_argument("--setting", default="")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--manifest-sha", default="")
    p.add_argument("--image-digest", default="")
    p.add_argument("--limits", default="")
    p.add_argument("--flags", default="")
    p.add_argument("--label", default="", help='watermark + title prefix, e.g. "SYNTHETIC"')
    args = p.parse_args(argv)

    metas, spans = load_run(args.run_id, args.spans_dir)
    low = any(m.get("cpu_low_precision") for m in metas)
    meta = metas[0] if metas else {}
    print(f"run {args.run_id}: {len(spans)} spans, {len(metas)} process file(s); "
          f"{meta.get('cpu_model')} {meta.get('cores_physical')}C/{meta.get('cores_logical')}T "
          f"{meta.get('os')}; process_time tick "
          f"{format_duration(meta.get('process_time_tick_measured_s'))}"
          f" (reported resolution {meta.get('process_time_resolution_s')} s)")
    print(format_tree(spans, cpu_low_precision=low))
    if not args.no_csv:
        rows = c1_rows(args.run_id, metas, spans, item=args.item, setting=args.setting,
                       repeat=args.repeat, manifest_sha=args.manifest_sha,
                       image_digest=args.image_digest, limits=args.limits,
                       flags=";".join(f for f in (args.flags, args.label.lower()) if f))
        append_results(args.results, rows)
        print(f"results.csv: +{len(rows)} row(s) -> {args.results}")
    if not args.no_figures:
        for flow in sorted({s["flow"] for s in spans}):
            out = args.figures / f"{args.figure_prefix}{flow}_waterfall_{args.run_id}.png"
            waterfall(spans, flow, out, meta=meta, label=args.label)
            print(f"waterfall: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
