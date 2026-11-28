"""P3 figures (no campaign ids are drawn).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_p3_figures.py

1. P3_generate_dryrun_sorted_seconds.png: per-campaign seconds of the generate-all dry run on the
   46 pinned campaigns, each run sorted ascending, pre-PR62 (Alembic 0019, P1b) vs 0020 (P3.0,
   frozen date). Lines over the campaign rank; dashed: the 10 s confirm deadline.
2. P3_check_build_seconds.png: seconds each check took per run (dump / old vs old / tampered).
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
DATA = T5 / "reports" / "data"
OUT = T5 / "figures"
INK, MUTED, ACCENT = "#191919", "#666666", "#c62828"
BLUE, GREY = "#257de0", "#9e9e9e"
SHADES = ["#9cc5f2", "#5a9be8", "#1f5fae"]
FOOT = "i5-6300U 2C/4T, Windows 10 · DRY RUN · 46 pinned campaigns x 1,382 creators, as_of 2026-11-28"


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#999999")
    ax.tick_params(colors=MUTED)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)


def sorted_seconds() -> Path:
    pre = sorted(c["seconds"] for c in json.loads(
        (DATA / "P1b_pre62_generate_all.json").read_text())["per_campaign"])
    now = sorted(json.loads((DATA / "P3_asof_generate_all_46.json").read_text())
                 ["per_campaign_seconds"].values())
    fig, ax = plt.subplots(figsize=(10, 4.4), dpi=150)
    xs = range(1, len(pre) + 1)
    ax.plot(xs, pre, color=GREY, linewidth=2, marker="o", markersize=4,
            label=f"pre-PR62 (0019), P1b: total {sum(pre):.0f} s")
    ax.plot(range(1, len(now) + 1), now, color=BLUE, linewidth=2, marker="o", markersize=4,
            label=f"0020, P3.0 frozen date: total {sum(now):.0f} s")
    ax.axhline(10, color=ACCENT, linewidth=1.2, linestyle="--")
    ax.text(45, 9.35, f"10 s confirm deadline: above it pre-PR62 {sum(s > 10 for s in pre)}, "
            f"0020 {sum(s > 10 for s in now)} of 46", color=ACCENT, fontsize=8, ha="right")
    ax.set_xlim(0, len(pre) + 3)
    ax.text(len(pre) + 0.4, pre[-1], f"{pre[-1]:.1f} s", color=MUTED, fontsize=8, va="center")
    ax.text(len(now) + 0.4, now[-1], f"{now[-1]:.1f} s", color=BLUE, fontsize=8, va="center")
    ax.set_xlabel("campaign, ranked by its own seconds (each run sorted ascending)", color=INK)
    ax.set_ylabel("seconds per campaign (s)", color=INK)
    ax.set_title("generate-all dry run: seconds per campaign, before and after PR #62 "
                 "(no spans; indicative)", color=INK, fontsize=11, loc="left")
    ax.legend(frameon=False, loc="upper left", fontsize=8)
    _style(ax)
    fig.text(0.01, 0.01, FOOT, fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    path = OUT / "P3_generate_dryrun_sorted_seconds.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def check_seconds() -> Path:
    checks = ["same_scores", "same_exclusions", "same_opportunities", "same_stored"]
    runs = [("dump", None), ("old vs old", "old_vs_old"), ("tampered", "tampered")]
    vals = {}
    for c in checks:
        dump = json.loads((T5 / "checks" / "ref" / f"{c}.json").read_text())
        vals[(c, "dump")] = dump["build_s"]
        for label, suffix in runs[1:]:
            vals[(c, label)] = json.loads((DATA / f"P3_{c}_{suffix}.json").read_text())["build_s"]
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    width = 0.26
    for j, (label, _) in enumerate(runs):
        xs = [i + (j - 1) * (width + 0.02) for i in range(len(checks))]
        ys = [vals[(c, label)] for c in checks]
        ax.bar(xs, ys, width=width, color=SHADES[j], label=label)
        for x, y in zip(xs, ys, strict=True):
            ax.text(x, y + 0.5, f"{y:.0f}", ha="center", fontsize=7, color=INK)
    ax.set_xticks(range(len(checks)), checks)
    ax.set_ylabel("seconds per run (s)", color=INK)
    ax.set_title("P3.1 checks: seconds per run on the 3-campaign subset "
                 "(same_opportunities: 5 creators x 46)", color=INK, fontsize=11, loc="left")
    ax.set_ylim(0, max(vals.values()) * 1.25)
    ax.legend(frameon=False, fontsize=8, ncol=3, loc="upper right")
    _style(ax)
    fig.text(0.01, 0.01, "i5-6300U 2C/4T, Windows 10 · frozen as_of 2026-11-28 · "
             "throwaway 49291dad (same_stored: bb_t5_checks clone)", fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    path = OUT / "P3_check_build_seconds.png"
    fig.savefig(path)
    plt.close(fig)
    return path


if __name__ == "__main__":
    for fn in (sorted_seconds, check_seconds):
        try:
            print(fn().relative_to(T5.parents[1]))
        except FileNotFoundError as exc:
            print(f"{fn.__name__}: skipped ({exc.filename} missing)")
