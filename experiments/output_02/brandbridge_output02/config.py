"""Versioned explicit configuration; no filesystem or database fallback."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

CLASSES = ("Brand-sponsored", "Affiliate / marketplace", "Self-promotion", "Organic")
EXPERIMENT = "output_02_method_01_RULES_CLASSIFIER"
VARIANTS = ("embedding", "tabular", "full")
MODELS = ("lr", "lightgbm")


def load_config(path: str | Path) -> dict[str, Any]:
    value = yaml.safe_load(Path(path).read_text())
    validate(value)
    return value


def validate(value: dict) -> None:
    if (
        value["experiment_id"] != EXPERIMENT
        or list(value["classes"].values()) != list(CLASSES)
        or list(value["classes"]) != ["0", "1", "2", "3"]
    ):
        raise ValueError("Exact Output02 experiment and four-class order required")
    if (
        len(value["features"]["counts"]) != 5
        or len(value["features"]["flags"]) != 7
        or value["features"]["dimensions"]
        != {"embedding": 384, "tabular": 13, "full": 397}
    ):
        raise ValueError("Required dimensions are 384/13/397")
    for pattern in value["patterns"].values():
        re.compile(pattern, re.IGNORECASE)
    t = value["thresholds"]
    if (
        not 0 <= t["precision_medium"] <= t["precision_high"] <= 1
        or t["unattainable"] != 1.01
        or t["minimum_predictions"] < 1
        or t["minimum_creators"] < 1
    ):
        raise ValueError("Invalid threshold policy")
    if (
        value["embedding"]["dimension"] != 384
        or value["embedding"]["max_length"] != 128
    ):
        raise ValueError("Output01 frozen encoder contract required")


def portable_config(config: dict) -> dict:
    result = copy.deepcopy(config)
    result["inputs"] = {}
    result["outputs"] = {}
    return result
