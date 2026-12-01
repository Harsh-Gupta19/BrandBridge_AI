"""Validator for campaign annotations (guide v2, schema `campaign_annotation_v2`). Pure.

Checks every rule the guide marks [checked]: fields present and nothing extra; `declared_categories`
equal to the stored ones; each dimension "not_stated" or a list within its count limits; ids that
exist in the taxonomy, of the right kind, selectable and not repeated; confidence in 0-1; evidence a
verbatim quote of the brief (<= 100 characters), "inferred: <reason>" (<= 120 characters), or
"inferred_from_deal_type" (commercial intent only, confidence <= 0.5); the `outside_declared` flag on
exactly the subcategories whose category is not among the declared categories as production reads them
(`declared_ids`); every required language code's group present (the approved M36 map without its
hinglish part) and `hinglish` backed by a quote; `conflicts` short strings; `unmapped_terms` phrases
found in the brief, mapped to an id used in that field or to nothing.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.ml.training.campaign_annotation.config import DIMENSIONS, AnnotationConfig

NOT_STATED = "not_stated"
INFERRED = "inferred: "
DEAL_TYPE = "inferred_from_deal_type"
OUTSIDE = "outside_declared"
HINGLISH = "hinglish"
FIELDS = ("campaign_id", "declared_categories", *DIMENSIONS, "conflicts", "unmapped_terms")
OPTIONAL = ("notes",)
VALUE_KEYS = {"id", "confidence", "evidence", "flags"}
UNMAPPED_KEYS = {"term", "dimension", "mapped_to"}


@dataclass(frozen=True)
class Term:
    """What the validator needs to know about a taxonomy term."""

    kind: str
    parent: str | None
    selectable: bool


@dataclass(frozen=True)
class Given:
    """The stored facts one annotation is checked against."""

    brief: str
    declared: Sequence[str]
    declared_ids: Sequence[str]
    required_groups: Sequence[str]


def terms_by_id(taxonomy: Mapping[str, Any]) -> dict[str, Term]:
    """{"kind:id": Term} of a taxonomy file (ids such as `unclear` repeat across kinds); read with `lookup`."""
    return {f"{t['kind']}:{t['id']}": Term(t["kind"], t.get("parent_id"), bool(t["rules"].get("selectable", True)))
            for t in taxonomy["terms"]}


def lookup(terms: Mapping[str, Term], kind: str, term_id: str) -> Term | None:
    """The term of that kind and id, if any."""
    return terms.get(f"{kind}:{term_id}")


def required_groups(codes: Sequence[str], language_map: Sequence[tuple[str, Sequence[str]]]) -> list[str]:
    """The language groups the required ISO codes map to (M36 map), without hinglish; unknown codes add none."""
    table = dict(language_map)
    return list(dict.fromkeys(g for c in codes for g in table.get(c, ()) if g != HINGLISH))


def evidence_problem(evidence: Any, value: Mapping[str, Any], dimension: str, brief: str,
                     config: AnnotationConfig) -> str | None:
    """Why the evidence is not acceptable (None when it is)."""
    if not isinstance(evidence, str) or not evidence.strip():
        return "evidence missing"
    if evidence == DEAL_TYPE:
        if dimension != "commercial_intent":
            return f"{DEAL_TYPE} is for commercial_intent only"
        confidence = value.get("confidence")
        return f"{DEAL_TYPE} needs confidence <= {config.deal_type_max_confidence}" \
            if isinstance(confidence, int | float) and confidence > config.deal_type_max_confidence else None
    if evidence.startswith(INFERRED):
        if dimension == "language_groups" and value.get("id") == HINGLISH:
            return "hinglish needs a quote from the brief"
        reason = evidence[len(INFERRED):].strip()
        if not reason:
            return "inferred evidence without a reason"
        return "inferred reason too long" if len(reason) > config.inferred_max else None
    if evidence.startswith("inferred"):
        return "malformed inferred evidence"
    if len(evidence) > config.quote_max:
        return "quote longer than the limit"
    return None if evidence in brief else "quote not found verbatim in the brief"


def value_problems(dimension: str, value: Any, given: Given, terms: Mapping[str, Term],
                   config: AnnotationConfig) -> list[str]:
    """Problems of one {id, confidence, evidence[, flags]} value."""
    kind = DIMENSIONS[dimension][0]
    if not isinstance(value, Mapping):
        return [f"{dimension}: value is not an object"]
    out = [f"{dimension}: unexpected key {k}" for k in sorted(set(value) - VALUE_KEYS)]
    term = lookup(terms, kind, value.get("id", ""))
    if term is None:
        out.append(f"{dimension}: unknown {kind} id {value.get('id')!r}")
    elif not term.selectable:
        out.append(f"{dimension}: {value['id']} is not selectable")
    confidence = value.get("confidence")
    if not isinstance(confidence, int | float) or isinstance(confidence, bool) or not 0 <= confidence <= 1:
        out.append(f"{dimension}: confidence must be a number in 0-1")
    problem = evidence_problem(value.get("evidence"), value, dimension, given.brief, config)
    if problem:
        out.append(f"{dimension} {value.get('id')}: {problem}")
    flags = value.get("flags", [])
    if not isinstance(flags, list) or any(f != OUTSIDE for f in flags):
        out.append(f"{dimension}: flags may only hold {OUTSIDE!r}")
    elif dimension != "subcategories" and flags:
        out.append(f"{dimension}: only subcategories carry flags")
    elif dimension == "subcategories" and term is not None:
        outside = bool(given.declared_ids) and term.parent not in given.declared_ids
        if outside != (OUTSIDE in flags):
            out.append(f"subcategories {value['id']}: {OUTSIDE} flag must be {'set' if outside else 'absent'}")
    return out


def dimension_problems(dimension: str, values: Any, given: Given, terms: Mapping[str, Term],
                       config: AnnotationConfig) -> list[str]:
    """Problems of one dimension: "not_stated" or a list within its limits, each value valid, no repeats."""
    if values == NOT_STATED:
        return []
    _, low, high = DIMENSIONS[dimension]
    if not isinstance(values, list):
        return [f"{dimension}: must be {NOT_STATED!r} or a list"]
    out = [] if low <= len(values) <= high else [f"{dimension}: {len(values)} values, allowed {low}-{high}"]
    for value in values:
        out += value_problems(dimension, value, given, terms, config)
    repeated = [i for i, n in Counter(v.get("id") for v in values if isinstance(v, Mapping)).items() if n > 1]
    return out + [f"{dimension}: {i} repeated" for i in repeated]


def ids_in(record: Mapping[str, Any], dimension: str) -> set[str]:
    """The ids annotated in one dimension of a record."""
    values = record.get(dimension)
    return {v.get("id") for v in values if isinstance(v, Mapping)} if isinstance(values, list) else set()


def language_problems(record: Mapping[str, Any], given: Given) -> list[str]:
    """Every required language code's group must be annotated."""
    if not given.required_groups:
        return []
    present = ids_in(record, "language_groups")
    return [f"language_groups: required group {g} missing" for g in given.required_groups if g not in present]


def list_problems(record: Mapping[str, Any], given: Given, config: AnnotationConfig) -> list[str]:
    """Problems of `conflicts` and `unmapped_terms`."""
    out: list[str] = []
    conflicts = record.get("conflicts", [])
    if not isinstance(conflicts, list) or any(not isinstance(c, str) or not c.strip()
                                              or len(c) > config.conflict_max for c in conflicts):
        out.append(f"conflicts: must be a list of non-empty strings up to {config.conflict_max} characters")
    unmapped = record.get("unmapped_terms", [])
    if not isinstance(unmapped, list):
        return [*out, "unmapped_terms: must be a list"]
    for item in unmapped:
        if not isinstance(item, Mapping) or set(item) != UNMAPPED_KEYS:
            out.append("unmapped_terms: each item needs exactly term, dimension, mapped_to")
            continue
        term, dimension, mapped = item["term"], item["dimension"], item["mapped_to"]
        if not isinstance(term, str) or not term.strip() or len(term) > config.term_max:
            out.append(f"unmapped_terms: term must be 1-{config.term_max} characters")
        elif term.lower() not in given.brief.lower():
            out.append(f"unmapped_terms: {term!r} not found in the brief")
        if dimension not in DIMENSIONS:
            out.append(f"unmapped_terms: unknown dimension {dimension!r}")
        elif mapped is not None and mapped not in ids_in(record, dimension):
            out.append(f"unmapped_terms: {term!r} mapped to {mapped!r}, which is not in {dimension}")
    return out


def record_problems(record: Mapping[str, Any], given: Given, terms: Mapping[str, Term],
                    config: AnnotationConfig) -> list[str]:
    """Every problem of one campaign's annotation (empty when valid)."""
    out = [f"missing field {f}" for f in FIELDS if f not in record]
    out += [f"unexpected field {f}" for f in sorted(set(record) - set(FIELDS) - set(OPTIONAL))]
    if list(record.get("declared_categories", [])) != list(given.declared):
        out.append("declared_categories differ from the stored preferred_categories")
    if len(record.get("notes", "")) > config.notes_max:
        out.append("notes too long")
    for dimension in DIMENSIONS:
        if dimension in record:
            out += dimension_problems(dimension, record[dimension], given, terms, config)
    return out + language_problems(record, given) + list_problems(record, given, config)


def given_for(item: Mapping[str, Any], config: AnnotationConfig) -> Given:
    """The stored facts of one exported campaign."""
    return Given(item["brief"], item["declared_categories"], item["declared_category_ids"],
                 required_groups(item.get("languages", []), config.language_map))


def file_problems(records: Sequence[Mapping[str, Any]], inputs: Mapping[str, Mapping[str, Any]],
                  terms: Mapping[str, Term], config: AnnotationConfig) -> dict[str, list[str]]:
    """{campaign_id: problems} for a whole annotation file (only campaigns with problems), including
    unknown and repeated campaign ids. `inputs`: campaign_id -> the exported campaign."""
    out: dict[str, list[str]] = {}
    seen: Counter[str] = Counter(r.get("campaign_id") for r in records)
    for i, record in enumerate(records):
        cid = record.get("campaign_id")
        key = cid if isinstance(cid, str) else f"line {i + 1}"
        if cid not in inputs:
            out[key] = ["campaign_id not in the exported input"]
            continue
        problems = record_problems(record, given_for(inputs[cid], config), terms, config)
        if seen[cid] > 1:
            problems.append("campaign annotated more than once")
        if problems:
            out[key] = problems
    return out
