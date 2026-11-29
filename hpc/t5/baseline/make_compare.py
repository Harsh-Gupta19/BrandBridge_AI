"""Baseline vs an after-run, side by side (idle profile on both sides).

    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_baseline.py   --tag after_m1
    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_parameters.py --tag after_m1
    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_compare.py --base baseline --after after_m1

Needs <tag>_summary.json and <tag>_parameters.json for both tags. Writes
hpc/t5/reports/data/compare_<base>_vs_<after>.json and .md, and figures
compare_<after>_stages.png, compare_<after>_per_campaign.png (compare_<base>_vs_<after>_* when
the base is not "baseline"). Only workloads present in both runs
are compared; the rest are listed as "not in both runs". Speed-up = base / after (higher is
better); CV = sample standard deviation / mean across repeats.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA = T5 / "reports" / "data"
FIG = T5 / "figures"
PAIRS = 63_572  # pinned workload: 46 campaigns x 1,382 creators
DEADLINE_S = 10.0
INK, MUTED, BASE_C, AFTER_C = "#191919", "#666666", "#bdbdbd", "#257de0"
HW = "Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10"
COST_FIELDS = ("wall_s", "process_cpu_s", "core_s", "core_h", "sql_statements", "sql_ms", "rows",
               "mb", "wal_mb", "llm_calls", "encoder_texts", "peak_rss_mb")


def load(tag: str) -> tuple[dict, dict]:
    def j(name: str) -> dict:
        path = DATA / name
        if not path.is_file():
            raise SystemExit(f"missing {name}: run make_baseline.py and make_parameters.py "
                             f"with --tag {tag} first")
        return json.loads(path.read_text(encoding="utf-8"))

    return j(f"{tag}_summary.json"), j(f"{tag}_parameters.json")


def pct(v: list[float], q: float) -> float:
    return float(np.percentile(v, q))


def cv(v: list[float]) -> float | None:
    return statistics.stdev(v) / statistics.mean(v) if len(v) > 1 and statistics.mean(v) else None


def speed(base: float, after: float) -> float | None:
    return base / after if isinstance(base, (int, float)) and isinstance(after, (int, float)) \
        and after else None


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def fmt(x, nd=2):
    if x is None:
        return "–"
    if isinstance(x, str):
        return x
    return f"{x:,.{nd}f}"


def generate_side(s: dict) -> dict | None:
    runs = s.get("generate", {}).get("runs") or []
    if not runs:
        return None
    totals = [r["total_s"] for r in runs]
    pc = [x for r in runs for x in r["per_campaign_s"]]
    camp = runs[0]["campaigns"]
    return {"repeats": len(runs), "totals": totals, "per_campaign": pc,
            "p50": pct(totals, 50), "p95": pct(totals, 95), "p99": pct(totals, 99),
            "cv": cv(totals), "pc_p50": pct(pc, 50), "pc_p95": pct(pc, 95), "pc_p99": pct(pc, 99),
            "misses": sum(1 for x in pc if x > DEADLINE_S), "miss_rate":
            sum(1 for x in pc if x > DEADLINE_S) / len(pc),
            "campaigns_per_s": camp / pct(totals, 50), "pairs_per_s": PAIRS / pct(totals, 50),
            "stages": {t["stage"].replace("**", ""): t for t in s["generate_stage_table"]}}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", default="baseline")
    p.add_argument("--after", required=True)
    a = p.parse_args()
    (bs, bp), (as_, ap) = load(a.base), load(a.after)
    out: dict = {"base": a.base, "after": a.after, "hardware": HW,
                 "after_env": ap["parameters"].get("run_env", {}),
                 "gate": {a.base: bs.get("profile", {}).get("cpu_gate_pct"),
                          a.after: as_.get("profile", {}).get("cpu_gate_pct")}}
    md: list[str] = [f"# {a.base} vs {a.after}", "",
                     f"Hardware: {HW}; core-seconds use the 4 logical threads. Idle profile on "
                     f"both sides (CPU gate <= {out['gate'][a.base]}% / "
                     f"{out['gate'][a.after]}%). After-run env: "
                     f"{' '.join(out['after_env'].get('env', [])) or 'none'}.", ""]

    # ---- generate-all
    gb, ga = generate_side(bs), generate_side(as_)
    if gb and ga:
        g = {"wall": {q: {"base": gb[q], "after": ga[q], "speedup": speed(gb[q], ga[q])}
                      for q in ("p50", "p95", "p99")},
             "cv": {"base": gb["cv"], "after": ga["cv"]},
             "per_campaign": {q: {"base": gb[q], "after": ga[q], "speedup": speed(gb[q], ga[q])}
                              for q in ("pc_p50", "pc_p95", "pc_p99")},
             "deadline": {"base": [gb["misses"], len(gb["per_campaign"]), gb["miss_rate"]],
                          "after": [ga["misses"], len(ga["per_campaign"]), ga["miss_rate"]]},
             "throughput": {k: {"base": gb[k], "after": ga[k], "speedup": speed(ga[k], gb[k])}
                            for k in ("campaigns_per_s", "pairs_per_s")},
             "stages": {}}
        for name, tb in gb["stages"].items():
            ta = ga["stages"].get(name)
            if ta:
                g["stages"][name] = {"base_p50": tb["p50_s"], "after_p50": ta["p50_s"],
                                     "speedup": speed(tb["p50_s"], ta["p50_s"]),
                                     "base_sql_n": tb["sql_n"], "after_sql_n": ta["sql_n"],
                                     "base_sql_ms": tb["sql_ms"], "after_sql_ms": ta["sql_ms"]}
        out["generate"] = g
        md += ["## generate-all (dry run, 46 campaigns)", "",
               "| Measure | Base | After | Speed-up |", "|---|---|---|---|"]
        for q in ("p50", "p95", "p99"):
            md.append(f"| run wall {q} (s) | {fmt(gb[q])} | {fmt(ga[q])} | "
                      f"{fmt(g['wall'][q]['speedup'])}× |")
        for q, lab in (("pc_p50", "p50"), ("pc_p95", "p95"), ("pc_p99", "p99")):
            md.append(f"| per-campaign {lab} (s) | {fmt(gb[q])} | {fmt(ga[q])} | "
                      f"{fmt(g['per_campaign'][q]['speedup'])}× |")
        md.append(f"| campaigns over 10 s | {gb['misses']} / {len(gb['per_campaign'])} "
                  f"({gb['miss_rate']:.1%}) | {ga['misses']} / {len(ga['per_campaign'])} "
                  f"({ga['miss_rate']:.1%}) | |")
        md.append(f"| throughput campaigns/s | {fmt(gb['campaigns_per_s'], 4)} | "
                  f"{fmt(ga['campaigns_per_s'], 4)} | {fmt(g['throughput']['campaigns_per_s']['speedup'])}× |")
        md.append(f"| throughput pairs/s | {fmt(gb['pairs_per_s'], 1)} | {fmt(ga['pairs_per_s'], 1)} | "
                  f"{fmt(g['throughput']['pairs_per_s']['speedup'])}× |")
        md.append(f"| CV of run wall across repeats | {fmt(gb['cv'], 4)} | {fmt(ga['cv'], 4)} | |")
        md += ["", "| Stage | Base p50 (s) | After p50 (s) | Speed-up | SQL n base → after | SQL ms base → after |",
               "|---|---|---|---|---|---|"]
        for name, v in g["stages"].items():
            md.append(f"| {name} | {fmt(v['base_p50'])} | {fmt(v['after_p50'])} | "
                      f"{fmt(v['speedup'])}× | {fmt(v['base_sql_n'], 0)} → {fmt(v['after_sql_n'], 0)} | "
                      f"{fmt(v['base_sql_ms'], 0)} → {fmt(v['after_sql_ms'], 0)} |")
        md.append("")
        fig_stages(g["stages"], a.base, a.after)
        fig_campaigns(gb["per_campaign"], ga["per_campaign"], a.base, a.after)
        md += [f"![stages](../figures/{fig_prefix(a.base, a.after)}_stages.png)", "",
               f"![per campaign](../figures/{fig_prefix(a.base, a.after)}_per_campaign.png)", ""]
    else:
        md += ["generate-all: not in both runs", ""]

    # ---- apply
    if bs.get("apply") and as_.get("apply"):
        rb, ra = bs["apply"]["runs"][0], as_["apply"]["runs"][0]
        db, da = bs["apply_db"], as_["apply_db"]
        out["apply"] = {"wall": {"base": rb["total_s"], "after": ra["total_s"],
                                 "speedup": speed(rb["total_s"], ra["total_s"])},
                        "rows": {"base": db["rows_written"], "after": da["rows_written"]},
                        "mb": {"base": db["mb_written"], "after": da["mb_written"]},
                        "wal_mb": {"base": db["wal_mb"], "after": da["wal_mb"]}}
        md += ["## generate-all with writes", "", "| Measure | Base | After | Speed-up |",
               "|---|---|---|---|",
               f"| wall (s) | {fmt(rb['total_s'])} | {fmt(ra['total_s'])} | "
               f"{fmt(out['apply']['wall']['speedup'])}× |",
               f"| rows written | {db['rows_written']:,} | {da['rows_written']:,} | |",
               f"| MB written / WAL MB | {db['mb_written']} / {db['wal_mb']} | "
               f"{da['mb_written']} / {da['wal_mb']} | |", ""]

    # ---- flows
    fb, fa = bs.get("flows", {}), as_.get("flows", {})
    pfb, pfa = bp["parameters"].get("sql_per_flow_event", {}), ap["parameters"].get("sql_per_flow_event", {})
    both = [f for f in ("campaign", "creator", "brand") if f in fb and f in fa]
    out["flows"] = {}
    if both:
        md += ["## Flows (3 runs × 5 events each)", "",
               "| Flow | Measure | Base | After | Speed-up |", "|---|---|---|---|---|"]
    for f in both:
        x, y = fb[f], fa[f]
        row = {}
        for k, lab in (("in_request_s", "user waits"), ("background_s", "background"),
                       ("fully_matchable_s", "fully matchable")):
            for q in (50, 95):
                kb, ka = x[f"{k}_{q}"], y[f"{k}_{q}"]
                row[f"{k}_{q}"] = {"base": kb, "after": ka, "speedup": speed(kb, ka)}
                md.append(f"| {f} | {lab} p{q} (s) | {fmt(kb)} | {fmt(ka)} | "
                          f"{fmt(speed(kb, ka))}× |")
        cb = bp["cost"].get(f"flow_{f}_per_event", {})
        ca = ap["cost"].get(f"flow_{f}_per_event", {})
        row["llm_calls_per_event"] = {"base": cb.get("llm_calls"), "after": ca.get("llm_calls")}
        row["sql_per_event"] = {"base": pfb.get(f, {}).get("span_statements_mean"),
                                "after": pfa.get(f, {}).get("span_statements_mean")}
        md.append(f"| {f} | LLM calls / event | {fmt(cb.get('llm_calls'), 1)} | "
                  f"{fmt(ca.get('llm_calls'), 1)} | |")
        md.append(f"| {f} | SQL statements / event | {fmt(row['sql_per_event']['base'], 0)} | "
                  f"{fmt(row['sql_per_event']['after'], 0)} | |")
        out["flows"][f] = row
    if both:
        md.append("")

    # ---- search / ingestion throughput
    for key, lab, unit in (("search", "search rebuild", "documents_encoded"),
                           ("ingest", "ingestion B0", "pdfs_found")):
        if bs.get(key) and as_.get(key):
            wb, wa = bs[key]["wall_s"], as_[key]["wall_s"]
            nb, na = bs[key][unit], as_[key][unit]
            out[key] = {"docs_per_s": {"base": nb / wb, "after": na / wa}, "wall": {
                "base": wb, "after": wa, "speedup": speed(wb, wa)}}
            md += [f"## {lab}", "", "| Measure | Base | After | Speed-up |", "|---|---|---|---|",
                   f"| wall (s) | {fmt(wb)} | {fmt(wa)} | {fmt(speed(wb, wa))}× |",
                   f"| docs/s | {fmt(nb / wb, 3)} | {fmt(na / wa, 3)} | {fmt(speed(na / wa, nb / wb))}× |"]
            if key == "search":
                md.append(f"| texts/s | {fmt(bs[key]['texts_per_s'], 3)} | "
                          f"{fmt(as_[key]['texts_per_s'], 3)} | |")
            md.append("")

    # ---- cost fields, SQL round trips, RSS, batch fill
    units = [u for u in bp["cost"] if u in ap["cost"]]
    out["cost"] = {u: {f_: {"base": bp["cost"][u].get(f_), "after": ap["cost"][u].get(f_)}
                       for f_ in COST_FIELDS} for u in units}
    if units:
        md += ["## Computational cost (base → after)", "",
               "| Unit | " + " | ".join(COST_FIELDS) + " |", "|---|" + "---|" * len(COST_FIELDS)]
        for u in units:
            cells = []
            for f_ in COST_FIELDS:
                vb, va = bp["cost"][u].get(f_), ap["cost"][u].get(f_)
                cells.append(f"{fmt(vb) if num(vb) else 'n/r'} → {fmt(va) if num(va) else 'n/r'}")
            md.append(f"| {u} | " + " | ".join(cells) + " |")
        md += ["", "n/r = not recorded.", ""]
    sb, sa = bp["parameters"].get("sql_per_campaign", {}), ap["parameters"].get("sql_per_campaign", {})
    out["sql_round_trips_per_campaign"] = {"base": sb.get("span_statements_run_mean"),
                                           "after": sa.get("span_statements_run_mean")}
    out["peak_rss_mb"] = {"base": bp["parameters"].get("peak_rss_mb"),
                          "after": ap["parameters"].get("peak_rss_mb")}
    out["batch_fill"] = {"base": bp["parameters"].get("encoder"),
                         "after": ap["parameters"].get("encoder")}
    rb_, ra_ = out["peak_rss_mb"]["base"] or {}, out["peak_rss_mb"]["after"] or {}
    md += ["## SQL round trips, memory, batches", "", "| Measure | Base | After |", "|---|---|---|",
           f"| SQL statements per campaign (client spans) | {fmt(sb.get('span_statements_run_mean'), 1)} | "
           f"{fmt(sa.get('span_statements_run_mean'), 1)} |",
           f"| SQL ms per campaign (client spans) | {fmt(sb.get('span_ms_run_mean'), 0)} | "
           f"{fmt(sa.get('span_ms_run_mean'), 0)} |",
           f"| peak RSS generate-all dry (MB) | {fmt(rb_.get('generate_dry'), 1)} | "
           f"{fmt(ra_.get('generate_dry'), 1)} |"]
    for k in ("search_rebuild", "ingestion_b0"):
        eb = (out["batch_fill"]["base"] or {}).get(k, {})
        ea = (out["batch_fill"]["after"] or {}).get(k, {})
        if eb or ea:
            md.append(f"| batch fill {k} (%) | {fmt(eb.get('batch_fill_pct'), 1)} | "
                      f"{fmt(ea.get('batch_fill_pct'), 1)} |")
    md.append("")

    # ---- checks
    out["checks"] = {"base": bs.get("checks", {}), "after": as_.get("checks", {})}
    md += ["## Checks", "", "| Check | Base | After |", "|---|---|---|"]
    for c in ("same_scores", "same_exclusions", "same_opportunities", "same_stored"):
        md.append(f"| {c} | {out['checks']['base'].get(c, 'not run')} | "
                  f"{out['checks']['after'].get(c, 'not run')} |")
    md.append("")

    name = f"compare_{a.base}_vs_{a.after}"
    (DATA / f"{name}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                       encoding="utf-8")
    (DATA / f"{name}.md").write_text("\n".join(md), encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join(md))
    return 0


def fig_prefix(base: str, after: str) -> str:
    """compare_<after> against the baseline (the original names), else compare_<base>_vs_<after>."""
    return f"compare_{after}" if base == "baseline" else f"compare_{base}_vs_{after}"


def fig_stages(stages: dict, base: str, after: str) -> None:
    names = list(stages)
    y = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(9.5, 0.55 * len(names) + 1.6), dpi=150)
    ax.barh(y - 0.2, [stages[n]["base_p50"] for n in names], height=0.38, color=BASE_C,
            label=base)
    ax.barh(y + 0.2, [stages[n]["after_p50"] for n in names], height=0.38, color=AFTER_C,
            label=after)
    for i, n in enumerate(names):
        sp = stages[n]["speedup"]
        ax.text(max(stages[n]["base_p50"], stages[n]["after_p50"]) * 1.02, i,
                f"{sp:.2f}×" if sp else "", va="center", fontsize=7, color=INK)
    ax.set_yticks(y, [n.replace("match.", "") for n in names], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per run, p50 (s)", color=INK)
    ax.set_title(f"generate-all stages: {base} vs {after}", color=INK, fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{HW} · idle profile", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{fig_prefix(base, after)}_stages.png")
    plt.close(fig)


def fig_campaigns(base: list[float], after_v: list[float], base_tag: str, after: str) -> None:
    fig, ax = plt.subplots(figsize=(9, 3.2), dpi=150)
    for i, (vals, color) in enumerate(((base, BASE_C), (after_v, AFTER_C))):
        xs = np.random.default_rng(i).uniform(i - 0.3, i + 0.3, len(vals))
        ax.scatter(xs, vals, s=12, color=color, edgecolor="white", linewidth=0.4)
        miss = sum(1 for v in vals if v > DEADLINE_S)
        ax.text(i, max(vals) * 1.05, f"p50 {pct(vals, 50):.2f} s · p99 {pct(vals, 99):.2f} s · "
                f">10 s: {miss}/{len(vals)}", ha="center", fontsize=7, color=INK)
    ax.axhline(DEADLINE_S, color="#d63031", linewidth=1, linestyle="--")
    ax.text(-0.45, DEADLINE_S - 0.15, "10 s confirm deadline", va="top", fontsize=7,
            color="#d63031")
    ax.set_xticks([0, 1], [base_tag, after], fontsize=8)
    ax.set_ylabel("match.generate per campaign (s)", color=INK)
    ax.set_ylim(0, max(max(base), max(after_v)) * 1.18)
    ax.set_title("Per-campaign generate time (all dry-run samples)", color=INK, fontsize=10,
                 loc="left")
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{HW} · idle profile", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{fig_prefix(base_tag, after)}_per_campaign.png")
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
