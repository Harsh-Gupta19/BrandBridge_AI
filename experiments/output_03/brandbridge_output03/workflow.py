"""CPU experiment orchestration; no Test path, model download or DB write."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import joblib

from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import fingerprint

from .artifacts import (
    atomic_json,
    code_bundle,
    csv_table,
    environment,
    event,
    export_predictions,
    report,
    seal,
)
from .baseline import load_detector
from .baseline import predict as baseline_predict
from .config import CLASSES, METHOD, ROOT, numeric_names
from .evaluation import basic, bootstrap, evaluate, iso_agreement
from .inference import predict_prepared
from .training import fit_candidates

OUTPUT = ROOT / ".local/output_03"


def run(config, *, audit_only=False):
    from .data import load_dataset

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    run_id = "language_" + stamp + "_" + uuid.uuid4().hex[:8]
    root = OUTPUT / "runs" / run_id
    root.mkdir(parents=True, mode=0o700)
    handler = logging.FileHandler(root / "run.log")
    log = logging.getLogger("output03." + run_id)
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    start = time.monotonic()
    atomic_json(root / "resolved_config.json", config)
    env = environment()
    atomic_json(root / "environment.json", env)
    asset = json.loads(Path(config["inputs"]["preprocessing_asset"]).read_text())
    try:
        log.info("Loading allowlisted Train/Validation only")
        print(json.dumps({"stage": "read_only_sources", "run_id": run_id}), flush=True)
        rows, audit = load_dataset(config, asset)
        overlay_audit = None
        if config.get("improvement_round") == 1:
            from .improvement import apply_overlay

            rows, overlay_audit = apply_overlay(
                rows, config["corrections_overlay"], root
            )
        log.info(
            "Loaded %s safe rows; source failures=%s", len(rows), len(audit["failures"])
        )
        atomic_json(root / "source_audit.json", audit)
        # Explicit, label-only eligibility artifact; no captions in audit/report HTML.
        csv_table(
            root / "eligibility.csv",
            [
                {
                    "post_id": r["post_id"],
                    "split": r["split"],
                    "target": r["target"],
                    "primary": r["primary"],
                    "classifier_train": r["train"],
                    "reason": r["reason"],
                    "source_weight": r["source_weight"],
                }
                for r in rows
            ],
        )
        identities = {
            "membership": digest(config["inputs"]["membership"]),
            "components": digest(config["inputs"]["components"]),
            "preprocessing": digest(config["inputs"]["preprocessing_asset"]),
            "labels": fingerprint(
                [
                    {
                        k: r[k]
                        for k in [
                            "post_id",
                            "language_detail",
                            "language_group",
                            "finalized",
                            "target",
                            "primary",
                            "reason",
                        ]
                    }
                    for r in rows
                ]
            ),
            "data": fingerprint(
                [
                    {
                        k: r[k]
                        for k in [
                            "post_id",
                            "creator_id",
                            "split",
                            "raw_caption",
                            "hashtags",
                        ]
                    }
                    for r in rows
                ]
            ),
            "workbook": audit["workbook_hashes"],
        }
        atomic_json(root / "fingerprints.json", identities)
        if overlay_audit is not None:
            reference_identities = json.loads(
                (Path(config["reference_run"]) / "fingerprints.json").read_text()
            )
            for key in ["membership", "components", "data", "workbook"]:
                if identities[key] != reference_identities[key]:
                    raise ValueError("Source/split drift before training: " + key)
        print(
            json.dumps(
                {
                    "stage": "source_audit_complete",
                    "rows": len(rows),
                    "finalized": audit["finalized_counts"],
                    "classifier_train": sum(r["train"] for r in rows),
                    "primary_validation": sum(
                        r["split"] == "validation" and r["primary"] and r["target"] != 4
                        for r in rows
                    ),
                    "test_accessed": False,
                }
            ),
            flush=True,
        )
        if audit_only:
            atomic_json(
                root / "completion.json",
                {
                    "status": "audit_only",
                    "training_performed": False,
                    "test_accessed": False,
                },
            )
            return root
        contenders, predictions, models = [], {}, {}
        validation = [r for r in rows if r["split"] == "validation"]
        for features, model, fit_info in fit_candidates(rows, config):
            C = fit_info["C"]
            log.info(
                "Fitted C=%s, converged=%s, iterations=%s",
                C,
                fit_info["converged"],
                fit_info["n_iter"],
            )
            candidate = root / ("C_" + str(C))
            candidate.mkdir()
            version = run_id + "_C" + str(C)
            p = predict_prepared(validation, features, model, config, version)
            if overlay_audit is not None:
                from .improvement import reference_view

                p = reference_view(p, validation, original=True)
            metrics = evaluate(p, config)
            atomic_json(candidate / "training.json", fit_info)
            atomic_json(candidate / "metrics.json", metrics)
            atomic_json(candidate / "config.json", dict(config, C=C))
            export_predictions(candidate, p)
            report(candidate, metrics, "Output03 Validation C=" + str(C))
            joblib.dump(
                {"features": features, "model": model, "model_version": version},
                candidate / "model.joblib",
                compress=3,
            )
            info = {
                "C": C,
                "selection_score": metrics["macro_f1"],
                "selectable": fit_info["converged"] and metrics["macro_f1"] is not None,
                "converged": fit_info["converged"],
                "n_eval": metrics["n_eval"],
                "path": str(candidate),
            }
            contenders.append(info)
            predictions[C], models[C] = p, (features, model, version)
            event(
                OUTPUT,
                "output03_candidate_complete",
                dict(run_id=run_id, method=METHOD, **info),
            )
            print(json.dumps(dict(stage="candidate_complete", **info)), flush=True)
        selectable = [r for r in contenders if r["selectable"]]
        if not selectable:
            raise RuntimeError(
                "No converged candidate with eligible Validation; inspect candidate training.json; no selection made"
            )
        winner = min(selectable, key=lambda r: (-r["selection_score"], r["C"]))
        selected_C = winner["C"]
        features, model, version = models[selected_C]
        selected = predictions[selected_C]
        atomic_json(
            root / "selection.json",
            {
                "selected": winner,
                "contenders": contenders,
                "tie_break": "smaller C",
                "population": "finalized workbook four-class Validation; complete rule+classifier pipeline",
                "criterion": "fixed-four-class macro-F1",
                "selection_reference": "original",
                "test_accessed": False,
            },
        )
        csv_table(root / "leaderboard.csv", contenders)
        # Reuse append-only Output01 events, with an Output03-only leaderboard view.
        historical = []
        for p in sorted((OUTPUT / "events").glob("*.json")):
            e = json.loads(p.read_text())
            if e["event"] == "output03_candidate_complete":
                historical.append(e["details"])
        leaderboard = OUTPUT / "leaderboard.csv"
        if leaderboard.exists():
            leaderboard.unlink()  # Derived view only; immutable events remain.
        csv_table(leaderboard, historical)
        paired = {}
        primary = lambda ps: [
            r
            for r in ps
            if r["primary_eligible"] and r["true_language_group"] in CLASSES[:4]
        ]
        for C, candidate_predictions in predictions.items():
            if C != selected_C:
                paired[str(C)] = bootstrap(
                    primary(selected), config, primary(candidate_predictions)
                )
        atomic_json(root / "paired_candidate_differences.json", paired)
        detector, baseline_identity = load_detector(config)
        baseline_result = {"identity": baseline_identity}
        if detector:
            standalone, pipeline = baseline_predict(primary(selected), detector)
            for name, pred in [
                ("standalone", standalone),
                ("shared_rule_pipeline", pipeline),
            ]:
                coverage = sum(r["language_group"] is not None for r in pred)
                baseline_result[name] = {
                    "metrics": basic(pred),
                    "coverage": coverage / len(pred) if pred else None,
                    "abstained": len(pred) - coverage,
                    "paired_selected_minus_baseline": bootstrap(
                        primary(selected), config, pred
                    ),
                }
                # Outputs are safe Validation IDs only; no invented detector confidence.
                csv_table(
                    root / ("baseline_" + name + ".csv"),
                    [
                        {
                            k: r.get(k)
                            for k in [
                                "post_id",
                                "detector_code",
                                "language_group",
                                "true_language_group",
                                "baseline_rule",
                            ]
                        }
                        for r in pred
                    ],
                )
        atomic_json(root / "baseline.json", baseline_result)
        final_metrics = json.loads((Path(winner["path"]) / "metrics.json").read_text())
        if overlay_audit is not None:
            from .improvement import compare_previous

            comparison = compare_previous(
                root, selected, validation, config, overlay_audit
            )
            final_metrics["improvement_comparison"] = comparison
        final_metrics.update(
            source_audit=audit,
            baseline=baseline_result,
            candidate_selection=json.loads((root / "selection.json").read_text()),
            paired_candidate_differences=paired,
        )
        report_root = root / "report"
        report_root.mkdir()
        atomic_json(report_root / "metrics.json", final_metrics)
        report(
            report_root,
            final_metrics,
            "BrandBridge Output03 — selected Validation model",
        )
        all_predictions = predict_prepared(rows, features, model, config, version)
        export_predictions(root / "selected_predictions", all_predictions)
        atomic_json(root / "iso_agreement.json", iso_agreement(all_predictions))
        unclear_train = [
            r
            for r in all_predictions
            if r["split"] == "train"
            and r["primary_eligible"]
            and r["true_language_group"] == "Unclear"
        ]
        atomic_json(
            root / "unclear_train_audit.json",
            {
                "n": len(unclear_train),
                "caught": sum(r["language_group"] == "Unclear" for r in unclear_train),
                "uncaught": [
                    {k: r[k] for k in ["post_id", "language_group", "rule_name"]}
                    for r in unclear_train
                    if r["language_group"] != "Unclear"
                ],
            },
        )
        atomic_json(
            root / "routing_counts.json",
            {
                split: dict(
                    Counter(
                        (r["rule_name"] or "classifier")
                        for r in all_predictions
                        if r["split"] == split
                    )
                )
                for split in ["train", "validation"]
            },
        )
        bundle = root / "bundle"
        bundle.mkdir()
        # No source connection paths/credentials required by the portable runtime.
        portable_config = {
            k: v
            for k, v in config.items()
            if k not in {"inputs", "corrections_overlay", "reference_run"}
        }
        atomic_json(bundle / "config.json", portable_config)
        atomic_json(bundle / "preprocessing.json", asset)
        atomic_json(
            bundle / "class_map.json",
            {
                "classes": CLASSES,
                "ids": list(range(5)),
                "classifier_ids": list(range(4)),
                "feature_order": numeric_names(config),
                "character_feature_order": "vectorizer.get_feature_names_out()",
                "model_version": version,
            },
        )
        atomic_json(bundle / "environment.json", env)
        atomic_json(
            bundle / "feature_order.json",
            {
                "character": features.vectorizer.get_feature_names_out().tolist(),
                "numeric": numeric_names(config),
                "combination": "character first, then numeric",
            },
        )
        joblib.dump(
            {"features": features, "model": model, "model_version": version},
            bundle / "model.joblib",
            compress=3,
        )
        code_bundle(bundle / "code_bundle.zip")
        (bundle / "requirements.lock.txt").write_text(
            "\n".join(k + "==" + v for k, v in env["packages"].items()) + "\n"
        )
        seal(
            bundle,
            {
                "method": METHOD,
                "model_version": version,
                "fingerprints": identities,
                "selection": winner,
                "trusted_joblib_only": True,
            },
        )
        atomic_json(
            root / "completion.json",
            {
                "status": "complete",
                "training_performed": True,
                "selected_C": selected_C,
                "selection_score": winner["selection_score"],
                "rows": len(rows),
                "seconds": time.monotonic() - start,
                "bundle": str(bundle),
                "test_accessed": False,
                "external_unseen_accessed": False,
                "database_writes": False,
            },
        )
        event(
            OUTPUT,
            "output03_run_complete",
            {
                "run_id": run_id,
                "selected_C": selected_C,
                "selection_score": winner["selection_score"],
            },
        )
        log.info(
            "Completed; selected C=%s, Validation macro-F1=%s",
            selected_C,
            winner["selection_score"],
        )
        print(
            json.dumps(
                {
                    "stage": "complete",
                    "run": str(root),
                    "bundle": str(bundle),
                    "selection_score": winner["selection_score"],
                }
            ),
            flush=True,
        )
        return root
    except Exception as exc:
        # Error type only: source adapter errors may contain connection details.
        atomic_json(
            root / "failure.json",
            {
                "status": "failed",
                "error_type": type(exc).__name__,
                "test_accessed": False,
            },
        )
        log.error("Run failed: %s", type(exc).__name__)
        raise
    finally:
        handler.close()
        log.removeHandler(handler)
