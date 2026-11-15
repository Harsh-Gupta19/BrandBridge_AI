"""Deterministic group sampling, independent blind reviews and adjudication checks."""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from app.ml.inference.category_review.core import (
    ANNOTATION_FIELDS,
    annotations,
    definitions,
    read_csv,
)

from .common import csv_text, digest, exposure, file_hash, json_verified, now, seal, write_verified

EXTRA = ["policy_version", "review_timestamp", "predictions_visible", "visual_media_used"]
FINAL = ["adjudicator", "adjudicated_at", "reviewer_ids", "resolution_reason", "caption_supported"]


def sample(config, target):
    audited = [
        json.loads(line)
        for line in Path(config["overlap_records"]).read_text().split("\n")
        if line.strip()
    ]
    summary = json.loads(Path(config["overlap_summary"]).read_text())
    seed = config.get("seed")
    cap = config.get("max_posts_per_group")
    limit = config.get("max_groups")
    if not isinstance(seed, int) or not isinstance(cap, int) or cap < 1:
        raise ValueError("Explicit integer seed and positive max_posts_per_group required")
    if limit is not None and (not isinstance(limit, int) or limit < 1):
        raise ValueError("max_groups is null/all or a positive integer")
    role = config.get("role")
    if role not in {"held_out_selection", "untouched_confirmation"}:
        raise ValueError("Explicit evaluation role required")
    reserved_groups = set()
    prior_roles = []
    for raw in config.get("prior_role_manifests", []):
        prior = json.loads(Path(raw).read_text())
        prior_roles.append({"path": raw, "sha256": file_hash(Path(raw)), "role": prior["role"]})
        if prior["role"] != role:
            reserved_groups.update(prior["group_assignments"].values())
    groups = defaultdict(list)
    for row in audited:
        reasons = list(row["inclusion_reasons"])
        if (
            config.get("reserved_test_role") == role
            and config.get("allow_protected_assignment") is True
        ):
            reasons = [r for r in reasons if r != "protected_test_assignment"]
        if not reasons and row["group_id"] not in reserved_groups:
            groups[row["group_id"]].append(row)
    rng = random.Random(seed)
    keys = sorted(groups)
    rng.shuffle(keys)
    if limit is not None:
        keys = keys[:limit]
    cohort = config["cohort_id"]
    rows = []
    for group in keys:
        options = sorted(groups[group], key=lambda r: r["post_id"])
        rng.shuffle(options)
        for row in options[:cap]:
            rows.append(
                {**row, "row_id": digest([cohort, row["post_id"]]), "provenance": row["provenance"]}
            )
    rows.sort(key=lambda r: r["row_id"])
    if not rows:
        json_verified(
            target / "readiness.json",
            {
                "ready": False,
                "blockers": [
                    "No eligible public-observable unseen identity-group captions under current rules"
                ],
                "alternatives": "Audit separately named seen-creator/synthetic strata; never silently blend them into primary",
            },
        )
        seal(target)
        return {"selected": 0, "groups": 0}
    json_verified(target / "private_samples.json", rows)
    blind = [
        {
            "row_id": r["row_id"],
            "caption": r["caption"],
            **dict.fromkeys([*ANNOTATION_FIELDS, *EXTRA], ""),
        }
        for r in rows
    ]
    for reviewer in ["A", "B"]:
        write_verified(target / f"blind_reviewer_{reviewer}.csv", csv_text(blind))
    write_verified(
        target / "adjudication_template.csv",
        csv_text([{**r, **dict.fromkeys(FINAL, "")} for r in blind]),
    )
    write_verified(
        target / "annotation_guide.md",
        Path(__file__)
        .parents[2]
        .joinpath("inference/category_review/annotation_guide.md")
        .read_text()
        + "\nFormal extension: fill policy_version, timezone-aware ISO review_timestamp, predictions_visible=false and visual_media_used=true/false. Two independent reviewers then one adjudicator. Labels must be caption supported. Do not expose predictions before final-label freeze.\n",
    )
    record = {
        "cohort_id": cohort,
        "role": role,
        "sampling": config,
        "prior_role_manifests": prior_roles,
        "other_role_groups_excluded": len(reserved_groups),
        "source_overlap_sha256": file_hash(Path(config["overlap_records"])),
        "source_summary_sha256": file_hash(Path(config["overlap_summary"])),
        "source_summary": summary,
        "selected_ids": [r["row_id"] for r in rows],
        "groups": len(keys),
        "posts": len(rows),
        "group_assignments": {r["row_id"]: r["group_id"] for r in rows},
        "provenance_counts": dict(Counter(r["provenance"] for r in rows)),
        "sampling_category_counts": dict(
            Counter(r.get("sampling_category") or "unlabelled" for r in rows)
        ),
        "sampling_population": "Deterministic group-capped convenience sample of the explicitly audited frame; not deployment-prevalence representative",
        "category_enriched": False,
        "created_utc": now(),
        "near_duplicate_risk": "Not semantically deduplicated",
        "private_samples_sha256": file_hash(target / "private_samples.json"),
    }
    json_verified(target / "sampling_manifest.json", record)
    json_verified(
        target / "readiness.json",
        {
            "ready_for_annotation": True,
            "ready_for_inference": False,
            "blockers": [
                "Independent reviews, adjudication, protocol decisions/approval and final freeze required"
            ],
        },
    )
    exposure(
        target,
        cohort,
        "blind_annotation_preparation",
        labels=False,
        details={"database_labels_in_private_audit_only": True},
    )
    seal(target)
    return record


def timestamp(value, where):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
    except (ValueError, AttributeError):
        raise ValueError("Timezone-aware ISO timestamp required: " + where) from None


def independent_reviews(package: Path, reviewer_paths: list[Path], policy_version: str, defs):
    from .common import verify_seal

    verify_seal(package)
    private = json.loads((package / "private_samples.json").read_text())
    inputs = [{**r, "post_id": r["post_id"]} for r in private]
    if len(reviewer_paths) != 2 or len({p.resolve() for p in reviewer_paths}) != 2:
        raise ValueError("Two distinct independent reviewer files required")
    reviews = []
    for path in reviewer_paths:
        validated, coverage = annotations(path, inputs, defs)
        raw = {r["row_id"]: r for r in read_csv(path)}
        if coverage["unreviewed_rows"]:
            raise ValueError(
                "Independent reviewer file has missing/unreviewed annotations: " + str(path)
            )
        for rid, row in raw.items():
            if row.get("policy_version") != policy_version:
                raise ValueError("Annotation policy differs: " + rid)
            timestamp(row.get("review_timestamp"), rid)
            if row.get("predictions_visible") != "false":
                raise ValueError("Blind primary review requires predictions_visible=false: " + rid)
            if row.get("visual_media_used") not in {"true", "false"}:
                raise ValueError("Record visual_media_used for " + rid)
        reviews.append((validated, raw))
    for r in inputs:
        if reviews[0][0][r["row_id"]]["reviewer"] == reviews[1][0][r["row_id"]]["reviewer"]:
            raise ValueError("Independent reviewers must differ: " + r["row_id"])
    return inputs, reviews


def validate_annotations(
    package: Path, reviewer_paths: list[Path], final_path: Path, policy_version: str, defs
):
    inputs, reviews = independent_reviews(package, reviewer_paths, policy_version, defs)
    final, coverage = annotations(final_path, inputs, defs)
    raw_final = {r["row_id"]: r for r in read_csv(final_path)}
    if coverage["unreviewed_rows"]:
        raise ValueError("Adjudication contains missing/unresolved review statuses")
    labels = []
    for r in inputs:
        rid = r["row_id"]
        a = reviews[0][0][rid]
        b = reviews[1][0][rid]
        f = raw_final[rid]
        if a["reviewer"] == b["reviewer"]:
            raise ValueError("Independent reviewers must differ: " + rid)
        if set(f.get("reviewer_ids", "").split("|")) != {a["reviewer"], b["reviewer"]}:
            raise ValueError("Adjudication must reference both reviewer IDs: " + rid)
        if not f.get("adjudicator") or not f.get("resolution_reason"):
            raise ValueError("Adjudicator/resolution_reason required: " + rid)
        timestamp(f.get("adjudicated_at"), rid)
        if f.get("policy_version") != policy_version or f.get("predictions_visible") != "false":
            raise ValueError("Final policy/blinding differs: " + rid)
        if f.get("caption_supported") not in {"true", "false"}:
            raise ValueError("Record caption_supported for every row: " + rid)
        use = final[rid]["review_status"] == "clear" and f["caption_supported"] == "true"
        labels.append(
            {
                **r,
                **final[rid],
                "adjudicator": f["adjudicator"],
                "adjudicated_at": f["adjudicated_at"],
                "reviewer_ids": f["reviewer_ids"],
                "resolution_reason": f["resolution_reason"],
                "language_reviewed": f.get("language_reviewed") == "true",
                "language_label": f.get("language_label")
                if f.get("language_reviewed") == "true"
                else None,
                "reviewers_visual_media_used": {
                    reviews[i][0][rid]["reviewer"]: reviews[i][1][rid]["visual_media_used"]
                    for i in range(2)
                },
                "primary_included": use,
                "primary_exclusion_reason": None if use else "not_clear_or_not_caption_supported",
                "review_references": [
                    {"file_sha256": file_hash(p), "row_id": rid} for p in reviewer_paths
                ],
            }
        )
    return labels


def adjudication_review(config, target):
    policy = json.loads(Path(config["protocol"]).read_text()).get("annotation_policy_version")
    if not policy:
        raise ValueError("Choose annotation_policy_version before reviewing captions")
    defs = definitions(config.get("scenario_paths"))
    rows, reviews = independent_reviews(
        Path(config["sampling_package"]), [Path(p) for p in config["reviewers"]], policy, defs
    )
    output = []
    for r in rows:
        rid = r["row_id"]
        a, b = reviews[0][0][rid], reviews[1][0][rid]
        item = {
            "row_id": rid,
            "caption": r["caption"],
            **dict.fromkeys([*ANNOTATION_FIELDS, *EXTRA, *FINAL], ""),
        }
        item["reviewer_ids"] = a["reviewer"] + "|" + b["reviewer"]
        item["policy_version"] = policy
        item["reviewer_disagreement"] = any(
            a[k] != b[k]
            for k in [
                "review_status",
                "primary_category_original_23",
                "alternative_categories_original_23",
            ]
        )
        for name, record in [("A", a), ("B", b)]:
            for field in ANNOTATION_FIELDS:
                item["reviewer_" + name + "__" + field] = record[field]
        output.append(item)
    write_verified(target / "adjudication_review.csv", csv_text(output))
    json_verified(target / "adjudication_review_exact.json", output)
    seal(target)
    return {
        "output": str(target),
        "rows": len(rows),
        "disagreements": sum(r["reviewer_disagreement"] for r in output),
        "final_labels_auto_filled": False,
    }


def validate_single_annotations(package: Path, annotation_path: Path, policy_version: str, defs):
    """One explicitly declared reviewer; never manufacture independent adjudication."""
    from .common import verify_seal

    verify_seal(package)
    inputs = json.loads((package / "private_samples.json").read_text())
    validated, coverage = annotations(annotation_path, inputs, defs)
    if coverage["unreviewed_rows"]:
        raise ValueError(
            f"Single-reviewer file has {coverage['unreviewed_rows']} missing/unreviewed rows"
        )
    raw = {r["row_id"]: r for r in read_csv(annotation_path)}
    reviewers = {r["reviewer"] for r in validated.values()}
    if len(reviewers) != 1:
        raise ValueError("Single-reviewer mode requires one consistent reviewer ID")
    labels = []
    for original in inputs:
        rid = original["row_id"]
        r = raw[rid]
        if r.get("policy_version") != policy_version:
            raise ValueError("Single-review policy version differs: " + rid)
        timestamp(r.get("review_timestamp"), rid)
        if r.get("predictions_visible") != "false" or r.get("visual_media_used") != "false":
            raise ValueError("Single-review page requires blind caption-only labels: " + rid)
        if r.get("finalised") != "true" or r.get("caption_supported") not in {"true", "false"}:
            raise ValueError("Explicit finalised=true and caption_supported required: " + rid)
        include = r["review_status"] == "clear" and r["caption_supported"] == "true"
        labels.append(
            {
                **original,
                **validated[rid],
                "annotation_review_mode": "single_reviewer",
                "independent_review": False,
                "adjudicator": None,
                "adjudicated_at": None,
                "reviewer_ids": r["reviewer"],
                "resolution_reason": "Single reviewer finalised this label; no independent adjudication",
                "primary_included": include,
                "primary_exclusion_reason": None
                if include
                else "not_clear_or_not_caption_supported",
                "language_reviewed": False,
                "language_label": None,
                "review_references": [{"file_sha256": file_hash(annotation_path), "row_id": rid}],
            }
        )
    return labels
