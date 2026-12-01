"""M1 figures and the Amdahl estimate, from the committed smoke runs and the frozen baseline.

    hpc/t5/.venv/Scripts/python hpc/t5/m1/make_m1_figures.py

Writes figures/m1_smoke_stages.png (4 smoke runs side by side per stage, plus load_facts per
campaign), figures/m1_amdahl_projection.png (baseline stages vs the M1a+M1b projection for the
46-campaign run) and reports/data/m1_amdahl.json. The projection uses only measured inputs:
the baseline stage p50s, the M1a share of match.score from the pyinstrument profile (52.5%) and
the M1b load_facts times from the smoke (first campaign, later campaigns).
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
INK, MUTED = "#191919", "#666666"
STAGES = ["match.load_facts", "match.rules", "match.features", "match.score", "match.write",
          "match.write_creator_tops"]
RUNS = [("smoke_m1a_before", "no flag", "#bdbdbd"),
        ("smoke_m1a_after", "T5_BRIEF_ONCE", "#9ec5f4"),
        ("smoke_m1b_before", "T5_BRIEF_ONCE (rerun)", "#5b9fe6"),
        ("smoke_m1b_after", "both flags", "#257de0")]


def j(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def amdahl() -> dict:
    base = {t["stage"]: t["p50_s"] for t in j("baseline_summary.json")["generate_stage_table"]}
    total = base["**total (discovery.generate_all)**"]
    campaigns = 46
    m1a_share = 13.56 / 25.818  # read_intents inside match.score, pyinstrument (BASELINE.md 5)
    after_b = j("smoke_m1b_after.json")
    lf = after_b["load_facts_per_campaign_s"]
    load_facts_new = lf[0] + (campaigns - 1) * float(np.mean(lf[1:]))
    score_new = base["match.score"] * (1 - m1a_share)
    projected = dict(base)
    projected["match.load_facts"] = load_facts_new
    projected["match.score"] = score_new
    projected.pop("**total (discovery.generate_all)**")
    new_total = sum(projected.values())
    p1 = base["match.load_facts"] / total
    p2 = base["match.score"] * m1a_share / total
    s1 = base["match.load_facts"] / load_facts_new
    amdahl_s = 1 / ((1 - p1 - p2) + p1 / s1 + 0.0)  # brief read once: its share goes to ~0
    out = {"baseline_total_s": total, "projected_total_s": new_total,
           "projected_speedup": total / new_total, "amdahl_speedup": amdahl_s,
           "p_load_facts": p1, "p_brief": p2, "load_facts_speedup": s1,
           "m1a_share_of_score": m1a_share, "load_facts_projected_s": load_facts_new,
           "score_projected_s": score_new, "baseline_stages": base, "projected_stages": projected,
           "upper_bound_if_load_facts_and_brief_were_free": 1 / (1 - p1 - p2)}
    (DATA / "m1_amdahl.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return out


def fig_smoke() -> None:
    runs = [(j(f"{name}.json"), lab, c) for name, lab, c in RUNS]
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(11, 3.9), dpi=150,
                                  gridspec_kw={"width_ratios": [2.2, 1]})
    y = np.arange(len(STAGES))
    h = 0.8 / len(runs)
    for k, (r, lab, c) in enumerate(runs):
        ax.barh(y + (k - 1.5) * h, [r["stages"][s] for s in STAGES], height=h, color=c,
                label=f"{lab} ({r['total_wall_s']:.1f} s total)")
    ax.set_yticks(y, [s.replace("match.", "") for s in STAGES], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds over 3 campaigns (s)", color=INK)
    ax.set_title("Smoke, 3 campaigns: stage time per run", color=INK, fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="lower right")
    for k, (r, lab, c) in enumerate(runs[2:]):
        lf = r["load_facts_per_campaign_s"]
        ax2.bar(np.arange(3) + (k - 0.5) * 0.38, lf, width=0.38, color=c, label=lab)
        for i, v in enumerate(lf):
            ax2.text(i + (k - 0.5) * 0.38, v + 0.05, f"{v:.2f}", ha="center", fontsize=6.5,
                     color=INK)
    ax2.set_xticks(range(3), ["campaign 1", "campaign 2", "campaign 3"], fontsize=8)
    ax2.set_ylabel("match.load_facts (s)", color=INK)
    ax2.set_title("load_facts per campaign (M1b)", color=INK, fontsize=10, loc="left")
    ax2.legend(frameon=False, fontsize=7)
    for a in (ax, ax2):
        a.grid(axis="x" if a is ax else "y", color="#e6e6e6", linewidth=0.6)
        a.set_axisbelow(True)
        for side in ("top", "right"):
            a.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{HW} · smoke (one run each, not idle-gated)", fontsize=6.5,
             color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / "m1_smoke_stages.png")
    plt.close(fig)


def fig_amdahl(a: dict) -> None:
    names = STAGES + ["other (generate_all self + glue)"]
    colors = ["#257de0", "#f47230", "#00b894", "#7b61ff", "#f2a600", "#8c8c8c", "#cfcfcf"]
    fig, ax = plt.subplots(figsize=(10, 3.1), dpi=150)
    for yy, stages in enumerate((a["baseline_stages"], a["projected_stages"])):
        left = 0.0
        for k, n in enumerate(names):
            v = stages[n]
            ax.barh(yy, v, left=left, color=colors[k], height=0.55, edgecolor="white",
                    linewidth=2, label=n.replace("match.", "") if yy == 0 else None)
            if v > 12:
                ax.text(left + v / 2, yy, f"{v:.0f}", ha="center", va="center", fontsize=7,
                        color="white" if k < 4 else INK)
            left += v
        ax.text(left + 3, yy, f"{left:.0f} s", va="center", fontsize=8, color=INK)
    ax.set_yticks([0, 1], ["baseline (measured, p50)", "M1a + M1b (projected)"], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per generate-all run, 46 campaigns (s)", color=INK)
    ax.set_title(f"Amdahl estimate: {a['projected_speedup']:.2f}x for M1a + M1b",
                 color=INK, fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.45),
              ncol=4)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{HW} · projection from measured inputs; tonight's after_m1 run "
             "measures it", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(FIG / "m1_amdahl_projection.png")
    plt.close(fig)


if __name__ == "__main__":
    a = amdahl()
    fig_smoke()
    fig_amdahl(a)
    print(json.dumps({k: round(v, 3) for k, v in a.items() if isinstance(v, float)}, indent=1))
