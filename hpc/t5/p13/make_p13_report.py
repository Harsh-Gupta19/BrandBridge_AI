"""P13 (ingestion): tables, figures and results rows from the smokes.

    hpc/t5/.venv/Scripts/python hpc/t5/p13/make_p13_report.py [--rows] [--combined LABEL]

Reads reports/data/p13_ref.json and p13_smoke_base2.json (the baseline path, this session),
p13_smoke_b1, p13_smoke_b2_b{16,32,64}, p13_smoke_b4_{commit,copy}, the optional combined run
(--combined), p13_chunk_bench.json and each run's _same_chunks.json; baseline_g_ingest.json (the
idle baseline) for reference. Writes reports/data/p13_smoke_tables.md and p13_smoke_summary.json,
figures/p13_stages.png, p13_chunk_scaling.png and p13_batch_sweep.png, and with --rows appends
the measurements to results.csv (C1 columns).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import statistics
import subprocess
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA, FIG, CSV = T5 / "reports" / "data", T5 / "figures", T5 / "results.csv"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
MAN = "49291dadb51f00aba4f0c7016ee0b04e5f67f6599615c24e976127b1a251786c"
CPU = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
LIM = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
STAGES = [("extract", "extract (pypdf)", "#264653"), ("chunk", "chunk", "#2a9d8f"),
          ("embed", "embed", "#7b61ff"), ("write", "write", "#f47230"),
          ("other", "status + commits", "#bdbdbd")]


def j(name: str) -> dict | None:
    f = DATA / f"{name}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def f(x, d=2):
    return "–" if x is None else f"{x:,.{d}f}"


def md(head, rows) -> str:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join("---" if i == 0 else "---:" for i in range(len(head))) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def check(label: str) -> str:
    r = j(f"{label}_same_chunks")
    if not r:
        return "not run"
    v = r.get("vectors", {})
    rows = "PASS" if not (r["missing"] or r["extra"] or r["mismatches"]) else "FAIL"
    vec = (f"{v.get('bit_identical')}/{v.get('compared')} bit-identical, min cos "
           f"{v.get('min_cosine'):.7f}, max |d| {v.get('max_abs_diff'):.1e}") if v else "–"
    return f"{'PASS' if r['ok'] else 'FAIL'} (rows {rows}; vectors {vec})"


def runs(combined: str | None) -> list[tuple[str, str, dict]]:
    names = [("p13_ref", "baseline path (reference run)"),
             ("p13_smoke_base2", "baseline path (old vs old)"),
             ("p13_smoke_base3", "baseline path (right before the combined run)"),
             ("p13_smoke_b1", "B1 linear chunker"),
             ("p13_smoke_b2_b16", "B2 batch 16"), ("p13_smoke_b2_b32", "B2 batch 32"),
             ("p13_smoke_b2_b64", "B2 batch 64"),
             ("p13_smoke_b4_commit", "B4 bulk write: commit"),
             ("p13_smoke_b4_copy", "B4 bulk write: copy")]
    if combined:
        names.append((combined, "all passing flags"))
    return [(n, t, d) for n, t in names if (d := j(n))]


def figures(rs, bench) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def style(ax):
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)

    fig, ax = plt.subplots(figsize=(10, 0.45 * len(rs) + 1.8), dpi=150)
    for y, (*_, d) in enumerate(rs):
        left = 0.0
        for key, label, color in STAGES:
            v = d["stages"][key]
            ax.barh(y, v, left=left, color=color, height=0.6, edgecolor="white", linewidth=2,
                    label=label if y == 0 else None)
            left += v
        ax.text(left + 3, y, f"{d['wall_s']:.0f} s, {d['commits']} commits", va="center",
                fontsize=7, color=INK)
    ax.set_yticks(range(len(rs)), [t for _, t, _ in rs], fontsize=7.5)
    ax.invert_yaxis()
    ax.set_xlim(0, max(d["wall_s"] for *_, d in rs) * 1.22)
    ax.set_xlabel("seconds for 200 PDFs (s)", fontsize=8, color=INK)
    ax.set_title("Ingest stages per run (smokes, same session)", fontsize=9, loc="left",
                 color=INK)
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.12 - 0.02
              * len(rs) / 4), ncol=5)
    style(ax)
    fig.text(0.01, 0.01, f"{HW} · smoke, not idle-gated", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(FIG / "p13_stages.png")
    plt.close(fig)

    if bench:
        sc = bench["scaling"]
        xs = [r["scale"] for r in sc]
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4), dpi=150)
        a1.plot(xs, [r["exact_s"] for r in sc], marker="o", linewidth=2, color="#f47230",
                label="exact (re-tokenise the growing chunk)")
        a1.plot(xs, [r["linear_s"] for r in sc], marker="o", linewidth=2, color="#2a9d8f",
                label="linear (each sentence once)")
        for r in sc:
            a1.annotate(f"{r['exact_s']:.1f}", (r["scale"], r["exact_s"]),
                        textcoords="offset points", xytext=(0, 7), ha="center", fontsize=7)
            a1.annotate(f"{r['linear_s']:.1f}", (r["scale"], r["linear_s"]),
                        textcoords="offset points", xytext=(0, -12), ha="center", fontsize=7)
        a1.set_xticks(xs, [f"{x}x" for x in xs])
        a1.set_ylim(0, max(r["exact_s"] for r in sc) * 1.15)
        a1.set_xlabel("document length (pages repeated)", fontsize=8, color=INK)
        a1.set_ylabel("chunking time, 200 documents (s)", fontsize=8, color=INK)
        a1.set_title("Chunk time vs document length", fontsize=9, loc="left", color=INK)
        a1.legend(frameon=False, fontsize=7, loc="upper left")
        a2.bar([x - 0.15 for x in xs], [r["exact_tokenizer_calls"] / 1000 for r in sc],
               width=0.3, color="#f47230", label="exact")
        a2.bar([x + 0.15 for x in xs], [r["linear_tokenizer_calls"] / 1000 for r in sc],
               width=0.3, color="#2a9d8f", label="linear")
        a2.set_xticks(xs, [f"{x}x" for x in xs])
        a2.set_xlabel("document length (pages repeated)", fontsize=8, color=INK)
        a2.set_ylabel("tokenizer calls (thousands)", fontsize=8, color=INK)
        a2.set_title("Tokenizer calls (chunk lists identical at every length)", fontsize=9,
                     loc="left", color=INK)
        a2.legend(frameon=False, fontsize=7)
        for ax in (a1, a2):
            style(ax)
        fig.text(0.01, 0.01, f"{HW} · E5 fd1525a9 tokenizer, no model weights", fontsize=6.5,
                 color=MUTED)
        fig.tight_layout(rect=(0, 0.05, 1, 1))
        fig.savefig(FIG / "p13_chunk_scaling.png")
        plt.close(fig)

    sweep = [(int(n.rsplit("_b", 1)[1]), d) for n, _, d in rs if n.startswith("p13_smoke_b2_b")]
    if sweep:
        names = {n for n, _, _ in rs}
        pick = ("p13_smoke_base3",) if "p13_smoke_base3" in names else ("p13_ref",
                                                                          "p13_smoke_base2")
        base = [d for n, _, d in rs if n in pick]
        base_tps = statistics.mean(926 / d["stages"]["embed"] for d in base) if base else None
        xs = [s for s, _ in sweep]
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4), dpi=150)
        tps = [926 / d["stages"]["embed"] for _, d in sweep]
        a1.plot(xs, tps, marker="o", linewidth=2, color="#7b61ff", label="batched, length-sorted")
        if base_tps:
            a1.axhline(base_tps, color=MUTED, linestyle="--", linewidth=1,
                       label=f"per document (baseline path) {base_tps:.2f}")
        for x, y in zip(xs, tps, strict=True):
            a1.annotate(f"{y:.2f}", (x, y), textcoords="offset points", xytext=(0, 7),
                        ha="center", fontsize=7)
        a1.set_xscale("log", base=2)
        a1.set_xticks(xs, [str(x) for x in xs])
        a1.minorticks_off()
        a1.set_ylim(0, max(tps + [base_tps or 0]) * 1.3)
        a1.set_xlabel("batch size (chunks per encoder call)", fontsize=8, color=INK)
        a1.set_ylabel("chunks embedded per second (texts/s)", fontsize=8, color=INK)
        a1.set_title("Embed throughput vs batch size (200 PDFs)", fontsize=9, loc="left",
                     color=INK)
        a1.legend(frameon=False, fontsize=7, loc="lower left")
        a2.plot(xs, [d["batching"]["batch_fill_pct"] for _, d in sweep], marker="o",
                linewidth=2, color="#2a9d8f", label="batch fill")
        a2.plot(xs, [d["batching"]["padding_waste_pct"] for _, d in sweep], marker="s",
                linewidth=2, color="#f47230", label="padding waste")
        a2.set_xscale("log", base=2)
        a2.set_xticks(xs, [str(x) for x in xs])
        a2.minorticks_off()
        a2.set_ylim(0, 105)
        a2.set_xlabel("batch size (chunks per encoder call)", fontsize=8, color=INK)
        a2.set_ylabel("percent (%)", fontsize=8, color=INK)
        a2.set_title("Batch fill and padding waste", fontsize=9, loc="left", color=INK)
        a2.legend(frameon=False, fontsize=7, loc="center right")
        for ax in (a1, a2):
            style(ax)
        fig.text(0.01, 0.01, f"{HW} · smoke, not idle-gated", fontsize=6.5, color=MUTED)
        fig.tight_layout(rect=(0, 0.05, 1, 1))
        fig.savefig(FIG / "p13_batch_sweep.png")
        plt.close(fig)


def add_rows(rs, bench, git: str) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    note = "smoke(not idle-gated)"

    def add(item, setting, value, flags, run_id, peak=None):
        if value is None or f"{item}," in existing:
            return
        ts = run_id.split("-")[-2] if run_id and run_id.count("-") > 2 else ""
        rows.append([item, setting, 1, f"{float(value):.6f}", "", peak or "",
                     f"{float(value):.6f}", "", git, MAN, "", "", CPU, 2, LIM, flags, run_id, ts])

    for name, _, d in rs:
        fl = f"{note};step g, 200 PDFs;" + ("+".join(f"{k}={v}" for k, v in d["flags"].items()
                                                     if v) or "flags off (baseline path)")
        for key in ("wall_s", "docs_per_s", "chunks_per_s", "commits", "process_cpu_s"):
            add(f"{name}_{key}", f"ingest 200 PDFs: {key}", d.get(key), fl, d["run_id"],
                d.get("peak_rss_mb"))
        for key in ("extract", "chunk", "embed", "write", "other", "encode_calls"):
            add(f"{name}_stage_{key}", f"ingest 200 PDFs: stage {key}", d["stages"].get(key), fl,
                d["run_id"], d.get("peak_rss_mb"))
        if d.get("batching"):
            for key in ("batch_fill_pct", "padding_waste_pct"):
                add(f"{name}_{key}", f"ingest 200 PDFs: {key}", d["batching"][key], fl,
                    d["run_id"], d.get("peak_rss_mb"))
    if bench:
        for r in bench["scaling"]:
            for k in ("exact_s", "linear_s"):
                add(f"p13_chunk_bench_x{r['scale']}_{k}",
                    f"chunk 200 PDFs, pages x{r['scale']}: {k}", r[k],
                    f"{note};no database;E5 fd1525a9 tokenizer", "")
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rows", action="store_true")
    p.add_argument("--combined", default=None)
    p.add_argument("--git", default="")
    a = p.parse_args()
    rs = runs(a.combined)
    bench = j("p13_chunk_bench")
    out = [md(["run", "wall (s)", "PDFs/s", "chunks/s", "extract (s)", "chunk (s)", "embed (s)",
               "write (s)", "status + commits (s)", "encode calls", "texts/call", "commits",
               "process CPU (s)", "peak RSS (MB)", "same_chunks"],
              [[t, f(d["wall_s"], 1), f(d["docs_per_s"], 3), f(d["chunks_per_s"], 2),
                f(d["stages"]["extract"], 1), f(d["stages"]["chunk"], 1),
                f(d["stages"]["embed"], 1), f(d["stages"]["write"], 1),
                f(d["stages"]["other"], 1), d["stages"]["encode_calls"],
                f(d["stages"]["texts_per_call"], 2), d["commits"], f(d["process_cpu_s"], 0),
                f(d["peak_rss_mb"], 0), check(n) if n != "p13_ref" else "reference"]
               for n, t, d in rs])]
    sweep = [(n, d) for n, _, d in rs if d.get("batching")]
    if sweep:
        out.append(md(["run", "batch size", "embed (s)", "texts/s (embed)", "encode calls",
                       "batch fill (%)", "padding waste (%)"],
                      [[n, d["flags"].get("T5_INGEST_BATCH_SIZE") or 16,
                        f(d["stages"]["embed"], 1), f(926 / d["stages"]["embed"], 2),
                        d["batching"]["batches"], f(d["batching"]["batch_fill_pct"], 1),
                        f(d["batching"]["padding_waste_pct"], 1)] for n, d in sweep]))
    if bench:
        out.append(md(["pages", "exact (s)", "linear (s)", "speed-up", "exact tokenizer calls",
                       "linear tokenizer calls", "chunks", "identical"],
                      [[f"{r['scale']}x", f(r["exact_s"]), f(r["linear_s"]), f(r["speedup"]),
                        r["exact_tokenizer_calls"], r["linear_tokenizer_calls"], r["chunks"],
                        r["identical"]] for r in bench["scaling"]]))
        b = bench["bound"]
        out.append(f"Estimate bound: {b['windows']} windows, max |estimate - exact| = "
                   f"{b['max_abs_diff']} tokens, over the margin ({bench['margin']}): "
                   f"{b['over_margin']}; histogram {b['hist']}")
    (DATA / "p13_smoke_tables.md").write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print("\n\n".join(out))
    (DATA / "p13_smoke_summary.json").write_text(json.dumps(
        {"runs": [{"label": n, "title": t, **d} for n, t, d in rs], "bench": bench}, indent=1,
        default=str) + "\n", encoding="utf-8")
    figures(rs, bench)
    if a.rows:
        git = a.git or subprocess.run(["git", "rev-parse", "HEAD"], cwd=T5, capture_output=True,
                                      text=True, check=True).stdout.strip() + "+dirty(P13)"
        print(f"added {add_rows(rs, bench, git)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
