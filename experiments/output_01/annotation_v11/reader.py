"""Explicit policy-aware reader; weights are separate from evaluation masks."""

import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .policy import HEADS, MULTI, POLICY


def read_supervision(path, *, allow_internal_test=False):
    """Return targets/masks/weights without reading captions or loading encoders.

    This is dataset loading, not Test inference or scoring. Test requires an
    explicit caller opt-in and must remain outside training orchestration.
    """
    path = Path(path)
    schema = pq.read_schema(path)
    if (schema.metadata or {}).get(b"annotation_policy") != POLICY.encode():
        raise ValueError("explicit v1.1 dataset required; no legacy fallback")
    contract = json.loads((path.parent / "annotation_contract.json").read_text())
    if (
        contract["annotation_policy"] != POLICY
        or contract["evaluation_weights"] is not False
    ):
        raise ValueError("annotation contract mismatch")
    columns = [
        "post_id",
        "creator_id",
        "identity_component_id",
        "split",
        "input_hash",
        "annotation_policy",
    ]
    for h in HEADS:
        columns += [
            h + "_target",
            h + "_element_mask",
            h + "_training_cell_weights",
            h + "_train_eligible",
            h + "_eval_eligible",
        ]
    rows = pq.read_table(path, columns=columns).to_pylist()
    splits = {r["split"] for r in rows}
    if not allow_internal_test and "test" in splits:
        raise ValueError("internal Test loading requires explicit opt-in")
    if len({r["post_id"] for r in rows}) != len(rows):
        raise ValueError("duplicate post IDs")
    result = {
        "post_ids": [r["post_id"] for r in rows],
        "input_hashes": [r["input_hash"] for r in rows],
        "annotation_policy": POLICY,
        "targets": {},
        "masks": {},
        "training_cell_weights": {},
        "train_eligible": {},
        "eval_eligible": {},
    }
    for h in HEADS:
        width = len(contract["label_order"][h])
        for dest, suffix, dtype in [
            ("targets", "target", np.float32 if h in MULTI else np.int64),
            ("masks", "element_mask", bool),
            ("training_cell_weights", "training_cell_weights", np.float32),
        ]:
            values = np.array([r[h + "_" + suffix] for r in rows], dtype=dtype)
            if suffix != "target" or h in MULTI:
                values = values.reshape(len(rows), width)
            result[dest][h] = values
        mask = result["masks"][h]
        weight = result["training_cell_weights"][h]
        if (
            not np.isfinite(weight).all()
            or (weight < 0).any()
            or (weight[~mask] != 0).any()
        ):
            raise ValueError("invalid training-cell weight or masked weight")
        result["train_eligible"][h] = np.array(
            [r[h + "_train_eligible"] for r in rows], dtype=bool
        )
        result["eval_eligible"][h] = np.array(
            [r[h + "_eval_eligible"] for r in rows], dtype=bool
        )
        if any(r[h + "_train_eligible"] and r["split"] != "train" for r in rows):
            raise ValueError("held-out training leakage")
    # Evaluation intentionally consumes result['masks'], never training weights.
    return result
