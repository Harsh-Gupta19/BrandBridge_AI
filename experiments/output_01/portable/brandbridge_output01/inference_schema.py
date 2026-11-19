"""Output01 input/output types and lossless, explicitly JSON-cell CSV exports."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Literal

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    model_validator,
)

from .schema import HEADS
from .val_io import csv_file, seal, verified

SCHEMA_VERSION = "output01_inference_rows_v1"
Head = Literal["category", "subcategory", "subject_tags", "editorial_format", "intent"]


class InputRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    post_id: StrictStr = Field(min_length=1)
    creator_id: StrictStr = Field(min_length=1)
    caption: StrictStr | None
    stored_hashtags: list[StrictStr] | None = None
    split: Literal["train", "validation", "test", "unlabelled"] = "unlabelled"
    true_category: StrictStr | None = None
    true_subcategory: StrictStr | None = None
    true_subject_tags: list[StrictStr] | None = None
    true_editorial_format: list[StrictStr] | None = None
    true_intent: StrictStr | None = None
    true_label_known: dict[Head, StrictBool] = Field(default_factory=dict)
    true_label_masks: dict[Head, list[StrictBool]] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def aliases(cls, value):
        if isinstance(value, dict) and "hashtags" in value:
            value = dict(value)
            if (
                "stored_hashtags" in value
                and value["stored_hashtags"] != value["hashtags"]
            ):
                raise ValueError("conflicting hashtag inputs")
            value["stored_hashtags"] = value.pop("hashtags")
        return value

    @model_validator(mode="after")
    def identifiers(self):
        if not self.post_id.strip() or not self.creator_id.strip():
            raise ValueError("blank identifiers")
        return self


class RankedCategory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: str
    prob: float = Field(ge=0, le=1)


class Output01Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    input_index: int
    post_id: str | None = None
    creator_id: str | None = None
    split: str = "unlabelled"
    record_status: Literal["completed", "gated", "partial", "invalid_input", "failed"]
    error_code: str | None = None
    error_message: str | None = None
    body: str | None = None
    model_text: str | None = None
    input_hash: str | None = None
    gate_unclear: bool | None = None
    gate_reason: str | None = None
    category: str | None = None
    category_id: str | None = None
    category_confidence: float | None = Field(default=None, ge=0, le=1)
    category_top3: list[RankedCategory] | None = None
    subcategory: str | None = None
    subcategory_id: str | None = None
    subcategory_confidence: float | None = Field(default=None, ge=0, le=1)
    subject_tags: list[str] | None = None
    subject_tag_probs: dict[str, float] | None = None
    editorial_format: list[str] | None = None
    editorial_format_ids: list[str] | None = None
    editorial_format_probs: dict[str, float] | None = None
    intent: str | None = None
    intent_id: str | None = None
    intent_confidence: float | None = Field(default=None, ge=0, le=1)
    needs_review: bool = True
    review_calibrated: bool = False
    label_source: Literal["MODEL", "RULE"] | None = None
    head_execution_status: dict[
        Head, Literal["not_executed", "executed", "failed", "unavailable"]
    ]
    annotation_status: dict[Head, Literal["unknown", "known", "known_empty"]]
    true_category: str | None = None
    true_subcategory: str | None = None
    true_subject_tags: list[str] | None = None
    true_editorial_format: list[str] | None = None
    true_intent: str | None = None
    true_label_known: dict[Head, bool]
    true_label_masks: dict[Head, list[bool] | None]
    embedding_status: Literal["not_executed", "executed", "failed"] = "not_executed"
    encoder_input_used: bool = False
    token_count_before_truncation: int | None = None
    tokens_used: int | None = None
    truncated: bool | None = None
    max_length: int = 128
    ht_total: int | None = None
    ht_reach: int | None = None
    ht_disclosure: int | None = None
    ht_marketplace: int | None = None
    ht_commercial: int | None = None
    run_id: str
    prediction_run_id: str
    model_version: str
    taxonomy_version: str
    taxonomy_id: str
    embedding_version: str
    preprocessing_version: str
    runtime_version: str
    schema_version: str = SCHEMA_VERSION

    @model_validator(mode="after")
    def status_contract(self):
        for values in (
            self.head_execution_status,
            self.annotation_status,
            self.true_label_known,
            self.true_label_masks,
        ):
            if set(values) != set(HEADS):
                raise ValueError("all five per-head statuses required")
        if self.label_source == "RULE" and (
            self.category != "Unclear"
            or self.category_confidence is not None
            or self.subcategory_confidence is not None
            or self.intent_confidence is not None
            or any(v != "not_executed" for v in self.head_execution_status.values())
        ):
            raise ValueError("gates cannot claim model execution or confidence")
        if (
            self.record_status in ("failed", "invalid_input")
            and self.category is not None
        ):
            raise ValueError("failed records cannot be classified")
        if self.editorial_format is not None and len(self.editorial_format) > 2:
            raise ValueError("format cap exceeded")
        for h in HEADS:
            value = getattr(self, "true_" + h)
            if not self.true_label_known[h] and (
                value is not None or self.true_label_masks[h] is not None
            ):
                raise ValueError("unknown annotation must be null, not empty")
            if self.true_label_known[h] and (
                self.true_label_masks[h] is None
                or len(self.true_label_masks[h])
                != dict(zip(HEADS, (14, 74, 90, 16, 7), strict=True))[h]
            ):
                raise ValueError(
                    "known annotations require full-width explicit element masks"
                )
        return self


def output_schema():
    string = pa.string()
    integer = pa.int64()
    boolean = pa.bool_()
    number = pa.float64()
    fields = {}

    def add(names, dtype):
        for name in names.split():
            fields[name] = pa.field(name, dtype)

    add(
        "input_index token_count_before_truncation tokens_used max_length ht_total ht_reach ht_disclosure ht_marketplace ht_commercial",
        integer,
    )
    add(
        "gate_unclear needs_review review_calibrated encoder_input_used truncated",
        boolean,
    )
    add("category_confidence subcategory_confidence intent_confidence", number)
    add(
        "subject_tags editorial_format editorial_format_ids true_subject_tags true_editorial_format",
        pa.list_(string),
    )
    add("subject_tag_probs editorial_format_probs", pa.map_(string, number))
    add(
        "category_top3",
        pa.list_(pa.struct([pa.field("label", string), pa.field("prob", number)])),
    )
    for name, dtype in (
        ("head_execution_status", string),
        ("annotation_status", string),
        ("true_label_known", boolean),
        ("true_label_masks", pa.list_(boolean)),
    ):
        add(name, pa.struct([pa.field(h, dtype) for h in HEADS]))
    for name in Output01Row.model_fields:
        if name not in fields:
            add(name, string)
    return pa.schema(
        [fields[n] for n in Output01Row.model_fields],
        metadata={b"schema_version": SCHEMA_VERSION.encode()},
    )


def write_outputs(rows, root):
    """New immutable output directory. CSV encodes EVERY cell as a JSON value."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    values = [
        r.model_dump(mode="json")
        if isinstance(r, Output01Row)
        else Output01Row.model_validate(r).model_dump(mode="json")
        for r in rows
    ]
    pq.write_table(
        pa.Table.from_pylist(values, schema=output_schema()),
        root / "output01.parquet",
        compression="zstd",
    )
    # Encoding scalar strings too preserves null vs literal 'null', '' and formula prefixes.
    csv_file(
        root / "output01.csv",
        [
            {
                k: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                for k, v in r.items()
            }
            for r in values
        ],
        list(Output01Row.model_fields),
    )
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "rows": len(values),
        "csv": "every cell is a JSON value; use json.loads, never truthiness or pipe splitting",
        "status_counts": {
            status: sum(r["record_status"] == status for r in values)
            for status in ("completed", "gated", "partial", "invalid_input", "failed")
        },
    }
    seal(root, metadata)
    return root


def read_outputs(root, format="parquet"):
    root = Path(root)
    verified(root)
    if format == "parquet":
        table = pq.read_table(root / "output01.parquet")
        # Parquet gives map entries their column name; logical types stay identical.
        if (
            not table.schema.equals(output_schema(), check_metadata=False)
            or table.schema.metadata != output_schema().metadata
        ):
            raise ValueError("Output01 schema mismatch")
        values = table.to_pylist()
        for r in values:
            for key in ("subject_tag_probs", "editorial_format_probs"):
                if r[key] is not None:
                    r[key] = dict(r[key])
    elif format == "csv":
        with (root / "output01.csv").open(newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != list(Output01Row.model_fields):
                raise ValueError("CSV columns mismatch")
            values = [{k: json.loads(v) for k, v in r.items()} for r in reader]
    else:
        raise ValueError("choose parquet or csv")
    return [Output01Row.model_validate(r) for r in values]
