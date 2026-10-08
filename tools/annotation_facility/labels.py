"""The original app vocabulary plus strict input/evidence validation."""

import copy
import hashlib
import json
from datetime import UTC, datetime

from .subjects import SUBJECT_CATALOG

LEGACY_TOPICS = [
    "Beauty & personal care",
    "Fashion & accessories",
    "Food & beverages",
    "Travel & hospitality",
    "Fitness & wellness",
    "Personal life",
    "Entertainment & arts",
    "Other",
]
TOPICS = LEGACY_TOPICS[:5] + ["Gadgets and Technology", "Children Products"] + LEGACY_TOPICS[5:]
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
LEGACY_DISCLOSURES = [
    "Paid advertisement/partnership disclosed",
    "Gifted product disclosed",
    "Affiliate relationship disclosed",
    "No explicit disclosure observed",
    "Unclear",
]
BRAND_EVALUATIONS = [
    "Brand praised",
    "Brand mentioned neutrally",
    "Brand criticized",
    "Mixed brand evaluation",
]
RELATIONSHIPS = LEGACY_DISCLOSURES[:3]
NO_COMMERCIAL = "No explicit commercial disclosure observed"
NO_BRAND_OR_DISCLOSURE = "No explicit disclosure or brand mention observed"
DISCLOSURES = BRAND_EVALUATIONS + RELATIONSHIPS + [NO_COMMERCIAL, "Unclear", NO_BRAND_OR_DISCLOSURE]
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
VERSION = "2.0"


def now():
    return datetime.now(UTC).isoformat()


def validate(review, *, allow_partial=False, schema=None):
    """A saved judgment needs an explicit answer per dimension and evidence for claims."""
    schema = schema or SCHEMA
    if not allow_partial and review["status"] in ("Skipped", "Draft"):
        return
    if review.get("assessability") not in ASSESS and not (
        allow_partial and review.get("assessability") == ""
    ):
        raise ValueError("Choose caption assessability.")
    if review["assessability"] == "Missing/unusable":
        if any(review["labels"].values()) or review.get("brand_mentions"):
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
        if schema["version"] == "1.0" and (
            dimension == "Disclosure"
            and any(x in labels for x in ["No explicit disclosure observed", "Unclear"])
            and len(labels) > 1
        ):
            raise ValueError("Disclosure: None observed and Unclear must each be selected alone.")
        if dimension == "Disclosure" and schema["version"] == "2.0":
            if NO_BRAND_OR_DISCLOSURE in labels and len(labels) > 1:
                raise ValueError("No disclosure or brand mention observed must stand alone.")
            absence = [label for label in labels if label in (NO_COMMERCIAL, "Unclear")]
            if len(absence) > 1 or (absence and any(label in RELATIONSHIPS for label in labels)):
                raise ValueError(
                    "Commercial absence/Unclear cannot accompany a disclosed relationship."
                )
        for label in labels:
            if dimension == "Language" or label in [
                UNKNOWN,
                "No explicit disclosure observed",
                "Unclear",
                NO_COMMERCIAL,
                NO_BRAND_OR_DISCLOSURE,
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
    if schema["version"] == "2.0":
        brands = review.get("brand_mentions", [])
        disclosure = review["labels"]["Disclosure"]
        if brands and any(label in disclosure for label in (UNKNOWN, NO_BRAND_OR_DISCLOSURE)):
            raise ValueError("Brand records conflict with an unknown/absent brand judgment.")
        if not allow_partial:
            for label in disclosure:
                if label in BRAND_EVALUATIONS and not any(b["evaluation"] == label for b in brands):
                    raise ValueError("Add a brand name and evaluation record for: " + label)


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
LEGACY_SCHEMA = dict(SCHEMA, version="1.0", topics=LEGACY_TOPICS, disclosures=LEGACY_DISCLOSURES)
SCHEMA["subject_suggestions"] = copy.deepcopy(SUBJECT_CATALOG)


def supported_schema(schema):
    if not isinstance(schema, dict):
        raise ValueError("Unsupported task policy")
    core = {key: value for key, value in schema.items() if key != "subject_suggestions"}
    current_core = {key: value for key, value in SCHEMA.items() if key != "subject_suggestions"}
    if core not in (current_core, LEGACY_SCHEMA):
        raise ValueError("Unsupported task policy; use the app version matching this task.")
    suggestions = schema.get("subject_suggestions", {})
    if not isinstance(suggestions, dict) or any(
        topic not in schema["topics"]
        or not isinstance(tags, list)
        or any(not isinstance(tag, str) or not tag.strip() for tag in tags)
        for topic, tags in suggestions.items()
    ):
        raise ValueError("Invalid task subject suggestions")
    return schema


def guide_text(schema):
    from pathlib import Path

    filename = "LABEL_GUIDE_v1.txt" if schema["version"] == "1.0" else "LABEL_GUIDE.txt"
    return (Path(__file__).parent / filename).read_text(encoding="utf-8")


def evidence_entries(caption, entries):
    if not isinstance(entries, list):
        raise ValueError("Evidence entries must be a list")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Evidence entry must contain start, end and excerpt")
        start, end = entry.get("start"), entry.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(caption):
            raise ValueError("Evidence offsets are outside the caption")
        if caption[start:end] != entry.get("excerpt"):
            raise ValueError("Evidence excerpt does not match caption")


def normalize_ai_format(caption, result):
    """Accept known dimension aliases and exact quote evidence without changing label meaning."""
    aliases = {d.casefold(): d for d in DIMENSIONS}
    aliases.update(
        topics="Topic",
        subjects="Subject",
        purposes="Purpose",
        disclosures="Disclosure",
        languages="Language",
    )

    def dimension(key):
        if not isinstance(key, str) or key.casefold() not in aliases:
            raise ValueError("Labels must be an object containing only known dimensions")
        return aliases[key.casefold()]

    labels = result.setdefault("labels", {})
    if not isinstance(labels, dict):
        raise ValueError("Labels must be an object containing only known dimensions")
    normalized = {}
    for key, values in labels.items():
        dim = dimension(key)
        if dim in normalized:
            raise ValueError("Duplicate dimension aliases: " + dim)
        normalized[dim] = values
    result["labels"] = normalized
    evidence = result.setdefault("evidence", {})
    if not isinstance(evidence, dict):
        raise ValueError("Evidence must be an object")
    flat = {}

    def convert(entries):
        if not isinstance(entries, list):
            raise ValueError("Evidence entries must be a list")
        output = []
        for entry in entries:
            if isinstance(entry, str):
                if not entry or entry not in caption:
                    raise ValueError("Evidence excerpt does not match caption")
                start = caption.index(entry)
                entry = dict(start=start, end=start + len(entry), excerpt=entry)
            output.append(entry)
        return output

    for key, entries in evidence.items():
        if isinstance(entries, dict):
            dim = dimension(key)
            for label, excerpts in entries.items():
                target = dim + "|" + label
                if target in flat:
                    raise ValueError("Duplicate evidence target")
                flat[target] = convert(excerpts)
        else:
            if not isinstance(key, str) or "|" not in key:
                raise ValueError("Evidence target must be Dimension|Label")
            dim, label = key.split("|", 1)
            target = dimension(dim) + "|" + label
            if target in flat:
                raise ValueError("Duplicate evidence target")
            flat[target] = convert(entries)
    subjects = result["labels"].get("Subject", [])
    if isinstance(subjects, list) and all(isinstance(s, str) for s in subjects):
        split = []
        for subject in subjects:
            parts = [part.strip() for part in subject.split(";") if part.strip()]
            if not parts:
                parts = [subject]  # Leave invalid empty subjects for strict validation.
            entries = flat.pop("Subject|" + subject, [])
            for part in parts:
                if part not in split:
                    split.append(part)
                if entries:
                    flat.setdefault("Subject|" + part, []).extend(entries)
        result["labels"]["Subject"] = split
    result["evidence"] = flat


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


def check_payload(caption, value, *, suggestion=False, schema=None):
    schema = supported_schema(schema or SCHEMA)
    if not isinstance(value, dict):
        raise ValueError("Review must be an object")
    result = copy.deepcopy(value)
    if suggestion:
        normalize_ai_format(caption, result)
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
    if not isinstance(result.get("evidence", {}), dict):
        raise ValueError("Evidence must be an object")
    if any(not isinstance(values, list) for values in result["labels"].values()):
        raise ValueError("Labels must be nonempty strings in lists")
    if schema["version"] == "2.0":
        brands = result.setdefault("brand_mentions", [])
        if not isinstance(brands, list):
            raise ValueError("brand_mentions must be a list")
        names = set()
        for brand in brands:
            if not isinstance(brand, dict) or not isinstance(brand.get("brand"), str):
                raise ValueError("Each brand record needs a brand name")
            name = brand["brand"].strip()
            if not name or "|" in name or name.casefold() not in caption.casefold():
                raise ValueError("Use the brand name/handle exactly as written in the caption")
            if name.casefold() in names:
                raise ValueError("One evaluation per brand; use Mixed brand evaluation if needed")
            names.add(name.casefold())
            evaluation = brand.get("evaluation")
            if evaluation not in BRAND_EVALUATIONS:
                raise ValueError("Unsupported brand evaluation")
            brand["brand"] = name
            brand.setdefault("evidence", [])
            evidence_entries(caption, brand["evidence"])
            if evaluation not in result["labels"]["Disclosure"]:
                if suggestion:
                    result["labels"]["Disclosure"].append(evaluation)
                else:
                    raise ValueError("Brand evaluation must also be selected in Disclosure")
            if not brand["evidence"] and (
                suggestion or result["status"] not in ("Draft", "Skipped")
            ):
                raise ValueError("Attach caption evidence for brand: " + name)
            if brand["evidence"] and not any(
                name.casefold() in entry["excerpt"].casefold() for entry in brand["evidence"]
            ):
                raise ValueError("Brand evidence must include its exact name/handle: " + name)
            target = "Disclosure|" + evaluation
            result["evidence"].setdefault(target, [])
            for entry in brand["evidence"]:
                if entry not in result["evidence"][target]:
                    result["evidence"][target].append(copy.deepcopy(entry))
    elif result.get("brand_mentions"):
        raise ValueError("Brand records require a policy 2.0 task; create a revised-policy copy")
    allowed = dict(
        Topic=schema["topics"],
        Purpose=PURPOSES,
        Disclosure=schema["disclosures"],
        Language=LANGUAGES,
    )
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
        evidence_entries(caption, entries)
    if result.get("assessability") == "Missing/unusable" and result.get("evidence"):
        raise ValueError("Unusable captions cannot have evidence")
    validate(result, allow_partial=suggestion, schema=schema)
    return result
