"""P2 (batched search rebuild): tables, figures and results rows from the smokes.

    hpc/t5/.venv/Scripts/python hpc/t5/p2/make_p2_report.py [--prefix p2_smoke] [--rows]

Reads reports/data/<prefix>_sweep_{perdoc,b16..b256}.json (P2a), <prefix>_threads_t{2,4}.json
(P2c), <prefix>_write_{perdoc,insert,copy}.json (P2b), <prefix>_gate_rebuild.json (the full
rebuild with all flags) and baseline_d_search.json. Writes reports/data/<prefix>_summary.json and
<prefix>_tables.md, figures/p2_batch_sweep.png and p2_rebuild_parts.png, and with --rows appends
the measurements to results.csv (C1 columns).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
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
SIZES = (16, 32, 64, 128, 256)


def j(name: str) -> dict | None:
    f = DATA / f"{name}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def sweep_rows(prefix: str) -> list[dict]:
    rows = []
    for key, size in [("perdoc", None)] + [(f"b{s}", s) for s in SIZES]:
        d = j(f"{prefix}_sweep_{key}")
        if not d:
            continue
        b = d.get("batching") or {}
        rows.append({"variant": "per document (baseline path)" if size is None else f"batch {size}",
                     "batch_size": size, "label": d["label"], "run_id": d["run_id"],
                     "documents": d["documents_encoded"], "encode_s": d["encode_s"],
                     "texts_per_s": d["texts_per_s"], "pieces": b.get("pieces"),
                     "pieces_per_s": b.get("pieces_per_s"), "encode_calls": b.get(
                         "encode_calls", d["documents_encoded"]),
                     "batch_fill_pct": b.get("batch_fill_pct"),
                     "padding_waste_pct": b.get("padding_waste_pct"),
                     "process_cpu_s": d["process_cpu_s"], "threads": d["torch_threads"],
                     "min_cosine": d["vs_reference"]["min_cosine"],
                     "bit_identical": d["vs_reference"]["bit_identical"]})
    base = next((r for r in rows if r["batch_size"] is None), None)
    for r in rows:
        r["speedup_vs_perdoc"] = (r["texts_per_s"] / base["texts_per_s"]) if base else None
    return rows


def md_table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---:" if i else "---"
                                                         for i in range(len(head))) + "|"]
    out += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


def f(x, d=2):
    return "–" if x is None else f"{x:,.{d}f}"


def figures(sweep: list[dict], base: dict, gates: list[tuple[str, dict]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def style(ax):
        ax.grid(color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)

    batched = [r for r in sweep if r["batch_size"]]
    per = next(r for r in sweep if r["batch_size"] is None)
    xs = [r["batch_size"] for r in batched]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10.5, 3.8), dpi=150)
    a1.plot(xs, [r["texts_per_s"] for r in batched], marker="o", markersize=5, linewidth=2,
            color="#257de0", label="batched, length-sorted")
    a1.axhline(per["texts_per_s"], color=MUTED, linestyle="--", linewidth=1,
               label=f"per document (baseline path) {per['texts_per_s']:.2f}")
    for r in batched:
        a1.annotate(f"{r['texts_per_s']:.2f}", (r["batch_size"], r["texts_per_s"]),
                    textcoords="offset points", xytext=(0, 7), ha="center", fontsize=7,
                    color=INK)
    a1.set_xscale("log", base=2)
    a1.set_xticks(xs, [str(x) for x in xs])
    a1.minorticks_off()
    a1.set_ylim(0, max(r["texts_per_s"] for r in sweep) * 1.25)
    a1.set_xlabel("batch size (pieces per encoder call)", fontsize=8, color=INK)
    a1.set_ylabel("documents encoded per second (texts/s)", fontsize=8, color=INK)
    a1.set_title("Throughput vs batch size (300-document subset, 3 threads)", fontsize=9,
                 loc="left", color=INK)
    a1.legend(frameon=False, fontsize=7, loc="lower left")
    a2.plot(xs, [r["batch_fill_pct"] for r in batched], marker="o", markersize=5, linewidth=2,
            color="#2a9d8f", label="batch fill (pieces / slots)")
    a2.plot(xs, [r["padding_waste_pct"] for r in batched], marker="s", markersize=5,
            linewidth=2, color="#f47230", label="padding waste (padded − real tokens)")
    a2.set_xscale("log", base=2)
    a2.set_xticks(xs, [str(x) for x in xs])
    a2.minorticks_off()
    a2.set_ylim(0, 105)
    a2.set_xlabel("batch size (pieces per encoder call)", fontsize=8, color=INK)
    a2.set_ylabel("percent (%)", fontsize=8, color=INK)
    a2.set_title("Why larger batches lose: padding grows, the last batch is part-empty",
                 fontsize=9, loc="left", color=INK)
    a2.legend(frameon=False, fontsize=7, loc="center left")
    for ax in (a1, a2):
        style(ax)
    fig.text(0.01, 0.01, f"{HW} · smoke, not idle-gated (background 30–50% CPU)", fontsize=6.5,
             color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / "p2_batch_sweep.png")
    plt.close(fig)

    if not gates:
        return
    parts = [("encode_s", "encode", "#7b61ff"), ("save_s", "save", "#f47230"),
             ("commit_s", "commit", "#e9c46a")]
    runs = [("baseline d_search (idle)", base), *gates]
    fig, ax = plt.subplots(figsize=(9.5, 0.6 * len(runs) + 1.6), dpi=150)
    for y, (_, d) in enumerate(runs):
        left = 0.0
        tot = {k: sum(v.get(k, 0.0) for v in d["per_kind"].values()) for k, _, _ in parts}
        for key, label, color in parts:
            ax.barh(y, tot[key], left=left, color=color, height=0.55, edgecolor="white",
                    linewidth=2, label=label if y == 0 else None)
            left += tot[key]
        other = max(0.0, d["wall_s"] - left)
        ax.barh(y, other, left=left, color="#dddddd", height=0.55, edgecolor="white",
                linewidth=2, label="other" if y == 0 else None)
        ax.text(d["wall_s"] + 8, y, f"{d['wall_s']:.0f} s, {d['commits']:,} commits",
                va="center", fontsize=7.5, color=INK)
    ax.set_yticks(range(len(runs)), [n for n, _ in runs], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, base["wall_s"] * 1.25)
    ax.set_xlabel("seconds for the full rebuild, 1,924 documents (s)", fontsize=8, color=INK)
    ax.set_title("Full search rebuild: where the time goes", fontsize=9, loc="left", color=INK)
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.32), ncol=4)
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(FIG / "p2_rebuild_parts.png")
    plt.close(fig)


def add_rows(items: list[tuple], git: str) -> int:
    existing = CSV.read_text(encoding="utf-8")
    rows = []
    for item, setting, value, flags, run_id, peak in items:
        if value is None or f"{item}," in existing:
            continue
        ts = run_id.split("-")[-2] if run_id and run_id.count("-") > 2 else ""
        rows.append([item, setting, 1, f"{value:.6f}", "", peak or "", f"{value:.6f}", "", git,
                     MAN, "", "", CPU, 2, LIM, flags, run_id, ts])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    text = existing if existing.endswith("\n") else existing + "\n"
    CSV.write_text(text + buf.getvalue(), encoding="utf-8", newline="\n")
    return len(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", default="p2_smoke")
    p.add_argument("--rows", action="store_true")
    p.add_argument("--git", default="")
    a = p.parse_args()
    base = j("baseline_d_search")
    sweep = sweep_rows(a.prefix)
    threads = [d for d in (j(f"{a.prefix}_threads_t{t}") for t in (2, 4)) if d]
    writes = {m: j(f"{a.prefix}_write_{m}") for m in ("perdoc", "insert", "copy")}
    wcheck = {m: j(f"{a.prefix}_write_{m}_same_vectors") for m in writes}
    gate = j(f"{a.prefix}_gate_rebuild")  # P2a + P2b + P2c (batched; reverted)
    gateb = j(f"{a.prefix}_gateb_rebuild")  # P2b alone (kept)
    gates = [(n, d) for n, d in (("P2b bulk write, kept (smoke)", gateb),
                                 ("P2a+b+c batched, reverted (smoke)", gate)) if d]
    incr = {k: j(f"{a.prefix}_incr_{k}") for k in ("perdoc_nochange", "perdoc_onecreator",
                                                   "bulk_nochange", "bulk_onecreator")}
    out = ["## P2a batch-size sweep", md_table(
        ["variant", "texts/s", "× per document", "pieces/s", "encode calls", "batch fill (%)",
         "padding waste (%)", "encode (s)", "process CPU (s)", "min cosine vs e5", "bit-identical"],
        [[r["variant"], f(r["texts_per_s"], 3), f(r["speedup_vs_perdoc"]), f(r["pieces_per_s"], 3),
          r["encode_calls"], f(r["batch_fill_pct"], 1), f(r["padding_waste_pct"], 1),
          f(r["encode_s"], 1), f(r["process_cpu_s"], 1), f(r["min_cosine"], 7),
          f"{r['bit_identical']} / {r['documents']}"] for r in sweep])]
    out += ["## P2c threads", md_table(
        ["threads", "texts/s", "encode (s)", "process CPU (s)", "CPU-s per encode-s",
         "peak RSS (MB)"],
        [[d["torch_threads"], f(d["texts_per_s"], 3), f(d["encode_s"], 1),
          f(d["process_cpu_s"], 1), f(d["process_cpu_s"] / d["encode_s"]),
          f(d["peak_rss_mb"], 0)] for d in threads])]
    out += ["## P2b write path (replay)", md_table(
        ["mode", "wall (s)", "save (s)", "commit (s)", "commits", "written", "same_vectors"],
        [[m, f(d["wall_s"]), f(d["save_s"]), f(d["commit_s"]), d["commits"],
          d["result"]["written"], "PASS" if (wcheck[m] or {}).get("ok") else "FAIL"]
         for m, d in writes.items() if d])]
    if gates:
        rows = []
        for name, d in (("baseline (idle)", base), *gates):
            for kind in ("brand", "campaign", "creator"):
                k = d["per_kind"][kind]
                rows.append([name, kind, int(k["documents"]), f(k["encode_s"], 1),
                             f(k.get("save_s"), 1), f(k.get("commit_s"), 1),
                             int(k.get("commits", 0)), f(k["texts_per_s"], 3),
                             f(k["s_per_document"], 4)])
        out += ["## Full rebuild per document type", md_table(
            ["run", "type", "documents", "encode (s)", "save (s)", "commit (s)", "commits",
             "texts/s", "s per document"], rows)]
    out += ["## Full rebuild totals", md_table(
        ["run", "wall (s)", "encode (s)", "texts/s", "docs/s", "encode calls", "commits",
         "save + commit (s)", "threads", "process CPU (s)", "peak RSS (MB)"],
        [[n, f(d["wall_s"], 1), f(d["encode_s"], 1), f(d["texts_per_s"], 3),
          f(d.get("docs_per_s") or d["documents_encoded"] / d["wall_s"], 3),
          (d.get("batching") or {}).get("encode_calls", d["documents_encoded"]), d["commits"],
          f(sum(k.get("save_s", 0) + k.get("commit_s", 0) for k in d["per_kind"].values()), 1),
          d.get("torch_threads"), f(d.get("process_cpu_s"), 1), f(d.get("peak_rss_mb"), 0)]
         for n, d in (("baseline (idle)", base), *gates)])]
    out += ["## P2d incremental rebuild (existing skip)", md_table(
        ["case", "written", "unchanged", "rebuild work (s)", "encode (s)", "commits",
         "imports (s)", "model load (s)"],
        [[k, d["result"]["written"], d["result"]["unchanged"], f(d["wall_s"]), f(d["encode_s"]),
          d["commits"], f(d["import_s"], 1), f(d["model_load_s"])]
         for k, d in incr.items() if d])]
    (DATA / f"{a.prefix}_tables.md").write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print("\n\n".join(out))
    summary = {"sweep": sweep, "threads": threads, "writes": writes, "gate": gate,
               "gateb": gateb, "incremental": incr}
    (DATA / f"{a.prefix}_summary.json").write_text(json.dumps(summary, indent=1, default=str)
                                                   + "\n", encoding="utf-8")
    figures(sweep, base, gates)
    if a.rows:
        git = a.git or subprocess.run(["git", "rev-parse", "HEAD"], cwd=T5, capture_output=True,
                                      text=True, check=True).stdout.strip() + "+dirty(P2)"
        note = "smoke(not idle-gated, background 30-50% CPU)"
        items = []
        for r in sweep:
            fl = (f"{note};subset=300;encode-only;T5_SEARCH_BATCH="
                  f"{1 if r['batch_size'] else 0}"
                  + (f"+T5_SEARCH_BATCH_SIZE={r['batch_size']}" if r["batch_size"] else "")
                  + f";threads={r['threads']}")
            for key, what in (("texts_per_s", "texts/s"), ("batch_fill_pct", "batch fill %"),
                              ("padding_waste_pct", "padding waste %"),
                              ("encode_s", "encode seconds")):
                items.append((f"{r['label']}_{key}", f"search encode, 300 docs: {what} "
                              "(as wall_s column)", r[key], fl, r["run_id"], None))
        for d in threads:
            fl = (f"{note};subset=300;encode-only;T5_SEARCH_BATCH=1+T5_SEARCH_BATCH_SIZE=16"
                  f"+T5_SEARCH_THREADS={d['torch_threads']}")
            items += [(f"{d['label']}_texts_per_s", "search encode, 300 docs: texts/s",
                       d["texts_per_s"], fl, d["run_id"], d["peak_rss_mb"]),
                      (f"{d['label']}_process_cpu", "search encode, 300 docs: process CPU s",
                       d["process_cpu_s"], fl, d["run_id"], d["peak_rss_mb"])]
        for d in writes.values():
            if not d:
                continue
            fl = f"{note};replay from bb_t5_throwaway_e5;" + "+".join(
                f"{k}={v}" for k, v in d["flags"].items() if v)
            for key in ("wall_s", "save_s", "commit_s", "commits"):
                items.append((f"{d['label']}_{key}", f"search rebuild write path, 1,924 docs: "
                              f"{key}", float(d[key]), fl, d["run_id"], d["peak_rss_mb"]))
        for _, g in gates:
            fl = f"{note};full rebuild;" + "+".join(
                f"{k}={v}" for k, v in g["flags"].items() if v)
            for key in ("wall_s", "encode_s", "texts_per_s", "docs_per_s", "commits",
                        "process_cpu_s"):
                items.append((f"{g['label']}_{key}", f"search rebuild, 1,924 docs: {key}",
                              float(g[key]), fl, g["run_id"], g["peak_rss_mb"]))
        for d in incr.values():
            if d:
                fl = f"{note};clone of bb_t5_throwaway_e5;" + "+".join(
                    f"{k}={v}" for k, v in d["flags"].items() if v)
                items.append((f"{d['label']}_wall_s", "search rebuild work, incremental (s); "
                              f"written {d['result']['written']}", float(d["wall_s"]), fl,
                              d["run_id"], d["peak_rss_mb"]))
        print(f"added {add_rows(items, git)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
