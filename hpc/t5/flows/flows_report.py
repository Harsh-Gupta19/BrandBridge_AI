"""Analyse flow-harness runs: step tables, waterfalls, in-request/background/freshness bars, and
results.csv rows. Reads hpc/t5/reports/data/flows_<flow>_<run_id>.json and the run's spans.

    hpc/t5/.venv/Scripts/python hpc/t5/flows/flows_report.py RUN_ID [RUN_ID ...] [--csv]

Per step (from the flow.step span and its descendants): wall, in-request = wall minus the
BackgroundTask spans that ran inside the call (TestClient runs them before returning), background,
SQL n/ms, LLM calls, rows written, and outcomes (deadline: campaign.confirm outcome; explanation
source). Writes reports/data/flows_summary_<flow>.json, figures/flows_waterfall_<flow>.png,
figures/flows_stacked.png and prints markdown tables.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

T5 = Path(__file__).resolve().parents[1]
REPO = T5.parents[1]
DATA = T5 / "reports" / "data"
FIG = T5 / "figures"
BACKGROUND = ("creator.sync.read_account", "ingest.background", "search.refresh_on_save")
KIND_COLOR = {"in_request": "#257de0", "background": "#f47230", "batch": "#00b894",
              "operator": "#f2a600", "prep": "#bdbdbd"}
INK, MUTED = "#191919", "#666666"
MACHINE = "i5-6300U 2C/4T, Windows 10"
# "Fully matchable": the step after which the new entity is in recommendations with every
# signal (A: generated in the confirm request; B: second opportunities refresh after the worker
# tick, search vector and clusters; C: brand search vector after the corpus rebuild).
FULLY_MATCHABLE_AT = {"campaign": "A3", "creator": "B5b", "brand": "C4"}
# Modelled wait before the work starts: the */5 worker cron for flow B (0 = tick starts at once,
# 150 = mean, 300 = worst). Flow C's ML steps have no schedule in the app (operator scripts),
# so the same values there mean "if they ran on a */5 schedule". Flow A has no wait.
TICK_WAIT_S = (0, 150, 300)
WAIT_APPLIES = {"campaign": False, "creator": True, "brand": True}


def freshness(flow: str, rows: list[dict]) -> dict[int, float]:
    """Per event: seconds from the first step's start to the end of the fully-matchable step
    (measured part, no modelled wait)."""
    target, out = FULLY_MATCHABLE_AT[flow], {}
    for e in sorted({r["event"] for r in rows}):
        sel = [r for r in rows if r["event"] == e and r["kind"] != "prep"]
        ends = [r["start_s"] + r["wall_s"] for r in sel if r["step"] == target]
        if sel and ends:
            out[e] = max(ends) - min(r["start_s"] for r in sel)
    return out


def top_steps(table: list[dict], k: int = 3) -> list[dict]:
    return sorted((t for t in table if t["kind"] != "prep"), key=lambda t: -t["mean_s"])[:k]


def load(run_id: str) -> tuple[dict, list[dict]]:
    summary = next(json.loads(p.read_text(encoding="utf-8"))
                   for p in DATA.glob(f"flows_*_{run_id}.json"))
    from harness import load_spans  # parent and child-process span files

    spans = load_spans(run_id)
    return summary, [s for s in spans if s.get("type") == "span"]


def analyse(summary: dict, spans: list[dict]) -> list[dict]:
    kids: dict[str, list[dict]] = defaultdict(list)
    for s in spans:
        if s.get("parent_id"):
            kids[s["parent_id"]].append(s)

    def descendants(sid: str) -> list[dict]:
        out, stack = [], list(kids.get(sid, ()))
        while stack:
            s = stack.pop()
            out.append(s)
            stack.extend(kids.get(s["span_id"], ()))
        return out

    def top_background(sid: str) -> list[dict]:
        out, stack = [], list(kids.get(sid, ()))
        while stack:
            s = stack.pop()
            if s["span"] in BACKGROUND:
                out.append(s)
            else:
                stack.extend(kids.get(s["span_id"], ()))
        return out

    steps = [s for s in spans if s["span"] == "flow.step" and s.get("flow") == summary["flow"]]
    t0 = min((s["ts_start"] for s in steps), default=0.0)
    rows = []
    for s in sorted(steps, key=lambda x: x["ts_start"]):
        a, desc = s["attrs"], descendants(s["span_id"])
        bg = sum(b["wall_s"] for b in top_background(s["span_id"]))
        # ML steps run in a worker-venv child process: its root span carries the child's SQL
        # (rolled up) and the split into interpreter start, imports and the work itself.
        child = [d for d in desc if d["span"] == "flow.ml_process"]
        imp = [d for d in desc if d["span"] == "flow.ml_import"]
        ml = None
        if child:
            c = child[0]
            ml = {"process_s": c["wall_s"], "import_s": imp[0]["wall_s"] if imp else 0.0,
                  "interpreter_start_s": c["attrs"].get("interpreter_start_s"),
                  "spawn_exit_s": s["wall_s"] - c["wall_s"]}
            ml["work_s"] = ml["process_s"] - ml["import_s"]
        confirm = [d["attrs"].get("outcome") for d in desc if d["span"] == "campaign.confirm"]
        rows.append({
            "event": a.get("event"), "step": a.get("step"), "kind": a.get("kind"),
            "start_s": s["ts_start"] - t0, "wall_s": s["wall_s"],
            "in_request_s": s["wall_s"] - bg if a.get("kind") == "in_request" else 0.0,
            "background_s": bg,
            "sql_n": s["sql_n"] + sum(c["sql_n"] for c in child),
            "sql_ms": s["sql_ms"] + sum(c["sql_ms"] for c in child),
            "llm_n": s["llm_n"] + sum(c["llm_n"] for c in child), "ml": ml,
            "rows": s["rows"] + sum(d["rows"] for d in desc),
            "status": a.get("status"), "source": a.get("source"), "mode": a.get("mode"),
            "confirm_outcome": confirm[0] if confirm else None,
            "enc_n": s.get("enc_n", 0),
        })
    labels = {(r["event"], r["step"]): r for r in summary["steps"]}
    for r in rows:
        r["label"] = labels.get((r["event"], r["step"]), {}).get("label", r["step"])
    return rows


def per_event(rows: list[dict]) -> dict[int, dict[str, float]]:
    out: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        if r["kind"] == "prep":
            continue
        e = out[r["event"]]
        e["in_request_s"] += r["in_request_s"]
        e["background_s"] += r["background_s"]
        if r["kind"] in ("batch", "operator"):
            e[r["kind"] + "_s"] += r["wall_s"]
    return out


def step_table(rows: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for r in rows:
        if r["step"] not in groups:
            order.append(r["step"])
        groups[r["step"]].append(r)
    ev = per_event(rows)
    flow_total = statistics.mean(sum(v for k, v in e.items()) for e in ev.values()) if ev else 1
    table = []
    for step in order:
        g = groups[step]
        events = sorted({r["event"] for r in g})
        per_ev = [sum(r["wall_s"] for r in g if r["event"] == e) for e in events]
        table.append({
            "step": step, "label": g[0]["label"], "kind": g[0]["kind"], "calls": len(g),
            "mean_s": statistics.mean(per_ev), "min_s": min(per_ev), "max_s": max(per_ev),
            "p50_s": statistics.median(per_ev),
            "share": (statistics.mean(per_ev) / flow_total) if g[0]["kind"] != "prep" else None,
            "bg_s": statistics.mean([sum(r["background_s"] for r in g if r["event"] == e)
                                     for e in events]),
            "sql_n": statistics.mean([sum(r["sql_n"] for r in g if r["event"] == e)
                                      for e in events]),
            "sql_ms": statistics.mean([sum(r["sql_ms"] for r in g if r["event"] == e)
                                       for e in events]),
            "llm_n": sum(r["llm_n"] for r in g) / len(events),
            "rows": sum(r["rows"] for r in g) / len(events),
            "sources": sorted({r["source"] for r in g if r["source"]}),
            "confirm": [r["confirm_outcome"] for r in g if r["confirm_outcome"]],
            "per_event_s": per_ev,
        })
    return table


def fmt(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.2f} s"


def markdown(summary: dict, table: list[dict], ev: dict) -> str:
    lines = ["| Step | What | Who waits | Mean (per event) | Min–max | % of flow | "
             "Background in call (s) | SQL n / ms | LLM n | Rows |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for t in table:
        share = "–" if t["share"] is None else f"{t['share']:.0%}"
        lines.append(f"| {t['step']} | {t['label']} | {t['kind']} | {fmt(t['mean_s'])} | "
                     f"{fmt(t['min_s'])}–{fmt(t['max_s'])} | {share} | {t['bg_s']:.3f} | "
                     f"{t['sql_n']:.0f} / {t['sql_ms']:.0f} | {t['llm_n']:.1f} | "
                     f"{t['rows']:.0f} |")
    return "\n".join(lines)


def waterfall(summary: dict, rows: list[dict], event: int = 0) -> Path:
    sel = [r for r in rows if r["event"] == event]
    t0 = min(r["start_s"] for r in sel)
    fig, ax = plt.subplots(figsize=(10, 0.42 * len(sel) + 1.6), dpi=150)
    for y, r in enumerate(sel):
        start = r["start_s"] - t0
        if r["kind"] == "in_request" and r["background_s"]:
            ax.barh(y, r["in_request_s"], left=start, color=KIND_COLOR["in_request"],
                    height=0.6, edgecolor="white", linewidth=1)
            ax.barh(y, r["background_s"], left=start + r["in_request_s"],
                    color=KIND_COLOR["background"], height=0.6, edgecolor="white", linewidth=1)
        else:
            ax.barh(y, r["wall_s"], left=start, color=KIND_COLOR.get(r["kind"], "#999999"),
                    height=0.6, edgecolor="white", linewidth=1)
        note = r["source"] or r["confirm_outcome"] or ""
        ax.text(start + r["wall_s"] + 0.05, y, f"{fmt(r['wall_s'])} {note}".strip(),
                va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(sel)), [f"{r['step']}  {r['label'][:52]}" for r in sel], fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("seconds since the event started (s)", color=INK)
    ax.set_title(f"Flow {summary['flow']}: event {event + 1} ({'cold' if event == 0 else 'warm'})"
                 f" waterfall", color=INK, fontsize=10, loc="left")
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in KIND_COLOR.values()]
    ax.legend(handles, ["in-request (user waits)", "background (BackgroundTask)",
                        "batch (worker cron)", "operator script", "fixture prep (untimed)"],
              frameon=False, fontsize=7, loc="upper right")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_xlim(0, max(r["start_s"] - t0 + r["wall_s"] for r in sel) * 1.25)
    tag = "CONTENDED" if summary.get("contended") else "no other job seen at start"
    fig.text(0.01, 0.01, f"run {summary['run_id']} · {MACHINE} · smoke · {tag} · "
             f"frozen as_of {summary['as_of']} · fake LLM 1.85 s", fontsize=6.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    suffix = "" if event == 0 else f"_event{event + 1}"
    out = FIG / f"flows_waterfall_{summary['flow']}{suffix}.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def stacked(per_flow: dict[str, dict[str, float]]) -> Path:
    parts = [("in_request_s", "in-request (user waits)", KIND_COLOR["in_request"]),
             ("background_s", "background (BackgroundTask)", KIND_COLOR["background"]),
             ("batch_s", "worker tick (batch, cron */5)", KIND_COLOR["batch"]),
             ("operator_s", "operator scripts (search vector, clusters, embeddings)",
              KIND_COLOR["operator"])]
    flows = list(per_flow)
    fig, ax = plt.subplots(figsize=(9, 1.8 + 0.8 * len(flows)), dpi=150)
    for y, f in enumerate(flows):
        left = 0.0
        for key, _, color in parts:
            v = per_flow[f].get(key, 0.0)
            ax.barh(y, v, left=left, color=color, height=0.55, edgecolor="white", linewidth=2)
            if v > 1.5:
                ax.text(left + v / 2, y, f"{v:.1f}", ha="center", va="center", fontsize=7,
                        color=INK)
            left += v
        ax.text(left + 0.3, y, f"{left:.1f} s", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(flows)), flows, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per event, median of the 5 smoke events (s)", color=INK)
    ax.set_title("Per flow: what the user waits for, what runs after, and the freshness delay",
                 color=INK, fontsize=10, loc="left")
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in parts],
              [n for _, n, _ in parts], frameon=False, fontsize=7, loc="upper center",
              bbox_to_anchor=(0.5, -0.32), ncol=2)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, f"{MACHINE} · smoke · B and C contended (RAG eval job running) · "
             "modelled worker wait excluded (0/150/300 s in the report)", fontsize=6.5,
             color=MUTED)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    out = FIG / "flows_stacked.png"
    fig.savefig(out)
    plt.close(fig)
    return out


def csv_rows(summary: dict, table: list[dict]) -> list[list[Any]]:
    meta = summary.get("run_meta", {})
    flags = ";".join(["smoke(1 repeat)", "frozen_date=" + summary["as_of"], "fake_llm=1.85s",
                      "clone=" + summary["clone"], "contended" if summary.get("contended")
                      else "no_other_job_at_start", "git_dirty(harness uncommitted)",
                      "span_timestamps_on_frozen_clock(durations real)"])
    out = []
    for t in table:
        if t["kind"] == "prep":
            continue
        vals = sorted(t["per_event_s"])
        p95 = vals[min(len(vals) - 1, round(0.95 * (len(vals) - 1)))]
        out.append([f"flows_{summary['flow']}_{t['step']}",
                    f"{t['label']} ({t['kind']}); {len(vals)} events, {t['calls']} calls",
                    1, f"{statistics.mean(vals):.6f}", "", "", f"{t['p50_s']:.6f}",
                    f"{p95:.6f}", meta.get("git_sha", ""), meta.get("manifest", ""),
                    meta.get("lock_hash", ""), "", meta.get("cpu_model", ""), 2,
                    "host 2c/4t 15.9GiB; docker_vm=4cpu/7.7GiB", flags, summary["run_id"],
                    meta.get("ts_utc", "")])
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("run_ids", nargs="+")
    p.add_argument("--csv", action="store_true", help="append step rows to results.csv")
    a = p.parse_args()
    per_flow: dict[str, dict[str, float]] = {}
    for run_id in a.run_ids:
        summary, spans = load(run_id)
        meta = next((json.loads(x) for x in (REPO / "profiles" / "spans" / f"{run_id}.jsonl")
                     .read_text(encoding="utf-8").splitlines() if '"type": "meta"' in x), {})
        summary["run_meta"] = {"cpu_model": meta.get("cpu_model", ""),
                               "lock_hash": meta.get("env_lock_hash", ""),
                               "git_sha": summary.get("git_sha", ""),
                               "manifest": summary.get("manifest", ""),
                               "ts_utc": summary.get("ts_utc", "")}
        rows = analyse(summary, spans)
        table = step_table(rows)
        ev = per_event(rows)
        n = max(len(ev), 1)
        mean = {k: sum(e.get(k, 0.0) for e in ev.values()) / n
                for k in ("in_request_s", "background_s", "batch_s", "operator_s")}
        fresh = freshness(summary["flow"], rows)
        mean["fully_matchable_measured_s"] = (statistics.mean(fresh.values()) if fresh
                                              else float("nan"))
        mean["freshness_s"] = mean["batch_s"] + mean["operator_s"]
        waits = TICK_WAIT_S if WAIT_APPLIES[summary["flow"]] else (0,)
        mean["fully_matchable_with_wait_s"] = {
            w: mean["fully_matchable_measured_s"] + w for w in waits}
        mean["top3"] = [(t["step"], t["label"], round(t["mean_s"], 3)) for t in top_steps(table)]
        # Medians over the events: robust to a one-off cold step (e.g. flow C's first corpus
        # rebuild re-encodes vectors built with an older E5 revision). The stacked bar uses these.
        med = {k: statistics.median(e.get(k, 0.0) for e in ev.values())
               for k in ("in_request_s", "background_s", "batch_s", "operator_s")}
        med["freshness_s"] = med["batch_s"] + med["operator_s"]
        med["fully_matchable_measured_s"] = statistics.median(fresh.values()) if fresh else 0.0
        mean["median"] = med
        mean["event1"] = {**{k: ev[min(ev)].get(k, 0.0) for k in med if k in ev[min(ev)]},
                          "fully_matchable_measured_s": fresh.get(min(ev), 0.0)}
        mean["contended"] = bool(summary.get("contended"))
        per_flow[summary["flow"]] = med
        waterfall(summary, rows, 0)
        if summary["flow"] == "brand":  # event 1: full re-encode
            waterfall(summary, rows, 1)
        (DATA / f"flows_summary_{summary['flow']}.json").write_text(json.dumps(
            {"run_id": run_id, "per_event": ev, "mean": mean, "table": table,
             "fully_matchable_per_event_s": fresh, "contended": summary.get("contended"),
             "other_jobs": summary.get("other_jobs"),
             "rows": rows}, indent=1, default=str), encoding="utf-8")
        print(f"\n## {summary['flow']} ({run_id})\n")
        print(markdown(summary, table, ev))
        print("\nper event:", {e: {k: round(v, 3) for k, v in d.items()} for e, d in ev.items()})
        print("mean:", json.dumps(mean, default=str))
        if a.csv:
            with open(T5 / "results.csv", "a", encoding="utf-8", newline="") as f:
                csv.writer(f, lineterminator="\n").writerows(csv_rows(summary, table))
    stacked(per_flow)


if __name__ == "__main__":
    sys.exit(main())
