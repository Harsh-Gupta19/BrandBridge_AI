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
    p.add_argument("--search", action="store_true",
                   help="the search rebuild only: <base>_d_search vs <after>_p2_rebuild_r*")
    p.add_argument("--ingest", action="store_true",
                   help="the ingest step g: <base>_g_ingest vs <after>_g_ingest[_r2]")
    p.add_argument("--flows", action="store_true",
                   help="the flow steps e: <base>_e_<flow>_r* vs <after>_e_<flow>_r*")
    a = p.parse_args()
    if a.search:
        return search_compare(a.base, a.after)
    if a.ingest or a.flows:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import compare_pipelines as cp

        return cp.ingest_compare(a.base, a.after) if a.ingest else cp.flows_compare(a.base,
                                                                                   a.after)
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
    ax.text(1.45, DEADLINE_S + 0.15, "10 s confirm deadline", va="bottom", ha="right", fontsize=7,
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



def _steps(tag: str) -> dict:
    """{step: (seconds, cpu_mean_pct)} from <tag>_steps.tsv (the step sampler)."""
    out = {}
    f = DATA / f"{tag}_steps.tsv"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines()[1:]:
            c = line.split("\t")
            out[c[0]] = (float(c[3]), float(c[5]))
    return out


def _search_side(d: dict, step: tuple[float, float] | None) -> dict:
    """One rebuild: stages from the harness timers (encode; save + commit = write), the rest of
    the search.rebuild span = other; SQL ms from the span file."""
    span = sql_ms = None
    f = REPO / "profiles" / "spans" / f"{d['run_id']}.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            x = json.loads(line)
            if x.get("type") == "span" and x.get("span") == "search.rebuild":
                span, sql_ms = x["wall_s"], x.get("sql_ms")
    k = d["per_kind"]
    enc = sum(v["encode_s"] for v in k.values())
    save = sum(v.get("save_s", 0.0) for v in k.values())
    commit = sum(v.get("commit_s", 0.0) for v in k.values())
    total = span if span is not None else d["wall_s"]
    side = {"label": d["label"], "run_id": d["run_id"], "rebuild_s": total, "encode_s": enc,
            "save_s": save, "commit_s": commit, "write_s": save + commit,
            "other_s": total - enc - save - commit, "commits": d["commits"],
            "documents": d["documents_encoded"], "texts_per_s": d["texts_per_s"],
            "sql_ms": sql_ms, "torch_threads": d.get("torch_threads"),
            "process_cpu_s": d.get("process_cpu_s"), "peak_rss_mb": d.get("peak_rss_mb"),
            "import_s": d.get("import_s"), "model_load_s": d.get("model_load_s"),
            "per_kind": {kind: {"documents": v["documents"], "encode_s": v["encode_s"],
                                "write_s": v.get("save_s", 0.0) + v.get("commit_s", 0.0),
                                "texts_per_s": v.get("texts_per_s")} for kind, v in k.items()}}
    if step:
        side.update(step_s=step[0], step_cpu_mean_pct=step[1],
                    core_s=step[0] * step[1] / 100 * 4)
    return side


def search_compare(base: str, after: str) -> int:
    """Baseline d_search vs an after-run's p2 rebuilds: stages, commits, CPU, memory, checks.
    Writes data/compare_<base>_vs_<after>_search.{json,md} and figures/compare_<after>_search.png.
    Core-seconds = step wall x mean system CPU % x 4 logical threads (the step sampler; it
    includes any background load)."""
    bsteps, asteps = _steps(base), _steps(after)
    b = _search_side(json.loads((DATA / f"{base}_d_search.json").read_text(encoding="utf-8")),
                     bsteps.get("d_search"))
    afters = []
    for f in sorted(DATA.glob(f"{after}_p2_rebuild_r*.json")):
        if not f.stem.rsplit("_", 1)[-1].startswith("r"):
            continue  # <label>_pgss.json
        d = json.loads(f.read_text(encoding="utf-8"))
        afters.append(_search_side(d, asteps.get(d["label"].removeprefix(f"{after}_"))))
    if not afters:
        print(f"no {after}_p2_rebuild_r*.json")
        return 1

    def mean(key):
        xs = [x[key] for x in afters if x.get(key) is not None]
        return sum(xs) / len(xs) if xs else None

    def cv(key):
        xs = [x[key] for x in afters if x.get(key) is not None]
        return statistics.stdev(xs) / statistics.mean(xs) if len(xs) > 1 else None

    checks = {}
    for c in ("same_vectors", "same_top10", "check_same_scores", "check_same_exclusions",
              "check_same_opportunities", "check_same_stored"):
        f = DATA / f"{after}_p2_{c}.json"
        checks[c] = ("PASS" if json.loads(f.read_text(encoding="utf-8")).get("ok") else "FAIL"
                     ) if f.exists() else "not run"
    pre = {}
    for tag in (base, after):
        f = DATA / f"{tag}_preflight.json"
        if f.exists():
            cl = json.loads(f.read_text(encoding="utf-8")).get("cpu_load", {})
            pre[tag] = {"mean_pct": cl.get("mean_pct"), "max_pct": cl.get("max_pct")}
    out = {"base": b, "after": afters,
           "after_mean": {k: mean(k) for k in (
               "rebuild_s", "encode_s", "write_s", "other_s", "commits", "texts_per_s",
               "core_s", "process_cpu_s", "peak_rss_mb", "step_s")},
           "cv": {k: cv(k) for k in ("rebuild_s", "encode_s", "write_s")}, "checks": checks,
           "preflight": pre, "hardware": HW}
    name = f"compare_{base}_vs_{after}_search"
    (DATA / f"{name}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    cols = [("rebuild (search.rebuild span, s)", "rebuild_s", 2), ("encode (s)", "encode_s", 2),
            ("write = save + commit (s)", "write_s", 2), ("other (s)", "other_s", 2),
            ("commits", "commits", 0), ("texts/s", "texts_per_s", 3),
            ("SQL ms (span)", "sql_ms", 0), ("step wall (s)", "step_s", 0),
            ("step mean system CPU (%)", "step_cpu_mean_pct", 1),
            ("core-seconds (step wall x CPU % x 4)", "core_s", 0),
            ("process CPU (s)", "process_cpu_s", 0), ("peak RSS (MB)", "peak_rss_mb", 0)]
    md = ["| Measure | Baseline | " + " | ".join(x["label"].removeprefix(f"{after}_")
                                                  for x in afters) + " |",
          "|---|---:|" + "---:|" * len(afters)]
    for title, key, nd in cols:
        md.append(f"| {title} | {fmt(b.get(key), nd)} | "
                  + " | ".join(fmt(x.get(key), nd) for x in afters) + " |")
    (DATA / f"{name}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(json.dumps({"cv": out["cv"], "checks": checks, "preflight": pre}))
    fig_search(b, afters, after)
    return 0


def fig_search(b: dict, afters: list[dict], after: str) -> None:
    runs = [("baseline d_search", b)] + [(x["label"].removeprefix(f"{after}_p2_"), x)
                                         for x in afters]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.4), dpi=150,
                                 gridspec_kw={"width_ratios": [2.2, 1]})
    parts = [("encode_s", "encode", "#7b61ff"), ("write_s", "write (save + commit)", "#f47230"),
             ("other_s", "other", "#bdbdbd")]
    for y, (_, r) in enumerate(runs):
        left = 0.0
        for key, label, color in parts:
            a1.barh(y, r[key], left=left, color=color, height=0.55, edgecolor="white",
                    linewidth=2, label=label if y == 0 else None)
            left += r[key]
        a1.text(left + 10, y, f"{r['rebuild_s']:.0f} s", va="center", fontsize=7.5, color=INK)
    a1.set_yticks(range(len(runs)), [n for n, _ in runs], fontsize=8)
    a1.invert_yaxis()
    a1.set_xlim(0, max(r["rebuild_s"] for _, r in runs) * 1.15)
    a1.set_xlabel("seconds (s)", fontsize=8, color=INK)
    a1.set_title("Full rebuild, 1,924 documents (wall not comparable: background load)",
                 fontsize=9, loc="left", color=INK)
    a1.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.22),
              ncol=3)
    xs = list(range(len(runs)))
    a2.bar(xs, [r["save_s"] for _, r in runs], color="#f47230", width=0.55, label="save",
           edgecolor="white", linewidth=2)
    a2.bar(xs, [r["commit_s"] for _, r in runs], bottom=[r["save_s"] for _, r in runs],
           color="#e9c46a", width=0.55, label="commit", edgecolor="white", linewidth=2)
    for x, (_, r) in zip(xs, runs, strict=True):
        a2.text(x, r["write_s"] + 1, f"{r['write_s']:.1f} s\n{r['commits']:,} commits",
                ha="center", fontsize=7, color=INK)
    a2.set_xticks(xs, [n.replace("baseline d_search", "baseline") for n, _ in runs],
                  fontsize=8)
    a2.set_ylim(0, b["write_s"] * 1.35)
    a2.set_ylabel("seconds (s)", fontsize=8, color=INK)
    a2.set_title("Write stage (P2b)", fontsize=9, loc="left", color=INK)
    a2.legend(frameon=False, fontsize=7, loc="upper right")
    for ax in (a1, a2):
        ax.grid(axis="x" if ax is a1 else "y", color="#e6e6e6", linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors=INK, labelsize=7)
    fig.text(0.01, 0.01, f"{HW} · idle profile, gate 20 %", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"compare_{after}_search.png")
    plt.close(fig)

if __name__ == "__main__":
    raise SystemExit(main())
