"""Pure target construction for complete-within-detailed-finalized v1.1."""

from copy import deepcopy

POLICY = "complete_within_detailed_finalized_v1.1"
HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")
FIELDS = dict(
    zip(
        HEADS,
        (
            "category_v1",
            "subcategory_v1",
            "subject_tag_ids",
            "editorial_format",
            "intent",
        ),
        strict=True,
    )
)
DB_FIELDS = dict(
    zip(
        HEADS,
        (
            "category_id",
            "subcategory_id",
            "subject_tag_ids",
            "editorial_format_ids",
            "intent_id",
        ),
        strict=True,
    )
)
MULTI = ("subject_tags", "editorial_format")
LIMITATIONS = [
    "Tags are keyword-rule mappings over topic annotations; synonyms may be missed (false negatives).",
    "Cross-cutting tag absences are weak evidence; negative training-cell weight is 0.3.",
    "Poetry & shayari and Story narration have known mapping issues; diagnostic only.",
    "Tag/format references are proxy reference: rule-derived from human annotations; negatives = absence within detailed-finalized.",
    "Independent precision assessment requires a human-reviewed set with explicit none-apply decisions; assumed review is not evidence of that set.",
    "Outside detailed-finalized, filled detailed labels remain stored but are not supervised.",
]


def taxonomy_maps(tax):
    kinds = {h: "subject_tag" if h == "subject_tags" else h for h in HEADS}
    labels = {h: [x["id"] for x in tax["label_indexes"][kinds[h]]] for h in HEADS}
    if [len(labels[h]) for h in HEADS] != [14, 74, 90, 16, 7]:
        raise ValueError("taxonomy widths must be 14/74/90/16/7")
    terms = {(t["kind"], t["id"]): t for t in tax["terms"]}
    parents = {
        h: {x: terms[(kinds[h], x)]["parent_id"] for x in labels[h]}
        for h in ("subcategory", "subject_tags")
    }
    return labels, parents


def construct(row, completion, labels, parents):
    """Preserve source values; return new supervision fields without mutations."""
    out = deepcopy(row)
    detailed = completion["detailed_finalized"]
    if not isinstance(detailed, bool):
        raise TypeError("detailed-finalized must be a verified boolean")
    excluded = bool(row["gate_unclear"] or row["reason"])
    category = row["category_v1"]
    out.update(
        annotation_policy=POLICY,
        annotation_version="v1.1",
        taxonomy_version="v1.0",
        detailed_finalized=detailed,
        detailed_finalized_evidence="database_mapping_or_explicit_completion",
        database_annotation_run=completion["run_id"],
    )
    for h in HEADS:
        value = completion[DB_FIELDS[h]]
        old = row[FIELDS[h]]
        # The frozen export may normalize unknown [] to null. No filled values may drift.
        if (old or None) != (value or None):
            raise ValueError("database/frozen mapped label mismatch: " + h)
        out["database_source_" + FIELDS[h]] = deepcopy(value)
        multi = h in MULTI
        if multi:
            if value is not None and (
                not isinstance(value, list)
                or any(not isinstance(v, str) for v in value)
            ):
                raise ValueError("malformed list label: " + h)
            if len(value or []) != len(set(value or [])):
                raise ValueError("duplicate labels: " + h)
            if any(v not in labels[h] for v in (value or [])):
                raise ValueError("unknown taxonomy label: " + h)
            if h == "editorial_format" and len(value or []) > 2:
                raise ValueError("more than two editorial formats")
        elif value is not None and value not in labels[h]:
            raise ValueError("unknown taxonomy label: " + h)
        if h == "subcategory" and value and parents[h][value] != category:
            raise ValueError("subcategory parent conflict")
        if h == "subject_tags" and any(
            parents[h][v] not in (None, category) for v in (value or [])
        ):
            raise ValueError("tag parent conflict")
        known = (
            bool(category) if h == "category" else detailed and (multi or bool(value))
        )
        available = bool(known and not excluded)
        mask = [
            available
            and (
                parents[h][v] in (None, category)
                if h == "subject_tags"
                else parents[h][v] == category
                if h == "subcategory"
                else True
            )
            for v in labels[h]
        ]
        targets = (
            [int(v in (value or [])) for v in labels[h]]
            if multi
            else labels[h].index(value)
            if value in labels[h]
            else -1
        )
        weights = [
            float(m)
            * (
                0.3
                if h == "subject_tags" and parents[h][v] is None and not targets[i]
                else 1.0
            )
            for i, (v, m) in enumerate(zip(labels[h], mask, strict=True))
        ]
        state = (
            "positive"
            if known and value
            else "known_empty"
            if known and multi
            else "outside_detailed_finalized"
            if h != "category" and not detailed
            else "unknown"
        )
        reason = (
            "excluded:" + str(row["reason"] or "gate_unclear")
            if excluded
            else "outside_detailed_finalized"
            if h != "category" and not detailed
            else "unknown_single_label"
            if not known
            else "eligible"
        )
        out[h + "_known"] = known
        out[h + "_observation_state"] = state
        out[h + "_element_mask"] = mask
        out[h + "_training_cell_weights"] = weights
        out[h + "_target"] = targets
        out[h + "_train_eligible"] = available and row["split"] == "train"
        out[h + "_eval_eligible"] = available and row["split"] in ("validation", "test")
        out[h + "_cleaner_proxy_eligible"] = (
            available
            and row["split"] in ("validation", "test")
            and row[h + "_cleaner_proxy_eligible"]
        )
        out[h + "_human_eval_eligible"] = (
            available
            and row["split"] in ("validation", "test")
            and row[h + "_human_eval_eligible"]
        )
        out[h + "_reason"] = reason
        out[h + "_review_assumed"] = bool(value)
    return out
