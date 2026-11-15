"""Consolidated reporting only after complete, identity-matched formal prediction."""

from __future__ import annotations

import html
import json
from collections import Counter

from .common import csv_text, exposure, file_hash, json_verified, read_json, seal, write_verified
from .metrics import paired_bootstrap, score
from .protocol import validate_package


def collect(package, expected_hash, prediction_run):
    from app.ml.inference.colab_batch.persistence import chunks

    m, p, inputs, labels = validate_package(package, expected_hash)
    session = read_json(prediction_run / "session_manifest.json")
    contract = session["contract"].get("protected_evaluation", {})
    if contract != {
        "evaluation_manifest_sha256": expected_hash,
        "protocol_sha256": m["protocol_sha256"],
        "labels_sha256": m["labels_sha256"],
        "inference_settings": p["inference"],
    }:
        raise ValueError("Prediction/protocol/input identities differ")
    if session["contract"]["input_sha256"] != m["inputs_sha256"]:
        raise ValueError("Prediction input bytes differ")
    candidates = read_json(package / "candidate_register.json")["candidates"]
    if list(session["candidate_runs"]) != [c["candidate_id"] for c in candidates]:
        raise ValueError("Candidate comparison population differs")
    by_candidate = {}
    coverage = {}
    for candidate in candidates:
        key = candidate["candidate_id"]
        rows = chunks(prediction_run, key)
        lookup = {r["supplied_id"]: r for r in rows}
        if len(lookup) != len(rows) or not set(lookup) <= set(m["sample_ids"]):
            raise ValueError("Duplicate/unknown prediction sample IDs")
        if session["contract"]["candidates"][key]["candidate"] != candidate:
            raise ValueError("Candidate artifact identity differs")
        for item in inputs:
            pred = lookup.get(item["sample_id"])
            if pred and (
                pred["caption"] != item["caption"]
                or pred["candidate_run_id"] != candidate["run_id"]
                or pred["original_predicted_category"] not in candidate["trained_class_order"]
            ):
                raise ValueError("Prediction caption/label/candidate identity differs")
        coverage[key] = {
            "required": len(inputs),
            "success": len(lookup),
            "missing_or_failed": len(inputs) - len(lookup),
        }
        by_candidate[key] = lookup
    return m, p, inputs, labels, candidates, by_candidate, coverage


def report(package, expected_hash, prediction_run, target):
    m, p, inputs, labels, candidates, pred, coverage = collect(
        package, expected_hash, prediction_run
    )
    if any(c["missing_or_failed"] for c in coverage.values()):
        json_verified(
            target / "readiness.json",
            {
                "comparable": False,
                "status": "incomplete_non_comparable",
                "coverage": coverage,
                "metrics_exposed": False,
                "evaluation_manifest_sha256": expected_hash,
                "protocol_sha256": m["protocol_sha256"],
                "evaluation_role": p["evaluation_role"],
            },
        )
        seal(target)
        return {"comparable": False, "coverage": coverage, "output": str(target)}
    definitions = read_json(package / "taxonomies.json")
    primary = [r for r in labels if r["primary_included"]]
    results = {}
    uncertainty = {}
    errors = []
    for scenario in ["original_23", "reduced_12"]:
        results[scenario] = {}
        for candidate in candidates:
            key = candidate["candidate_id"]
            guesses = [pred[key][r["row_id"]]["original_predicted_category"] for r in primary]
            metrics, per, matrix = score(primary, guesses, definitions[scenario])
            strata = {}
            for provenance in sorted({r["provenance"] for r in primary}):
                subset = [r for r in primary if r["provenance"] == provenance]
                strata[provenance] = score(
                    subset,
                    [pred[key][r["row_id"]]["original_predicted_category"] for r in subset],
                    definitions[scenario],
                )[0]
            languages = {}
            for language in sorted(
                {
                    r.get("language_label")
                    for r in primary
                    if r.get("language_reviewed") and r.get("language_label")
                }
            ):
                subset = [
                    r
                    for r in primary
                    if r.get("language_reviewed") and r.get("language_label") == language
                ]
                languages[language] = score(
                    subset,
                    [pred[key][r["row_id"]]["original_predicted_category"] for r in subset],
                    definitions[scenario],
                )[0]
            results[scenario][key] = {
                "metrics": metrics,
                "per_category": per,
                "confusion": matrix,
                "by_provenance": strata,
                "by_reviewed_caption_language": languages,
                "language_limitation": None
                if languages
                else "No reviewed caption-language annotations; no language-performance claim",
            }
        by = {
            c["candidate_id"]: [
                pred[c["candidate_id"]][r["row_id"]]["original_predicted_category"] for r in primary
            ]
            for c in candidates
        }
        uncertainty[scenario] = paired_bootstrap(
            primary, by, definitions[scenario], p["uncertainty"]
        )
    for row in labels:
        item = {
            k: row.get(k)
            for k in [
                "row_id",
                "caption",
                "creator_id",
                "group_id",
                "provenance",
                "review_status",
                "primary_category_original_23",
                "primary_included",
                "primary_exclusion_reason",
                "adjudicator",
                "reviewer",
                "annotation_review_mode",
                "independent_review",
                "review_references",
            ]
        }
        for scenario in definitions:
            mapping = definitions[scenario]["definition"]["mapping"]
            truth = mapping.get(row["primary_category_original_23"])
            item[scenario + "_true"] = truth
            for c in candidates:
                key = c["candidate_id"]
                guess = pred[key][row["row_id"]]["original_predicted_category"]
                mapped = mapping[guess]
                item[key + "__original_prediction"] = guess
                item[key + "__" + scenario] = (
                    mapped if mapped is not None else "__excluded_prediction__"
                )
                item[key + "__" + scenario + "__correct"] = (
                    None if not row["primary_included"] or truth is None else truth == mapped
                )
        errors.append(item)
    flow = {
        "sampled": len(labels),
        "reviewed": len(labels),
        "clear_in_taxonomy": sum(r["review_status"] == "clear" for r in labels),
        "primary_metric_rows": len(primary),
        "review_status_counts": dict(Counter(r["review_status"] for r in labels)),
        "nonprimary_reason_counts": dict(
            Counter(r["primary_exclusion_reason"] for r in labels if not r["primary_included"])
        ),
        "overlap_excluded_source_rows": m["sampling_manifest"]["source_summary"][
            "exclusion_counts"
        ],
        "coverage": coverage,
    }
    operational = read_json(prediction_run / "status.json")
    observations = {}
    for c in candidates:
        key = c["candidate_id"]
        state = operational["candidates"][key]
        op = state.get("operational_observations", {})
        elapsed = op.get("inference_seconds")
        components = session_sources(prediction_run, key)
        unique = {
            v["sha256"]: v["bytes"] for v in components.values() if v.get("bytes") is not None
        }
        observations[key] = {
            **op,
            "throughput_captions_per_second": len(inputs) / elapsed if elapsed else None,
            "unique_artifact_bytes": sum(unique.values()) if unique else None,
            "artifact_size_scope": "Unique inference files: model/tokenizer/classifier/configuration; no optimizer states or embedding caches",
            "artifact_components_bytes": {
                k: v.get("bytes") for k, v in session_sources(prediction_run, key).items()
            },
            "comparison_scope": "Operational single-run observations, not controlled benchmark; full caption-to-category, not cached vectors",
        }
    payload = {
        "comparable": True,
        "evaluation_role": p["evaluation_role"],
        "protocol": p,
        "evaluation_manifest_sha256": expected_hash,
        "primary_scenario": p["primary_scenario"],
        "results": results,
        "uncertainty": uncertainty,
        "flow": flow,
        "operational": observations,
        "runtime_environment": read_json(prediction_run / "environment.json")
        if (prediction_run / "environment.json").is_file()
        else {"fixture_or_missing": True},
        "candidates": candidates,
        "error_inspection": errors,
        "source_sampling_annotation_audit": m,
        "selection_caveat": "Performance of the selected candidate may be optimistic because the same evaluation informed candidate selection."
        if p["evaluation_role"] == "held_out_selection"
        else "Untouched confirmation evaluates an already accepted candidate; no reselection.",
        "limitations": [
            "Convenience/group-capped sampling is not deployment-prevalence sampling",
            "Rare/unsupported categories remain explicit in fixed macro denominators",
            "Template screening is heuristic, not semantic deduplication",
            "Small group bootstrap intervals are conditional, not universal significance tests",
            "Labels cannot be corrected within this evaluation version after inspecting errors",
        ],
    }
    json_verified(target / "metrics.json", payload)
    write_verified(
        target / "error_inspection.jsonl",
        "\n".join(json.dumps(r, ensure_ascii=False) for r in errors) + "\n",
    )
    write_verified(
        target / "error_inspection.csv",
        csv_text([{**r, "review_references": json.dumps(r["review_references"])} for r in errors]),
    )
    table = []
    for scenario, values in results.items():
        for key, value in values.items():
            table.append({"scenario": scenario, "candidate": key, **value["metrics"]})
            write_verified(
                target / f"{scenario}_{key}_per_category.csv", csv_text(value["per_category"])
            )
            json_verified(target / f"{scenario}_{key}_confusion.json", value["confusion"])
    write_verified(target / "comparison.csv", csv_text(table))
    body = '<!doctype html><html><meta charset="utf-8"><title>BrandBridge held-out evaluation</title><style>body{font:15px system-ui;margin:24px}pre{white-space:pre-wrap;overflow-wrap:anywhere}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:8px}</style>'
    body += (
        "<h1>"
        + html.escape(p["evaluation_role"])
        + "</h1><p>"
        + html.escape(payload["selection_caveat"])
        + "</p>"
    )
    if p["annotation_review_mode"] == "single_reviewer":
        body += "<p>Single-reviewer labels: no independent second review, adjudication or inter-reviewer agreement estimate.</p>"
    body += (
        "<h2>Primary comparison: "
        + html.escape(p["primary_scenario"])
        + "</h2><table><tr><th>Scenario</th><th>Candidate</th><th>Accuracy</th><th>Fixed macro-F1</th><th>Unsupported categories</th></tr>"
    )
    for r in table:
        body += (
            "<tr>"
            + "".join(
                "<td>" + html.escape(str(r.get(k))) + "</td>"
                for k in ["scenario", "candidate", "accuracy", "macro_f1", "unsupported_labels"]
            )
            + "</tr>"
        )
    body += (
        "</table><h2>Protocol, uncertainty, support, provenance and operations</h2><pre>"
        + html.escape(
            json.dumps(
                {k: v for k, v in payload.items() if k != "error_inspection"},
                ensure_ascii=False,
                indent=2,
            )
        )
        + "</pre><h2>Side-by-side error inspection</h2><p>Full exact caption rows are in CSV/JSONL; first 100 shown here. Non-primary/challenge rows are retained with undefined correctness.</p>"
    )
    body += (
        '<div style="overflow:auto"><table><tr><th>Caption / audit identity</th><th>Human reviewed label</th>'
        + "".join("<th>" + html.escape(c["candidate_id"]) + "</th>" for c in candidates)
        + "</tr>"
    )
    for row in errors[:100]:
        cells = [
            str(row.get("caption"))
            + "\nGroup: "
            + str(row.get("group_id"))
            + "\nProvenance: "
            + str(row.get("provenance")),
            "Original: "
            + str(row["primary_category_original_23"])
            + "\nReduced: "
            + str(row["reduced_12_true"])
            + "\nPrimary included: "
            + str(row["primary_included"])
            + "\nAdjudicator: "
            + str(row["adjudicator"])
            + "\nReview refs: "
            + str(row["review_references"]),
        ]
        for c in candidates:
            key = c["candidate_id"]
            cells.append(
                "Original: "
                + str(row[key + "__original_prediction"])
                + "\nReduced: "
                + str(row[key + "__reduced_12"])
                + "\nOriginal correct: "
                + str(row[key + "__original_23__correct"])
                + "\nReduced correct: "
                + str(row[key + "__reduced_12__correct"])
            )
        body += (
            "<tr>"
            + "".join(
                '<td style="white-space:pre-wrap;vertical-align:top">'
                + html.escape(value)
                + "</td>"
                for value in cells
            )
            + "</tr>"
        )
    body += "</table></div></html>"
    write_verified(target / "report.html", body)
    exposure(
        target,
        m["cohort_id"],
        "consolidated_formal_report",
        labels=True,
        predictions=True,
        results=True,
    )
    json_verified(
        target / "report_identity.json",
        {
            "evaluation_manifest_sha256": expected_hash,
            "protocol_sha256": m["protocol_sha256"],
            "prediction_manifest_sha256": file_hash(prediction_run / "session_manifest.json"),
            "metrics_sha256": file_hash(target / "metrics.json"),
        },
    )
    seal(target)
    return {"comparable": True, "output": str(target)}


def session_sources(run, key):
    manifest = read_json(run / "session_manifest.json")
    return manifest.get("formal_artifacts", {}).get(key, {})
