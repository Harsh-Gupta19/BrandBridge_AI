"""Per-post predictions as files: rows mirroring `content_item_predictions`, read back as signals.Prediction.

One row per (post, output_type). Columns are the stored-row fields the summaries read (status,
label, label_score, sublabel, result, decided_by, rule_name, error_code) plus the post id and
the caption revision (`input_hash`). Files are sorted by (post_id, output order), so the same
rows always give byte-identical files.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.content.signals import Prediction

OUTPUT_ORDER = ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE")
COLUMNS = ("post_id", "input_hash", "output_type", "status", "label", "label_score", "sublabel",
           "decided_by", "rule_name", "error_code", "result_json")
SCHEMA = pa.schema([("post_id", pa.string()), ("input_hash", pa.string()), ("output_type", pa.string()),
                    ("status", pa.string()), ("label", pa.string()), ("label_score", pa.float64()),
                    ("sublabel", pa.string()), ("decided_by", pa.string()), ("rule_name", pa.string()),
                    ("error_code", pa.string()), ("result_json", pa.string())])


def prediction_row(post_id: str, input_hash: str | None, output_type: str,
                   fields: Mapping[str, Any]) -> dict[str, Any]:
    """One stored-prediction row from mapper fields (`PredictionIn` field names)."""
    if output_type not in OUTPUT_ORDER:
        raise ValueError(f"unknown output type {output_type!r}")
    score = fields.get("label_score")
    return {"post_id": post_id, "input_hash": input_hash, "output_type": output_type,
            "status": fields["status"], "label": fields.get("label"),
            "label_score": None if score is None else float(score), "sublabel": fields.get("sublabel"),
            "decided_by": fields.get("decided_by"), "rule_name": fields.get("rule_name"),
            "error_code": fields.get("error_code"),
            "result_json": json.dumps(fields.get("result") or {}, sort_keys=True, ensure_ascii=False)}


def sort_rows(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Rows in file order: by post id, then OUTPUT01, COMMERCIAL_INTENT, LANGUAGE."""
    return sorted(rows, key=lambda r: (r["post_id"], OUTPUT_ORDER.index(r["output_type"])))


def write_predictions(rows: Iterable[Mapping[str, Any]], path: Path) -> Path:
    """Write rows (sorted) to a zstd parquet file; returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(sort_rows(rows), schema=SCHEMA), path, compression="zstd")
    return path


def read_rows(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """All rows of one or more prediction files, as dicts, in file order."""
    rows: list[dict[str, Any]] = []
    for path in paths:
        rows.extend(pq.read_table(Path(path), schema=SCHEMA).to_pylist())
    return rows


def to_prediction(row: Mapping[str, Any]) -> Prediction:
    """A stored-prediction row as the plain `signals.Prediction` the summaries read."""
    return Prediction(id=None, output_type=row["output_type"], status=row["status"], label=row["label"],
                      score=row["label_score"], sublabel=row["sublabel"],
                      result=json.loads(row["result_json"]), input_hash=row["input_hash"])


def predictions_by_post(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[Prediction]]:
    """{post_id: [Prediction, ...]} in output order."""
    grouped: dict[str, list[Prediction]] = defaultdict(list)
    for row in sort_rows(rows):
        grouped[row["post_id"]].append(to_prediction(row))
    return dict(grouped)
