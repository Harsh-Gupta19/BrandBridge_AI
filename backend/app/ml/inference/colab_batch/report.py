"""Saved-hard-prediction mapping, descriptive agreement and offline HTML."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from app.ml.inference.category_console.catalog import Catalog
from app.ml.inference.category_console.storage import csv_text
from app.ml.training.category_classification.config import file_hash

from .inputs import input_view
from .persistence import chunks, json_verified, read_json, write_verified


def mapped_records(records, definitions):
    catalog = Catalog.__new__(Catalog)
    catalog.scenarios = {
        k: {**v["definition"], "definition_sha256": v["sha256"]} for k, v in definitions.items()
    }
    result = []
    for record in records:
        row = input_view(record)
        for scenario in definitions:
            view = (
                catalog.map_prediction(row["original_predicted_category"], scenario)
                if row["execution_status"] == "success"
                else None
            )
            row[scenario] = view["mapped_category"] if view else None
            row[scenario + "_status"] = view["mapping_status"] if view else "unavailable"
            row[scenario + "_display"] = (
                view["mapping_message"] if view else row["execution_status"]
            )
        row["score_scope"] = (
            "Original predicted label only; not an aggregated merged-category probability"
        )
        result.append(row)
    return result


def summarize(records, candidates):
    ids = sorted({r["row_id"] for r in records})
    lookup = {(r["row_id"], r["candidate_id"]): r for r in records}
    if len(lookup) != len(records) or len(records) != len(ids) * len(candidates):
        raise ValueError("Consolidation requires exactly one status per row/candidate")
    coverage = {
        key: dict(Counter(lookup[(rid, key)]["execution_status"] for rid in ids))
        for key in candidates
    }
    result = {
        "population_rows": len(ids),
        "coverage": coverage,
        "scenarios": {},
        "interpretation": "Agreement is not accuracy. Native scores are not calibrated/comparable. No ground truth evaluated.",
    }
    for scenario in ["original_23", "reduced_12"]:
        counts, outside = {}, {}
        for key in candidates:
            values = [
                lookup[(rid, key)]
                for rid in ids
                if lookup[(rid, key)]["execution_status"] == "success"
            ]
            counts[key] = dict(Counter(r[scenario] for r in values if r[scenario] is not None))
            outside[key] = sum(r[scenario] is None for r in values)

        def agreement(keys, scenario=scenario):
            successful = [
                [lookup[(rid, k)] for k in keys]
                for rid in ids
                if all(lookup[(rid, k)]["execution_status"] == "success" for k in keys)
            ]
            in_domain = [
                group for group in successful if all(r[scenario] is not None for r in group)
            ]
            agree = sum(len({r[scenario] for r in group}) == 1 for group in in_domain)
            return {
                "participants": list(keys),
                "numerator": agree,
                "denominator": len(in_domain),
                "rate": agree / len(in_domain) if in_domain else None,
                "successful_required_predictions_rows": len(successful),
                "missing_result_rows": len(ids) - len(successful),
                "outside_mapping_rows": len(successful) - len(in_domain),
                "denominator_definition": "All required predictions succeeded and all mapped to substantive categories",
            }

        result["scenarios"][scenario] = {
            "category_counts": counts,
            "outside_counts": outside,
            "pairwise": [agreement(pair) for pair in combinations(candidates, 2)],
            "all_selected": agreement(candidates),
        }
    return result


def wide_records(records, candidates):
    grouped = {}
    for row in records:
        item = grouped.setdefault(
            row["row_id"],
            {k: row[k] for k in ["row_id", "row_position", "supplied_id", "caption", "metadata"]},
        )
        key = row["candidate_id"]
        for field in [
            "original_predicted_category",
            "original_23",
            "reduced_12",
            "reduced_12_status",
            "execution_status",
            "native_score",
            "score_type",
            "truncated",
            "error_reference",
        ]:
            item[key + "__" + field] = row.get(field)
    return sorted(grouped.values(), key=lambda r: r["row_position"])


def html_report(records, overview):
    # JSON strings cannot terminate the data script; rendering uses textContent only.
    payload = json.dumps(
        {"records": records, "overview": overview}, ensure_ascii=False, allow_nan=False
    )
    payload = (
        payload.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    template = Path(__file__).with_name("report_template.html").read_text()
    return template.replace("__PAYLOAD__", payload)


def export_report(local: Path, drive: Path, records, manifest, definitions) -> Path:
    mapped = [{**r, "run_id": manifest["run_id"]} for r in mapped_records(records, definitions)]
    candidates = list(manifest["candidate_runs"])
    summaries = summarize(mapped, candidates)
    wide = wide_records(mapped, candidates)
    overview = {
        "run": manifest,
        "summaries": summaries,
        "scenarios": definitions,
        "candidates": candidates,
        "candidate_observations": read_json(drive / "status.json")
        if (drive / "status.json").is_file()
        else {},
        "status_field_definitions": {
            "input_validation_status": "Initial caption eligibility: valid_caption or skipped_blank; not execution progress",
            "execution_status": "Per-candidate prediction outcome: success, pending, skipped_blank, failed or cancelled/unprocessed",
        },
        "timing_note": "Operational observations only; not a controlled cross-model benchmark",
    }
    # Always a unique generation, including remapping-only regenerations.
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    target = drive / "reports" / name
    scratch = local / "reports" / name
    target.mkdir(parents=True, exist_ok=False)
    scratch.mkdir(parents=True, exist_ok=False)
    long_csv = [{**r, "metadata": json.dumps(r["metadata"], ensure_ascii=False)} for r in mapped]
    wide_csv = [{**r, "metadata": json.dumps(r["metadata"], ensure_ascii=False)} for r in wide]
    files = {
        "predictions_long.csv": csv_text(long_csv),
        "predictions_long.jsonl": "\n".join(
            json.dumps({**r, "run_id": manifest["run_id"]}, ensure_ascii=False, allow_nan=False)
            for r in mapped
        )
        + "\n",
        "predictions_wide.csv": csv_text(wide_csv),
        "scenario_summaries.json": json.dumps(summaries, ensure_ascii=False, indent=2),
        "report.html": html_report(mapped, overview),
    }
    for filename, content in files.items():
        write_verified(scratch / filename, content)
        write_verified(target / filename, (scratch / filename).read_bytes())
    json_verified(
        target / "report_manifest.json",
        {
            "run_id": manifest["run_id"],
            "scenario_definitions": definitions,
            "files": {k: file_hash(target / k) for k in files},
            "created_utc": datetime.now(UTC).isoformat(),
        },
    )
    write_verified(
        target / "COMPLETE",
        "All report outputs verified; inspect coverage for incomplete predictions\n",
    )
    return target


def regenerate(run: Path, definitions: dict, local: Path) -> Path:
    """No model imports/loading: regenerate new views from existing committed chunks."""
    manifest = read_json(run / "session_manifest.json")
    if file_hash(run / "input_snapshot.json") != manifest["input_snapshot_sha256"]:
        raise ValueError("Saved input snapshot hash differs")
    inputs = read_json(run / "input_snapshot.json")
    input_manifest = read_json(run / "input_manifest.json")
    if [r["row_id"] for r in inputs] != manifest["contract"]["row_ids"] or input_manifest[
        "source_sha256"
    ] != manifest["contract"]["input_sha256"]:
        raise ValueError("Saved input selection identity differs")
    status = read_json(run / "status.json")["candidates"]
    records = []
    for key in manifest["candidate_runs"]:
        successful = chunks(run, key)
        if len(successful) < status[key].get("completed_rows", 0):
            raise ValueError("Previously durable predictions missing")
        found = {r["row_id"]: r for r in successful}
        if not set(found) <= set(manifest["contract"]["row_ids"]):
            raise ValueError("Unselected prediction in saved chunks")
        for row in inputs:
            if row["row_id"] in found:
                pred = found[row["row_id"]]
                if any(
                    pred[k] != row[k]
                    for k in [
                        "caption",
                        "caption_sha256",
                        "row_position",
                        "metadata",
                        "supplied_id",
                    ]
                ):
                    raise ValueError("Saved prediction/input mismatch")
                if pred["candidate_run_id"] != manifest["candidate_runs"][key]:
                    raise ValueError("Saved candidate/run identity differs")
                records.append(pred)
            else:
                state = row["input_status"]
                if state != "skipped_blank":
                    state = {"failed": "failed", "interrupted": "cancelled/unprocessed"}.get(
                        status[key]["state"], "pending"
                    )
                records.append(
                    {
                        **row,
                        "candidate_id": key,
                        "candidate_run_id": manifest["candidate_runs"][key],
                        "execution_status": state,
                        "original_predicted_category": None,
                        "native_score": None,
                        "score_type": None,
                        "truncated": None,
                        "error_reference": status[key].get("error"),
                        "device": manifest["contract"]["candidates"][key]["device"],
                        "dtype": manifest["contract"]["candidates"][key]["dtype"],
                    }
                )
    return export_report(local, run, records, manifest, definitions)
