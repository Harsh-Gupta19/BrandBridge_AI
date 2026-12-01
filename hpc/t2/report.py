"""Step-trace report (HPC Topic 2, P6): tables and charts from ``hpc/t2/traces/*.jsonl``.

    backend/.venv/bin/python hpc/t2/report.py --label baseline [--path-filter REGEX] [files…]

Writes to ``hpc/t2/plots/``:

- ``report_<label>.md``: per path, the request p50 / p95 and
  (a) a per-step table: count, p50, p95, mean, share of request time, cpu/wall ratio;
  (c) "where the time goes": the mean milliseconds per category, as a table;
- ``waterfall_<label>_<path>_{p50,p95}.svg``: (b) the median and the p95 request as a
  waterfall (when each step started and how long it ran; hover a bar for details);
- ``where_time_goes_<label>.svg``: (c) as a stacked bar per path.

**How time is split into categories, without counting anything twice.** Every step's *self time*
(its wall time minus the wall time of the steps inside it) goes to exactly one category:

- an LLM attempt that succeeded and was streamed → **TTFT** (network + queue + prefill: until
  the first chunk) and **Decode** (the rest);
- an LLM attempt that succeeded but was not streamed → **LLM, not streamed**;
- an LLM attempt that failed (timeout, 429, schema rejected, invalid…) → **Failed / retried calls**;
- the DB time the step waited for (``db_ms``, from ``observability/db.py``) → **Database**;
- retrieval steps (E5, the SQL searches, RRF, chunk loading, guidelines) → **Retrieval**;
- client and graph set-up (``client_init``, ``rag.service_init``, ``graph.build``) → **Set-up**;
- everything else, and time not covered by any step → **Other**.

The bars therefore add up to the request's wall time when the steps ran one after another.
When steps run in parallel (O2), their self times add up to *more* than the wall time; the
report then says so.

No third-party dependency: the SVG is written by hand (colours: the validated categorical
palette, light and dark).
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRACES = ROOT / "hpc" / "t2" / "traces"
PLOTS = ROOT / "hpc" / "t2" / "plots"

# Fixed order = stacking order = palette slot (never re-ordered by size).
CATEGORIES = ["TTFT", "Decode", "LLM, not streamed", "Failed / retried calls", "Set-up",
              "Retrieval", "Database", "Other"]
LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"]
DESCRIBE = {
    "TTFT": "network + queue + prefill, until the first chunk",
    "Decode": "writing the answer, token by token",
    "LLM, not streamed": "a successful call we could not split (function_calling)",
    "Failed / retried calls": "timeouts, 429s, rejected schemas, invalid replies",
    "Set-up": "chat-client / encoder / graph set-up",
    "Retrieval": "E5 encoding, search, fusion, chunk loading (our code)",
    "Database": "waiting for SQL statements and commits",
    "Other": "everything else (validation, logging code, framework)",
}
RETRIEVAL = {"rag.retrieve", "rag.encode_question", "rag.sql_vector", "rag.sql_keyword",
             "rag.rrf", "rag.load_chunks", "rag.neighbours", "chain.guidelines",
             "graph.retrieve_brand_guidelines"}
SETUP = {"chain.client_init", "rag.service_init", "graph.build"}
ATTEMPT = re.compile(r"^(llm|chain)\.attempt\[\d+\]$")
ITEM = re.compile(r"\.item\[\d+\]")


# ---- loading and maths ------------------------------------------------------------------------


def load(paths: list[Path], path_filter: str | None = None) -> list[dict[str, Any]]:
    records = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    if path_filter:
        pattern = re.compile(path_filter)
        records = [r for r in records if pattern.search(r["path"])]
    return records


def percentile(values: list[float], q: float) -> float:
    data = sorted(values)
    if not data:
        return math.nan
    pos = (len(data) - 1) * q / 100
    low = int(pos)
    high = min(low + 1, len(data) - 1)
    return data[low] + (data[high] - data[low]) * (pos - low)


def nearest(records: list[dict[str, Any]], q: float) -> dict[str, Any]:
    """The real request at the q-th percentile of total time (not an average of requests)."""
    ordered = sorted(records, key=lambda r: r["total_wall_ms"])
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q / 100 * len(ordered)) - 1))]


def normalise(name: str) -> str:
    return ITEM.sub(".item[*]", name)


# ---- categories -----------------------------------------------------------------------------


def self_times(record: dict[str, Any]) -> dict[int, float]:
    children: dict[int, float] = defaultdict(float)
    for s in record["steps"]:
        if s["parent"] is not None:
            children[s["parent"]] += s["wall_ms"]
    return {s["id"]: max(0.0, s["wall_ms"] - children[s["id"]]) for s in record["steps"]}


def category_of(step: dict[str, Any]) -> str:
    name = step["name"]
    if name in RETRIEVAL:
        return "Retrieval"
    if name in SETUP:
        return "Set-up"
    return "Other"


def breakdown(record: dict[str, Any]) -> dict[str, float]:
    """Milliseconds per category for one request (see the module docstring)."""
    out = dict.fromkeys(CATEGORIES, 0.0)
    selfs = self_times(record)
    for s in record["steps"]:
        own = selfs[s["id"]]
        attrs = s.get("attrs") or {}
        db = min(own, float(attrs.get("db_ms") or 0))
        out["Database"] += db
        own -= db
        if ATTEMPT.match(s["name"]):
            if attrs.get("outcome") != "ok":
                out["Failed / retried calls"] += own
            elif attrs.get("ttft_ms") is not None:
                ttft = min(own, float(attrs["ttft_ms"]))
                out["TTFT"] += ttft
                out["Decode"] += own - ttft
            else:
                out["LLM, not streamed"] += own
        else:
            out[category_of(s)] += own
    top = sum(s["wall_ms"] for s in record["steps"] if s["parent"] is None)
    out["Other"] += max(0.0, record["total_wall_ms"] - top)
    return out


def bar_segments(step: dict[str, Any], own: float) -> list[tuple[str, float]]:
    """How a waterfall bar is coloured: (category, ms) pieces of the step's own time."""
    attrs = step.get("attrs") or {}
    if ATTEMPT.match(step["name"]):
        if attrs.get("outcome") != "ok":
            return [("Failed / retried calls", step["wall_ms"])]
        if attrs.get("ttft_ms") is not None:
            ttft = min(step["wall_ms"], float(attrs["ttft_ms"]))
            return [("TTFT", ttft), ("Decode", step["wall_ms"] - ttft)]
        return [("LLM, not streamed", step["wall_ms"])]
    db = min(step["wall_ms"], float(attrs.get("db_ms") or 0))
    pieces = [("Database", db)] if db else []
    return pieces + [(category_of(step), step["wall_ms"] - db)]


# ---- tables ---------------------------------------------------------------------------------


def step_table(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    total = sum(r["total_wall_ms"] for r in records)
    walls: dict[str, list[float]] = defaultdict(list)
    cpus: dict[str, float] = defaultdict(float)
    first_seen: dict[str, float] = {}
    for r in records:
        for s in r["steps"]:
            name = normalise(s["name"])
            walls[name].append(s["wall_ms"])
            cpus[name] += s["cpu_ms"]
            first_seen.setdefault(name, s["start_ms"] + s["depth"] * 1e-6)
    rows = []
    for name in sorted(walls, key=lambda n: first_seen[n]):
        w = walls[name]
        rows.append({"step": name, "count": len(w), "p50": percentile(w, 50),
                     "p95": percentile(w, 95), "mean": sum(w) / len(w),
                     "share": sum(w) / total if total else 0.0,
                     "cpu_wall": cpus[name] / sum(w) if sum(w) else 0.0})
    return rows


def fmt_ms(ms: float) -> str:
    if math.isnan(ms):
        return "–"
    return f"{ms / 1000:.2f} s" if ms >= 1000 else f"{ms:.1f} ms"


def markdown(groups: dict[str, list[dict[str, Any]]], label: str,
             means: dict[str, dict[str, float]], files: dict[str, list[str]]) -> str:
    lines = [f"# Step-trace report · {label}", "",
             f"{sum(len(v) for v in groups.values())} requests in {len(groups)} paths.", ""]
    lines += ["## Where the time goes (mean per request)", "",
              "| Path | " + " | ".join(CATEGORIES) + " | Total |",
              "|---|" + "---:|" * (len(CATEGORIES) + 1)]
    for path, cats in means.items():
        total = sum(cats.values())
        wall = sum(r["total_wall_ms"] for r in groups[path]) / len(groups[path])
        cells = [f"{fmt_ms(cats[c])} ({cats[c] / total:.0%})" if total else "–"
                 for c in CATEGORIES]
        note = "" if total <= wall * 1.02 else " ⚠ parallel steps"
        lines.append(f"| `{path}` | " + " | ".join(cells) + f" | {fmt_ms(total)}{note} |")
    lines += ["", "Categories: " + "; ".join(f"**{c}** = {DESCRIBE[c]}" for c in CATEGORIES)
              + ".", ""]
    for path, records in groups.items():
        totals = [r["total_wall_ms"] for r in records]
        lines += [f"## `{path}`", "",
                  f"- requests: {len(records)} · total p50 **{fmt_ms(percentile(totals, 50))}**"
                  f" · p95 **{fmt_ms(percentile(totals, 95))}** · max {fmt_ms(max(totals))}",
                  "- charts: " + ", ".join(f"`{f}`" for f in files.get(path, [])), "",
                  "| Step | Count | p50 | p95 | Mean | Share of request | CPU ÷ wall |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for row in step_table(records):
            lines.append(f"| `{row['step']}` | {row['count']} | {fmt_ms(row['p50'])} | "
                         f"{fmt_ms(row['p95'])} | {fmt_ms(row['mean'])} | {row['share']:.1%} | "
                         f"{row['cpu_wall']:.2f} |")
        lines += ["", "*Share* = the step's time ÷ all request time of this path (a parent "
                  "step includes its children). *CPU ÷ wall* near 0 = waiting (network, DB, "
                  "another thread); near 1 = our own code computing.", ""]
    return "\n".join(lines) + "\n"


# ---- SVG ------------------------------------------------------------------------------------


def style() -> str:
    light = "".join(f"--c{i}:{c};" for i, c in enumerate(LIGHT))
    dark = "".join(f"--c{i}:{c};" for i, c in enumerate(DARK))
    fills = "".join(f".s{i}{{fill:var(--c{i})}}" for i in range(len(CATEGORIES)))
    return (
        "<style>"
        f":root{{--surface:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--grid:#e6e5e1;"
        f"--box:#9a998f;{light}}}"
        f"@media (prefers-color-scheme: dark){{:root{{--surface:#1a1a19;--ink:#f0efec;"
        f"--ink2:#c3c2b7;--grid:#34332f;--box:#77766e;{dark}}}}}"
        "svg{font-family:system-ui,-apple-system,'Segoe UI',sans-serif}"
        ".bg{fill:var(--surface)}.t{fill:var(--ink);font-size:12px}"
        ".t2{fill:var(--ink2);font-size:11px}.h{fill:var(--ink);font-size:15px;"
        "font-weight:600}.g{stroke:var(--grid);stroke-width:1}"
        ".box{fill:none;stroke:var(--box);stroke-width:1}"
        ".gap{stroke:var(--surface);stroke-width:2}.v{fill:var(--ink);font-size:11px}"
        f"{fills}</style>")


def nice_step(span: float, target: int = 6) -> float:
    raw = max(span, 1e-9) / target
    power = 10 ** math.floor(math.log10(raw))
    return next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)


def axis(x0: float, width: float, top: float, bottom: float, span: float) -> list[str]:
    out = []
    step = nice_step(span)
    tick = 0.0
    while tick <= span + 1e-9:
        x = x0 + width * tick / span
        out.append(f'<line class="g" x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}"/>')
        out.append(f'<text class="t2" x="{x:.1f}" y="{bottom + 14}" '
                   f'text-anchor="middle">{fmt_ms(tick)}</text>')
        tick += step
    return out


def legend(x: float, y: float, used: list[str], max_width: float) -> tuple[list[str], float]:
    # an even grid: every entry gets the width of the longest one, so the gaps line up
    out, cx, cy = [], x, y
    w = 15 + max((len(c) for c in used), default=4) * 6.4 + 16
    for c in used:
        if cx + w > x + max_width:
            cx, cy = x, cy + 18
        i = CATEGORIES.index(c)
        out.append(f'<rect class="s{i}" x="{cx:.1f}" y="{cy - 9}" width="10" height="10" '
                   f'rx="2"/><text class="t" x="{cx + 15:.1f}" y="{cy}">{escape(c)}</text>')
        cx += w
    return out, cy + 10


def waterfall_svg(record: dict[str, Any], title: str, max_rows: int = 80) -> str:
    steps = record["steps"][:max_rows]
    selfs = self_times(record)
    has_children = {s["parent"] for s in record["steps"] if s["parent"] is not None}
    label_w = max([len("  " * s["depth"] + s["name"]) for s in steps] + [10]) * 6.6 + 16
    plot_w, row_h = 760, 18
    span = max(record["total_wall_ms"], 1.0)
    used = []
    for s in steps:
        if s["id"] not in has_children:
            used += [c for c, ms in bar_segments(s, selfs[s["id"]]) if ms > 0]
    used = [c for c in CATEGORIES if c in used]
    legend_items, legend_end = legend(16, 58, used, label_w + plot_w)
    top = legend_end + 10
    height = top + row_h * len(steps) + 40
    width = label_w + plot_w + 24
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
           f'width="{width:.0f}" height="{height:.0f}" role="img" '
           f'aria-label="{escape(title)}">', style(),
           '<rect class="bg" width="100%" height="100%"/>',
           f'<text class="h" x="16" y="24">{escape(title)}</text>',
           f'<text class="t2" x="16" y="42">{escape(record["path"])} · total '
           f'{fmt_ms(record["total_wall_ms"])} · grey outline = a step that contains other '
           f'steps · hover a bar for details</text>', *legend_items]
    out += axis(label_w, plot_w, top - 4, top + row_h * len(steps), span)
    for row, s in enumerate(steps):
        y = top + row * row_h
        out.append(f'<text class="t" x="{16 + 12 * s["depth"]}" y="{y + 12}">'
                   f'{escape(s["name"])}</text>')
        x = label_w + plot_w * s["start_ms"] / span
        w = max(1.0, plot_w * s["wall_ms"] / span)
        attrs = {k: v for k, v in (s.get("attrs") or {}).items()
                 if k in ("outcome", "method", "kind", "model", "ttft_ms", "decode_ms",
                          "tokens_in", "tokens_out", "db_round_trips", "db_ms", "cache_hit",
                          "rows", "reason")}
        tip = (f"{s['name']}\nstart {fmt_ms(s['start_ms'])} · wall {fmt_ms(s['wall_ms'])}"
               f" · cpu {fmt_ms(s['cpu_ms'])}\n" + ", ".join(f"{k}={v}" for k, v in
                                                             attrs.items()))
        if s["id"] in has_children:
            out.append(f'<rect class="box" x="{x:.1f}" y="{y + 3}" width="{w:.1f}" '
                       f'height="{row_h - 6}" rx="2"><title>{escape(tip)}</title></rect>')
            continue
        cx = x
        for cat, ms in bar_segments(s, selfs[s["id"]]):
            if ms <= 0:
                continue
            sw = max(1.0, plot_w * ms / span)
            out.append(f'<rect class="s{CATEGORIES.index(cat)}" x="{cx:.1f}" y="{y + 3}" '
                       f'width="{sw:.1f}" height="{row_h - 6}" rx="2">'
                       f'<title>{escape(tip)}\n{cat}: {fmt_ms(ms)}</title></rect>')
            cx += sw
    out.append("</svg>")
    return "\n".join(out)


def stacked_svg(means: dict[str, dict[str, float]], title: str) -> str:
    label_w = max([len(p) for p in means] + [10]) * 6.6 + 24
    plot_w, bar_h, gap = 720, 30, 22
    span = max([sum(c.values()) for c in means.values()] + [1.0])
    used = [c for c in CATEGORIES if any(m[c] > 0 for m in means.values())]
    legend_items, legend_end = legend(16, 58, used, label_w + plot_w)
    top = legend_end + 14
    height = top + (bar_h + gap) * len(means) + 40
    width = label_w + plot_w + 72  # room for the total after the longest bar
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
           f'width="{width:.0f}" height="{height:.0f}" role="img" '
           f'aria-label="{escape(title)}">', style(),
           '<rect class="bg" width="100%" height="100%"/>',
           f'<text class="h" x="16" y="24">{escape(title)}</text>',
           '<text class="t2" x="16" y="42">mean time per request, split by what it was spent '
           'on · hover a segment for the exact value</text>', *legend_items]
    out += axis(label_w, plot_w, top - 6, top + (bar_h + gap) * len(means) - gap + 6, span)
    for row, (path, cats) in enumerate(means.items()):
        y = top + row * (bar_h + gap)
        total = sum(cats.values())
        out.append(f'<text class="t" x="16" y="{y + bar_h / 2 + 4}">{escape(path)}</text>')
        clip = f"clip{row}"
        out.append(f'<clipPath id="{clip}"><rect x="{label_w}" y="{y}" '
                   f'width="{plot_w * total / span:.1f}" height="{bar_h}" rx="4"/></clipPath>')
        out.append(f'<g clip-path="url(#{clip})">')
        x = label_w
        labels = []
        for c in CATEGORIES:
            ms = cats[c]
            if ms <= 0:
                continue
            w = plot_w * ms / span
            out.append(f'<rect class="s{CATEGORIES.index(c)} gap" x="{x:.1f}" y="{y}" '
                       f'width="{w:.1f}" height="{bar_h}"><title>{escape(path)}\n{c}: '
                       f'{fmt_ms(ms)} ({ms / total:.0%})</title></rect>')
            if w >= 44:
                labels.append(f'<text class="v" x="{x + w / 2:.1f}" y="{y - 4}" '
                              f'text-anchor="middle">{fmt_ms(ms)}</text>')
            x += w
        out.append("</g>")
        out += labels
        out.append(f'<text class="t" x="{label_w + plot_w * total / span + 6:.1f}" '
                   f'y="{y + bar_h / 2 + 4}">{fmt_ms(total)}</text>')
    out.append("</svg>")
    return "\n".join(out)


# ---- main -----------------------------------------------------------------------------------


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "path"


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description="Tables and charts from step traces")
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--label", default="run")
    parser.add_argument("--path-filter")
    parser.add_argument("--out", type=Path, default=PLOTS)
    args = parser.parse_args(argv)
    files = args.files or sorted(TRACES.glob("steps-*.jsonl"))
    records = load(files, args.path_filter)
    if not records:
        raise SystemExit("no traces found (set HPC_STEP_PROFILING=1 and send some requests)")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        groups[r["path"]].append(r)
    args.out.mkdir(parents=True, exist_ok=True)
    means: dict[str, dict[str, float]] = {}
    charts: dict[str, list[str]] = {}
    for path, group in groups.items():
        parts = [breakdown(r) for r in group]
        means[path] = {c: sum(p[c] for p in parts) / len(parts) for c in CATEGORIES}
        for q in (50, 95):
            name = f"waterfall_{slug(args.label)}_{slug(path)}_p{q}.svg"
            pick = nearest(group, q)
            (args.out / name).write_text(waterfall_svg(
                pick, f"p{q} request · {fmt_ms(pick['total_wall_ms'])}"), encoding="utf-8")
            charts.setdefault(path, []).append(name)
    stacked = f"where_time_goes_{slug(args.label)}.svg"
    (args.out / stacked).write_text(stacked_svg(means, f"Where the time goes · {args.label}"),
                                    encoding="utf-8")
    report = args.out / f"report_{slug(args.label)}.md"
    report.write_text(markdown(groups, args.label, means, charts), encoding="utf-8")
    print(f"{len(records)} requests, {len(groups)} paths → {report}")
    print(f"charts: {stacked} + {sum(len(v) for v in charts.values())} waterfalls in {args.out}")
    return report


if __name__ == "__main__":
    main()
