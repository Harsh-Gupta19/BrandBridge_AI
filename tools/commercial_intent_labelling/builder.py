"""Construct the private labelling CSV from metadata-selected, safe caption IDs only."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from .selection import (
    GROUPS,
    ORDER_SEED,
    RANDOM_SEED,
    classify,
    map_pool,
    select,
    shuffle_rows,
)
from .validation import SHEET_COLUMNS
from .workbook import MetadataWorkbook

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / ".local/output_02/labelling"
# Exact strings observed in the user-confirmed unpacked workbook. No fuzzy mapping.
SOURCE_GROUPS = {
    "1 promotional type unknown": "1_promo_type_unknown",
    "2 conflict tags vs label": "2_conflict_tags_vs_label",
    "3 verify brand-sponsored": "3_verify_brand_sponsored",
    "3 verify affiliate": "3_verify_affiliate",
    "3 verify self-promotion": "3_verify_self_promotion",
    "4 organic with commercial tags": "4_organic_with_commercial_tags",
}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical_hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def workbook_pool(path):
    workbook = MetadataWorkbook(path)
    rows = list(
        workbook.metadata(
            {"post_id", "creator_id", "relabel_pool", "commercial_intent_weak"}
        )
    )
    adapted = []
    for row in rows:
        raw = row.get("relabel_pool", "")
        if raw and raw not in SOURCE_GROUPS:
            raise ValueError("Unknown source subgroup; stop without guessing")
        adapted.append(dict(row, source_group=raw, relabel_pool=bool(raw)))
    pool, weak, info = map_pool(adapted, "source_group", SOURCE_GROUPS)
    creator_by_post = {
        r["post_id"]: r.get("creator_id") for r in rows if r.get("post_id")
    }
    info["encoding"] = (
        "Non-empty relabel_pool stores exact subgroup text; it is not a boolean column"
    )
    return workbook, pool, weak, creator_by_post, info


def hashtags_text(value):
    if value is None:
        return ""
    if not isinstance(value, list) or any(not isinstance(t, str) for t in value):
        raise ValueError("Stored hashtags must be a JSON array of strings")
    return " ".join("#" + tag.lstrip("#") for tag in value)


def write_sheet(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def build(
    workbook_path: Path,
    membership_path: Path,
    assignments_path: Path,
    policy_path: Path,
    sources: list,
    *,
    random_size=500,
):
    csv_path = OUTPUT / "commercial_intent_labelling.csv"
    manifest_path = OUTPUT / "labelling_manifest.json"
    if csv_path.exists() or manifest_path.exists():
        raise ValueError(
            "Labelling output already exists; preserve it rather than overwrite"
        )
    workbook, pool, weak, workbook_creators, info = workbook_pool(workbook_path)
    with membership_path.open() as f:
        members = {r["post_id"]: r for r in csv.DictReader(f)}
    with assignments_path.open() as f:
        assignments = list(csv.DictReader(f))
    policy = json.loads(policy_path.read_text())
    if policy["identity"]["membership_sha256"] != sha(membership_path) or policy[
        "identity"
    ]["components_sha256"] != sha(assignments_path):
        raise ValueError("Phase3 policy and frozen split metadata identities differ")
    metadata = {}
    origin = {}
    source_counts = {}
    identities = {}
    for source in sources:
        rows = source.metadata()
        source_counts[source.name] = len(rows)
        identities[source.name] = source.identity()
        if identities[source.name]["read_only"] != "on":
            raise ValueError("A source connection is not READ ONLY")
        seen = set()
        for row in rows:
            identity = row["post_id"]
            if identity in seen:
                raise ValueError("Duplicate source post metadata")
            seen.add(identity)
            if identity in metadata:
                if (row["creator_id"], row["platform"]) != (
                    metadata[identity]["creator_id"],
                    metadata[identity]["platform"],
                ):
                    raise ValueError("Source identity/platform conflict")
            else:
                metadata[identity] = dict(row)
                origin[identity] = source.name
    eligible, excluded = classify(metadata.values(), members, assignments, policy)
    for identity in pool:
        if (
            identity in metadata
            and workbook_creators[identity] != metadata[identity]["creator_id"]
        ):
            raise ValueError("Workbook/database creator join mismatch")
    # Some protected pool IDs were never copied into either authorised DB.
    # Explain their exclusion from policy metadata without fetching their captions.
    pool_excluded = dict(excluded)
    denied_posts = set(policy["excluded_post_ids"])
    denied_creators = set(policy["excluded_creator_ids"])
    for identity in set(pool) - set(metadata):
        reasons = []
        if workbook_creators[identity] in denied_creators:
            reasons.append("phase3_excluded_creator_identity")
        if identity in denied_posts:
            reasons.append("phase3_excluded_post")
        if reasons:
            pool_excluded[identity] = reasons
    selected, selection = select(eligible, pool_excluded, pool, random_size=random_size)
    # Missing permitted original-pool IDs are a source coverage failure, not a safety exclusion.
    allowed_posts = set(policy["allowed_post_ids"])
    missing = {i for i in pool if i in allowed_posts and i not in metadata}
    if missing:
        raise ValueError(
            "Eligible pool posts are missing from sources; resolve coverage before exporting"
        )
    for identity in selected:
        if identity in excluded or identity not in eligible:
            raise ValueError("Unsafe selected caption ID")
    caption_rows = {}
    caption_sources = Counter()
    for source in sources:
        ids = sorted(i for i in selected if origin[i] == source.name)
        for row in source.fetch(ids, selected):
            identity = row["post_id"]
            if identity not in selected or identity in caption_rows:
                raise ValueError("Unexpected/duplicate caption join row")
            if row["creator_id"] != eligible[identity]["creator_id"]:
                raise ValueError("Caption creator join mismatch")
            caption_rows[identity] = row
            caption_sources[source.name] += 1
    if set(caption_rows) != set(selected):
        raise ValueError("Selected captions did not join exactly once")
    output = []
    for identity, group in selected.items():
        row = caption_rows[identity]
        output.append(
            {
                "post_id": identity,
                "creator_id": row["creator_id"],
                "platform": row["platform"].lower(),
                "split": eligible[identity]["split"],
                "relabel_group": group,
                "caption": row["caption"],
                "hashtags": hashtags_text(row["hashtags"]),
                "commercial_intent_weak": weak.get(identity, ""),
            }
        )
    output = shuffle_rows(output)
    all_primary = Counter(reasons[0] for reasons in excluded.values())
    all_overlap = Counter(r for reasons in excluded.values() for r in reasons)
    input_hashes = {
        str(p): sha(p) for p in (membership_path, assignments_path, policy_path)
    }
    parts = [
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        workbook.sheets()["Post Rows (mapped)"],
    ]
    # Hash only the parts actually used. Never read the raw-caption Post Rows sheet.
    if workbook_path.is_dir():
        for part in parts:
            input_hashes[str(workbook_path / part)] = sha(workbook_path / part)
    else:
        input_hashes[str(workbook_path)] = sha(workbook_path)
    population = selection.pop("random_population_ids")
    manifest = {
        "status": "complete",
        "row_count": len(output),
        "output_csv": str(csv_path),
        "seeds": {"random": RANDOM_SEED, "order": ORDER_SEED},
        "sampling_algorithm": "Python random.Random string seed version2; sample without replacement from lexicographically sorted eligible post IDs; no stratification",
        "random_eligible_population_sha256": canonical_hash(population),
        "source_file_hashes": input_hashes,
        "source_workbook": str(workbook_path),
        "source_sheet": "Post Rows (mapped)",
        "workbook_encoding": info["encoding"],
        "original_subgroups": info["original_subgroups"],
        "group_mapping": info["group_mapping"],
        "group_sizes_before_exclusions": dict(GROUPS, **{"5_random": random_size}),
        **selection,
        "source_post_counts": source_counts,
        "combined_metadata_posts": len(metadata),
        "eligible_posts_before_pool_removal": len(eligible),
        "population_exclusions_primary": dict(all_primary),
        "population_exclusions_overlapping": dict(all_overlap),
        "population_excluded_posts": len(excluded),
        "source_identities": identities,
        "caption_source_counts": dict(caption_sources),
        "hashtag_source": "training annotation.current_post_annotations.hashtags, fallback public metrics_json.hashtags; Phase3 public metrics_json.hashtags for supplemental posts",
        "platform_counts": dict(Counter(r["platform"] for r in output)),
        "split_counts": dict(Counter(r["split"] for r in output)),
        "null_captions": sum(r["caption"] is None for r in output),
        "captions_preprocessed": False,
        "database_writes": False,
        "test_captions_loaded_or_exported": False,
        "external_unseen_accessed": False,
        "training_performed": False,
        "population_scope": "Union of explicitly authorised training and Phase3 local DB posts, after frozen identity/role/quarantine exclusions and requiring an existing frozen creator split.",
    }
    OUTPUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    OUTPUT.chmod(0o700)
    temporary = OUTPUT / "commercial_intent_labelling.csv.partial"
    if temporary.exists():
        raise ValueError(
            "An incomplete prior export exists; inspect it before retrying"
        )
    write_sheet(temporary, output)
    # Verify every original caption exactly survives CSV quoting and Unicode encoding.
    with temporary.open(encoding="utf-8", newline="") as f:
        roundtrip = list(csv.DictReader(f))
    if len(roundtrip) != len(output) or any(
        a["caption"] != (b["caption"] if b["caption"] is not None else "")
        for a, b in zip(roundtrip, output, strict=True)
    ):
        raise ValueError("Caption CSV round-trip failed")
    manifest["output_csv_sha256"] = sha(temporary)
    manifest_tmp = OUTPUT / "labelling_manifest.json.partial"
    manifest_tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    temporary.chmod(0o600)
    manifest_tmp.chmod(0o600)
    temporary.rename(csv_path)
    manifest_tmp.rename(manifest_path)
    return manifest
