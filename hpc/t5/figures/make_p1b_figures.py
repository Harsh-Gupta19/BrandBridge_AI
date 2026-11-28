"""P1b figures from hpc/t5/reports/data/P1b_pre62_generate_all.json (no campaign ids).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_p1b_figures.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
DATA = json.loads((T5 / "reports" / "data" / "P1b_pre62_generate_all.json").read_text())
INK, MUTED, GRID, SERIES, ACCENT = "#191919", "#666666", "#e6e6e6", "#257de0", "#c62828"
FOOT = ("pre-PR62 code (Alembic 0019), DRY RUN, 46 pinned campaigns x 1,382 creators, as_of "
        "2026-11-28 · i5-6300U 2C/4T, Windows 10 · manifest f05b4337")


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#999999")
    ax.tick_params(colors=MUTED)
    ax.set_axisbelow(True)


def per_campaign_seconds() -> Path:
    secs = [c["seconds"] for c in DATA["per_campaign"]]  # sorted ascending
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    xs = range(1, len(secs) + 1)
    ax.bar(xs, secs, width=0.8, color=SERIES)
    ax.axhline(10, color=ACCENT, linewidth=1.2, linestyle="--")
    over = sum(1 for s in secs if s > 10)
    ax.text(0.8, 18.6, f"dashed line: 10 s in-request deadline (MATCHING_GENERATE_TIMEOUT_SECONDS): "
            f"{over} of {len(secs)} campaigns above it", fontsize=8, color=ACCENT,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 2})
    ax.set_xlabel("campaigns, sorted by time (1 = fastest)", color=MUTED)
    ax.set_ylabel("seconds per campaign (s)", color=MUTED)
    ax.set_xlim(0.3, len(secs) + 0.7)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    _style(ax)
    ax.set_title(f"generate-all per campaign, pre-PR62 reference: total {DATA['script_seconds']:.0f} s",
                 loc="left", fontsize=11, color=INK, fontweight="bold")
    fig.text(0.01, 0.01, FOOT, fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "P1b_pre62_per_campaign_seconds.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def rows_written() -> Path:
    t = DATA["would_write"]
    a = DATA["after_0020_upper_bound"]
    items = [
        ("before 0020: match_scores (both directions)", t["scores"]),
        ("before 0020: match_evidence", t["evidence"]),
        ("before 0020: eligibility_exclusions", t["exclusions"]),
        ("after 0020: match_scores brand->creator (top 200 eligible)", a["brand_to_creator_scores"]),
        ("after 0020: match_scores creator tops (at most 3 per creator)", a["creator_tops_max"]),
        ("after 0020: match_campaign_summaries", a["campaign_summaries"]),
    ]
    fig, ax = plt.subplots(figsize=(10, 3.8), dpi=150)
    ys = range(len(items))
    colors = [MUTED if lbl.startswith("before") else SERIES for lbl, _ in items]
    ax.barh(ys, [v for _, v in items], height=0.6, color=colors)
    for y, (_, v) in zip(ys, items, strict=True):
        ax.text(v * 1.1, y, f"{v:,}", va="center", fontsize=8, color=INK)
    ax.set_yticks(list(ys))
    ax.set_yticklabels([lbl for lbl, _ in items], fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlim(10, 3e6)
    ax.set_xlabel("rows one generate-all run writes (log scale)", color=MUTED)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    _style(ax)
    ax.set_title("Rows per generate-all run: before 0020 vs after (upper bound)",
                 loc="left", fontsize=11, color=INK, fontweight="bold")
    fig.text(0.01, 0.01, "before: would_write of the pre-PR62 dry run; after: min(200, eligible) "
             "per campaign + 3 x pool + 1 per campaign; 46 pinned campaigns", fontsize=7,
             color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "P1b_rows_written_before_after.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    for path in (per_campaign_seconds(), rows_written()):
        print(path)
