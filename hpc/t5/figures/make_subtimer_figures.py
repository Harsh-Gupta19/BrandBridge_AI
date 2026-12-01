"""match.score split into its per-pair sub-timers (rules / features / weighted_sum / excluded).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_subtimer_figures.py

Left: seconds per campaign, stacked. Right: microseconds per pair in each bucket (bucket seconds /
pairs that lapped it). Reads profiles/spans/<run>.jsonl of the smoke run in subtimers_smoke.json.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
RUN = json.loads((T5 / "reports" / "data" / "subtimers_smoke.json").read_text())["run_id"]
BUCKETS = [("rules", "rules: rule evidence (all pairs)"),
           ("features", "features: versions, intent, 14 signals (scored)"),
           ("weighted_sum", "weighted sum, gate, result (scored)"),
           ("excluded", "excluded: versions, intent, result (excluded)")]
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # validated categorical slots 1-4, in order
INK, MUTED = "#191919", "#666666"


def load() -> list[dict]:
    rows = [json.loads(x) for x in (REPO / "profiles" / "spans" / f"{RUN}.jsonl").read_text(
        encoding="utf-8").splitlines() if '"type": "span"' in x]
    return [r for r in rows if r["span"] == "match.score"]


def main() -> Path:
    scores = load()
    labels = [f"campaign {i + 1}\n({r['attrs']['features_n']} scored / "
              f"{r['attrs']['excluded_n']} excluded)" for i, r in enumerate(scores)]
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.6), dpi=150)
    ys = list(range(len(scores)))[::-1]
    starts = [0.0] * len(scores)
    for (key, name), color in zip(BUCKETS, COLORS, strict=True):
        vals = [r["attrs"].get(f"{key}_s", 0.0) for r in scores]
        left.barh(ys, vals, left=starts, color=color, height=0.55, label=name,
                  edgecolor="white", linewidth=2)
        for y, s, v in zip(ys, starts, vals, strict=True):
            if v > 0.6:
                left.text(s + v / 2, y, f"{v:.1f}", ha="center", va="center", fontsize=7,
                          color=INK)
        starts = [s + v for s, v in zip(starts, vals, strict=True)]
    for y, r in zip(ys, scores, strict=True):
        left.text(r["wall_s"] + 0.1, y, f"{r['wall_s']:.2f} s", va="center", fontsize=8,
                  color=INK)
    left.set_yticks(ys, labels, fontsize=8)
    left.set_xlim(0, max(r["wall_s"] for r in scores) * 1.2)
    left.set_xlabel("seconds in match.score (s)", color=INK)
    left.set_title("match.score per campaign, split by sub-timer", color=INK, fontsize=10,
                   loc="left")

    width = 0.2
    for b, ((key, _), color) in enumerate(zip(BUCKETS, COLORS, strict=True)):
        per = [1e6 * r["attrs"].get(f"{key}_s", 0.0) / max(r["attrs"].get(f"{key}_n", 0), 1)
               for r in scores]
        xs = [i + (b - 1.5) * width for i in range(len(scores))]
        right.bar(xs, per, width=width, color=color, edgecolor="white", linewidth=2)
        for x, v in zip(xs, per, strict=True):
            right.text(x, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=6.5, color=INK)
    right.set_xticks(range(len(scores)), [f"campaign {i + 1}" for i in range(len(scores))],
                     fontsize=8)
    right.set_ylabel("microseconds per pair (µs)", color=INK)
    right.set_title("cost per pair in each bucket", color=INK, fontsize=10, loc="left")
    for ax in (left, right):
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=MUTED)
        ax.grid(axis="x" if ax is left else "y", color="#e6e6e6", linewidth=0.6)
        ax.set_axisbelow(True)
    handles, names = left.get_legend_handles_labels()
    fig.legend(handles, names, frameon=False, fontsize=8, ncol=4, loc="upper center",
               bbox_to_anchor=(0.5, 1.0))
    fig.text(0.01, 0.01, f"run {RUN} · i5-6300U 2C/4T, Windows 10 · CONTENDED (another pytest job "
             "running) · smoke, 1 repeat · PIPELINE_TIMERS=1 · frozen as_of 2026-11-28 · "
             "throwaway 49291dad", fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.92))
    out = T5 / "figures" / "subtimers_match_score_split.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print(main().relative_to(REPO))
