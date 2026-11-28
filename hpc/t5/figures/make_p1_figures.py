"""P1 figures from hpc/t5/reports/data/P1_workload.json and P1_live_by_date.json (counts only).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_p1_figures.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
DATA = T5 / "reports" / "data"
INK, MUTED, GRID, SERIES, ACCENT = "#191919", "#666666", "#e6e6e6", "#257de0", "#c62828"
MACHINE = "throwaway 127.0.0.1:56450/bb_t5_throwaway · manifest f05b4337 · read-only counts"

LABELS = [  # (key, label) in reading order
    ("creators_in_pool", "creators in matching pool"),
    ("pool_creators_with_content_items", "pool creators with content items"),
    ("creator_representations", "creator search vectors"),
    ("campaigns_live", "live campaigns (as of 2026-11-28)"),
    ("campaigns_published", "published campaigns"),
    ("brands_discoverable", "discoverable brands"),
    ("documents_product_sheet", "product-sheet documents"),
    ("document_chunks", "document chunks"),
    ("content_items", "content items"),
]


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#999999")
    ax.spines["bottom"].set_color("#999999")
    ax.tick_params(colors=MUTED)
    ax.set_axisbelow(True)


def workload() -> Path:
    counts = json.loads((DATA / "P1_workload.json").read_text())["counts"]
    items = [(label, counts[key]) for key, label in LABELS]
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=150)
    ys = range(len(items))
    ax.barh(ys, [v for _, v in items], height=0.6, color=SERIES)
    for y, (_, v) in zip(ys, items, strict=True):
        ax.text(v * 1.08, y, f"{v:,}", va="center", fontsize=8, color=INK)
    ax.set_yticks(list(ys))
    ax.set_yticklabels([lbl for lbl, _ in items], fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlim(10, max(v for _, v in items) * 4)
    ax.set_xlabel("rows (log scale)", color=MUTED)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    _style(ax)
    ax.set_title("P1 workload sizes on the throwaway", loc="left", fontsize=11, color=INK,
                 fontweight="bold")
    fig.text(0.01, 0.01, MACHINE, fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "P1_workload_counts.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def live_by_date() -> Path:
    series = json.loads((DATA / "P1_live_by_date.json").read_text())["live_campaigns_by_as_of"]
    days = [date.fromisoformat(d) for d in series]
    values = list(series.values())
    fig, ax = plt.subplots(figsize=(9, 4), dpi=150)
    ax.plot(days, values, color=SERIES, linewidth=2, marker="o", markersize=4)
    ax.axhspan(49, 54, color=GRID, zorder=0)
    ax.text(days[-1], 51.5, "handoff 49-54", ha="right", va="center", fontsize=8, color=MUTED)
    today = date(2026, 11, 28)
    ax.axvline(today, color=ACCENT, linewidth=1, linestyle="--")
    ax.text(today, max(values), "  counted 2026-11-28: 46", fontsize=8, color=ACCENT, va="top")
    for d, v in zip(days, values, strict=True):
        if d in (days[0], date(2026, 11, 25), date(2026, 11, 26), days[-1]):
            ax.annotate(str(v), (d, v), textcoords="offset points", xytext=(0, 7), ha="center",
                        fontsize=8, color=INK)
    ax.set_ylabel("live campaigns (count)", color=MUTED)
    ax.set_xlabel("as_of date passed to list_opportunity_candidates", color=MUTED)
    ax.set_ylim(0, max(values) * 1.15)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    _style(ax)
    fig.autofmt_xdate()
    ax.set_title("Live campaigns shrink as campaigns end (same data, different as_of)",
                 loc="left", fontsize=11, color=INK, fontweight="bold")
    fig.text(0.01, 0.01, MACHINE, fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "P1_live_campaigns_by_date.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    for path in (workload(), live_by_date()):
        print(path)
