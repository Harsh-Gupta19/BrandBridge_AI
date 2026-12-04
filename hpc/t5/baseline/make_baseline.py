"""Build the idle-baseline numbers, figures and results.csv rows from the baseline outputs.

    hpc/t5/.venv/Scripts/python hpc/t5/baseline/make_baseline.py [--tag baseline] [--csv]

Reads hpc/t5/reports/data/<tag>_*.json (written by run_baseline.sh, the "idle" profile), the
flow summaries, the spans and <tag>_steps.tsv (per-step CPU mean/max); writes
hpc/t5/reports/data/<tag>_summary.json (every number the report quotes), figures/<tag>_*.png,
and with --csv appends one row per measured item to results.csv (flags: the tag, idle profile,
pre-flight CPU, and the CPU mean/max of the step(s) behind the row).
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA = T5 / "reports" / "data"
FIG = T5 / "figures"
sys.path.insert(0, str(T5 / "flows"))
import flows_report as FR  # noqa: E402
from harness import load_spans  # noqa: E402

MACHINE = "i5-6300U 2C/4T, Windows 10"
STAGES = ["match.load_facts", "match.rules", "match.features", "match.score", "match.write",
          "match.write_creator_tops"]
STAGE_COLORS = ["#257de0", "#f47230", "#00b894", "#7b61ff", "#f2a600", "#8c8c8c", "#cfcfcf"]
INK, MUTED = "#191919", "#666666"
DEADLINE_S = 10.0
TAG = "baseline"


def j(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def t(label: str) -> str:
    """File name of a step output: <tag>_<label>.json."""
    return f"{TAG}_{label}.json"


def step_cpu() -> dict[str, dict]:
    """<tag>_steps.tsv: the last ok record of every step (CPU mean/max, seconds)."""
    path = DATA / f"{TAG}_steps.tsv"
    out: dict[str, dict] = {}
    if path.is_file():
        lines = path.read_text(encoding="utf-8").splitlines()
        head = lines[0].split("\t")
        for line in lines[1:]:
            rec = dict(zip(head, line.split("\t"), strict=False))
            if rec.get("status") == "ok":
                out[rec["step"]] = rec
    return out


def cpu_flag(steps: dict, names: list[str]) -> str:
    recs = [steps[n] for n in names if n in steps]
    if not recs:
        return "step_cpu=unknown"
    mean = statistics.mean(float(r["cpu_mean_pct"]) for r in recs)
    peak = max(float(r["cpu_max_pct"]) for r in recs)
    return f"step_cpu_mean={mean:.1f}%;step_cpu_max={peak:.1f}%"


def pct(values: list[float], q: float) -> float:
    return float(np.percentile(values, q)) if values else float("nan")


def pyinstrument_top(html: Path, top: int = 10) -> dict:
    """Top frames by self time from a pyinstrument HTML (its embedded sessionData frame tree).
    Self time = a frame's time minus its real children's; pseudo frames such as "[self]" are
    counted toward their parent. Returns function, file:line, self s and share of the profile."""
    text = html.read_text(encoding="utf-8")
    start = text.index("sessionData =") + len("sessionData =")
    data, _ = json.JSONDecoder().raw_decode(text[start:].lstrip())
    total = data["session"]["duration"] or 1.0
    self_time: dict[tuple[str, str], float] = defaultdict(float)
    stack = [data["frame_tree"]]
    while stack:
        node = stack.pop()
        kids = node.get("children") or []
        real = [k for k in kids if not k["identifier"].startswith("[")]
        fn, _, rest = node["identifier"].partition("\x00")
        path, _, line = rest.partition("\x00")
        if not fn.startswith("["):
            self_time[(fn, f"{Path(path).name}:{line}")] += node["time"] - sum(k["time"] for k in real)
        stack.extend(real)
    rows = sorted(self_time.items(), key=lambda kv: -kv[1])[:top]
    return {"duration_s": round(total, 3), "sample_count": data["session"].get("sample_count"),
            "top_self": [{"function": fn, "where": w, "self_s": round(t, 3),
                          "share": round(t / total, 4)} for (fn, w), t in rows]}


def spans_of(run_id: str) -> list[dict]:
    """The run's spans, plus those of T5_WORKERS pool workers (<run_id>-w<pid>.jsonl, M2)."""
    out = load_spans(run_id)
    for path in sorted((REPO / "profiles" / "spans").glob(f"{run_id}-w*.jsonl")):
        out += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [s for s in out if s.get("type") == "span"]


def import_packages(path: Path, top: int = 10) -> list[dict]:
    """-X importtime: self time summed per top-level package (nested chains counted once)."""
    per: dict[str, int] = defaultdict(int)
    count: dict[str, int] = defaultdict(int)
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("import time:") or "self [us]" in line:
            continue
        self_us, _cum, name = line[len("import time:"):].split("|", 2)
        pkg = name.strip().split(".")[0]
        per[pkg] += int(self_us.strip())
        count[pkg] += 1
    return [{"package": k, "self_s": round(v / 1e6, 3), "modules": count[k]}
            for k, v in sorted(per.items(), key=lambda kv: -kv[1])[:top]]


def ingest_stages(run_id: str) -> list[dict]:
    """B0 per stage: the ingest.* spans summed over documents (wall, SQL, count)."""
    rows: dict[str, dict] = defaultdict(lambda: {"wall_s": 0.0, "n": 0, "sql_n": 0, "sql_ms": 0.0,
                                                   "enc_texts": 0})
    for sp in spans_of(run_id):
        if sp["span"].startswith("ingest.") or sp["span"] == "baseline.ingest_b0":
            r = rows[sp["span"]]
            r["wall_s"] += sp["wall_s"]
            r["n"] += 1
            r["sql_n"] += sp.get("sql_n", 0)
            r["sql_ms"] += sp.get("sql_ms", 0.0)
            r["enc_texts"] += sp.get("enc_texts", 0)
    return [{"span": k, **{x: round(y, 3) if isinstance(y, float) else y for x, y in v.items()}}
            for k, v in sorted(rows.items(), key=lambda kv: -kv[1]["wall_s"])]


# ---------------------------------------------------------------- generate-all (items a, b)

def generate(labels: list[str]) -> dict:
    runs = []
    for label in labels:
        meta = j(t(label))
        sp = spans_of(meta["run_id"])
        root = [s for s in sp if s["span"] == "discovery.generate_all"]
        total = root[0]["wall_s"] if root else meta["wall_s"]
        stage = {}
        for name in STAGES:
            sel = [s for s in sp if s["span"] == name]
            stage[name] = {"wall_s": sum(s["wall_s"] for s in sel),
                           "sql_n": sum(s["sql_n"] for s in sel),
                           "sql_ms": sum(s["sql_ms"] for s in sel),
                           "rows": sum(s["rows"] for s in sel), "n": len(sel)}
        pool = [s for s in sp if s["span"] == "m2.task"]
        if pool:  # T5_WORKERS > 1 (M2): stages are work summed over the pool workers, so they
            # can add up to more than the run wall; "other" is the main process's own work
            # (broadcast, prefetch, final tops, glue) plus the pool's task overhead, never the
            # time the main process waits for the workers (m2.wait)
            wait = sum(s["wall_s"] for s in sp if s["span"] == "m2.wait")
            overhead = sum(s["self_s"] for s in pool) + sum(
                s["wall_s"] for s in sp if s["span"] == "m2.materialize")
            other = total - wait - stage["match.write"]["wall_s"] + overhead
        else:
            other = total - sum(v["wall_s"] for v in stage.values())
        stage["other (generate_all self + glue)"] = {
            "wall_s": other, "sql_n": 0, "sql_ms": 0.0, "rows": 0, "n": 1}
        # per campaign: match.generate (serial); in the pool, m2.task (scoring one campaign in a
        # worker, under contention from the other workers)
        per_campaign = [s["wall_s"] for s in sp if s["span"] == "match.generate"] or \
            [s["wall_s"] for s in pool]
        split = defaultdict(float)
        for s in sp:
            if s["span"] == "match.score":
                for b in ("rules", "features", "weighted_sum", "excluded"):
                    split[b + "_s"] += float((s.get("attrs") or {}).get(b + "_s") or 0)
                    split[b + "_n"] += float((s.get("attrs") or {}).get(b + "_n") or 0)
        runs.append({"label": label, "run_id": meta["run_id"], "total_s": total,
                     "process_wall_s": meta["wall_s"], "stage": stage,
                     "per_campaign_s": per_campaign, "score_split": dict(split),
                     "deadline_hits": sum(1 for x in per_campaign if x > DEADLINE_S),
                     "campaigns": meta["campaigns"], "run": meta.get("run", {})})
    return {"runs": runs}


def stage_table(gen: dict) -> list[dict]:
    names = list(gen["runs"][0]["stage"])
    totals = [r["total_s"] for r in gen["runs"]]
    out = []
    for n in names:
        walls = [r["stage"][n]["wall_s"] for r in gen["runs"]]
        out.append({"stage": n, "p50_s": pct(walls, 50), "p95_s": pct(walls, 95),
                    "share": pct(walls, 50) / pct(totals, 50),
                    "sql_n": statistics.median(r["stage"][n]["sql_n"] for r in gen["runs"]),
                    "sql_ms": statistics.median(r["stage"][n]["sql_ms"] for r in gen["runs"]),
                    "rows": statistics.median(r["stage"][n]["rows"] for r in gen["runs"])})
    out.append({"stage": "**total (discovery.generate_all)**", "p50_s": pct(totals, 50),
                "p95_s": pct(totals, 95), "share": 1.0,
                "sql_n": sum(x["sql_n"] for x in out), "sql_ms": sum(x["sql_ms"] for x in out),
                "rows": sum(x["rows"] for x in out)})
    return out


def fig_stages(gen: dict, apply: dict | None) -> Path:
    runs = [(f"dry run {i + 1}", r) for i, r in enumerate(gen["runs"])]
    if apply:
        runs.append(("--apply (clone)", apply["runs"][0]))
    names = list(runs[0][1]["stage"])
    fig, ax = plt.subplots(figsize=(10, 1.6 + 0.6 * len(runs)), dpi=150)
    for y, (_label, r) in enumerate(runs):
        left = 0.0
        for k, n in enumerate(names):
            v = r["stage"][n]["wall_s"]
            ax.barh(y, v, left=left, color=STAGE_COLORS[k % len(STAGE_COLORS)], height=0.55,
                    edgecolor="white", linewidth=2)
            if v > 0.06 * r["total_s"]:
                ax.text(left + v / 2, y, f"{v:.0f}", ha="center", va="center", fontsize=7,
                        color="white" if k < 4 else INK)
            left += v
        ax.text(left + 2, y, f"{left:.0f} s", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(runs)), [x for x, _ in runs], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per run, 46 pinned campaigns (s)", color=INK)
    ax.set_title("generate-all by stage (idle baseline)", color=INK, fontsize=10, loc="left")
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=STAGE_COLORS[k % len(STAGE_COLORS)])
               for k in range(len(names))], [n.replace("match.", "") for n in names],
              frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.3),
              ncol=4)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{MACHINE} · idle baseline · frozen as_of 2026-11-28",
             fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    out = FIG / f"{TAG}_generate_stages.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def fig_campaigns(gen: dict) -> Path:
    fig, ax = plt.subplots(figsize=(10, 3.2), dpi=150)
    for i, r in enumerate(gen["runs"]):
        vals = r["per_campaign_s"]
        xs = np.random.default_rng(i).uniform(i - 0.25, i + 0.25, len(vals))
        ax.scatter(xs, vals, s=14, color="#257de0", alpha=0.75, edgecolor="white",
                   linewidth=0.5)
        ax.text(i, max(vals) * 1.04, f"p50 {pct(vals, 50):.1f} s · p95 {pct(vals, 95):.1f} s"
                f" · >10 s: {r['deadline_hits']}", ha="center", fontsize=7, color=INK)
    ax.axhline(DEADLINE_S, color="#d63031", linewidth=1, linestyle="--")
    ax.text(-0.45, DEADLINE_S - 0.15, "10 s confirm deadline", va="top", ha="left", fontsize=7,
            color="#d63031")
    ax.set_xticks(range(len(gen["runs"])), [f"dry run {i + 1}" for i in range(len(gen["runs"]))],
                  fontsize=8)
    ax.set_ylabel("match.generate per campaign (s)", color=INK)
    ax.set_title("Per-campaign generate time, 46 campaigns × 3 runs", color=INK, fontsize=10,
                 loc="left")
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(max(r["per_campaign_s"]) for r in gen["runs"]) * 1.15)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{MACHINE} · idle baseline", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    out = FIG / f"{TAG}_generate_per_campaign.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def fig_score_split(split: dict) -> Path:
    parts = [("rules_s", "rules (all pairs)"), ("features_s", "features (scored pairs)"),
             ("weighted_sum_s", "weighted sum"), ("excluded_s", "excluded pairs (rule outcome)")]
    total = sum(split[k] for k, _ in parts) or 1.0
    fig, ax = plt.subplots(figsize=(9, 2.6), dpi=150)
    left = 0.0
    for k, (key, name) in enumerate(parts):
        v = split[key]
        ax.barh(0, v, left=left, color=STAGE_COLORS[k], height=0.5, edgecolor="white",
                linewidth=2, label=f"{name}: {v:.1f} s ({v / total:.0%})")
        left += v
    ax.set_yticks([])
    ax.set_xlabel("seconds inside match.score, median of 3 dry runs (s)", color=INK)
    ax.set_title("match.score split (idle)", color=INK, fontsize=10, loc="left")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    fig.legend(*ax.get_legend_handles_labels(), frameon=False, fontsize=7, loc="lower center",
               ncol=2)
    fig.tight_layout(rect=(0, 0.22, 1, 1))
    out = FIG / f"{TAG}_score_split.png"
    fig.savefig(out)
    plt.close(fig)
    return out


# ---------------------------------------------------------------- flows (item e)

def flows() -> dict:
    out = {}
    for flow in ("campaign", "creator", "brand"):
        events, runs = [], []
        for path in sorted(DATA.glob(f"flows_{flow}_flow-{flow}-*.json")):
            summary = json.loads(path.read_text(encoding="utf-8"))
            if not str(summary.get("label", "")).startswith(f"{TAG}_e_"):
                continue
            rows = FR.analyse(summary, spans_of(summary["run_id"]))
            ev = FR.per_event(rows)
            fresh = FR.freshness(flow, rows)
            table = FR.step_table(rows)
            runs.append({"run_id": summary["run_id"], "label": summary["label"],
                         "contended": summary.get("contended"), "table": table})
            for e, v in ev.items():
                events.append({"in_request_s": v.get("in_request_s", 0.0),
                               "background_s": v.get("background_s", 0.0),
                               "batch_s": v.get("batch_s", 0.0),
                               "operator_s": v.get("operator_s", 0.0),
                               "fully_matchable_s": fresh.get(e, float("nan")),
                               "cold_event": e == 0})
        if not runs:
            continue
        steps: dict[str, list[float]] = defaultdict(list)
        labels = {}
        for r in runs:
            for t in r["table"]:
                if t["kind"] != "prep":
                    steps[t["step"]] += t["per_event_s"]
                    labels[t["step"]] = (t["label"], t["kind"])
        out[flow] = {
            "runs": [{k: v for k, v in r.items() if k != "table"} for r in runs],
            "events": len(events),
            **{f"{k}_{q}": pct([e[k] for e in events], q)
               for k in ("in_request_s", "background_s", "batch_s", "operator_s",
                         "fully_matchable_s") for q in (50, 95)},
            "steps": [{"step": s, "label": labels[s][0], "kind": labels[s][1],
                       "p50_s": pct(v, 50), "p95_s": pct(v, 95), "mean_s": statistics.mean(v)}
                      for s, v in steps.items()],
        }
    return out


def fig_flows(fl: dict) -> Path:
    parts = [("in_request_s", "in-request (user waits)", "#257de0"),
             ("background_s", "background (BackgroundTask)", "#f47230"),
             ("batch_s", "worker tick (batch)", "#00b894"),
             ("operator_s", "operator scripts", "#f2a600")]
    names = list(fl)
    fig, ax = plt.subplots(figsize=(9, 1.8 + 0.8 * len(names)), dpi=150)
    for y, f in enumerate(names):
        left = 0.0
        for key, _, color in parts:
            v = fl[f][f"{key}_50"]
            ax.barh(y, v, left=left, color=color, height=0.55, edgecolor="white", linewidth=2)
            if v > 1.5:
                ax.text(left + v / 2, y, f"{v:.1f}", ha="center", va="center", fontsize=7,
                        color=INK)
            left += v
        ax.text(left + 0.5, y, f"{left:.1f} s", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(names)), names, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per event, p50 over 3 runs × 5 events (s)", color=INK)
    ax.set_title("Flows A/B/C (idle baseline)", color=INK, fontsize=10, loc="left")
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in parts],
              [n for _, n, _ in parts], frameon=False, fontsize=7, loc="upper center",
              bbox_to_anchor=(0.5, -0.32), ncol=2)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{MACHINE} · idle baseline · B and C from bb_t5_throwaway_e5 · "
             "modelled worker wait excluded", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    out = FIG / f"{TAG}_flows.png"
    fig.savefig(out)
    plt.close(fig)
    return out


# ---------------------------------------------------------------- results.csv rows

def csv_rows(summary: dict, pre: dict, steps: dict) -> list[list]:
    sha, manifest = pre["git"]["head"], pre["manifest_sha256"]
    cpu = "Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz"
    limits = "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB"
    prof = pre.get("profile", {})
    base = (f"{TAG};profile=idle;cpu_gate<={prof.get('cpu_gate_pct', 'unknown')}%;"
            f"preflight_cpu_mean={pre['cpu_load']['mean_pct']}%;"
            f"preflight_cpu_max={pre['cpu_load']['max_pct']}%;"
            f"power={pre['power']['windows_power_scheme']};frozen_date=2026-11-28;"
            f"bg_cpu={pre['cpu_load']['mean_pct']}")
    if prof.get("warning"):
        base += f";preflight_warning={prof['warning'].replace(';', ',')}"
    env_file = DATA / f"{TAG}_run_env.json"
    env = json.loads(env_file.read_text(encoding="utf-8")).get("env", []) if env_file.is_file() else []
    base += ";env=" + ("+".join(env) if env else "none")
    rows = []

    def add(item, setting, repeats, wall, p50, p95, run_id, extra="", step_names=()):
        flags = ";".join(x for x in (base, cpu_flag(steps, list(step_names)), extra) if x)
        rows.append([item, setting, repeats, f"{wall:.6f}", "", "", f"{p50:.6f}", f"{p95:.6f}",
                     sha, manifest, "", "", cpu, 2, limits, flags, run_id, pre["ts_utc"]])

    a_steps = ["a_dry_r1", "a_dry_r2", "a_dry_r3"]

    for st in summary["generate_stage_table"]:
        name = st["stage"].replace("**", "").split(" ")[0]
        add(f"{TAG}_generate_{name}", f"generate-all dry run, 46 pinned campaigns; stage "
            f"{st['stage'].replace('**', '')} (sum over campaigns)", 3, st["p50_s"], st["p50_s"],
            st["p95_s"], ";".join(r["run_id"] for r in summary["generate"]["runs"]),
            step_names=a_steps)
    pc = [x for r in summary["generate"]["runs"] for x in r["per_campaign_s"]]
    hits = sum(r["deadline_hits"] for r in summary["generate"]["runs"])
    pooled = summary.get("pooled")
    add(f"{TAG}_generate_per_campaign",
        "m2.task per campaign in the T5_WORKERS pool (46 x 3)" if pooled
        else "match.generate per campaign (46 x 3)", 3,
        statistics.mean(pc), pct(pc, 50), pct(pc, 95), "", f"deadline_hits={hits}",
        step_names=a_steps)
    if summary.get("apply"):
        r = summary["apply"]["runs"][0]
        db = summary["apply_db"]
        add(f"{TAG}_generate_apply", "generate-all --apply on a clone, 46 campaigns", 1,
            r["total_s"], r["total_s"], r["total_s"], r["run_id"],
            f"rows_written={db.get('rows_written')};mb_written={db.get('mb_written')};"
            f"wal_mb={db.get('wal_mb')}", step_names=["b_apply"])
    if summary.get("search"):
        s = summary["search"]
        add(f"{TAG}_search_rebuild",
            f"full search rebuild, E5 fd1525a9, {s['documents_encoded']} documents", 1,
            s["wall_s"], s["wall_s"], s["wall_s"], s["run_id"],
            f"texts_per_s={s['texts_per_s']};commits={s['commits']}", step_names=["d_search"])
    for flow, f in summary.get("flows", {}).items():
        ids = ";".join(r["run_id"] for r in f["runs"])
        e_steps = [f"e_{flow}_r{r}" for r in (1, 2, 3)]
        add(f"{TAG}_flow_{flow}_in_request",
            f"flow {flow}: in-request per event (3 runs x 5 events)", 3,
            f["in_request_s_50"], f["in_request_s_50"], f["in_request_s_95"], ids,
            step_names=e_steps)
        add(f"{TAG}_flow_{flow}_fully_matchable",
            f"flow {flow}: time to fully matchable per event, measured (no modelled wait)", 3,
            f["fully_matchable_s_50"], f["fully_matchable_s_50"], f["fully_matchable_s_95"], ids,
            step_names=e_steps)
    if summary.get("importtime"):
        it = summary["importtime"]
        add(f"{TAG}_worker_importtime", "worker tick imports (-X importtime, worker venv)", 1,
            it["total_s"], it["total_s"], it["total_s"], "", f"modules={it['modules']}",
            step_names=["f_importtime"])
    if summary.get("ingest"):
        g = summary["ingest"]
        add(f"{TAG}_ingest_b0", f"load_product_docs, {g['pdfs_found']} PDFs on a clone", 1,
            g["wall_s"], g["wall_s"], g["wall_s"], g["run_id"],
            f"chunks={g['chunks']};chunks_per_s={g['chunks_per_s']}", step_names=["g_ingest"])
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--csv", action="store_true")
    p.add_argument("--tag", default="baseline")
    a = p.parse_args()
    global TAG
    TAG = a.tag
    pre = j(t("preflight"))
    steps = step_cpu()
    summary: dict = {"preflight": {k: v for k, v in pre.items() if k != "cpu_load"},
                     "cpu_load": {k: v for k, v in pre["cpu_load"].items() if k != "samples"}}
    gen = generate(["a_dry_r1", "a_dry_r2", "a_dry_r3"])
    summary["generate"] = gen
    summary["generate_stage_table"] = stage_table(gen)
    summary["pooled"] = any(s["span"] == "m2.task" for s in spans_of(gen["runs"][0]["run_id"]))
    split = {k: statistics.median(r["score_split"].get(k, 0.0) for r in gen["runs"])
             for k in gen["runs"][0]["score_split"]}
    summary["score_split"] = split
    summary["steps"] = steps
    summary["profile"] = pre.get("profile", {})  # BASELINE.md quotes profile["description"]
    if (DATA / t("b_apply")).is_file():
        summary["apply"] = generate(["b_apply"])
        db = j(f"{TAG}_b_apply_db.json")
        summary["apply_db"] = {**db, "rows_written": sum(t["rows_delta"] for t in db["tables"].values()),
                               "mb_written": round(sum(t["mb_delta"] for t in db["tables"].values()), 2)}
    for key, label in (("pyinstrument", "c_pyinstrument"), ("cprofile", "c_cprofile_summary"),
                       ("search", "d_search"), ("e5_manifest", "d_e5_manifest"),
                       ("importtime", "f_importtime"), ("ingest", "g_ingest")):
        name = t(label)
        if (DATA / name).is_file():
            summary[key] = j(name)
    pyi = summary.get("pyinstrument", {}).get("pyinstrument")
    if pyi and (REPO / pyi["html"]).is_file():  # self time with "[self]" credited to its parent
        pyi.update(pyinstrument_top(REPO / pyi["html"].replace("\\", "/")))
    if (DATA / f"{TAG}_f_importtime.txt").is_file():
        summary["import_packages"] = import_packages(DATA / f"{TAG}_f_importtime.txt")
    if summary.get("ingest"):
        summary["ingest_stages"] = ingest_stages(summary["ingest"]["run_id"])
    summary["flows"] = flows()
    summary["checks"] = {c: ("PASS" if j(t(f"check_{c}")).get("ok") else "FAIL")
                         for c in ("same_scores", "same_exclusions", "same_opportunities",
                                   "same_stored") if (DATA / t(f"check_{c}")).is_file()}
    figs = [fig_stages(gen, summary.get("apply")), fig_campaigns(gen), fig_score_split(split)]
    if summary["flows"]:
        figs.append(fig_flows(summary["flows"]))
    summary["figures"] = [str(f.relative_to(REPO)).replace("\\", "/") for f in figs]
    (DATA / f"{TAG}_summary.json").write_text(json.dumps(summary, indent=1, default=str) + "\n",
                                                encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("generate_stage_table", "score_split", "checks")},
                     indent=1, default=str))
    if a.csv:
        with open(T5 / "results.csv", "a", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(csv_rows(summary, pre, steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
