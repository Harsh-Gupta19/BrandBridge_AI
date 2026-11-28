"""Smoke generate-all stage totals before and after the PR #63 resync (same 3 pinned campaigns).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_sync_pr63_figures.py
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
RUNS = [("old base a9f14a0 + 0020 (idle)", "generate-smoke-20261128T081935Z-24e5", "#257de0"),
        ("new base e59f042 + 0021 (contended?)",
         json.loads((T5 / "reports" / "data" / "sync_pr63_smoke.json").read_text())["run_id"],
         "#f47230")]
ORDER = ["match.load_facts", "match.rules", "match.features", "match.score", "match.write",
         "match.write_creator_tops", "other (self time of parents)"]
INK, MUTED = "#191919", "#666666"


def totals(run: str) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for line in (REPO / "profiles" / "spans" / f"{run}.jsonl").read_text(
            encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("type") != "span":
            continue
        if r["span"] in ORDER:
            out[r["span"]] += r["wall_s"]
        elif r["span"] in ("discovery.generate_all", "match.generate"):
            out[ORDER[-1]] += r["self_s"]
        if r["span"] == "discovery.generate_all":
            out["_root"] = r["wall_s"]
    return out


def main() -> Path:
    data = [(label, totals(run), color) for label, run, color in RUNS]
    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=150)
    h = 0.38
    for k, (label, tot, color) in enumerate(data):
        ys = [len(ORDER) - 1 - i + (0.5 - k) * h for i in range(len(ORDER))]
        vals = [tot[n] for n in ORDER]
        ax.barh(ys, vals, height=h, color=color, edgecolor="white", linewidth=2,
                label=f"{label}: {tot['_root']:.1f} s total")
        for y, v in zip(ys, vals, strict=True):
            ax.text(v + 0.08, y, f"{v:.2f}", va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(ORDER)), ORDER[::-1], fontsize=8)
    ax.set_xlabel("seconds, summed over the 3 campaigns (s)", color=INK)
    ax.set_title("Smoke generate-all per stage, before vs after the PR #63 resync", color=INK,
                 fontsize=11, loc="left")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=MUTED)
    fig.text(0.01, 0.01, "i5-6300U 2C/4T, Windows 10 · smoke, 1 repeat each · dry run · "
             "PIPELINE_TIMERS=1 · frozen as_of 2026-11-28 · same data manifest 49291dad",
             fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "sync_pr63_smoke_stages.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print(main().relative_to(REPO))
