"""P0 figure: rows per table on the throwaway, from the counts-only manifest (no row values).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_p0_figure.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
MANIFEST = T5 / "reports" / "data" / "P0_manifest.json"
OUT = T5 / "figures" / "P0_rows_per_table.png"
SERIES, TEXT, TEXT2, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"  # dataviz default palette


def main() -> None:
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = {n: t["rows"] for n, t in m["tables"].items()}
    filled = sorted(((n, r) for n, r in rows.items() if r), key=lambda x: x[1])
    empty = sorted(n for n, r in rows.items() if not r)

    fig, ax = plt.subplots(figsize=(9, 0.26 * len(filled) + 2.2), dpi=150)
    names, counts = zip(*filled, strict=True)
    ax.barh(names, counts, color=SERIES, height=0.7, edgecolor="white", linewidth=1)
    ax.set_xscale("log")
    for y, c in enumerate(counts):
        ax.text(c * 1.12, y, f"{c:,}", va="center", fontsize=7, color=TEXT2)
    ax.set_xlim(0.8, max(counts) * 4)
    ax.set_xlabel("rows (log scale)", color=TEXT2, fontsize=9)
    ax.tick_params(axis="y", labelsize=7.5, colors=TEXT, length=0)
    ax.tick_params(axis="x", labelsize=8, colors=TEXT2)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.set_title(f"P0 throwaway: rows per table ({len(filled)} of {len(rows)} model tables "
                 f"hold rows)\n{m['source']} · alembic {', '.join(m['alembic_version'])} · "
                 f"manifest {m['manifest_sha256'][:12]}", loc="left", fontsize=9.5, color=TEXT)
    fig.text(0.01, 0.005, f"0 rows ({len(empty)}): " + ", ".join(empty), fontsize=6.5,
             color=TEXT2, wrap=True, va="bottom")
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
