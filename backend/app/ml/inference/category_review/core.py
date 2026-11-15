"""Blind and assisted review of saved Step 4 outputs; no model dependencies."""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.ml.evaluation.category_frozen_html import safe_json
from app.ml.inference.category_files import csv_text, file_hash, spreadsheet_safe
from app.ml.inference.colab_batch.persistence import (
    chunks,
    json_verified,
    read_json,
    write_verified,
)

ROOT = Path(__file__).resolve().parents[5]
STATUSES = {"clear", "ambiguous", "insufficient_information", "outside_original_taxonomy"}
FINDINGS = {
    "plausible_prediction",
    "likely_model_error",
    "taxonomy_ambiguity",
    "insufficient_context",
    "reviewer_label_needs_revision",
    "unresolved",
}
ANNOTATION_FIELDS = [
    "reviewer",
    "primary_category_original_23",
    "alternative_categories_original_23",
    "review_status",
    "notes",
]
TITLE = "Synthetic exploratory human review — not formal Test evaluation."


def read_csv(path: Path, encoding="utf-8-sig", required=()) -> list[dict]:
    try:
        raw = path.read_bytes()
        if len(raw) > 50 * 1024**2:
            raise ValueError("Review CSV exceeds 50 MB safety bound")
        reader = csv.reader(io.StringIO(raw.decode(encoding), newline=""), strict=True)
        headers = next(reader)
        if not headers or len(headers) != len(set(headers)):
            raise ValueError("CSV requires unique headers")
        if not set(required) <= set(headers):
            raise ValueError(
                "Missing required CSV columns: " + str(sorted(set(required) - set(headers)))
            )
        rows = []
        for position, values in enumerate(reader):
            if len(values) != len(headers):
                raise ValueError(f"Malformed CSV row {position}: field count differs")
            rows.append(dict(zip(headers, values, strict=True)))
            if len(rows) > 100000:
                raise ValueError("Review CSV exceeds 100,000 data rows")
        return rows
    except (csv.Error, UnicodeError, StopIteration) as error:
        raise ValueError(f"Cannot parse {path.name}: {error}") from error


def definitions(paths: dict[str, str] | None = None) -> dict:
    paths = paths or {
        s: str(ROOT / f"experiments/category_classification/taxonomies/{s}_v1.json")
        for s in ["original_23", "reduced_12"]
    }
    if set(paths) != {"original_23", "reduced_12"}:
        raise ValueError("Review needs original_23 and reduced_12 definitions")
    result = {}
    for key, path in paths.items():
        value = read_json(Path(path))
        if value["scenario_id"] != key or set(value["mapping"]) != set(value["original_labels"]):
            raise ValueError("Invalid versioned taxonomy definition: " + key)
        if any(
            v is not None and v not in value["evaluation_labels"] for v in value["mapping"].values()
        ):
            raise ValueError("Mapping target outside versioned taxonomy: " + key)
        result[key] = {"definition": value, "sha256": file_hash(Path(path))}
    if (
        result["original_23"]["definition"]["original_labels"]
        != result["reduced_12"]["definition"]["original_labels"]
    ):
        raise ValueError("Scenario original label vocabularies differ")
    return result


def view(label, scenario, defs):
    if not label:
        return {"label": None, "status": "unavailable", "display": "Unavailable"}
    definition = defs[scenario]["definition"]
    if label not in definition["mapping"]:
        raise ValueError("Unknown original_23 category: " + label)
    mapped = definition["mapping"][label]
    return {
        "label": mapped,
        "status": "outside_reduced_taxonomy" if mapped is None else "mapped",
        "display": f"Outside reduced taxonomy — original prediction: {label}"
        if mapped is None
        else definition["display_names"][mapped],
    }


def load_source(input_csv: Path, run: Path, declared_provenance: str | None = None):
    manifest = read_json(run / "session_manifest.json")
    info = read_json(run / "input_manifest.json")
    if manifest.get("purpose") != "exploratory" or info.get("purpose") != "exploratory":
        raise ValueError("Only saved exploratory prediction runs may be reviewed")
    sha = file_hash(input_csv)
    if sha != manifest["contract"]["input_sha256"] or sha != info["source_sha256"]:
        raise ValueError(
            "Original input bytes differ from Step 4 input hash; supply the unchanged CSV"
        )
    if file_hash(run / "input_snapshot.json") != manifest["input_snapshot_sha256"]:
        raise ValueError("Saved input snapshot checksum differs")
    inputs = read_json(run / "input_snapshot.json")
    if [r["row_id"] for r in inputs] != manifest["contract"]["row_ids"] or len(
        {r["row_id"] for r in inputs}
    ) != len(inputs):
        raise ValueError("Saved selected row IDs differ or duplicate")
    parsing = info["parsing"]
    raw = read_csv(input_csv, parsing["encoding"])
    for row in inputs:
        position = row["row_position"]
        if position >= len(raw) or row["row_id"] != f"{sha}:{position}":
            raise ValueError("Stable row identity/position differs")
        original = raw[position]
        if (
            original[parsing["caption_column"]] != row["caption"]
            or hashlib.sha256(row["caption"].encode()).hexdigest() != row["caption_sha256"]
        ):
            raise ValueError("Input caption differs from saved prediction population")
        supplied = original[parsing["id_column"]] if parsing["id_column"] else None
        if row["supplied_id"] != supplied or row["metadata"] != {
            k: original[k] for k in parsing["metadata_columns"]
        }:
            raise ValueError("Saved input ID/selected metadata differs")
        row["post_id"] = original.get("post_id", "")
        recorded = original.get("provenance", original.get("data_provenance"))
        row["provenance"] = (
            recorded if recorded is not None else declared_provenance or "unspecified"
        )
        row["provenance_source"] = (
            "csv"
            if recorded is not None
            else "user_declaration"
            if declared_provenance
            else "unspecified"
        )
    candidates = list(manifest["candidate_runs"])
    states = read_json(run / "status.json")["candidates"]
    lookup = {}
    for key in candidates:
        successful = chunks(run, key)
        if len(successful) < states[key].get("completed_rows", 0):
            raise ValueError("Previously durable predictions missing: " + key)
        for pred in successful:
            identity = {r["row_id"]: r for r in inputs}
            if pred["row_id"] not in identity:
                raise ValueError("Prediction contains unknown input ID")
            row = identity[pred["row_id"]]
            if any(
                pred.get(k) != row[k]
                for k in ["caption", "caption_sha256", "row_position", "supplied_id", "metadata"]
            ):
                raise ValueError("Input/prediction identity mismatch: " + pred["row_id"])
            if pred["candidate_run_id"] != manifest["candidate_runs"][key]:
                raise ValueError("Prediction candidate identity differs")
            lookup[(pred["row_id"], key)] = pred
    for row in inputs:
        for key in candidates:
            if (row["row_id"], key) not in lookup:
                state = (
                    "skipped_blank"
                    if not row["caption"].strip()
                    else {"failed": "failed", "interrupted": "cancelled/unprocessed"}.get(
                        states[key]["state"], "pending"
                    )
                )
                lookup[(row["row_id"], key)] = {
                    "execution_status": state,
                    "original_predicted_category": None,
                }
    return inputs, lookup, manifest


def identity_fields(row):
    return {k: row[k] for k in ["row_id", "post_id", "caption", "provenance"]}


def annotations(path: Path | None, inputs: list[dict], defs: dict):
    known = {r["row_id"]: r for r in inputs}
    labels = set(defs["original_23"]["definition"]["original_labels"])
    result = {}
    errors = []
    for line, record in enumerate(
        read_csv(path, required=["row_id", *ANNOTATION_FIELDS]) if path else [], 2
    ):
        rid = record.get("row_id", "")
        prefix = f"Annotation CSV line {line}"
        if rid not in known:
            errors.append(prefix + ": unknown row_id " + rid)
            continue
        if rid in result:
            errors.append(prefix + ": duplicate row_id " + rid)
            continue
        missing = set(["row_id", *ANNOTATION_FIELDS]) - set(record)
        if missing:
            errors.append(prefix + ": missing columns " + str(sorted(missing)))
            continue
        for field in ["caption", "post_id", "provenance"]:
            if field in record and record[field] not in {
                str(known[rid][field]),
                str(spreadsheet_safe(known[rid][field])),
            }:
                errors.append(prefix + f": {field} differs from source; edit annotations only")
        status = record["review_status"]
        primary = record["primary_category_original_23"]
        alternatives = record["alternative_categories_original_23"]
        alts = alternatives.split("|") if alternatives else []
        if status and status not in STATUSES:
            errors.append(prefix + ": invalid review_status " + repr(status))
        if primary and primary not in labels:
            errors.append(prefix + ": invalid primary category " + repr(primary))
        if any(a not in labels for a in alts) or len(set(alts)) != len(alts):
            errors.append(
                prefix
                + ": alternatives must be unique original_23 IDs separated by | (no surrounding spaces)"
            )
        if primary and primary in alts:
            errors.append(prefix + ": primary category repeated as an alternative")
        if status == "clear" and (not primary or alts):
            errors.append(prefix + ": clear requires one primary category and no alternatives")
        if status and not record["reviewer"].strip():
            errors.append(prefix + ": reviewer is required for completed annotations")
        if not status and (primary or alternatives):
            errors.append(prefix + ": labels require an explicit review_status")
        result[rid] = {k: record[k] for k in ANNOTATION_FIELDS}
    if errors:
        raise ValueError("\n".join(errors))
    return result, {
        "input_rows": len(inputs),
        "annotation_rows": len(result),
        "missing_annotations": len(known.keys() - result.keys()),
        "unreviewed_rows": sum(not result.get(k, {}).get("review_status") for k in known),
    }


def findings(path: Path | None, inputs, keys):
    known = {r["row_id"] for r in inputs}
    result = []
    seen = set()
    for line, row in enumerate(
        read_csv(
            path, required=["row_id", "candidate_id", "finding", "finding_note", "review_mode"]
        )
        if path
        else [],
        2,
    ):
        rid, key = row.get("row_id"), row.get("candidate_id")
        if rid not in known or key not in keys or (rid, key) in seen:
            raise ValueError(
                f"Findings line {line}: unknown/duplicate row_id and candidate_id pair"
            )
        seen.add((rid, key))
        if row.get("finding", "") and row["finding"] not in FINDINGS:
            raise ValueError(f"Findings line {line}: invalid finding")
        if row.get("review_mode", "") not in {"", "blind", "model_assisted"}:
            raise ValueError(f"Findings line {line}: review_mode must be blind or model_assisted")
        if row.get("finding") and not row.get("review_mode"):
            raise ValueError(f"Findings line {line}: select review_mode for a finding")
        result.append(
            {
                k: row.get(k, "")
                for k in ["row_id", "candidate_id", "finding", "finding_note", "review_mode"]
            }
        )
    return result


def joined(inputs, predictions, keys, ann, defs):
    result = []
    for source in inputs:
        row = identity_fields(source)
        row.update({k: ann.get(row["row_id"], {}).get(k, "") for k in ANNOTATION_FIELDS})
        row["review_status"] = row["review_status"] or "unreviewed"
        primary = row["primary_category_original_23"]
        row["reviewer_reduced_12"] = view(primary, "reduced_12", defs)
        row["candidates"] = {}
        for key in keys:
            pred = predictions[(row["row_id"], key)]
            original = pred["original_predicted_category"]
            row["candidates"][key] = {
                "original": original,
                "execution_status": pred["execution_status"],
                **{s: view(original, s, defs) for s in ["original_23", "reduced_12"]},
            }
        for scenario in ["original_23", "reduced_12"]:
            successful = [
                p[scenario]["label"]
                for p in row["candidates"].values()
                if p["execution_status"] == "success" and p[scenario]["label"] is not None
            ]
            row[scenario + "_disagreement"] = len(set(successful)) > 1
            row[scenario + "_available_candidates"] = len(successful)
        result.append(row)
    return result


def summaries(rows, keys):
    statuses = dict(Counter(r["review_status"] for r in rows))
    result = {
        "rows": len(rows),
        "reviewed": sum(r["review_status"] != "unreviewed" for r in rows),
        "unreviewed": statuses.get("unreviewed", 0),
        "review_status_counts": statuses,
        "mismatches": {},
        "interpretation": "Descriptive label mismatches only, not model errors, accuracy, F1 or formal evaluation.",
    }
    for scenario in ["original_23", "reduced_12"]:
        counts = {}
        for key in keys:
            clear = [r for r in rows if r["review_status"] == "clear"]
            success = [r for r in clear if r["candidates"][key]["execution_status"] == "success"]
            eligible = [
                r
                for r in success
                if scenario == "original_23" or r["reviewer_reduced_12"]["label"] is not None
            ]

            def matches(r, scenario=scenario):
                return (
                    r["primary_category_original_23"]
                    if scenario == "original_23"
                    else r["reviewer_reduced_12"]["label"]
                )

            counts[key] = {
                "clear_reviewed_rows": len(clear),
                "unavailable_prediction_rows": len(clear) - len(success),
                "reviewer_outside_reduced_rows": len(success) - len(eligible),
                "denominator": len(eligible),
                "label_mismatch_count": sum(
                    r["candidates"][key][scenario]["label"] != matches(r) for r in eligible
                ),
                "predicted_outside_mapping_rows": sum(
                    r["candidates"][key][scenario]["label"] is None for r in eligible
                ),
                "denominator_definition": "Clear primary-labelled rows with successful candidate predictions; reduced view additionally requires substantive mapped reviewer label. Outside candidate predictions count as mismatches, not a model-error verdict.",
            }
        result["mismatches"][scenario] = counts
    return result


def generate(config: dict, action: str):
    allowed = {
        "input_csv",
        "prediction_run",
        "annotations_csv",
        "findings_csv",
        "output_root",
        "annotation_policy_version",
        "reviewer",
        "scenario_paths",
        "expected_provenance",
        "declared_provenance",
    }
    if set(config) - allowed:
        raise ValueError("Unknown review configuration keys: " + str(sorted(set(config) - allowed)))
    if action not in {"prepare", "validate", "report"}:
        raise ValueError("Choose prepare, validate or report")
    input_csv, run = (
        Path(config["input_csv"]).expanduser(),
        Path(config["prediction_run"]).expanduser(),
    )
    inputs, predictions, manifest = load_source(input_csv, run, config.get("declared_provenance"))
    expected_provenance = config.get("expected_provenance")
    if expected_provenance and any(r["provenance"] != expected_provenance for r in inputs):
        raise ValueError(
            "Input provenance differs from expected_provenance="
            + expected_provenance
            + "; choose the intended collection, do not relabel source records"
        )
    defs = definitions(config.get("scenario_paths"))
    annpath = (
        Path(config["annotations_csv"]).expanduser() if config.get("annotations_csv") else None
    )
    if action in {"validate", "report"} and annpath is None:
        raise ValueError("Configure annotations_csv for validation/report generation")
    ann, validation = annotations(annpath, inputs, defs)
    keys = list(manifest["candidate_runs"])
    followups = findings(
        Path(config["findings_csv"]) if config.get("findings_csv") else None, inputs, keys
    )
    if action == "validate":
        return {"valid": True, **validation}
    rows = joined(inputs, predictions, keys, ann, defs)
    root = Path(config["output_root"]).expanduser().resolve()
    protected = [run.resolve(), input_csv.resolve()]
    if annpath:
        protected.append(annpath.resolve())
    if any(root == p or root.is_relative_to(p) for p in protected):
        raise ValueError("Choose separate review output_root outside prediction/source directories")
    if root.is_relative_to(ROOT) and not root.is_relative_to(
        ROOT / "experiments/category_classification/outputs"
    ):
        raise ValueError(
            "Private review outputs belong under ignored experiment outputs or outside repository"
        )
    target = root / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_review_" + uuid.uuid4().hex[:8]
    )
    target.mkdir(parents=True, exist_ok=False)
    if action == "prepare":
        blind = [{**identity_fields(r), **dict.fromkeys(ANNOTATION_FIELDS, "")} for r in inputs]
        write_verified(target / "blind_annotations.csv", csv_text(blind))
        json_verified(target / "blind_annotations_exact.json", blind)
        policy = Path(__file__).with_name("annotation_guide.md").read_text()
        write_verified(
            target / "annotation_guide.md",
            policy
            + "\nAllowed original_23 IDs: "
            + ", ".join(defs["original_23"]["definition"]["original_labels"])
            + "\n",
        )
    assisted = []
    for row in rows:
        flat = {k: v for k, v in row.items() if k != "candidates"}
        flat["reviewer_reduced_12"] = row["reviewer_reduced_12"]["label"]
        flat["reviewer_reduced_12_status"] = row["reviewer_reduced_12"]["status"]
        for key, pred in row["candidates"].items():
            flat.update(
                {
                    key + "__original_prediction": pred["original"],
                    key + "__execution_status": pred["execution_status"],
                    key + "__reduced_12": pred["reduced_12"]["label"],
                    key + "__reduced_12_status": pred["reduced_12"]["status"],
                }
            )
        assisted.append(flat)
    write_verified(target / "model_assisted_review.csv", csv_text(assisted))
    if not followups:
        followups = [
            {
                "row_id": r["row_id"],
                "candidate_id": k,
                "finding": "",
                "finding_note": "",
                "review_mode": "",
            }
            for r in inputs
            for k in keys
        ]
    write_verified(target / "findings.csv", csv_text(followups))
    summary = summaries(rows, keys)
    payload = {
        "title": TITLE,
        "rows": rows,
        "findings": followups,
        "summary": summary,
        "candidates": keys,
        "taxonomy_definitions": defs,
    }
    json_verified(target / "review_exact.json", payload)
    if action == "report":
        template = Path(__file__).with_name("report_template.html").read_text()
        write_verified(target / "report.html", template.replace("__PAYLOAD__", safe_json(payload)))
    record = {
        "action": action,
        "created_utc": datetime.now(UTC).isoformat(),
        "title": TITLE,
        "config": config,
        "annotation_policy_version": config.get("annotation_policy_version", ""),
        "reviewer": config.get("reviewer", ""),
        "validation": validation,
        "provenance_counts": dict(Counter(r["provenance"] for r in inputs)),
        "provenance_evidence_counts": dict(Counter(r["provenance_source"] for r in inputs)),
        "provenance_note": "All-synthetic exploratory collection requested by user; per-row source provenance preserved, not independently validated.",
        "sources": {
            "input_csv": {"path": str(input_csv), "sha256": file_hash(input_csv)},
            "prediction_manifest": {
                "path": str(run / "session_manifest.json"),
                "sha256": file_hash(run / "session_manifest.json"),
            },
            "input_snapshot_sha256": manifest["input_snapshot_sha256"],
            "chunk_files": {
                str(p.relative_to(run)): file_hash(p) for p in (run / "chunks").rglob("*.json")
            },
        },
        "annotation_file": {"path": str(annpath), "sha256": file_hash(annpath)}
        if annpath
        else None,
        "findings_file": {
            "path": config["findings_csv"],
            "sha256": file_hash(Path(config["findings_csv"])),
        }
        if config.get("findings_csv")
        else None,
        "taxonomy_definitions": defs,
        "files": {p.name: file_hash(p) for p in target.iterdir() if p.is_file()},
        "training": False,
        "inference": False,
        "database_access": False,
        "test_access": False,
    }
    json_verified(target / "review_manifest.json", record)
    write_verified(
        target / "COMPLETE", "Review files verified; missing annotations remain unreviewed\n"
    )
    return {"output": str(target), "validation": validation, "summary": summary}
