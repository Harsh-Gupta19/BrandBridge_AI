"""Figures and tables for reports/M1c_vectorise.md (run with hpc/t5/.venv, needs matplotlib).

    hpc/t5/.venv/Scripts/python hpc/t5/m1/make_m1c_figures.py

Reads reports/data/smoke_m1c*_{before,after}_tree.txt, bench_rules_detail.json and
m1c_amdahl.json (written here from the after_m1 stages and the measured factors). Writes
figures/m1c_smoke_stages.png, m1c_rules_detail.png, m1c_amdahl.png and
reports/data/m1c_smoke_stages.json; prints the markdown tables.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

T5 = Path(__file__).resolve().parents[1]
DATA, FIG = T5 / "reports" / "data", T5 / "figures"
HW = ("Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB RAM, "
      "Windows 10, plugged in, High performance")
STAGES = ["match.load_facts", "match.rules", "match.features", "match.score", "match.write",
          "match.write_creator_tops"]
STEPS = ["m1c0", "m1c1", "m1c1b", "m1c2"]
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BEFORE, AFTER = "#9aa5b1", "#7b61ff"


def seconds(text: str) -> float:
    v, unit = text.split()
    return float(v) / (1000 if unit == "ms" else 1)


def tree(path: Path) -> dict[str, float]:
    out = dict.fromkeys(STAGES + ["generate_self", "total"], 0.0)
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^[|`\- ]*(\S+)\s+([\d.]+ m?s)\s+([\d.]+ m?s)", line)
        if not m:
            continue
        name, wall = m.group(1), seconds(m.group(2))
        if name == "match.generate":  # own time, outside the stage spans
            out["generate_self"] += seconds(m.group(3))
        elif name in out:
            out[name] += wall
        elif name == "discovery.generate_all":
            out["total"] = wall
    return out


def style(ax):
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=INK, labelsize=7)


def smoke() -> dict:
    stages = {s: {w: tree(DATA / f"smoke_{s}_{w}_tree.txt") for w in ("before", "after")}
              for s in STEPS}
    (DATA / "m1c_smoke_stages.json").write_text(json.dumps(stages, indent=1) + "\n",
                                                encoding="utf-8")
    fig, axes = plt.subplots(1, 4, figsize=(13, 3.6), dpi=150, sharey=True)
    names = STAGES + ["generate_self", "total"]
    for ax, s in zip(axes, STEPS, strict=True):
        y = range(len(names))
        b = [stages[s]["before"][n] for n in names]
        a = [stages[s]["after"][n] for n in names]
        ax.barh([i - 0.2 for i in y], b, height=0.38, color=BEFORE, label="flag off",
                edgecolor="white")
        ax.barh([i + 0.2 for i in y], a, height=0.38, color=AFTER, label="flag on",
                edgecolor="white")
        ax.set_yticks(list(y), [n.replace("match.", "") for n in names])
        ax.invert_yaxis()
        ax.set_title("M1c-" + s[3:], fontsize=9, color=INK, loc="left")
        ax.set_xlabel("wall (s), 3 campaigns", fontsize=7, color=INK)
        style(ax)
    axes[0].legend(frameon=False, fontsize=7, loc="lower right")
    fig.suptitle("Smoke runs per sub-step (3 campaigns, smoke-grade)", fontsize=10, color=INK,
                 x=0.01, ha="left")
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(FIG / "m1c_smoke_stages.png")
    plt.close(fig)
    print("| stage (s) | " + " | ".join(f"{s} off → on" for s in STEPS) + " |")
    print("|---|" + "---:|" * len(STEPS))
    for n in names:
        print(f"| {n} | " + " | ".join(f"{stages[s]['before'][n]:.2f} → {stages[s]['after'][n]:.2f}"
                                      for s in STEPS) + " |")
    return stages


def rules_detail() -> None:
    d = json.loads((DATA / "bench_rules_detail.json").read_text(encoding="utf-8"))["rules_detail"]
    items = sorted(d.items(), key=lambda x: -x[1])
    total = sum(d.values())
    arr = {"R1", "R2", "R3", "R7", "R8", "R10", "R13"}
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=150)
    y = range(len(items))
    ax.barh(list(y), [v for _, v in items], height=0.6, edgecolor="white",
            color=[AFTER if k.split("_")[0] in arr else ("#f47230" if k.startswith("R6_") else BEFORE)
                   for k, _ in items])
    for i, (k, v) in enumerate(items):
        ax.text(v + 0.15, i, f"{v:.2f} s ({100 * v / total:.1f}%)", va="center", fontsize=7,
                color=INK)
    ax.set_yticks(list(y), [k for k, _ in items])
    ax.invert_yaxis()
    ax.set_xlabel("seconds, each rule alone over 13,820 pairs (per-pair code, flags off) (s)",
                  fontsize=7, color=INK)
    ax.set_title("Per-rule cost before M1c (R6 orange: keyword table; purple: array rules)",
                 fontsize=9, color=INK, loc="left")
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / "m1c_rules_detail.png")
    plt.close(fig)


def amdahl() -> None:
    bench = json.loads((DATA / "bench_score.json").read_text(encoding="utf-8"))["variants"]
    conf = json.loads((DATA / "confirm_rules.json").read_text(encoding="utf-8"))
    sm = json.loads((DATA / "m1c_smoke_stages.json").read_text(encoding="utf-8"))
    # after_m1 idle run (compare_after_m1.md), generate-all dry run, 46 campaigns, s
    base = {"load_facts": 6.05, "rules": 87.27, "features": 29.09, "score": 30.30,
            "write": 5.17, "write_creator_tops": 4.97}
    base["other"] = round(166.59 - sum(base.values()), 2)
    f_rules = bench["v1"]["rules_s_p50"] / bench["v4"]["rules_s_p50"]
    f_score_lo = bench["v1"]["score_s_p50"] / bench["v4"]["score_s_p50"]
    s1 = sm["m1c1"]
    # lazy evidence moves the full results of the stored pairs into match.write and those of
    # the creator-top entries into match.generate's own time: the smoke factor counts all three
    lazy_parts = ("match.score", "match.write", "generate_self")
    f_score_hi = (sum(s1["before"][k] for k in lazy_parts)
                  / sum(s1["after"][k] for k in lazy_parts))
    f_feat = sm["m1c1b"]["before"]["match.features"] / sm["m1c1b"]["after"]["match.features"]
    # conservative: bench factors only (features unchanged: the 3-campaign smoke is noisy)
    lo = dict(base, rules=base["rules"] / f_rules, score=base["score"] / f_score_lo)
    # optimistic: the smoke's lazy factor over score + write + other, features from the smoke
    hi = dict(lo, features=base["features"] / f_feat)
    lazy_before = base["score"] + base["write"] + base["other"]
    hi.update(score=lazy_before / max(f_score_hi, f_score_lo), write=0.0, other=0.0)
    gen = {"before_s": 166.59, "stages_before_s": base,
           "factors": {"rules (bench v1→v4)": f_rules, "score low (bench v1→v4)": f_score_lo,
                       "score+write+generate self (smoke M1c-1)": f_score_hi,
                       "features (smoke M1c-1b)": f_feat},
           "note": "optimistic 'score' = score + write + other after the lazy factor",
           "conservative": {"stages_s": lo, "total_s": sum(lo.values())},
           "optimistic": {"stages_s": hi, "total_s": sum(hi.values())}}
    gen["conservative"]["speedup"] = 166.59 / gen["conservative"]["total_s"]
    gen["optimistic"]["speedup"] = 166.59 / gen["optimistic"]["total_s"]
    # confirm (flow A step A3, after_m1: 5.34 s = load_facts ~3.4 + rules ~1.8 + rest)
    f_kw = bench["v1"]["rules_s_p50"] / bench["v2"]["rules_s_p50"]
    f_arr = conf["speedup_p50"]
    a3 = {"load_facts": 3.4, "rules": 1.8}
    a3["rest"] = round(5.34 - sum(a3.values()), 2)
    a3_after = {"load_facts": 3.4, "rules": 1.8 / (f_kw * f_arr), "rest": a3["rest"]}
    a3_tot = sum(a3_after.values())
    conf_est = {"a3_before_s": 5.34, "stages_before_s": a3, "factor_keyword": f_kw,
                "factor_arrays": f_arr, "stages_after_s": a3_after, "a3_after_s": a3_tot,
                "a3_speedup": 5.34 / a3_tot, "flow_a_before_s": 17.09,
                "flow_a_after_s": 17.09 - (5.34 - a3_tot),
                "flow_a_speedup": 17.09 / (17.09 - (5.34 - a3_tot)),
                "rules_share_of_a3_before": 1.8 / 5.34,
                "amdahl_limit_a3_if_rules_free": 5.34 / (5.34 - 1.8)}
    out = {"generate_all": gen, "confirm": conf_est}
    (DATA / "m1c_amdahl.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    order = ["load_facts", "rules", "features", "score", "write", "write_creator_tops", "other"]
    colors = ["#2a9d8f", "#f47230", "#e9c46a", "#7b61ff", "#264653", "#8d99ae", "#cccccc"]
    rows = [("after_m1 (measured)", base), ("after M1c, conservative", lo),
            ("after M1c, optimistic", hi)]
    fig, ax = plt.subplots(figsize=(9.5, 2.9), dpi=150)
    for i, (label, st) in enumerate(rows):
        left = 0.0
        for k, c in zip(order, colors, strict=True):
            v = st.get(k, 0.0)
            ax.barh(i, v, left=left, color=c, height=0.55, edgecolor="white", linewidth=2,
                    label=k if i == 0 else None)
            left += v
        ax.text(left + 1.5, i, f"{left:.1f} s ({166.59 / left:.2f}×)", va="center", fontsize=7,
                color=INK)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.invert_yaxis()
    ax.set_xlabel("generate-all dry run, 46 campaigns (s)", fontsize=7, color=INK)
    ax.set_title("Amdahl estimate for full generate-all (stages × measured factors)", fontsize=9,
                 color=INK, loc="left")
    ax.legend(frameon=False, fontsize=6.5, ncol=7, loc="upper center",
              bbox_to_anchor=(0.5, -0.28))
    style(ax)
    fig.text(0.01, 0.01, HW, fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / "m1c_amdahl.png")
    plt.close(fig)


if __name__ == "__main__":
    smoke()
    rules_detail()
    amdahl()
