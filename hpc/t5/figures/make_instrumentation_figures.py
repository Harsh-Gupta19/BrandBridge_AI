"""Stage totals of the instrumented smoke run (bars per stage, summed over its campaigns).

    hpc/t5/.venv/Scripts/python hpc/t5/figures/make_instrumentation_figures.py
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
SMOKE = json.loads((T5 / "reports" / "data" / "instrumentation_smoke.json").read_text())
RUN = SMOKE["run_id"]
ORDER = ["match.load_facts", "match.rules", "match.features", "match.score", "match.write",
         "match.write_creator_tops", "other (self time of parents)"]
INK, MUTED, BLUE, GREY = "#191919", "#666666", "#257de0", "#9e9e9e"


def main() -> Path:
    rows = [json.loads(x) for x in (REPO / "profiles" / "spans" / f"{RUN}.jsonl").read_text(
        encoding="utf-8").splitlines() if '"type": "span"' in x]
    total, sql = defaultdict(float), defaultdict(float)
    for r in rows:
        if r["span"] in ORDER:
            total[r["span"]] += r["wall_s"]
            sql[r["span"]] += r["sql_ms"] / 1000.0
        elif r["span"] in ("discovery.generate_all", "match.generate"):
            total[ORDER[-1]] += r["self_s"]
    root = next(r["wall_s"] for r in rows if r["span"] == "discovery.generate_all")
    fig, ax = plt.subplots(figsize=(10, 4.4), dpi=150)
    ys = list(range(len(ORDER)))[::-1]
    vals = [total[n] for n in ORDER]
    ax.barh(ys, vals, color=[GREY if n.startswith("other") else BLUE for n in ORDER], height=0.6)
    ax.barh(ys, [sql[n] for n in ORDER], color="#9cc5f2", height=0.6, label="of which SQL")
    for y, v in zip(ys, vals, strict=True):
        ax.text(v + 0.1, y, f"{v:.2f} s ({v / root:.0%})", va="center", fontsize=8, color=INK)
    ax.set_yticks(ys, ORDER)
    ax.set_xlim(0, max(vals) * 1.3)
    ax.set_xlabel("seconds, summed over the 3 campaigns (s)", color=INK)
    ax.set_title(f"generate-all smoke run: where {root:.1f} s go (3 pinned campaigns, dry run)",
                 color=INK, fontsize=11, loc="left")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=MUTED)
    fig.text(0.01, 0.01, f"run {RUN} · i5-6300U 2C/4T, Windows 10 · idle · PIPELINE_TIMERS=1 · "
             "frozen as_of 2026-11-28 · throwaway 49291dad", fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = T5 / "figures" / "instrumentation_stage_totals.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print(main().relative_to(REPO))
