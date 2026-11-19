"""Predeclared one-factor v1.2 experiments; annotation v1.1 and taxonomy v1.0 stay fixed."""

import copy
import hashlib
from collections import Counter

import numpy as np

from .annotation_policy import POLICY
from .embedding_cache import canonical

BASE = {
    "cross_negative_weight": 0.3,
    "tag_class_balancing": True,
    "intent_class_weighting": "balanced",
    "synthetic_train": "include",
    "suppress_rare_tags": False,
    "selection_population": "all_eligible_reference",
    "intent_loss_weight": 1.0,
}
CHANGES = {
    "I": {"intent_loss_weight": 2.0},
    "A": {"cross_negative_weight": 1.0},
    "B": {"tag_class_balancing": False},
    "C": {"suppress_rare_tags": True},
    "D": {"intent_class_weighting": "sqrt_inverse_frequency"},
    "S": {"synthetic_train": "exclude"},
    "PUBLIC_SELECTION": {"selection_population": "public_observable_reference"},
}


def variant_config(base, variant):
    result = copy.deepcopy(base)
    result.update(BASE)
    result.update(CHANGES.get(variant, {}))
    result["ablation_variant"] = variant
    result["annotation_policy"] = POLICY
    return result


def validate_variant_config(config):
    variant = config.get("ablation_variant")
    if variant not in (*CHANGES, "COMBINED", "BASELINE"):
        raise ValueError("explicit predeclared ablation variant required")
    if variant != "COMBINED":
        expected = {**BASE, **CHANGES.get(variant, {})}
        if any(config.get(k, v) != v for k, v in expected.items()):
            raise ValueError("one-factor experiment has unplanned change")
    if config.get("cross_negative_weight", 0.3) not in (0.3, 1.0):
        raise ValueError("unplanned cross-negative weight")
    if config.get("intent_class_weighting", "balanced") not in (
        "balanced",
        "sqrt_inverse_frequency",
    ):
        raise ValueError("unplanned intent weighting")
    if config.get("synthetic_train", "include") not in ("include", "exclude"):
        raise ValueError("unplanned synthetic treatment")
    if config.get("intent_loss_weight", 1.0) not in (1.0, 2.0):
        raise ValueError("unplanned intent loss coefficient")
    if (
        variant == "COMBINED"
        and config["selection_population"] != "public_observable_reference"
    ):
        raise ValueError("combined candidate uses new public-selection protocol")


def prepare_variant_train(data, config):
    if data["split"] != "train":
        raise ValueError("training perturbations are TRAIN-only")
    validate_variant_config(config)
    selected = np.array(
        [
            r["record_provenance"] != "SYNTHETIC"
            or config["synthetic_train"] != "exclude"
            for r in data["rows"]
        ],
        dtype=bool,
    )
    if not selected.any():
        raise ValueError("empty TRAIN after synthetic exclusion")
    result = dict(data)
    result["rows"] = [r for r, keep in zip(data["rows"], selected, strict=True) if keep]
    result["x"] = data["x"] if selected.all() else data["x"][selected]
    for field in ("y", "mask", "eligible", "human", "cleaner", "weak", "cell_weights"):
        result[field] = {
            h: np.array(v[selected], copy=True) for h, v in data[field].items()
        }
    cross = data["parents"]["subject_tags"] < 0
    negative = result["y"]["subject_tags"] == 0
    observed = result["mask"]["subject_tags"]
    at = negative & observed & cross[None, :]
    result["cell_weights"]["subject_tags"][at] = config["cross_negative_weight"]
    result["training_subset_identity"] = {
        "rows": len(result["rows"]),
        "source_provenance_counts": dict(
            Counter(str(r.get("record_provenance") or "unknown") for r in data["rows"])
        ),
        "retained_provenance_counts": dict(
            Counter(
                str(r.get("record_provenance") or "unknown") for r in result["rows"]
            )
        ),
        "source_rows": len(data["rows"]),
        "synthetic_excluded": int((~selected).sum()),
        "ordered_post_ids_sha256": hashlib.sha256(
            canonical([r["post_id"] for r in result["rows"]]).encode()
        ).hexdigest(),
    }
    return result


def suppression_metadata(data, config):
    if data["split"] != "validation":
        raise ValueError("suppression support must use validation, never Test")
    public = config["selection_population"] == "public_observable_reference"
    rows = data["eligible"]["subject_tags"].copy()
    if public:
        rows &= np.array(
            [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]]
        )
    positives = (
        (data["y"]["subject_tags"] > 0) & data["mask"]["subject_tags"] & rows[:, None]
    ).sum(axis=0)
    return [
        {
            "tag_id": tag,
            "validation_positives": int(n),
            "suppressed": bool(config.get("suppress_rare_tags", False) and n < 20),
            "reason": "suppressed: insufficient validation support (<20)"
            if config.get("suppress_rare_tags", False) and n < 20
            else None,
            "support_population": config["selection_population"],
            "support_rule_version": "validation_min20_v1",
            "reenablement": "recompute at a new frozen validation/model version; no live automatic toggle",
        }
        for tag, n in zip(data["labels"]["subject_tags"], positives, strict=True)
    ]
