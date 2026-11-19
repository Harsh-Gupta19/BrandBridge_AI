"""Single canonical wire schema; legacy style means editorial format only."""

import json

import pyarrow as pa

HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")
ALIASES = {
    "content_style": "editorial_format",
    "content_style_known": "editorial_format_known",
    "content_formats": "editorial_format",
}
LABEL_FIELDS = {
    "category": "category_v1",
    "subcategory": "subcategory_v1",
    "subject_tags": "subject_tag_ids",
    "editorial_format": "editorial_format",
    "intent": "intent",
}
MULTILABELS = ("subject_tag_ids", "editorial_format")


def schema():
    fields = []

    def add(names, type_, nullable=False):
        fields.extend(
            pa.field(name, type_, nullable=nullable) for name in names.split()
        )

    add(
        "post_id creator_id identity_component_id split platform source_record_hash input_hash preprocessing_version split_version",
        pa.string(),
    )
    add(
        "raw_caption category_v1 subcategory_v1 intent language_group",
        pa.string(),
        True,
    )
    add("hashtags", pa.list_(pa.field("element", pa.string())))
    add(
        "subject_tag_ids editorial_format",
        pa.list_(pa.field("element", pa.string())),
        True,
    )
    add("has_topics finalized", pa.bool_(), True)
    add("workbook_finalized ai_finalized gate_unclear", pa.bool_())
    add(
        "body model_text gate_reason reason label_provenance review_metadata",
        pa.string(),
    )
    add("ht_total ht_reach ht_disclosure ht_marketplace ht_commercial", pa.int32())
    for h in HEADS:
        add(
            h
            + "_known "
            + h
            + "_train_eligible "
            + h
            + "_eval_eligible "
            + h
            + "_cleaner_proxy_eligible "
            + h
            + "_human_eval_eligible",
            pa.bool_(),
        )
        add(h + "_reason " + h + "_observation_state", pa.string())
        add(h + "_element_mask", pa.list_(pa.field("element", pa.bool_())))
    return pa.schema(
        fields,
        metadata={
            b"format_version": b"output01_parquet_v1",
            b"editorial_format_legacy_alias": b"content_style",
        },
    )


def parsed_list(value):
    """Retain null vs explicit [], accepting the historical pipe/semicolon syntax."""
    if value is None:
        return None
    if isinstance(value, list):
        if not all(isinstance(v, str) for v in value):
            raise ValueError("list labels must be strings")
        return value
    if not isinstance(value, str):
        raise ValueError("expected list, legacy string, or null")  # noqa: TRY004
    value = value.strip()
    if not value:
        return None  # a blank legacy cell does not establish a negative
    if value.startswith("["):
        return parsed_list(json.loads(value))
    if value.startswith("|") and value.endswith("|") and ";" not in value:
        values = value[1:-1].split("|")
        if any(not part for part in values):
            raise ValueError("empty label inside pipe list")
        return values
    if ";" in value.replace("; ", ""):
        raise ValueError("styles must use the explicit semicolon-space separator")
    return [
        p.strip().strip("|").strip()
        for p in value.split("; ")
        if p.strip().strip("|").strip()
    ]


def normalize_legacy(row):
    out = dict(row)
    for old, new in ALIASES.items():
        if old in out:
            if new in out and out[new] != out[old]:
                raise ValueError("conflicting legacy/canonical field: " + new)
            out[new] = out.pop(old)
    for name in (*MULTILABELS, "hashtags"):
        if name in out:
            out[name] = parsed_list(out[name])
    for h, field in LABEL_FIELDS.items():
        known = out.get(h + "_known")
        if known is not None and not isinstance(known, bool):
            raise ValueError("known flags must be parsed booleans, not truthy strings")
        if field in MULTILABELS and known is False and out.get(field) == []:
            out[field] = None
    return out
