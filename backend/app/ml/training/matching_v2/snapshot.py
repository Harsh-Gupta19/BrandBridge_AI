"""The Monastery matching snapshot v2 (P9): aggregates of Matching v2 in the v1 snapshot format. Pure.

Aggregates only: no ids, names, handles, emails, captions, brief text or per-pair rows; checked by v1's privacy check
(`matching_experiment.snapshot.privacy_problems`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from app.ml.training.matching_experiment.snapshot import BARE_AT_K, estimate, privacy_problems

VERSION = 2
METRICS = ("ndcg_mutual", "ndcg_brand", "ndcg_creator", "mismatch")
DEVIATIONS = ("N01", "N07", "N08", "N09", "N13", "N14", "N15")
NOTES = [
    "Aggregates only: no ids, names, handles, emails, captions, brief text or per-pair rows.",
    "Validated against AI judges (Claude + second family), not humans (N09). The test judge (ChatGPT-6.2 Astra) is a "
    "different OpenAI version from the Gate 2 check judge (GPT-5) (N19).",
    "Selection = B0 (content off, v1 M51); V2a is the strongest rejected arm and every V2a result is descriptive.",
]


def strip_paths(obj: Any) -> Any:
    """Keys or values that are private (.local) paths reduced to their file name."""
    def name(x: Any) -> Any:
        return x.rsplit("/", 1)[-1] if isinstance(x, str) and x.startswith(".local/") else x
    if isinstance(obj, Mapping):
        return {name(k): strip_paths(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [strip_paths(v) for v in obj]
    return name(obj)


def decision_rows(text: str) -> list[dict[str, str]]:
    """{id, date, decision} for every N-row of the v2 decision table (a bare "@5" written as "top-5")."""
    rows = []
    for line in text.splitlines():
        m = re.match(r"^\| (N\d+) \| (\d{4}-\d{2}-\d{2}) \| (.*) \|$", line)
        if m:
            rows.append({"id": m.group(1), "date": m.group(2), "decision": BARE_AT_K.sub(r"top-\1", m.group(3))})
    return rows


def headline(h: Mapping[str, Any]) -> dict[str, Any]:
    """A P5 comparison headline, estimates only."""
    return {"a_mutual": h["a_mutual"], "b_mutual": h["b_mutual"],
            **{k: estimate(h[k]) for k in ("diff_mutual", "diff_brand", "diff_creator", "diff_mismatch",
                                            "stratified_diff", "within_source", "cross_source")},
            "per_source_b_minus_a": h["per_source_b_minus_a"], "adopted": h["adopt"]}


def rq1(report: Mapping[str, Any]) -> dict[str, Any]:
    dims = report["dimensions"]
    return {"campaigns": report["campaigns"],
            "f1": {d: {"f1": v["f1"], "ci95": v["f1_ci95"], **({"top1": v["top1"]} if "top1" in v else {})}
                   for d, v in dims.items()},
            "gate_1": {k: report["gate_1"][k] for k in ("threshold", "passed", "dropped")}}


def p8(test: Mapping[str, Any]) -> dict[str, Any]:
    def block(part):
        return {view: {"campaigns": v["campaigns"], "B0_mutual": estimate(v["B0"]["ndcg_mutual"]),
                       "V2a_mutual": estimate(v["V2a"]["ndcg_mutual"]),
                       "V2a_minus_B0": {t: estimate(v["V2a_minus_B0"][t]) for t in METRICS}}
                for view, v in part.items() if isinstance(v, Mapping)}

    return {"model": test["model"], "pairs": test["pairs"],
            **{p: block(test[p]) for p in ("all_campaigns", "gold", "non_gold", "v1_human_guard")}}


def build(reports: Mapping[str, Mapping[str, Any]], decisions_text: str, record: Mapping[str, Any],
          record_sha256: str, meta: Mapping[str, Any]) -> dict[str, Any]:
    """The snapshot document."""
    rows = decision_rows(decisions_text)
    by_id = {r["id"]: r for r in rows}
    gate2 = reports["gate2"]
    control = reports["control"]
    labels = reports["labels"]
    p5 = reports["p5"]
    p5b = reports["p5b"]
    return {
        "name": f"monastery_matching_snapshot_v{VERSION}",
        "schema": f"monastery_matching_snapshot/{VERSION}",
        "phase": 9, "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(), "notes": NOTES,
        "meta": {**meta, "record_sha256": record_sha256},
        "selection": strip_paths({"selected": record["selected"], "strongest_rejected": record["strongest_rejected"]}),
        "baselines": {"b0_parity_m38": reports["parity"]},
        "questions": {
            "RQ1": rq1(reports["rq1"]),
            "RQ2": {"part1": {k: {s: {x: gate2["rq2_part1"][k][s][x] for x in
                                       ("quadratic_kappa", "kappa_ci95", "exact", "within_1", "mean_difference_b_minus_a")}
                                  for s in ("brand", "creator")} for k in ("second_vs_v1", "claude_vs_v1")},
                    "control_content_effect": {s: {x: control["content_effect_without_vs_with"][s][x] for x in
                                                   ("quadratic_kappa", "kappa_ci95", "exact", "within_1",
                                                    "mean_difference_b_minus_a")} for s in ("brand", "creator")},
                    "control_judge_prompt_effect": {s: {x: control["judge_prompt_effect_v1_vs_without"][s][x] for x in
                                                        ("quadratic_kappa", "kappa_ci95", "exact", "within_1",
                                                         "mean_difference_b_minus_a")} for s in ("brand", "creator")},
                    "part2": {g: {"pairs": v["pairs"], **{s: {x: v[s][x] for x in ("quadratic_kappa", "exact",
                                                                                   "within_1",
                                                                                   "mean_difference_b_minus_a")}
                                                          for s in ("brand", "creator") if s in v}}
                              for g, v in p5["rq2_part2"].items()}},
            "RQ3_RQ4_tournament": {"steps": [{"step": s["step"], **headline(s["headline"])} for s in p5["steps"]],
                                   "b1_reference": headline(p5["b1_vs_b0"]["headline"]),
                                   "secondary_views": {s["step"]: {v: {"diff_mutual": estimate(x["diff_mutual"]),
                                                                       "adopted": x["adopt"]}
                                                                   for v, x in s["secondary"].items()}
                                                       for s in p5["steps"]},
                                   "separation_s8_s9": p5["separation"], "final": p5["final"]["arm"]},
            "ablations_on_V2a": {g: {"diff_mutual": estimate(h["diff_mutual"]), "diff_brand": estimate(h["diff_brand"]),
                                     "diff_creator": estimate(h["diff_creator"])}
                                 for g, h in p5b["ablations_on_V2a"].items()},
            "V3_on_V2a": {"l2": p5b["v3_on_v2a"]["fit"]["l2"], "rows": p5b["v3_on_v2a"]["fit"]["rows"],
                          "vs_V2a": headline(p5b["v3_on_v2a"]["vs_V2a"]), "vs_B0": headline(p5b["v3_on_v2a"]["vs_B0"])},
            "RQ5_arm_G_on_V2a": {split: {"campaigns": x["campaigns"],
                                         "diff": {t: estimate(x["diff"][t]) for t in METRICS}}
                                 for split, x in p5b["arm_g_on_v2a"]["results"].items()}},
        "gates": {"gate_1": rq1(reports["rq1"])["gate_1"],
                  "gate_2": {"decision": gate2["gate_2"]["decision"],
                             "claude_vs_second": {s: {x: gate2["gate_2"]["claude_vs_second"][s][x] for x in
                                                      ("quadratic_kappa", "kappa_ci95", "exact", "within_1")}
                                                  for s in ("brand", "creator")},
                             "unsure": gate2["unsure"]},
                  "gate_3": {"record_sha256": record_sha256, "n": "N17"}},
        "judge_labels": {"summary": labels["summary"], "drift": {s: {x: labels["drift"][s][x] for x in
                                                                     ("quadratic_kappa", "kappa_ci95", "exact",
                                                                      "within_1")} for s in ("brand", "creator")},
                         "repeats": labels["repeats_rated"], "distribution": labels["distribution"]},
        "coverage_p4": {arm: {s: v for s, v in (r["coverage"] or {}).items() if s.startswith("S")}
                        for arm, r in reports["p4"]["arms"].items() if r.get("coverage")},
        "phase8_test": p8(reports["p8"]),
        "decisions": rows,
        "deviations": [by_id[n] for n in DEVIATIONS if n in by_id],
    }


def check(snapshot: Any) -> list[str]:
    """v1's privacy check on the snapshot."""
    return privacy_problems(snapshot)
