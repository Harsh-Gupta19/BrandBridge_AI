"""Typed Output02 Parquet; CSV nested values use JSON, never Python repr."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .config import CLASSES

JSON_FIELDS = ("ci_probs", "evidence", "rule_matches", "label_provenance")


def schema() -> pa.Schema:
    strings = "post_id creator_id split rule_name commercial_intent confidence_band organic_or_sponsored label_source true_commercial_intent model_version embedding_version taxonomy_version raw_top_class decision_reason preprocessing_version rule_version threshold_version identity_component_id language_group"
    fields = [
        pa.field(
            n,
            pa.string(),
            nullable=n in ("rule_name", "true_commercial_intent", "raw_top_class"),
        )
        for n in strings.split()
    ]
    fields += [
        pa.field(n, pa.bool_(), nullable=False)
        for n in (
            "gate_unclear",
            "rule_fired",
            "needs_review",
            "suppressed_non_organic",
            "has_hashtags",
        )
    ]
    fields += [pa.field("raw_top_probability", pa.float64())]
    fields += [
        pa.field("ci_probs", pa.map_(pa.string(), pa.float64()), nullable=False),
        pa.field(
            "rule_matches",
            pa.list_(
                pa.struct(
                    [
                        pa.field("name", pa.string()),
                        pa.field("class_id", pa.int32()),
                        pa.field("kind", pa.string()),
                        pa.field("value", pa.string()),
                        pa.field("start", pa.int32()),
                        pa.field("end", pa.int32()),
                    ]
                )
            ),
            nullable=False,
        ),
        pa.field("evidence", pa.string(), nullable=False),
        pa.field("label_provenance", pa.string(), nullable=False),
    ]
    return pa.schema(fields, metadata={b"output02_schema": b"output02_v1"})


def write_outputs(rows: list[dict], root: Path, stem="predictions") -> None:
    for row in rows:
        if row["commercial_intent"] not in CLASSES or (
            row["label_source"] == "RULE" and row["ci_probs"] != {}
        ):
            raise ValueError("Output class/rule-probability contract violated")
    wire = []
    for row in rows:
        item = dict(row)
        item["ci_probs"] = list(item["ci_probs"].items())
        for name in ("evidence", "label_provenance"):
            item[name] = json.dumps(item[name], ensure_ascii=False, allow_nan=False)
        wire.append(item)
    pq.write_table(
        pa.Table.from_pylist(wire, schema=schema()), root / (stem + ".parquet")
    )
    with (root / (stem + ".csv")).open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=schema().names)
        writer.writeheader()
        for row in rows:
            item = dict(row)
            for name in JSON_FIELDS:
                item[name] = json.dumps(item[name], ensure_ascii=False, allow_nan=False)
            writer.writerow(item)
