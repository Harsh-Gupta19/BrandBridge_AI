"""Figure: encoder speed-up vs torch threads on two laptops (P2_search.md section 13).

    hpc/t5/.venv/Scripts/python hpc/t5/bench/make_two_laptops.py

Reads the two summary files the benchmark wrote (no other data) and draws S(p) = p50(t1) / p50(tp)
per mode, with the physical / performance-core count of each laptop marked.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BENCH = Path(__file__).resolve().parent
OUT = BENCH.parents[0] / "figures" / "encode_threads_two_laptops.png"
LAPTOPS = [
    # (summary, label, colour, real cores, core label)
    (BENCH / "bench_out" / "2882f54af7_summary.json",
     "Intel i5-6300U, 2C/4T (--quick, smoke: 26.3 % background)", "#2a6fdb", 2,
     "i5: 2 physical cores"),
    (BENCH / "results" / "297fc6be7b" / "full" / "297fc6be7b_summary.json",
     "Apple M1, 4P+4E (full, LOADED: 22.7 % background)", "#d9730d", 4,
     "M1: 4 performance cores"),
]
MODES = {"per_doc": ("o", "-"), "batch16": ("s", "--")}


def series(summary: dict, mode: str) -> tuple[list[int], list[float]]:
    rows = sorted((r for r in summary["results"] if r["mode"] == mode), key=lambda r: r["threads"])
    t1 = rows[0]["p50_s"]
    return [r["threads"] for r in rows], [t1 / r["p50_s"] for r in rows]


def main() -> None:
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=150)
    top = 1
    for path, label, colour, cores, core_label in LAPTOPS:
        s = json.loads(path.read_text(encoding="utf-8"))
        for mode, (marker, style) in MODES.items():
            x, y = series(s, mode)
            top = max(top, max(x))
            ax.plot(x, y, marker=marker, linestyle=style, color=colour, linewidth=2, markersize=8,
                    label=f"{label} – {mode}")
        ax.axvline(cores, color=colour, linestyle=":", linewidth=1.5)
        ax.text(cores + 0.08, 0.62, core_label, color="#333333", rotation=90, va="bottom", fontsize=8)
    ax.plot([1, 2.4], [1, 2.4], color="#999999", linestyle=":", linewidth=1, label="ideal S(p) = p")
    ax.set_xlim(0.7, top + 0.3)
    ax.set_ylim(0.6, 2.4)
    ax.set_xticks(range(1, top + 1))
    ax.set_xlabel("torch threads")
    ax.set_ylabel("speed-up S(p) vs 1 thread, same mode (×)")
    ax.set_title("E5 encoder thread scaling: the gain stops at the real (performance) cores")
    ax.grid(True, color="#e5e5e5", linewidth=0.8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(fontsize=7.5, loc="lower right", frameon=False)
    fig.tight_layout()
    fig.savefig(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
