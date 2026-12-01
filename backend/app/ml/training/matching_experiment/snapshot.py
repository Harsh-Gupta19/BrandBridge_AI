"""The Monastery matching snapshot (M06): aggregates of the matching experiment for the Monastery viewer.

Built from the run reports (private, local), the committed dataset manifest, the selection record and the
decision log; written to `docs/ml/matching-experiment/monastery_matching_snapshot_v1.json`. Follows the
envelope of the content experiment's snapshots (name, schema, phase, generated_at, notes, meta, data,
per-phase sections, decisions, deviations). Bulky per-variant `detail` blocks are dropped; the result must
pass the content snapshots' privacy check (no ids, emails, links or handles, no per-pair fields).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

VERSION = 1
METRICS = ("ndcg_mutual", "ndcg_brand", "ndcg_creator", "mismatch")
VIEWS = ("all", "in_sample", "clean")
BARE_AT_K = re.compile(r"(?<![\w.])@(\d+)\b")  # "at @5" in decision text reads as a handle to the privacy check

FINDINGS = (
    {"id": "D1", "kind": "defect", "m": ["M37", "M56"],
     "text": ("R4 (language) compares ISO codes with Output03 language-group keys, so it never finds the required "
              "language once content models are active: with content on, 1,743 of 1,800 ELIGIBLE validation pairs "
              "(about 97 %) become REVIEW and Discover, which stores ELIGIBLE pairs only, would hide them. Fix: map ISO "
              "codes to the groups (the approved mapping changes 4 pairs).")},
    {"id": "D2", "kind": "defect", "m": ["M62"],
     "text": ("creator_hard_boundary_cap (0.2) is configured and validated but read by no code; live Sc has no cap "
              "(the only 0.2 cap is a literal in the unused reciprocal.creator_side); pay below the creator's minimum "
              "rate lowers Sc only through pay_fit's weight.")},
    {"id": "D3", "kind": "defect", "m": ["M03"],
     "text": ("The committed deal-model-remap-v1 agrees with the shared database's bulk remap for only 368 of 820 "
              "creators; preferred_models was imported instead.")},
    {"id": "G1", "kind": "gap", "m": ["M54"],
     "text": ("CONTENT_TYPE as a hard FAIL removes about 10-11 % of the AI raters' mutual positives on its own "
              "(v4 train 47 of 421, v4 validation 8 of 77); a REVIEW instead of FAIL is suggested.")},
    {"id": "G2", "kind": "gap", "m": ["M44"],
     "text": ("Subcategory is stored but unused in matching; editorial format (and subject tags, the commercial-intent "
              "label) are not summarised into creator profiles.")},
    {"id": "G3", "kind": "gap", "m": ["M44"],
     "text": "The LLM brief parser exists but no frontend calls it; the live parser is rule-based (brief-rules-0.3)."},
    {"id": "G4", "kind": "gap", "m": ["M44"],
     "text": "Unused brief fields: budget_min, target ages, extraction confidence and subject tags; category and "
             "attendance_city are always empty from the reader."},
    {"id": "G5", "kind": "gap", "m": ["M55"],
     "text": ("Campaigns without a per-creator budget leave budget_fit and pay_fit missing (19-30 % of labelled "
              "pairs); the AI raters rate those pairs positive far less often (v4 validation 7.8 % vs 38.8 %).")},
)


def strip_detail(obj: Any) -> Any:
    """`obj` without any `detail` block (the bulky per-variant summaries)."""
    if isinstance(obj, Mapping):
        return {k: strip_detail(v) for k, v in obj.items() if k != "detail"}
    if isinstance(obj, list):
        return [strip_detail(v) for v in obj]
    return obj


def estimate(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """{mean, ci95, n} of a bootstrap estimate (None when absent)."""
    if not value:
        return None
    return {"mean": value.get("mean"), "ci95": value.get("ci95"), "n": value.get("n")}


def combined(summary: Mapping[str, Any], view: str = "all") -> dict[str, Any]:
    """The combined-validation mutual / brand / creator NDCG@5 of one summary (per view)."""
    block = summary[view]["combined"]
    return {m: estimate(block.get(m)) for m in METRICS[:3]}


def difference(result: Mapping[str, Any]) -> dict[str, Any]:
    """A comparison's paired differences (combined, v4, v5; stratified when present) and the rule's verdict."""
    diff = result["differences"]["all"]
    out = {"combined": {m: estimate(diff["combined"].get(m)) for m in METRICS[:3]},
           "v4_mutual": estimate(diff["v4"]["ndcg_mutual"]), "v5_mutual": estimate(diff["v5"]["ndcg_mutual"]),
           "in_sample_mutual": estimate(result["differences"]["in_sample"]["combined"]["ndcg_mutual"]),
           "clean_mutual": estimate(result["differences"]["clean"]["combined"]["ndcg_mutual"]),
           "adopted": result["decision"]["adopt"]}
    if "stratified" in diff:
        out["stratified_mutual"] = estimate(diff["stratified"]["ndcg_mutual"])
    return out


def questions(p4: Mapping, mq3: Mapping, on_off: Mapping, p5: Mapping, p6: Mapping) -> dict[str, Any]:
    """MQ1-MQ7 headline numbers (combined validation, all creators) and their decisions."""
    mq1 = p4["mq1"]
    mq2 = p4["mq2"]
    q7 = p6["mq7"]
    return {
        "MQ1": {"m": "M40", "descriptive": True, "levels": {g: combined(s) for g, s in mq1["summaries"].items()},
                "on_minus_off": {g: {m: estimate(d["differences"]["all"]["combined"].get(m)) for m in METRICS[:3]}
                                 for g, d in mq1["on_minus_off"].items()}},
        "MQ2": {"m": "M41", "levels": {g: combined(s) for g, s in mq2["summaries"].items()},
                "new_vs_old": difference(mq2["new_vs_old"]),
                "oracle_minus_new": estimate(mq2["oracle_vs_new"]["differences"]["all"]["combined"]["ndcg_mutual"]),
                "decision": "OLD stays"},
        "content_on_vs_off": {"m": "M43", "levels": {g: combined(s) for g, s in on_off["summaries"].items()},
                              "on_vs_off": difference(on_off["on_vs_off"]), "decision": "content off"},
        "MQ3": {"m": "M42", "levels": {g: combined(s) for g, s in mq3["summaries"].items()},
                "summary_vs_profile": difference(mq3["summary_vs_profile"]),
                "mix_vs_profile": difference(mq3["mix_vs_profile"]), "decision": "profile categories"},
        "MQ4": {"m": "M45", "baseline": combined(p5["mq4"]["baseline"]), "learned": combined(p5["mq4"]["learned"]),
                "learned_vs_scoring_v2": difference(p5["mq4"]), "weights": p5["mq4"]["refit"]["brand"],
                "decision": "scoring-v2 brand weights stay"},
        "MQ5": {"m": "M46", "variants": {n: {"weights": v["refit"]["creator"], "l2": v["refit"]["l2"],
                                             "vs_hand": difference(v),
                                             "without_circular": difference(p5["circularity"]["variants"][n])}
                                         for n, v in p5["mq5"]["variants"].items()},
                "decision": "hand creator weights stay"},
        "MQ6": {"m": "M49", "weighted_share": p6["mq6"]["weighted_share"]["share"],
                "vs_harmonic": {n: difference(r) for n, r in p6["mq6"]["results"].items()},
                "decision": p6["mq6"]["chosen"]},
        "MQ7": {"m": "M50", "vs_lr_v4": {n: {**difference(r), "decomposition": {
                    k: estimate(r["decomposition"][k]) for k in ("total", "within_source", "cross_source")},
                    "without_circular": difference(r["without_circular"])} for n, r in q7["results"].items()},
                "lambdamart": {n: {"setting": f["setting"], "rows": f["n_rows"], "groups": f["n_groups"],
                                   "importances_top": dict(list(f["importances"].items())[:9])}
                               for n, f in q7["lambdamart"].items()},
                "decision": "logistic regression on v4 (scoring-v2)"},
    }


def mq8(p7: Mapping[str, Any]) -> dict[str, Any]:
    """MQ8 (descriptive): ablations, thresholds, false exclusions, slices, missingness, R4, documents, rank
    movement; the compact tables only."""
    return {"m": ["M52", "M53", "M54", "M55", "M56", "M57", "M58"],
            "ablations": {f: v["table"] for f, v in p7["ablations"].items()},
            "gate": strip_detail(p7["gate"]),
            "rescale": strip_detail(p7["rescale"]),
            "sponsored": strip_detail(p7["sponsored"]),
            "false_exclusions": {s: {"rules": {r: v for r, v in x["rules"].items() if v},
                                     **{k: v for k, v in x.items() if k != "rules"}}
                                 for s, x in p7["false_exclusions"].items()},
            "slices": slices(p7["slices"]),
            "missingness": {"budget_fit_vs_label": p7["missingness"]["budget_fit_vs_label"],
                            "rates": p7["missingness"]["rates"]},
            "r4": strip_detail(p7["r4"]),
            "documents": strip_detail(p7["documents"]),
            "rank_movement": p7["rank_movement"]}


def slices(report: Mapping[str, Any]) -> dict[str, Any]:
    """Per slice value: campaigns, pairs, mutual NDCG@5 and its random baseline (combined, all creators)."""
    out: dict[str, Any] = {}
    for kind, values in report.items():
        out[kind] = {}
        for value, block in values.items():
            c = block["combined"]["all"]
            out[kind][value] = {"campaigns": c["campaigns"], "pairs": c.get("pairs"),
                                "ndcg_mutual": estimate(c.get("ndcg_mutual")), "random_mutual": c.get("random_mutual")}
    return out


def scale_block(summary: Mapping[str, Any]) -> dict[str, Any]:
    """Metrics of one entry / view / scale."""
    return {"campaigns": summary.get("campaigns"), "pairs": summary.get("pairs"),
            **{m: estimate(summary.get(m)) for m in METRICS}}


def phase8(test: Mapping[str, Any]) -> dict[str, Any]:
    """The one-time human test: every record entry, view and scale, and each candidate minus E5b-brand."""
    entries = {}
    for name, e in test["entries"].items():
        entries[name] = {view: {scale: scale_block(e[view][scale]) for scale in ("averaged", "single_rater")}
                         for view in VIEWS}
        if "minus_baseline" in e:
            entries[name]["minus_e5b_brand"] = {
                view: {scale: {m: estimate(e["minus_baseline"][view][scale][m]) for m in METRICS}
                       for scale in ("averaged", "single_rater")} for view in VIEWS}
    random = test["random"]
    return {"m": ["M59", "M60", "M61"], "wording": test["wording"], "record_sha256": test["record_sha256"],
            "labelled_pairs": test["labelled_pairs"], "scored_pairs": test["scored_pairs"], "checks": test["checks"],
            "entries": entries,
            "noise_ceiling": {"basis": test["noise_ceiling"]["basis"],
                              **{m: estimate(test["noise_ceiling"][m]) for m in METRICS[:3]}},
            "random": {"averaged": {v: {m: estimate(random["averaged"][v][m]) for m in METRICS[:3]} for v in VIEWS},
                       "single_rater": {m: estimate(random["single_rater"][m]) for m in METRICS[:3]}}}


def baselines(report: Mapping[str, Any]) -> dict[str, Any]:
    """M38: validation and test baselines (E5, E5b-brand, random) and the noise ceiling."""
    test = report["test"]
    return {"m": "M38",
            "validation_combined": {n: {m: estimate(report["validation"][n]["combined"]["all"].get(m)) for m in METRICS[:3]}
                                    for n in ("E5", "E5b-brand")},
            "test": {n: {m: estimate(test[n].get(m)) for m in METRICS} for n in ("E5", "E5b-brand")},
            "test_random": {m: estimate(test["random"]["test"]["all"].get(m)) for m in METRICS[:3]},
            "test_e5b_brand_minus_e5": {m: estimate(v) for m, v in test["E5b-brand_minus_E5"].items()},
            "single_rater": {n: {m: estimate(report["single_rater"][n].get(m)) for m in METRICS[:3]}
                             for n in ("random", "E5", "E5b-brand")},
            "noise_ceiling": {m: estimate(report["noise_ceiling"][m]) for m in METRICS[:3]}}


def decision_rows(text: str) -> list[dict[str, str]]:
    """{id, date, decision} for every row of the decision table (a bare "@5" written as "top-5")."""
    rows = []
    for line in text.splitlines():
        m = re.match(r"^\| (M\d+) \| (\d{4}-\d{2}-\d{2}) \| (.*) \|$", line)
        if m:
            rows.append({"id": m.group(1), "date": m.group(2), "decision": BARE_AT_K.sub(r"top-\1", m.group(3))})
    return rows


def rater_bias(report: Mapping[str, Any]) -> dict[str, Any]:
    """Leniency per rater / source and the judge-vs-human summary (no per-pair data)."""
    jvh = report["judge_vs_human"]
    return {"leniency": report["leniency"], "judge_vs_human": {
        "pairs": jvh["pairs"], "campaigns": jvh["campaigns"],
        **{side: dict(jvh[side]) for side in ("brand", "creator")}}}


def build(reports: Mapping[str, Mapping[str, Any]], manifest: Mapping[str, Any], record: Mapping[str, Any],
          record_sha256: str, decisions_text: str, config: Any, git: Mapping[str, str]) -> dict[str, Any]:
    """The snapshot document."""
    p9 = config.phase9
    rows = decision_rows(decisions_text)
    by_id = {r["id"]: r for r in rows}
    return {
        "name": f"monastery_matching_snapshot_v{VERSION}",
        "schema": f"monastery_matching_snapshot/{VERSION}",
        "phase": 9,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "notes": ["Aggregates only (M06): no ids, names, handles, emails, captions, brief text or per-pair rows.",
                  "Selection = E5b-brand (M51); every Phase 8 candidate is descriptive and does not change the selection.",
                  "No label source saw posts or content-model outputs (M44): content effects were not measurable with "
                  "these labels."],
        "meta": {"branch": git.get("branch"), "head": git.get("head"), "record_commit": p9.record_commit,
                 "results_commit": p9.results_commit, "record_sha256": record_sha256,
                 "preregistration_sha256": p9.preregistration_sha256, "dataset": manifest["dataset"],
                 "dataset_sha256": manifest["export_sha256"], "dataset_frozen_at": manifest["frozen_at"],
                 "test_run_date": "2026-12-01", "runs": {k: getattr(p9, k) for k in (
                     "phase4_run", "mq3_run", "on_off_run", "creator_content_run", "phase7_run", "phase8_test_run")}},
        "data": {"per_source": manifest["per_source"],
                 "v5_without_excluded": manifest.get("v5_per_source_without_excluded"),
                 "use_flag": manifest.get("use_flag")},
        "selection": {"selected": record["selected"]["name"], "settings": record["selected"]["settings"],
                      "candidates": [{"name": c["name"], "kind": c["kind"], "settings": {
                          k: v for k, v in c["settings"].items() if k != "columns"}, "training": c["training"]}
                          for c in record["candidates"]]},
        "baselines": baselines(reports["baselines"]),
        "questions": questions(reports["phase4"], reports["mq3"], reports["on_off"], reports["phase5"],
                               reports["phase6"]),
        "mq8": mq8(reports["phase7"]),
        "profile_accuracy": reports["creator_content"]["profile_accuracy"],
        "rater_bias": rater_bias(reports["phase7"]["rater_bias"]),
        "stage_timings": reports["phase7"]["timings"],
        "phase8_test": phase8(reports["phase8_test"]),
        "production_findings": list(FINDINGS),
        "decisions": rows,
        "deviations": [by_id[m] for m in p9.deviations if m in by_id],
    }


def read_reports(runs_root: Path, config: Any) -> dict[str, Any]:
    """The run reports the snapshot summarises (files only)."""
    p8, p9 = config.phase8, config.phase9
    names = {"phase4": p9.phase4_run, "mq3": p9.mq3_run, "on_off": p9.on_off_run, "phase5": p8.phase5_run,
             "phase6": p8.phase6_run, "phase7": p9.phase7_run, "baselines": p8.baselines_run,
             "phase8_test": p9.phase8_test_run}
    out = {k: json.loads((runs_root / run / "report.json").read_text()) for k, run in names.items()}
    out["creator_content"] = json.loads((runs_root / p9.creator_content_run / "metrics.json").read_text())
    return out


def privacy_problems(snapshot: Any) -> list[str]:
    """The content snapshots' privacy check (ids, emails, links, handles, per-post / per-pair fields)."""
    from app.ml.training.content_understanding.experiments.phase10.snapshot import (
        privacy_violations,
    )

    extra = [f"$.{k}" for k in walk_keys(snapshot) if k in ("campaign_id", "creator_id", "pair_id")]
    return privacy_violations(snapshot) + extra


def walk_keys(obj: Any) -> Sequence[str]:
    """Every mapping key in `obj`, recursively."""
    if isinstance(obj, Mapping):
        return [k for k in obj] + [k2 for v in obj.values() for k2 in walk_keys(v)]
    if isinstance(obj, list):
        return [k for v in obj for k in walk_keys(v)]
    return []
