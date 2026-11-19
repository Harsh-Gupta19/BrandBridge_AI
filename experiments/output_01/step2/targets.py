"""Observed targets and elementwise masks; no fitting or inferred human gold."""

from experiments.output_01.audit import HEADS, eligibility

FIELDS = {
    "category": "category_id",
    "subcategory": "subcategory_id",
    "subject_tags": "subject_tag_ids",
    "editorial_format": "editorial_format_ids",
    "intent": "intent_id",
}
KINDS = {"subject_tags": "subject_tag", **{h: h for h in HEADS if h != "subject_tags"}}


def targets(row, taxonomy, ai_run):
    row = dict(row)
    row["prior_topics"] = (
        (row.get("original_labels") or {}).get("effective_features", {}).get("topics")
    )
    observed = eligibility(row, ai_run)
    terms = {(t["kind"], t["id"]): t for t in taxonomy["terms"]}
    parent = row["category_id"]
    result = {}
    for head in HEADS:
        labels = [v["id"] for v in taxonomy["label_indexes"][KINDS[head]]]
        value = row[FIELDS[head]]
        known = observed[head + "_known"]
        if head == "subject_tags":
            # A missing parent masks home labels, not assessed cross-cutting labels.
            known = (
                observed["effective_finalized"]
                or observed["has_topics_evidence"]
                or observed["direct_tag_assessment"]
            )
        assessed = observed.get(head + "_assessed", known)
        meta = (row.get("field_metadata") or {}).get(
            "editorial_formats" if head == "editorial_format" else head, {}
        )
        mask = []
        for label in labels:
            owned = True
            if head == "subject_tags":
                home = terms[("subject_tag", label)]["parent_id"]
                owned = home is None or home == parent
            if head == "subcategory":
                owned = terms[("subcategory", label)]["parent_id"] == parent
            mask.append(bool(known and owned))
        if head in ("subject_tags", "editorial_format"):
            encoding = [int(label in (value or [])) for label in labels]
        else:
            encoding = labels.index(value) if value in labels else None
        # Completeness is assessment evidence, not correctness or human review.
        result[head] = {
            "state": "positive"
            if known and value
            else "known_empty"
            if assessed and not value
            else "unknown",
            "observed": bool(known),
            "target": encoding,
            "element_mask": mask,
            "available": bool(known and any(mask) and (encoding is not None)),
            "source": meta.get("source", "unknown"),
            "human_reviewed": meta.get("human_verified") is True,
        }
    return result, observed


def eligibility_flags(targets_by_head, split, reasons, cleaner_proxy):
    out = {}
    for h, target in targets_by_head.items():
        available = target["available"] and not reasons
        heldout = split in ("validation", "test")
        out[h] = {
            "train": bool(available and split == "train"),
            "reference_eval": bool(available and heldout),
            "cleaner_proxy_eval": bool(available and heldout and cleaner_proxy),
            "human_eval": bool(available and heldout and target["human_reviewed"]),
            "reference_status": "human_reviewed"
            if target["human_reviewed"]
            else "provisional_weak_reference"
            if "RULE" in target["source"].upper()
            or "MAPPING" in target["source"].upper()
            else "provisional_proxy",
            "reason": ";".join(reasons)
            if reasons
            else "unknown_or_single_label_empty"
            if not target["available"]
            else "training_component"
            if split == "train"
            else "heldout_reference",
        }
    return out
