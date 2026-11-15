"""Fingerprint-matched Train/Development overlap audit; no predictions or Test metrics."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .common import ROOT, digest, file_hash, json_verified, write_verified


def references(register_path: Path):
    import pandas as pd

    register = json.loads(register_path.read_text())
    root = Path(register["dataset"]["directory"])
    if not root.is_absolute():
        root = ROOT / root
    for name, key in [
        ("dataset.parquet", "raw_dataset_sha256"),
        ("split_manifest.parquet", "raw_split_sha256"),
    ]:
        if file_hash(root / name) != register["dataset"][key]:
            raise ValueError("Frozen " + name + " fingerprint mismatch")
    frame = pd.read_parquet(root / "dataset.parquet")
    used = frame.loc[frame.included & frame.split.isin(["Train", "Development"])]
    if (
        len(used.loc[used.split == "Train"]) != register["dataset"]["expected_train"]
        or len(used.loc[used.split == "Development"]) != register["dataset"]["expected_development"]
    ):
        raise ValueError("Frozen Train/Development populations differ")
    return (
        register,
        used.to_dict("records"),
        frame[["creator_id", "identity_group", "group_id"]].drop_duplicates().to_dict("records"),
    )


def read_exposures(paths):
    from app.ml.inference.category_review.core import read_csv

    result = []
    identities = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.is_file():
            raise ValueError("Missing explicitly configured exploratory input: " + str(path))
        rows = read_csv(path) if path.suffix.lower() == ".csv" else json.loads(path.read_text())
        for row in rows:
            result.append(
                {
                    "post_id": row.get("post_id") or row.get("supplied_id"),
                    "identity_group": row.get("identity_group")
                    or row.get("metadata", {}).get("identity_group"),
                    "group_id": row.get("group_id") or row.get("metadata", {}).get("group_id"),
                    "creator_id": row.get("creator_id")
                    or row.get("metadata", {}).get("creator_id"),
                    "caption": row.get("caption", row.get("original_caption", "")),
                }
            )
        identities.append({"path": str(path), "sha256": file_hash(path), "rows": len(rows)})
    return result, identities


def compare(records, used, all_groups, exposed):
    from app.ml.training.category_classification.dataset import template_key
    from app.ml.training.category_classification.text import clean_caption

    used_ids = {str(r["post_id"]) for r in used}
    used_creators = {str(r["creator_id"]) for r in used}
    used_groups = {str(r["group_id"]) for r in used}
    used_identity = {str(r["identity_group"]) for r in used if r.get("identity_group")}
    group_map = {str(r["creator_id"]): str(r["group_id"]) for r in all_groups}
    norms = {digest(clean_caption(r["original_caption"])) for r in used}
    exacts = {digest(r["original_caption"]) for r in used}
    templates = {digest(template_key(clean_caption(r["original_caption"]))) for r in used}
    exposure_ids = {str(r["post_id"]) for r in exposed if r.get("post_id")}
    exposure_creators = {str(r["creator_id"]) for r in exposed if r.get("creator_id")}
    identity_map = {
        str(r["creator_id"]): str(r["identity_group"])
        for r in all_groups
        if r.get("identity_group")
    }
    exposed_groups = {r.get("group_id") or group_map.get(str(r.get("creator_id"))) for r in exposed}
    exposed_identities = {
        r.get("identity_group") or identity_map.get(str(r.get("creator_id"))) for r in exposed
    }
    exposed_groups.discard(None)
    exposed_identities.discard(None)
    exposure_norms = {
        digest(clean_caption(r["caption"])) for r in exposed if isinstance(r.get("caption"), str)
    }
    within = Counter(digest(clean_caption(r.get("caption") or "")) for r in records)
    split_indexes = {}
    for split in ["Train", "Development"]:
        subset = [r for r in used if r.get("split") == split]
        split_indexes[split] = {
            "post_id": {str(r["post_id"]) for r in subset},
            "creator_id": {str(r["creator_id"]) for r in subset},
            "group_id": {str(r["group_id"]) for r in subset},
            "identity_group": {str(r["identity_group"]) for r in subset if r.get("identity_group")},
            "exact": {digest(r["original_caption"]) for r in subset},
            "normalised": {digest(clean_caption(r["original_caption"])) for r in subset},
            "template": {
                digest(template_key(clean_caption(r["original_caption"]))) for r in subset
            },
        }
    audited = []
    for original in records:
        r = dict(original)
        text = r.get("caption") or ""
        normalized = digest(clean_caption(text))
        cid = str(r.get("creator_id") or "")
        identity = r.get("identity_group")
        group = group_map.get(cid, str(identity) if identity else None)
        seen_post = str(r.get("post_id")) in used_ids
        seen_group = cid in used_creators or group in used_groups or identity in used_identity
        resolved = bool(cid and identity and group)
        concern = []
        if not text.strip():
            concern.append("blank_caption")
        if seen_post:
            concern.append("seen_post")
        if digest(text) in exacts:
            concern.append("exact_caption_overlap")
        if normalized in norms:
            concern.append("normalised_caption_overlap")
        if digest(template_key(clean_caption(text))) in templates:
            concern.append("template_overlap_heuristic")
        if within[normalized] > 1:
            concern.append("within_source_duplicate")
        if (
            str(r.get("post_id")) in exposure_ids
            or normalized in exposure_norms
            or cid in exposure_creators
            or group in exposed_groups
            or identity in exposed_identities
        ):
            concern.append("previous_exploratory_exposure")
        if not resolved:
            concern.append("unknown_identity")
        if seen_group:
            concern.append("seen_creator_or_group")
        if r.get("provenance") != "PUBLIC_OBSERVABLE":
            concern.append("non_public_provenance")
        if r.get("creator_role") == "test_only":
            concern.append("protected_test_assignment")
        r.update(
            group_id=group,
            normalised_caption_hash=normalized,
            exact_caption_hash=digest(text),
            template_hash=digest(template_key(clean_caption(text))),
            inclusion_reasons=concern,
            primary_eligible=not concern,
            independence_status="seen_post"
            if seen_post
            else "unseen_post_seen_creator"
            if seen_group
            else "unseen_creator_caption"
            if resolved
            and not {
                "exact_caption_overlap",
                "normalised_caption_overlap",
                "template_overlap_heuristic",
            }
            & set(concern)
            else "duplicate_template_concern"
            if resolved
            else "unknown_identity",
        )
        r["reference_overlap"] = {
            split: {
                "post_id": str(r.get("post_id")) in index["post_id"],
                "creator_id": cid in index["creator_id"],
                "group_id": group in index["group_id"],
                "identity_group": identity in index["identity_group"],
                "exact_caption": r["exact_caption_hash"] in index["exact"],
                "normalised_caption": normalized in index["normalised"],
                "template": r["template_hash"] in index["template"],
            }
            for split, index in split_indexes.items()
        }
        audited.append(r)
    return audited


def audit(config, target):
    register, used, groups = references(Path(config["register"]))
    records = [
        json.loads(line)
        for line in Path(config["source_records"]).read_text().split("\n")
        if line.strip()
    ]
    if len({r.get("post_id") for r in records}) != len(records):
        raise ValueError("Duplicate source post IDs")
    exposed, exposure_refs = read_exposures(config.get("exploratory_inputs", []))
    rows = compare(records, used, groups, exposed)
    summary = {
        "source_records": len(rows),
        "source_creators": len({r.get("creator_id") for r in rows}),
        "source_identity_groups": len(
            {r.get("identity_group") for r in rows if r.get("identity_group")}
        ),
        "eligible_creators": len({r["creator_id"] for r in rows if r["primary_eligible"]}),
        "reference_overlap_counts": {
            split: dict(
                Counter(
                    flag
                    for r in rows
                    for flag, value in r["reference_overlap"][split].items()
                    if value
                )
            )
            for split in ["Train", "Development"]
        },
        "eligible_posts": sum(r["primary_eligible"] for r in rows),
        "independent_groups": len({r["group_id"] for r in rows if r["primary_eligible"]}),
        "by_provenance": dict(Counter(r.get("provenance", "unknown") for r in rows)),
        "blank_captions": sum(not (r.get("caption") or "").strip() for r in rows),
        "unlabelled": sum(not r.get("sampling_category") for r in rows),
        "sampling_category_counts": dict(
            Counter(r.get("sampling_category") or "unlabelled" for r in rows)
        ),
        "label_quality_counts": dict(Counter(r.get("label_provenance") or "unknown" for r in rows)),
        "roles": dict(Counter(r.get("creator_role", "unknown") for r in rows)),
        "exclusion_counts": dict(
            Counter(reason for r in rows for reason in r["inclusion_reasons"])
        ),
        "independence_counts": dict(Counter(r["independence_status"] for r in rows)),
        "eligible_sampling_category_support": dict(
            Counter(
                r.get("sampling_category") or "unlabelled" for r in rows if r["primary_eligible"]
            )
        ),
        "language_metadata": "Profile languages are unverified creator metadata, not caption language labels",
        "template_method": "Existing clean_caption + template_key; remove hashtags, replace digits, casefold/whitespace. Not semantic deduplication.",
        "near_duplicate_screen": "Not supported by existing utilities; not assessed; residual lexical/semantic duplicate risk requires protocol acknowledgement",
        "exposure_history_complete": config.get("exposure_history_complete", False),
        "exploratory_inputs": exposure_refs,
        "reference_dataset": register["dataset"],
        "raw_source_sha256": file_hash(Path(config["source_records"])),
    }
    write_verified(
        target / "overlap_records.jsonl",
        "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in rows) + "\n",
    )
    json_verified(target / "overlap_summary.json", summary)
    return summary
