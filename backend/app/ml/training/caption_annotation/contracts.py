"""Strict data contracts and deterministic helpers for exploratory annotations."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

GUIDE_VERSION = "v1"
CATEGORIES = {
    "beauty_grooming",
    "fashion_accessories",
    "food_cooking",
    "health_fitness_wellness",
    "sports",
    "technology_gaming",
    "automotive",
    "travel_places",
    "home_garden",
    "parenting_child_development",
    "education_learning",
    "finance_business",
    "arts_entertainment",
    "lifestyle_hobbies",
    "animals_nature",
    "culture_religion_spirituality",
    "politics_society_public_affairs",
    "environment_sustainability",
    "other",
    "unclear",
}
STYLES = {
    "conversational",
    "instructional",
    "narrative",
    "humorous",
    "promotional",
    "analytical",
    "performance",
    "poetic",
    "news_report",
    "descriptive",
    "abstract",
    "unclear",
}
PURPOSES = {
    "teach",
    "inform",
    "entertain",
    "review",
    "promote",
    "inspire",
    "share_experience",
    "engage",
    "unclear",
}
LANGUAGES = {"english", "hindi", "hinglish", "other", "unclear"}
CONFIDENCES = {"high", "medium", "low"}
SOURCE_FIELDS = {
    "caption_id",
    "creator_id",
    "identity_group",
    "caption",
    "platform",
    "data_provenance",
    "creator_role",
    "existing_category",
    "existing_topic",
}
ANNOTATION_FIELDS = {
    "caption_id",
    "caption_sha256",
    "guide_version",
    "category",
    "subcategory",
    "new_category_candidate",
    "topics",
    "style",
    "purpose",
    "intended_audience",
    "language",
    "language_detail",
    "category_confidence",
    "language_confidence",
    "review_note",
    "evidence",
}


def caption_hash(text: str) -> str:
    """Hash the exact original UTF-8 text without normalisation."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        # Bounded larger reads reduce filesystem round trips on the private
        # Documents volume; chunk size does not change the exact SHA-256 value.
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_source_metadata(metadata: dict[str, Any]) -> None:
    """Require positive source proof; a missing flag never means safe."""
    required = {"status", "user", "database", "transaction_read_only", "membership_safety"}
    if not isinstance(metadata, dict) or not required <= metadata.keys():
        raise ValueError("Source metadata lacks read-only trainer and membership proof")
    if (
        metadata["status"] != "exported"
        or metadata["user"] != "trainer"
        or metadata["database"] != "brandbridge"
        or metadata["transaction_read_only"] is not True
    ):
        raise ValueError("Only the read-only brandbridge/trainer export is allowed")
    safety = metadata["membership_safety"]
    if not isinstance(safety, dict) or any(
        type(safety.get(key)) is not int or safety[key] != 0
        for key in ("protected_links", "orphan_posts")
    ):
        raise ValueError("Protected identities or orphan memberships require resolution")
    if metadata.get("unknown_creator_roles", 0) != 0:
        raise ValueError("Unknown creator roles are not eligible for exploration")


def validate_source_record(record: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(record, dict) or not SOURCE_FIELDS <= record.keys():
        raise ValueError("Source record is missing required fields")
    for key in ("caption_id", "creator_id", "identity_group", "platform"):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f"Source {key} must be a nonblank string")
    if record["creator_role"] != "pool":
        raise ValueError("Reserved or unknown creator role: only pool captions are allowed")
    if record["data_provenance"] not in {"PUBLIC_OBSERVABLE", "SYNTHETIC"}:
        raise ValueError("Unknown source provenance must not be silently relabelled")
    if not isinstance(record["caption"], str) or not record["caption"].strip():
        raise ValueError("Blank or non-text caption requires explicit source resolution")
    for key in ("existing_category", "existing_topic"):
        if record[key] is not None and not isinstance(record[key], str):
            raise ValueError(f"Source {key} must be a string or null")
    result = {key: record[key] for key in sorted(SOURCE_FIELDS)}
    result["caption_sha256"] = caption_hash(record["caption"])
    if "caption_sha256" in record and record["caption_sha256"] != result["caption_sha256"]:
        raise ValueError("Source caption hash mismatch")
    return result


def validate_annotation(
    annotation: dict[str, Any], source_record: dict[str, Any], guide_version: str = GUIDE_VERSION
) -> dict[str, Any]:
    """Validate identity, coverage fields and evidence, without inventing semantic labels."""
    if not isinstance(annotation, dict) or set(annotation) != ANNOTATION_FIELDS:
        raise ValueError("Annotation fields differ from the versioned contract")
    if annotation["caption_id"] != source_record["caption_id"]:
        raise ValueError("Annotation caption ID differs from the allocated source")
    if annotation["caption_sha256"] != caption_hash(source_record["caption"]):
        raise ValueError("Annotation caption hash mismatch")
    if annotation["guide_version"] != guide_version:
        raise ValueError("Annotation guide version mismatch")
    enums = {
        "category": CATEGORIES,
        "style": STYLES,
        "purpose": PURPOSES,
        "language": LANGUAGES,
        "category_confidence": CONFIDENCES,
        "language_confidence": CONFIDENCES,
    }
    for key, choices in enums.items():
        if not isinstance(annotation[key], str) or annotation[key] not in choices:
            raise ValueError(f"Unsupported annotation {key}")
    for key in ANNOTATION_FIELDS - {"topics"}:
        if not isinstance(annotation[key], str):
            raise ValueError(f"Annotation {key} must be a string")
    topics = annotation["topics"]
    if (
        not isinstance(topics, list)
        or len(topics) > 3
        or any(not isinstance(t, str) or not t.strip() or len(t) > 200 for t in topics)
        or len(set(topics)) != len(topics)
    ):
        raise ValueError("Topics must be up to three distinct nonblank short strings")
    if annotation["category"] != "unclear" and not topics:
        raise ValueError("A supported subject requires a grounded topic")
    if not annotation["intended_audience"].strip():
        raise ValueError("Audience must be an interest description or Not stated")
    if annotation["category"] == "unclear":
        if (
            annotation["subcategory"]
            or annotation["new_category_candidate"]
            or annotation["category_confidence"] != "low"
        ):
            raise ValueError("Unclear requires low confidence and no invented subcategory")
    elif annotation["category"] == "other":
        if not annotation["new_category_candidate"].strip():
            raise ValueError("Other requires a suggested missing subject category")
    elif annotation["new_category_candidate"]:
        raise ValueError("A new broad category belongs in an Other candidate outcome")
    if annotation["language"] == "other" and not annotation["language_detail"].strip():
        raise ValueError("Other language requires language or mixture detail")
    if annotation["language"] == "unclear" and annotation["language_confidence"] != "low":
        raise ValueError("Unclear language requires low confidence")
    if (
        annotation["category"] in {"other", "unclear"}
        or annotation["category_confidence"] != "high"
        or annotation["language_confidence"] != "high"
    ) and not annotation["review_note"].strip():
        raise ValueError("Uncertainty or a new-category candidate requires a review note")
    evidence = annotation["evidence"]
    if not evidence or len(evidence) > 160 or evidence not in source_record["caption"]:
        raise ValueError("Evidence must be an exact original-caption span of up to 160 characters")
    return json.loads(json.dumps(annotation, ensure_ascii=False))


def extract_hashtags(text: str) -> list[str]:
    """Keep all occurrences, spelling and combining marks; exclude URL fragments."""
    clean = re.sub(r"(?:https?://|www\.)\S+", " ", text, flags=re.IGNORECASE)
    tags = []
    index = 0
    while index < len(clean):
        if clean[index] != "#":
            index += 1
            continue
        start = index
        index += 1
        if index == len(clean) or not (
            clean[index] == "_" or unicodedata.category(clean[index])[0] in {"L", "N"}
        ):
            continue
        while index < len(clean) and (
            clean[index] == "_" or unicodedata.category(clean[index])[0] in {"L", "N", "M"}
        ):
            index += 1
        tags.append(clean[start:index])
    return tags


def csv_text(rows: list[dict[str, Any]], fields: list[str]) -> str:
    """Spreadsheet-safe CSV; JSONL remains the exact original-text representation."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        converted = {}
        for key in fields:
            value = row.get(key)
            if isinstance(value, list | dict):
                value = json.dumps(value, ensure_ascii=False)
            elif value is None:
                value = ""
            else:
                value = str(value)
            if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r")):
                value = "'" + value
            converted[key] = value
        writer.writerow(converted)
    return "\ufeff" + buffer.getvalue()
