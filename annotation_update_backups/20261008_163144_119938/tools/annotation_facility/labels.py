"""The original app vocabulary plus strict input/evidence validation."""

import copy
import hashlib
import json
from datetime import UTC, datetime

TOPICS = [
    "Beauty & personal care",
    "Fashion & accessories",
    "Food & beverages",
    "Travel & hospitality",
    "Fitness & wellness",
    "Personal life",
    "Entertainment & arts",
    "Other",
]
PURPOSES = [
    "Tutorial/how-to",
    "Review/evaluation",
    "Recommendation",
    "Comparison",
    "Personal experience/story",
    "Information/explanation",
    "Entertainment",
    "Showcase",
]
DISCLOSURES = [
    "Paid advertisement/partnership disclosed",
    "Gifted product disclosed",
    "Affiliate relationship disclosed",
    "No explicit disclosure observed",
    "Unclear",
]
LANGUAGES = [
    "English",
    "Hindi",
    "Marathi",
    "Tamil",
    "Telugu",
    "Malayalam",
    "Kannada",
    "Bengali",
    "Gujarati",
    "Punjabi",
    "Other",
]
UNKNOWN = "Unable to determine"
ASSESS = ["Sufficient to label", "Limited but partly labelable", "Missing/unusable"]
DIMENSIONS = ["Topic", "Subject", "Purpose", "Disclosure", "Language"]
VERSION = "1.0"


def now():
    return datetime.now(UTC).isoformat()


def validate(review, *, allow_partial=False):
    """A saved judgment needs an explicit answer per dimension and evidence for claims."""
    if not allow_partial and review["status"] in ("Skipped", "Draft"):
        return
    if review.get("assessability") not in ASSESS and not (
        allow_partial and review.get("assessability") == ""
    ):
        raise ValueError("Choose caption assessability.")
    if review["assessability"] == "Missing/unusable":
        if any(review["labels"].values()):
            raise ValueError(
                "Missing/unusable text should have no labels. Clear labels, or choose Limited."
            )
        return
    for dimension in DIMENSIONS:
        labels = review["labels"].get(dimension, [])
        if not labels:
            if allow_partial:
                continue
            raise ValueError(f"Choose {dimension}, or select Unable to determine.")
        if UNKNOWN in labels and len(labels) > 1:
            raise ValueError(f"{dimension}: Unable to determine cannot accompany another label.")
        if (
            dimension == "Disclosure"
            and any(x in labels for x in ["No explicit disclosure observed", "Unclear"])
            and len(labels) > 1
        ):
            raise ValueError("Disclosure: None observed and Unclear must each be selected alone.")
        for label in labels:
            if dimension == "Language" or label in [
                UNKNOWN,
                "No explicit disclosure observed",
                "Unclear",
            ]:
                continue
            key = dimension + "|" + label
            if not review.get("evidence", {}).get(key):
                raise ValueError(f"Attach caption evidence for {dimension}: {label}.")
    if (
        any("Other" in review["labels"].get(d, []) for d in ["Topic", "Language"])
        and not review.get("notes", "").strip()
    ):
        raise ValueError("Explain Other topic/language in the review note.")


SCHEMA = dict(
    version=VERSION,
    source_scope="caption_only",
    dimensions=DIMENSIONS,
    topics=TOPICS,
    purposes=PURPOSES,
    disclosures=DISCLOSURES,
    languages=LANGUAGES,
    assessability=ASSESS,
    unresolved=UNKNOWN,
)


def caption_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def payload_hash(payload):
    return caption_hash(json.dumps(payload, sort_keys=True, ensure_ascii=False))


def blank():
    return dict(
        reviewer="",
        status="Not reviewed",
        assessability="",
        notes="",
        labels={dimension: [] for dimension in DIMENSIONS},
        evidence={},
        annotation_origin="human independent",
        suggestion_id=None,
        revision=0,
    )


def check_payload(caption, value, *, suggestion=False):
    if not isinstance(value, dict):
        raise ValueError("Review must be an object")
    result = copy.deepcopy(value)
    if suggestion:
        result["status"] = "Needs another look"
        result.setdefault("assessability", "")
        result.setdefault("notes", "")
        result.setdefault("evidence", {})
        labels = result.setdefault("labels", {})
        if not isinstance(labels, dict) or set(labels) - set(DIMENSIONS):
            raise ValueError("Labels must be an object containing only known dimensions")
        for dimension in DIMENSIONS:
            labels.setdefault(dimension, [])
    elif result.get("status") not in ("Saved", "Draft", "Skipped", "Needs another look"):
        raise ValueError("Unknown decision status")
    if not isinstance(result.get("labels"), dict) or set(result["labels"]) != set(DIMENSIONS):
        raise ValueError("All five label dimensions must be present")
    allowed = dict(Topic=TOPICS, Purpose=PURPOSES, Disclosure=DISCLOSURES, Language=LANGUAGES)
    for dimension, values in result["labels"].items():
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() for v in values
        ):
            raise ValueError("Labels must be nonempty strings in lists")
        if len(values) != len(set(values)):
            raise ValueError("Duplicate labels")
        if dimension in allowed and any(v not in allowed[dimension] + [UNKNOWN] for v in values):
            raise ValueError("Unsupported label in " + dimension)
    if not isinstance(result.get("notes", ""), str):
        raise ValueError("Notes must be text")
    if not isinstance(result.get("evidence", {}), dict):
        raise ValueError("Evidence must be an object")
    for key, entries in result.get("evidence", {}).items():
        dimension, label = key.split("|", 1)
        if label not in result["labels"].get(dimension, []):
            raise ValueError("Evidence has no assigned label")
        if not isinstance(entries, list):
            raise ValueError("Evidence entries must be a list")
        for entry in entries:
            start, end = entry["start"], entry["end"]
            if (
                type(start) is not int
                or type(end) is not int
                or not 0 <= start < end <= len(caption)
            ):
                raise ValueError("Evidence offsets are outside the caption")
            if caption[start:end] != entry["excerpt"]:
                raise ValueError("Evidence excerpt does not match caption")
    if result.get("assessability") == "Missing/unusable" and result.get("evidence"):
        raise ValueError("Unusable captions cannot have evidence")
    validate(result, allow_partial=suggestion)
    return result
