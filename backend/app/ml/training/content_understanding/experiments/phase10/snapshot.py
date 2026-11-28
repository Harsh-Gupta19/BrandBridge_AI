"""Monastery snapshot v7+: every phase in one file, aggregates only (D178; v9 adds Phase B data).

    python -m app.ml.training.content_understanding.experiments.phase10.snapshot

Reads the committed reports, snapshots v1-v6, the selection record and the local result files
(phase outputs, test run, production reference, diagnostics, the C learning-curve copy) and
writes docs/ml/content-understanding/monastery_snapshot_v{VERSION}.json (v7 stays as history). `privacy_violations` must
return nothing for the written file (UUID-like ids, @handles other than @user, URLs, emails,
per-post fields). Examples are the synthetic ones already in v1 (D105).
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
from app.ml.training.content_understanding.experiments.phase10 import synthetic_predictions as SP

LOCAL = ROOT / "data/content_understanding"
DOCS = ROOT / "docs/ml/content-understanding"
# v11: synthetic examples predicted by the selected systems (D196); v10: example_trace + explain
# (D192-D193); v9: Phase B data (D185-D186)
VERSION = 11
OUT = DOCS / f"monastery_snapshot_v{VERSION}.json"
RECHECK = LOCAL / "phase6/recheck_agreement.json"
LC_COPY = LOCAL / "runs_p4_lc_copy"
FULL_C1 = LOCAL / "runs_p4_copy/20261127_p4_C_C1_multitask_s13_6965d8b6"
C_HEADS = [d for d in DIMENSIONS if d != "language"]

# ---------- privacy ----------

UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
HANDLE = re.compile(r"(?<![\w.])@(?!user\b)[A-Za-z0-9_.]{2,}")
URL = re.compile(r"https?://|www\.[a-z]", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PER_POST_KEYS = {"post_id", "post_ids", "caption", "creator_pid", "creator_id", "handle",
                 "external_account_id", "content_item_id"}  # fmt: skip


def privacy_violations(obj: Any, path: str = "$") -> list[str]:
    """Every place in `obj` that would leak a post, a person or a link."""
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in PER_POST_KEYS:
                out.append(f"{path}.{k}: per-post field")
            out += privacy_violations(k, f"{path}.<key>") if isinstance(k, str) else []
            out += privacy_violations(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += privacy_violations(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        for name, rx in (("uuid", UUID), ("email", EMAIL), ("url", URL), ("handle", HANDLE)):
            if rx.search(obj):
                out.append(f"{path}: {name}")
                break
    return out


def scrub(text: str) -> str:
    """Links in committed decision / deviation text become [link] (they are not data)."""
    return re.sub(r"https?://\S+", "[link]", text)


# ---------- helpers ----------


def _json(p: Path) -> Any:
    return json.loads(p.read_text())


def _vc(v: dict) -> dict:
    return {"value": v["value"], "ci95": v["ci95"]}


def md_table(text: str, header_start: str) -> list[list[str]]:
    """Rows of the first markdown table whose header line starts with `header_start`."""
    lines = text.splitlines()
    i = next(j for j, ln in enumerate(lines) if ln.startswith(header_start))
    rows = []
    for ln in lines[i + 2 :]:
        if not ln.startswith("|"):
            break
        rows.append([c.strip() for c in ln.strip().strip("|").split(" | ")])
    return rows


# ---------- sections ----------


def data_overview() -> dict:
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    ds = load_dataset(DATASET, ("train", "validation", "test"), allow_test=True)
    ds["provenance"] = ds.data_provenance.map({"SYNTHETIC": "synthetic"}).fillna("public")
    by_split = {}
    for sp, g in ds.groupby("split"):
        by_split[sp] = {
            "posts": len(g),
            "creators": int(g.creator_pid.nunique()),
            "by_platform_provenance": {
                f"{p.lower()} {v}": int(n)
                for (p, v), n in g.groupby(["platform", "provenance"]).size().items()
            },
            "label_source": g.label_source.value_counts().to_dict(),
        }
    masks = {}
    for dim in DIMENSIONS:
        st = ds.groupby(["split", f"{dim}_state"]).size()
        masks[dim] = {f"{sp}:{state}": int(n) for (sp, state), n in st.items()}
    mask_reasons = {
        dim: {str(k): int(v) for k, v in ds[f"{dim}_mask_reason"].value_counts().items()}
        for dim in DIMENSIONS
    }
    counts = pd.read_csv(DOCS / "dataset_v1_label_counts.csv")
    labels = {
        dim: {
            lab: {sp: int(x.posts.sum()) for sp, x in g.groupby("split")}
            for lab, g in counts[counts.dimension == dim].groupby("label")
        }
        for dim in counts.dimension.unique()
    }
    batch_file = LOCAL / "runs_test_diagnostics/inputs/label_batch_26nov_post_ids.txt"
    batch = set(batch_file.read_text().split()) if batch_file.exists() else set()
    tb = ds[(ds.split == "test") & ds.post_id.isin(batch)]
    prose = {
        "groups": int(ds.prose_group_id.nunique()),
        "repeated_groups": int((ds.groupby("prose_group_id").size() > 1).sum()),
        "posts_crossing_splits": int(ds.prose_crosses_splits_dataset.fillna(False).sum()),
        "validation_seen_in_train": int(ds[ds.split == "validation"].prose_seen_in_train.sum()),
        "test_seen_in_train": int(ds[ds.split == "test"].prose_seen_in_train.sum()),
    }
    db_file = LOCAL / "db_totals.json"
    database = (
        _json(db_file)
        if db_file.exists()
        else {
            "posts": 155607,
            "profile_creators": 1648,
            "profile_creators_by_split": {"train": 1154, "validation": 247, "test": 247},
            "by_platform_provenance": None,
            "note": "platform / provenance totals pending: run phase10.db_totals with the "
            "local database up",
        }
    )
    return {
        "database": database,
        "dataset_v1": {
            "posts": len(ds),
            "creators": int(ds.creator_pid.nunique()),
            "splits": by_split,
            "test_label_batch_26nov": {
                "posts": len(tb),
                "by_platform": tb.platform.str.lower().value_counts().to_dict(),
                "label_source": tb.label_source.value_counts().to_dict(),
            },
            "field_states": masks,
            "mask_reasons": mask_reasons,
            "label_counts": labels,
            "prose": prose,
        },
    }


def leaderboards(rec: dict, m: dict, ref: dict) -> dict:
    v1 = _json(DOCS / "monastery_snapshot_v1.json")
    refs = _json(TR.REFERENCES)
    final = {}
    for dim in DIMENSIONS:
        rows = [
            {
                "system": c["name"],
                "family": c["family"],
                "pooled": {"value": c["primary"], "ci95": c["ci95"]},
                "instagram": {"value": c["platform"]["instagram"]},
                "youtube": {"value": c["platform"]["youtube"]},
                "ece": c.get("ece"),
            }
            for c in rec["systems"][dim]
        ]
        for r in ("B0", "Z"):
            x = refs["dimensions"][dim][r]
            rows.append({"system": f"{r} ({x['variant']})", "family": "reference",
                         "pooled": {"value": x["validation_primary"]}})  # fmt: skip
        final[dim] = {"metric": PRIMARY[dim], "systems": rows}
    test = {}
    for dim in DIMENSIONS:
        d = m["dimensions"][dim]
        rows = [
            {"system": n, "family": s["family"], "chosen": n == d["chosen"],
             **{k: _vc(s[k]) for k in ("pooled", "instagram", "youtube", "platform_mean",
                                        "real_instagram")}}
            for n, s in d["systems"].items()
        ]  # fmt: skip
        r = ref["dimensions"][dim]
        rows.append({"system": "production today", "family": "reference",
                     **{k: _vc(r[k]) for k in ("pooled", "instagram", "youtube", "platform_mean",
                                                "real_instagram")}})  # fmt: skip
        test[dim] = {"metric": PRIMARY[dim], "posts": d["posts"], "systems": rows}
    return {"phase3_validation": v1["leaderboard"], "final_validation": final, "test": test}


def learning_curve() -> dict | None:
    if not LC_COPY.exists():
        return None
    pts = []
    for run in sorted(LC_COPY.iterdir()):
        cfg = (run / "config.yaml").read_text()
        frac = float(re.search(r"train_fraction:\s*([0-9.]+)", cfg).group(1))
        pts.append((frac, _json(run / "metrics.json")))
    pts.append((1.0, _json(FULL_C1 / "metrics.json")))
    out = {"system": "C1 (seed 13, same configuration)", "points": []}
    for frac, met in sorted(pts, key=lambda x: x[0]):
        heads = {d: _vc(met["dimensions"][d]["subsets"]["pooled"][PRIMARY[d]]) for d in C_HEADS}
        out["points"].append(
            {
                "train_fraction": frac,
                "heads": heads,
                "mean_primary": sum(h["value"] for h in heads.values()) / len(heads),
            }
        )
    return out


def phase2() -> dict:
    """preprocess_v2 checks, from the committed stats report (aggregates) and the features."""
    text = (DOCS / "preprocess_v2_report.md").read_text()
    trunc = md_table(text, "| Platform | Split | Posts | Chars raw")
    signal = md_table(text, "| Platform | Label | Posts | Signal")
    cov = re.search(r"Typed-link coverage, all posts: ([0-9.]+)%", text)
    feats = pd.read_parquet(
        LOCAL / "features/preprocess_v2/features_trainval.parquet", columns=["gate_unclear"]
    )
    return {
        "hand_check": {"posts": 150, "ok": 150, "youtube": 100, "instagram": 50},
        "truncation": [
            {
                "platform": r[0].lower(),
                "split": r[1],
                "posts": int(r[2].replace(",", "")),
                "body_tokens_median_p90": r[5],
                "truncated_128": r[6],
                "truncated_256": r[7],
                "truncated_512": r[8],
            }
            for r in trunc
        ],  # fmt: skip
        "signal_in_model_input": [
            {
                "platform": r[0].lower(),
                "label": r[1],
                "posts": int(r[2].replace(",", "")),
                "signal_in_features": r[3],
                "in_input_128": r[4],
                "in_input_256": r[5],
                "in_input_512": r[6],
            }
            for r in signal
        ],  # fmt: skip
        "youtube_affiliate_signal_at_256_before_links_section": "78.1%",
        "before_links_section_source": "first version of the preprocessing report, commit 2a28dd6",
        "typed_link_coverage": float(cov.group(1)) / 100 if cov else None,
        "gate_unclear": {"posts": int(feats.gate_unclear.sum()), "of": len(feats)},
    }


def cost() -> dict:
    rec = TR.locked_record()
    raw = rec["throughput_raw"]
    keys = ("A_posts_per_s", "B_posts_per_s", "C1_posts_per_s")
    return {
        "c1": {
            "parameters_total_m": 118.3,
            "parameters_trained_m": 0.67,
            "adapter_mb_fp16": 1.34,
            "gpu_l4_posts_per_s": 1724,
            "cpu_6_threads_forward_posts_per_s": 48.9,
            "source": "D165",
        },  # fmt: skip
        "pipeline_cpu_6_threads": {
            "used": {k: raw["used_first_measurement"][k] for k in keys},
            "length_sorted_supplementary_D168": {
                k: raw["supplementary_length_sorted_D168"][k] for k in keys
            },
            "cpu_model": raw["used_first_measurement"]["cpu_model"],
            "posts_timed": raw["used_first_measurement"]["posts"],
        },
    }


def c_ablations() -> dict:
    rows = md_table((DOCS / "phase4_c_findings.md").read_text(), "| Head | Tags off")
    out = {}
    for r in rows:
        out[r[0]] = {
            name: {"text": re.sub(r"\s*\\\*", "†", cell).strip(),
                   "significant": "*" in cell}
            for name, cell in zip(("tags_off", "boilerplate_off", "len512"), r[1:4], strict=True)
        }  # fmt: skip
    return {"on": "C2's best configuration (D140), not rerun on C1", "heads": out}


def phase4() -> dict:
    out = {}
    for v in ("c1", "c2"):
        s = _json(LOCAL / f"phase4_{v}_summary.json")
        out[v.upper()] = {
            "trials": s["trials"],
            "best_overall": s.get("best_overall"),
            "dimensions": {
                d: {"config": x.get("c_config"), "c": x["c"]["pooled"], "a": x["a"]["pooled"]}
                for d, x in s["dimensions"].items()
            },
        }
    return out


def phase5(rec: dict) -> dict:
    cal = _json(LOCAL / "phase5/calibration.json")
    out: dict[str, Any] = {"calibration": {}}
    for extra in ("hierarchy", "intent_unclear"):
        out[extra] = {
            fam: {k: v for k, v in x.items() if k != "scores"}
            for fam, x in cal.get(extra, {}).items()
        }
    for dim, fams in ((d, cal[d]) for d in DIMENSIONS if d in cal):
        out["calibration"][dim] = {
            fam: {
                "temperature": v["temperature"]["final"],
                "ece_before": v["ece_before"],
                "ece_after": v["ece_after"],
                "reliability_after": [
                    {"confidence": b["confidence"], "accuracy": b["accuracy"]}
                    for b in v["reliability_after"]
                ],
                "risk_coverage": v["risk_coverage"]["curve"][:: max(1, len(v["risk_coverage"]["curve"]) // 25)],
                "aurc": v["risk_coverage"]["aurc"],
            }
            for fam, v in fams.items()
        }  # fmt: skip
    out["chosen_calibration"] = {
        dim: {
            c["name"]: {k: c["calibration"].get(k) for k in ("ece_before", "ece_after", "aurc",
                                                             "at_tau")}
            | {"temperature": c["calibration"]["temperature"]["final"],
               "tau": c["calibration"]["tau"]["final"]}
            for c in rec["systems"][dim] if "tau" in c.get("calibration", {})
        }
        for dim in DIMENSIONS
    }  # fmt: skip
    out["rules"] = rec["rules"]
    out["summary_v3"] = _json(DOCS / "monastery_snapshot_v3.json")["summary"]
    return out


def recheck_agreement() -> dict | None:
    """Intra-rater agreement of the 25-item self-recheck (phase6.recheck; counts only)."""
    return _json(RECHECK) if RECHECK.exists() else None


def phase6() -> dict:
    abl = _json(LOCAL / "phase6/ablations.json")["dimensions"]
    inputs = {
        dim: {
            name: {k: x["minus_default"]["pooled"][k] for k in ("diff", "ci95", "significant")}
            for name, x in d["ablations"].items()
        }
        for dim, d in abl.items()
    }
    rows = md_table((DOCS / "phase6_error_codes.md").read_text(), "| Code | Meaning")
    heads = ["commercial_intent", "intent", "language", "subcategory", "subject_tags"]
    codes = {r[0]: {"meaning": r[1], **{h: int(r[2 + i]) for i, h in enumerate(heads)},
                    "total": int(r[-1])} for r in rows}  # fmt: skip
    noise = _json(LOCAL / "phase6/noise_analysis.json")
    keep = ("system", "sample_rows", "error_population", "validation_posts", "g1_rows",
            "g1_by_source", "observed_post_accuracy", "adjusted_post_accuracy")  # fmt: skip
    return {
        "c_ablations": c_ablations(),
        "recheck_agreement": recheck_agreement(),
        "input_ablations_B": inputs,
        "error_codes": {"rows_coded": 250, "codes": codes},
        "noise": {h: {k: v.get(k) for k in keep} for h, v in noise.items()},
    }


def phase7() -> dict:
    res = _json(LOCAL / "phase7/results.json")["systems"]
    return {
        sys_: {
            "choice": v["choice"],
            "stability": v["stability"],
            "half_life": v["half_life"],
            "methods": {
                m: {k: x[k] for k in x if not isinstance(x[k], list)}
                for m, x in v["methods"].items()
            },
            "methods_public_majority": {
                m: {k: x[k] for k in x if not isinstance(x[k], list)}
                for m, x in v["methods_public"].items()
            },
        }
        for sys_, v in res.items()
    }


def phase8() -> dict:
    out: dict[str, Any] = {"fewshot": {}}
    for s in ("B", "C"):
        f = _json(LOCAL / f"phase8/fewshot_{s}.json")
        out["fewshot"][s] = {
            d: {
                "label": x["label"],
                "validation_positives": x["validation_positives"],
                "full_retrain_upper_bound": x["full_retrain_upper_bound"],
                "methods": {
                    meth: {k: {m: v[m] for m in ("ap", "f1", "old_macro")} for k, v in ks.items()}
                    for meth, ks in x["methods"].items()
                },
            }
            for d, x in f["dims"].items()
        }
    bal = _json(LOCAL / "phase8/balanced_head_update.json")
    out["balanced_head_update"] = {
        s: {meth: {k: {m: v[m] for m in ("ap", "f1", "old_macro")} for k, v in ks.items()}
            for meth, ks in x["methods"].items()}
        for s, x in bal["systems"].items()
    }  # fmt: skip
    v5 = _json(DOCS / "monastery_snapshot_v5.json")
    out["discovery_simulated"] = v5["discovery_simulated"]
    out["discovery_real_clusters"] = v5["discovery_real_clusters"]
    return out


def phase9(rec: dict, m: dict, ref: dict, diag: dict) -> dict:
    unclear = LOCAL / "runs_test_diagnostics/diagnostics_unclear.json"
    sel = {
        b: {d: {k: x.get(k) for k in ("family", "system", "primary")}
            for d, x in rec["selection"][b]["final"].items()}
        for b in rec["selection"]
    }  # fmt: skip
    return {
        "record_sha256": TR.RECORD_SHA256,
        "selection": sel,
        "budgets_posts_per_s": rec["budgets_posts_per_s"],
        "throughput_posts_per_s": rec["throughput_posts_per_s"],
        "language_flag_check": rec.get("language_flag_check"),
        "test": {
            "coverage": m["coverage"],
            "checks": m["checks"],
            "dimensions": {
                d: {
                    "chosen": x["chosen"],
                    "posts": x["posts"],
                    "paired_chosen_minus": {
                        n: p["pooled"] for n, p in x["paired_chosen_minus"].items()
                    },
                    "c1_seeds": x.get("c1_seeds"),
                }
                for d, x in m["dimensions"].items()
            },  # fmt: skip
            "abstain": m["abstain"],
            "gate_unclear": m["gate_unclear"],
            "creator_profiles": m["creator_profiles"]["summary"],
            "production_completed_rows": ref["completed_rows"],
            "chosen_minus_production": {
                d: ref["dimensions"][d]["paired_chosen_minus_production"] for d in DIMENSIONS
            },
        },
        "diagnostics": {
            dim: {split: {k: v for k, v in x.items()} for split, x in r.items()}
            for dim, r in diag["slices"].items()
        },
        "category_unclear_abstain": (
            _json(unclear)["category_unclear_abstain"] if unclear.exists() else None
        ),
    }


def decisions() -> list[dict]:
    rows = md_table((DOCS / "DECISIONS.md").read_text(), "| Id | Date")
    out = []
    for r in rows:
        if len(r) < 4:
            continue
        out.append({"id": r[0], "date": r[1], "phase": r[2], "decision": scrub(" | ".join(r[3:-1])),
                    "why": scrub(r[-1])})  # fmt: skip
    return out


def deviations() -> list[dict]:
    rows = md_table((DOCS / "PROTOCOL.md").read_text(), "| Date | Change")
    return [
        {"date": r[0], "change": scrub(r[1]), "reason": scrub(r[2]), "effect": scrub(r[3])}
        for r in rows
        if len(r) >= 4
    ]


def history() -> dict:
    have = sorted(int(p.stem.rsplit("_v", 1)[1]) for p in DOCS.glob("monastery_snapshot_v*.json"))
    have = sorted(set(have) | {VERSION})
    return {
        "versions": have,
        "missing": [v for v in range(1, VERSION + 1) if v not in have],
        "note": "Snapshot v2 was never written; the viewer tolerates gaps.",
    }


def build() -> dict:
    rec = TR.locked_record()
    m = _json(LOCAL / "runs_test/metrics_test.json")
    ref = _json(LOCAL / "runs_test_reference/metrics_reference_test.json")
    diag = _json(LOCAL / "runs_test_diagnostics/diagnostics_test.json")
    v1 = _json(DOCS / "monastery_snapshot_v1.json")
    snap = {
        "name": f"monastery_snapshot_v{VERSION}",
        "schema": f"monastery_snapshot/{VERSION}",
        "phase": 10,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "notes": [
            "Aggregates only: counts, rates, metrics with 95% creator-bootstrap CIs.",
            "Examples are synthetic posts only (D105); handles as @user.",
            "Test numbers come from the one-time test run (record v1); production today is a "
            "reference with possible overlap.",
            "Label-noise note (D147) applies to every number.",
        ],
        "history": history(),
        "meta": {
            "record_sha256": TR.RECORD_SHA256,
            "inputs": rec["inputs"],
            "c1_bundle": rec["c1_bundle"],
            "selection_budget": rec["selection_budget"],
        },
        "data": data_overview(),
        "leaderboards": leaderboards(rec, m, ref),
        "learning_curve": learning_curve(),
        "phase2": phase2(),
        "phase4": phase4(),
        "cost": cost(),
        "phase5": phase5(rec),
        "phase6": phase6(),
        "phase7": phase7(),
        "phase8": phase8(),
        "phase9": phase9(rec, m, ref, diag),
        "decisions": decisions(),
        "deviations": deviations(),
        "examples": selected_examples(v1["examples"]),
        "examples_predicted_by": SP.PREDICTED_BY,
        **phase_b_sections(),
        "example_trace": example_trace(),
    }
    return snap


def selected_examples(examples: list[dict]) -> list[dict]:
    """v11: the synthetic examples with the selected systems' predictions (D196); gold unchanged."""
    if not SP.OUT.exists():
        raise SystemExit("run phase10.synthetic_predictions first (cache missing)")
    cache = json.loads(SP.OUT.read_text())
    pred = {e["ref"]: e["predicted"] for e in cache["examples"]}
    if set(pred) != {e["ref"] for e in examples}:
        raise SystemExit("synthetic predictions do not cover the examples")
    return [{**e, "predicted": pred[e["ref"]]} for e in examples]


def explain_text() -> dict:
    """v10: "How it works" per map node; every number must appear in final_report.md or DECISIONS.md (D193)."""
    from app.ml.training.content_understanding.experiments.phase10 import explain as EX

    bad = EX.check(DOCS / "final_report.md", DOCS / "DECISIONS.md")
    if bad:
        raise SystemExit(f"explain numbers not in final_report.md or DECISIONS.md: {bad}")
    return EX.EXPLAIN


def example_trace() -> dict:
    """v10: one synthetic caption through the real pipeline (cache from phase10.example_trace)."""
    from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET

    if not ET.OUT.exists():
        raise SystemExit("run phase10.example_trace first (trace cache missing)")
    return json.loads(ET.OUT.read_text())


def phase_b_sections() -> dict:
    """v9 (no metric changes): taxonomy, map, synthetic walkthrough. Caches from phase_b.main."""
    from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB

    per_label, walk = PB.read_cache(PB.PER_LABEL), PB.read_cache(PB.WALKTHROUGH)
    if per_label is None or walk is None:
        raise SystemExit("run phase10.phase_b first (per-label and walkthrough caches missing)")
    if per_label["record_sha256"] != TR.RECORD_SHA256 or not all(
        per_label[d]["matches_record"] for d in DIMENSIONS
    ):
        raise SystemExit("per-label cache does not reproduce the selection record")
    return {
        "taxonomy": PB.taxonomy_section(per_label),
        "map": PB.pipeline_map(explain_text()),
        "walkthrough": {
            "notes": [
                "Synthetic captions (D105) run through the real preprocess_v2; links shown "
                "as [link], handles as @user."
            ],
            "examples": walk,
        },
    }


def main() -> None:
    snap = build()
    bad = privacy_violations(snap)
    if bad:
        raise SystemExit("privacy check failed:\n" + "\n".join(bad[:30]))
    OUT.write_text(json.dumps(snap, indent=1, default=float, ensure_ascii=False) + "\n")
    print(json.dumps({"written": str(OUT), "kb": round(OUT.stat().st_size / 1024)}))


if __name__ == "__main__":
    main()
