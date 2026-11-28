"""Flow A by step, baseline vs after_m1 (p50 over 3 runs x 5 events): why the flow gains ~1.06x.

    hpc/t5/.venv/Scripts/python hpc/t5/m1/make_flow_a_compare.py

Reads reports/data/{baseline,after_m1}_summary.json; writes figures/compare_after_m1_flow_a.png
and prints the step table.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

T5 = Path(__file__).resolve().parents[1]
DATA, FIG = T5 / "reports" / "data", T5 / "figures"
HW = "Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10"
LABELS = {"A1": "A1 create", "A2": "A2 save", "A3": "A3 confirm (generate in request)",
          "A5": "A5 first view (recs + exclusions)", "A6.production": "A6 explain, production",
          "A6.llm": "A6 explain, LLM path"}


def steps(tag: str) -> dict:
    s = json.loads((DATA / f"{tag}_summary.json").read_text(encoding="utf-8"))
    return {x["step"]: x for x in s["flows"]["campaign"]["steps"]}


def main() -> int:
    b, a = steps("baseline"), steps("after_m1")
    names = [n for n in LABELS if n in b and n in a]
    y = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(9.5, 3.6), dpi=150)
    ax.barh(y - 0.2, [b[n]["p50_s"] for n in names], height=0.38, color="#bdbdbd",
            label="baseline")
    ax.barh(y + 0.2, [a[n]["p50_s"] for n in names], height=0.38, color="#257de0",
            label="after_m1 (M1a only applies)")
    for i, n in enumerate(names):
        sp = b[n]["p50_s"] / a[n]["p50_s"]
        ax.text(max(b[n]["p50_s"], a[n]["p50_s"]) + 0.1, i, f"{sp:.2f}×", va="center",
                fontsize=7, color="#191919")
        print(f"{n:15s} {b[n]['p50_s']:6.2f} -> {a[n]['p50_s']:6.2f}  {sp:.2f}x")
    ax.set_yticks(y, [LABELS[n] for n in names], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per event, p50 over 3 runs x 5 events (s)", color="#191919")
    ax.set_title("Flow A by step: baseline vs after_m1", color="#191919", fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="upper right")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{HW} · idle profile · fake LLM 1.85 s", fontsize=6.5, color="#666666")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / "compare_after_m1_flow_a.png")
    plt.close(fig)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
