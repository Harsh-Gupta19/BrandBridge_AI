"""Metadata-only full-snapshot audit and blind Train/validation repair pilot."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.schema import (
    HEADS,
    LABEL_FIELDS,
)
from experiments.output_01.portable.brandbridge_output01.val_io import csv_file, seal

ROOT = Path(__file__).resolve().parents[3]
STEP1 = ROOT / ".local/output_01/step1/audit_source_20261118T125957666404Z"
SNAPSHOT = ROOT / ".local/output_01/step2/snapshot_20261118T131611050618Z"
EXPORT = ROOT / ".local/output_01/step3/export_20261118T133211499071Z"
SEED = "output01_label_repair_pilot_140_v1_20261119"
GROUPS = (
    "poetry_mapping",
    "narrative_mapping",
    "cross_category_tag_origin",
    "catchall_mapping",
    "tag_completeness",
    "review_to_inform",
    "direct_ai_controls",
)


def hash_text(value):
    return hashlib.sha256(value.encode()).hexdigest()


def source_class(provenance, head):
    source = (provenance.get(head, {}) or {}).get("source", "")
    if source == "AI_DIRECT_SEMANTIC":
        return "AI_DIRECT_SEMANTIC"
    if (
        "WEAK" in source.upper()
        or "RULE" in source.upper()
        or "MAPPING" in source.upper()
    ):
        return "weak_rule_or_mapping"
    return source or "unknown"


def annotation_state(value, finalized):
    """User-assumed review status, never a rewrite of evidenced provenance."""
    empty = (
        value is None or value == [] or (isinstance(value, str) and not value.strip())
    )
    if not empty:
        return "filled_assumed_human_reviewed"
    return "reviewed_unknown" if finalized is True else "unfilled"


def tag_mask_proposal(row, provenance):
    """Empty fields provide no positives or negatives, regardless of source."""
    if (
        annotation_state(row["subject_tag_ids"], row.get("finalized"))
        == "filled_assumed_human_reviewed"
    ):
        return None
    old = row["subject_tags_element_mask"]
    if not row["subject_tags_known"] and not any(old):
        return None
    return {
        "head": "subject_tags",
        "action": "PROPOSE_EMPTY_FIELD_UNKNOWN",
        "old_value": row["subject_tag_ids"],
        "proposed_value": None,
        "old_known": row["subject_tags_known"],
        "proposed_known": False,
        "old_observed_indices": [i for i, v in enumerate(old) if v],
        "proposed_observed_indices": [],
        "positives_preserved": [],
        "negative_elements_proposed_unknown": sum(old),
        "annotation_state": annotation_state(
            row["subject_tag_ids"], row.get("finalized")
        ),
        "status": "candidate_not_applied",
        "reason": "empty field is unknown or unfilled, never none-apply",
        "training_blocker": "versioned masks and eligibility must be rebuilt before training",
        "annotation_version": "v1.1",
        "repair_rule_version": "label_repair_rules_v1.1-draft-r2",
    }


def issues_for(row, old, mapped, provenance, catchalls, cross_ids):
    issues = []
    fmt_source = source_class(provenance, "editorial_format")
    direct_fmt = fmt_source == "AI_DIRECT_SEMANTIC"
    if (
        not direct_fmt
        and old.get("style") == "poetic"
        and "poetry_and_shayari" in (row["editorial_format"] or [])
    ):
        issues.append("poetry_mapping")
    if not direct_fmt and old.get("style") == "narrative":
        issues.append("narrative_mapping")
    if (
        mapped.get("subcategory_method") == "cross_category_to_tag"
        and source_class(provenance, "subject_tags") != "AI_DIRECT_SEMANTIC"
    ):
        issues.append("cross_category_tag_origin")
    if (
        row["subcategory_v1"] in catchalls
        and source_class(provenance, "subcategory") != "AI_DIRECT_SEMANTIC"
    ):
        issues.append("catchall_mapping")
    if tag_mask_proposal(row, provenance):
        issues.append("tag_completeness")
    if (
        str(old.get("purpose", "")).strip().casefold() == "review"
        and row["intent"] == "inform"
        and source_class(provenance, "intent") != "AI_DIRECT_SEMANTIC"
    ):
        issues.append("review_to_inform")
    if source_class(provenance, "subject_tags") == "AI_DIRECT_SEMANTIC":
        issues.append("direct_ai_controls")
    return issues


def sample_pilot(pools, per_group=20):
    """Fixed salted order, round-robin strata, unique posts; soft creator cap2."""
    chosen = []
    used = set()
    creators = Counter()
    for group in GROUPS:
        strata = defaultdict(list)
        for row in pools.get(group, []):
            if row["split"] not in ("train", "validation") or not row["usable"]:
                continue
            strata[(row["platform"], row["provenance"], row["split"])].append(row)
        for values in strata.values():
            values.sort(key=lambda r: hash_text(SEED + group + r["post_id"]))
        n = 0
        for cap in (2, 999):
            cursors = {key: 0 for key in strata}
            while n < per_group:
                progressed = False
                for key in sorted(strata):
                    values = strata[key]
                    while cursors[key] < len(values):
                        row = values[cursors[key]]
                        cursors[key] += 1
                        if row["post_id"] in used or creators[row["creator_id"]] >= cap:
                            continue
                        chosen.append({**row, "selection_group": group})
                        used.add(row["post_id"])
                        creators[row["creator_id"]] += 1
                        n += 1
                        progressed = True
                        break
                    if n >= per_group:
                        break
                if not progressed:
                    break
        if n != per_group:
            raise ValueError(
                "insufficient eligible development pilot rows for " + group
            )
    return chosen


def load_metadata(path, fields):
    out = {}
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            if any(k in r for k in ("caption", "raw_caption", "model_text")):
                raise ValueError("workbook metadata unexpectedly contains caption text")
            post = r["post_id"]
            if post in out:
                raise ValueError("duplicate workbook metadata join")
            out[post] = {k: r.get(k) for k in fields}
    return out


def file_specs():
    return [
        (EXPORT / "training_upload/train.parquet", "train"),
        (EXPORT / "training_upload/validation.parquet", "validation"),
        (EXPORT / "protected_internal_test/internal_test.parquet", "test"),
        (EXPORT / "local_quarantine/quarantine.parquet", "quarantine"),
    ]


def audit(output_root):
    # Verify explicit immutable inputs; no .env, DB, model or encoder access.
    if (
        digest(STEP1 / "manifest.json")
        != "7fdf72ecb4848a605d307e6761fca578dac5d3e4bb5f17f258405dfe3ff250d9"
    ):
        raise ValueError("Step1 source identity mismatch")
    if (
        digest(SNAPSHOT / "manifest.json")
        != "208b44c99e0aeca7df080829fc605ced33e29d809269e87f6af4644e88228996"
    ):
        raise ValueError("snapshot identity mismatch")
    source_manifest = json.loads((STEP1 / "manifest.json").read_text())
    for name in (
        "pool_workbook_original_records.jsonl.gz",
        "pool_workbook_mapped_records.jsonl.gz",
    ):
        if digest(STEP1 / name) != source_manifest[name]:
            raise ValueError("workbook metadata checksum mismatch")
    originals = load_metadata(
        STEP1 / "pool_workbook_original_records.jsonl.gz",
        ("creator_id", "style", "purpose", "subcategory", "topics", "v2_category"),
    )
    mapped = load_metadata(
        STEP1 / "pool_workbook_mapped_records.jsonl.gz",
        (
            "creator_id",
            "category_v1",
            "subcategory_v1",
            "subcategory_method",
            "content_formats",
            "subject_tag_ids",
            "purpose_norm",
            "finalized",
        ),
    )
    if len(originals) != 95877 or originals.keys() != mapped.keys():
        raise ValueError("workbook scope/join mismatch")
    tax = json.loads((SNAPSHOT / "taxonomy.json").read_text())
    tag_ids = [r["id"] for r in tax["label_indexes"]["subject_tag"]]
    catchalls = {
        r["id"]
        for r in tax["terms"]
        if r["kind"] == "subcategory" and r["id"].endswith("_other")
    }
    cross_ids = {
        r["id"]
        for r in tax["terms"]
        if r["kind"] == "subject_tag" and r["parent_id"] is None
    }
    root = Path(output_root).resolve()
    if not root.is_relative_to(ROOT / ".local/output_01/label_repair"):
        raise ValueError("use private explicit .local/output_01/label_repair root")
    out = root / ("audit_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    counts = Counter()
    status_counts = Counter()
    eligibility_changes = Counter()
    rules = Counter()
    provenance_counts = Counter()
    mask_impact = Counter()
    format_source = Counter()
    label_sources = Counter()
    poetic_current = Counter()
    poetic_mapped = Counter()
    narrative = Counter()
    submethods = Counter()
    cross_origins = Counter()
    pools = defaultdict(list)
    seen = set()
    tag_stats = {tag: Counter() for tag in tag_ids}
    columns = [
        "post_id",
        "creator_id",
        "split",
        "platform",
        "category_v1",
        "subcategory_v1",
        "subject_tag_ids",
        "editorial_format",
        "intent",
        "label_provenance",
        "review_metadata",
        "finalized",
        "workbook_finalized",
        "ai_finalized",
        "has_topics",
        "gate_unclear",
        "reason",
    ]
    for h in HEADS:
        columns.extend([h + "_known", h + "_element_mask"])
    used_inputs = {}
    with gzip.open(
        out / "repair_candidates_development.jsonl.gz", "wt", compresslevel=3
    ) as ledger:
        for path, partition in file_specs():
            manifest = json.loads((path.parent / "manifest.json").read_text())
            if digest(path) != manifest["files"][path.name]["sha256"]:
                raise ValueError("Parquet source hash mismatch")
            used_inputs[str(path.relative_to(ROOT))] = manifest["files"][path.name][
                "sha256"
            ]
            for batch in pq.ParquetFile(path).iter_batches(
                batch_size=512, columns=columns
            ):
                for row in batch.to_pylist():
                    ident = row["post_id"]
                    if ident in seen or ident not in originals:
                        raise ValueError("source membership join/uniqueness failure")
                    seen.add(ident)
                    old = originals[ident]
                    m = mapped[ident]
                    if (
                        old["creator_id"] != row["creator_id"]
                        or m["creator_id"] != row["creator_id"]
                    ):
                        raise ValueError("creator metadata mismatch")
                    prov = json.loads(row["label_provenance"])
                    review = json.loads(row["review_metadata"])
                    row["_tag_ids"] = tag_ids
                    row["_cross_tag_ids"] = cross_ids
                    split = row["split"]
                    usable = (
                        not row["gate_unclear"]
                        and not row["reason"]
                        and partition != "quarantine"
                    )
                    origin = prov.get("record_provenance") or "unknown"
                    counts["rows"] += 1
                    counts[
                        "detailed_finalized"
                        if row["finalized"] is True
                        else "not_detailed_finalized"
                    ] += 1
                    for head in HEADS:
                        state = annotation_state(
                            row[LABEL_FIELDS[head]], row["finalized"]
                        )
                        status_counts[(head, state, split, usable)] += 1
                        if state != "filled_assumed_human_reviewed" and (
                            row[head + "_known"] or any(row[head + "_element_mask"])
                        ):
                            eligibility_changes[(head, split, usable)] += 1
                    counts["usable" if usable else "excluded"] += 1
                    provenance_counts[(split, row["platform"], origin, usable)] += 1
                    for h in HEADS:
                        label_sources[
                            (
                                split,
                                h,
                                source_class(prov, h),
                                bool(review.get(h, {}).get("human_reviewed")),
                                usable,
                            )
                        ] += 1
                    submethods[m["subcategory_method"] or "<empty>"] += 1
                    if old.get("style") == "poetic":
                        poetic_current[row["category_v1"]] += 1
                        poetic_mapped[m["category_v1"]] += 1
                        format_source[
                            (
                                source_class(prov, "editorial_format"),
                                "|".join(row["editorial_format"] or []),
                            )
                        ] += 1
                    if old.get("style") == "narrative":
                        narrative[(m["category_v1"], m["content_formats"] or "")] += 1
                    if m.get("subcategory_method") == "cross_category_to_tag":
                        cross_origins[old.get("subcategory") or "<empty>"] += 1
                    issues = issues_for(row, old, m, prov, catchalls, cross_ids)
                    for rule in issues:
                        rules[(rule, split, usable)] += 1
                    proposal = tag_mask_proposal(row, prov)
                    for j, tag in enumerate(tag_ids):
                        observed = row["subject_tags_element_mask"][j]
                        if observed:
                            positive = tag in (row["subject_tag_ids"] or [])
                            tag_stats[tag]["old_observed"] += 1
                            tag_stats[tag]["positive" if positive else "negative"] += 1
                            if (
                                proposal
                                and observed
                                and j not in proposal["proposed_observed_indices"]
                            ):
                                tag_stats[tag]["negative_proposed_unknown"] += 1
                                if split in ("train", "validation") and usable:
                                    tag_stats[tag][
                                        "development_usable_negative_proposed_unknown"
                                    ] += 1
                    if proposal:
                        mask_impact[(split, usable, "rows")] += 1
                        mask_impact[(split, usable, "negative_elements")] += proposal[
                            "negative_elements_proposed_unknown"
                        ]
                        mask_impact[
                            (
                                split,
                                usable,
                                "rows_becoming_unknown"
                                if not proposal["proposed_known"]
                                else "rows_retaining_partial_positives",
                            )
                        ] += 1
                    if split not in ("train", "validation"):
                        continue
                    compact = {
                        "post_id": ident,
                        "creator_id": row["creator_id"],
                        "split": split,
                        "platform": row["platform"],
                        "provenance": origin,
                        "usable": usable,
                    }
                    current = {h: row[LABEL_FIELDS[h]] for h in HEADS}
                    # No caption or internal-Test per-post rows in the proposal ledger.
                    if issues:
                        ledger.write(
                            json.dumps(
                                {
                                    **compact,
                                    "issues": issues,
                                    "current": current,
                                    "proposed_annotation_states": {
                                        h: annotation_state(
                                            current[h], row["finalized"]
                                        )
                                        for h in HEADS
                                    },
                                    "filled_values_protected": True,
                                    "sources": {
                                        h: source_class(prov, h) for h in HEADS
                                    },
                                    "original_style": old["style"],
                                    "original_purpose": old["purpose"],
                                    "subcategory_method": m["subcategory_method"],
                                    "tag_mask_proposal": proposal,
                                    "status": "candidate_not_applied",
                                    "category_change_proposed": False,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                    for group in issues:
                        if usable:
                            pools[group].append(compact)
    if len(seen) != 95877:
        raise ValueError("full selected pool count mismatch")
    pilot = sample_pilot(pools)
    pilot_ids = {r["post_id"] for r in pilot}
    # Only selected Train/validation captions are loaded. Test/quarantine text is never read.
    texts = {}
    for split in ("train", "validation"):
        p = EXPORT / "training_upload" / (split + ".parquet")
        table = pq.read_table(
            p,
            filters=[("post_id", "in", sorted(pilot_ids))],
            columns=[
                "post_id",
                "creator_id",
                "raw_caption",
                "hashtags",
                "category_v1",
                "subcategory_v1",
                "subject_tag_ids",
                "editorial_format",
                "intent",
            ],
        )
        for row in table.to_pylist():
            texts[row["post_id"]] = row
    if set(texts) != pilot_ids:
        raise ValueError("pilot text join differs from safe development selection")
    blind = []
    unblinded = []
    for i, member in enumerate(pilot):
        r = texts[member["post_id"]]
        blind.append(
            {
                "number": i + 1,
                "post_id": r["post_id"],
                "creator_id": r["creator_id"],
                "split": member["split"],
                "platform": member["platform"],
                "provenance": member["provenance"],
                "caption": r["raw_caption"],
                "stored_hashtags": r["hashtags"],
            }
        )
        unblinded.append(
            {
                **member,
                "number": i + 1,
                "current": {h: r[LABEL_FIELDS[h]] for h in HEADS},
            }
        )
    (out / "pilot_blind_captions.json").write_text(
        json.dumps(blind, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "pilot_reference_labels_private.json").write_text(
        json.dumps(unblinded, ensure_ascii=False, indent=2) + "\n"
    )
    csv_file(
        out / "pilot_review_template.csv",
        [
            {
                "post_id": r["post_id"],
                "reviewer": "",
                "review_status": "not_reviewed",
                **{h + "_assessment": "not_reviewed" for h in HEADS},
                "category": "",
                "subcategory": "",
                "subject_tag_ids": "null",
                "explicit_negative_tag_ids": "null",
                "editorial_format_ids": "null",
                "explicit_negative_format_ids": "null",
                "intent": "",
                "note": "",
            }
            for r in blind
        ],
        [
            "post_id",
            "reviewer",
            "review_status",
            *[h + "_assessment" for h in HEADS],
            "category",
            "subcategory",
            "subject_tag_ids",
            "explicit_negative_tag_ids",
            "editorial_format_ids",
            "explicit_negative_format_ids",
            "intent",
            "note",
        ],
    )
    summary = {
        "version": "label_repair_candidate_audit_v1.1-r2",
        "filled_labels_assumed_human_reviewed": True,
        "review_assumption_is_not_provenance_evidence": True,
        "empty_field_states": ["reviewed_unknown", "unfilled"],
        "nonempty_multilabel_omissions": "unchanged; no blanket policy inference",
        "per_head_annotation_states": {
            h: {
                state: sum(
                    n
                    for (head, st, split, usable), n in status_counts.items()
                    if head == h and st == state
                )
                for state in (
                    "filled_assumed_human_reviewed",
                    "reviewed_unknown",
                    "unfilled",
                )
            }
            for h in HEADS
        },
        "empty_fields_with_legacy_known_or_observed_masks": {
            h: sum(
                n
                for (head, split, usable), n in eligibility_changes.items()
                if head == h
            )
            for h in HEADS
        },
        "taxonomy_version": "v1.0",
        "annotation_version": "v1.1-draft",
        "development_candidate_counts": {
            g: sum(
                n
                for (r, split, usable), n in rules.items()
                if r == g and split in ("train", "validation") and usable
            )
            for g in GROUPS
        },
        "seed": SEED,
        "audit_code_hashes": {
            name: digest(Path(__file__).parent / name)
            for name in ("audit.py", "pages.py")
        },
        "counts": dict(counts),
        "catchall_labels": len(catchalls),
        "cross_cutting_tags": sorted(cross_ids),
        "poetic_source_rows": sum(poetic_mapped.values()),
        "poetic_mapped_category_counts": dict(poetic_mapped),
        "poetic_current_category_counts": dict(poetic_current),
        "poetic_music_mapped_pct": 100
        * poetic_mapped["Music & dance"]
        / max(1, sum(poetic_mapped.values())),
        "cross_category_to_tag_rows": submethods["cross_category_to_tag"],
        "subcategory_methods": dict(submethods),
        "cross_category_original_subcategories": dict(cross_origins),
        "pilot_rows": len(pilot),
        "pilot_creators": len({r["creator_id"] for r in pilot}),
        "pilot_groups": dict(Counter(r["selection_group"] for r in pilot)),
        "pilot_platforms": dict(Counter(r["platform"] for r in pilot)),
        "pilot_provenance": dict(Counter(r["provenance"] for r in pilot)),
        "pilot_splits": dict(Counter(r["split"] for r in pilot)),
        "mask_proposal_applied": False,
        "tag_positive_labels_unchanged": True,
        "labels_changed": False,
        "DB_used": False,
        "GPU_used": False,
        "test_caption_read": False,
        "test_per_post_export": False,
        "model_predictions_read": False,
        "external_unseen_accessed": False,
        "training_blocked_until_pilot_and_policy_freeze": True,
        "source_files": used_inputs,
        "workbook_metadata_hashes": {
            n: source_manifest[n]
            for n in (
                "pool_workbook_original_records.jsonl.gz",
                "pool_workbook_mapped_records.jsonl.gz",
            )
        },
        "snapshot_manifest_sha256": digest(SNAPSHOT / "manifest.json"),
    }
    csv_file(
        out / "annotation_state_counts.csv",
        [
            {"head": h, "state": st, "split": sp, "usable": u, "posts": n}
            for (h, st, sp, u), n in sorted(status_counts.items())
        ],
        ["head", "state", "split", "usable", "posts"],
    )
    csv_file(
        out / "legacy_empty_mask_conflicts.csv",
        [
            {"head": h, "split": sp, "usable": u, "posts": n}
            for (h, sp, u), n in sorted(eligibility_changes.items())
        ],
        ["head", "split", "usable", "posts"],
    )
    (out / "audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    csv_file(
        out / "repair_rule_counts.csv",
        [
            {"rule": a, "split": b, "usable": c, "posts": n}
            for (a, b, c), n in sorted(rules.items())
        ],
        ["rule", "split", "usable", "posts"],
    )
    csv_file(
        out / "source_provenance_counts.csv",
        [
            {"split": a, "platform": b, "provenance": c, "usable": d, "posts": n}
            for (a, b, c, d), n in sorted(provenance_counts.items())
        ],
        ["split", "platform", "provenance", "usable", "posts"],
    )
    csv_file(
        out / "head_source_counts.csv",
        [
            {
                "split": a,
                "head": b,
                "source": c,
                "human_reviewed": d,
                "usable": e,
                "posts": n,
            }
            for (a, b, c, d, e), n in sorted(label_sources.items())
        ],
        ["split", "head", "source", "human_reviewed", "usable", "posts"],
    )
    csv_file(
        out / "tag_mask_impact.csv",
        [
            {"split": a, "usable": b, "measure": c, "count": n}
            for (a, b, c), n in sorted(mask_impact.items())
        ],
        ["split", "usable", "measure", "count"],
    )
    csv_file(
        out / "tag_observation_audit.csv",
        [
            {
                "tag_id": k,
                **{
                    field: v[field]
                    for field in (
                        "old_observed",
                        "positive",
                        "negative",
                        "negative_proposed_unknown",
                        "development_usable_negative_proposed_unknown",
                    )
                },
            }
            for k, v in tag_stats.items()
        ],
        [
            "tag_id",
            "old_observed",
            "positive",
            "negative",
            "negative_proposed_unknown",
            "development_usable_negative_proposed_unknown",
        ],
    )
    csv_file(
        out / "narrative_mapping_counts.csv",
        [
            {"mapped_category": a, "mapped_formats": b, "posts": n}
            for (a, b), n in sorted(narrative.items())
        ],
        ["mapped_category", "mapped_formats", "posts"],
    )
    from .pages import build_pages, policy

    (out / "repair_policy_draft.json").write_text(json.dumps(policy(), indent=2) + "\n")
    build_pages(out, summary, blind, tax)
    seal(out, summary)
    return out, summary
