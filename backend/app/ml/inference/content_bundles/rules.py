"""Kept rules of bundles v1.1 (ported from the experiment's phase5 rules, behaviour unchanged):
commercial intent (C1_disclosure) and language (L_other_indic). First match wins, in file order,
among the kept rules; a rule that fired decides the label (decided_by RULE)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import regex
import yaml

from app.ml.inference.content_bundles.features import script_shares

NO_RULE = ""


@dataclass(frozen=True)
class RuleSet:
    version: str
    sha256: str
    rules: tuple[dict[str, Any], ...]

    @property
    def names(self) -> list[str]:
        return [r["name"] for r in self.rules]

    def label_of(self, name: str) -> str:
        return next(r["label"] for r in self.rules if r["name"] == name)


def load_rules(path: Path) -> RuleSet:
    raw = Path(path).read_bytes()
    cfg = yaml.safe_load(raw)
    return RuleSet(cfg["version"], hashlib.sha256(raw).hexdigest(), tuple(cfg["rules"]))


def _any_pattern(texts: pd.Series, patterns: list[str]) -> np.ndarray:
    if not patterns:
        return np.zeros(len(texts), bool)
    compiled = [regex.compile(p) for p in patterns]
    return np.array([any(c.search(t) for c in compiled) for t in texts.fillna("")], bool)


def _any_count(frame: pd.DataFrame, columns: list[str]) -> np.ndarray:
    out = np.zeros(len(frame), bool)
    for c in columns:
        out |= frame[c].to_numpy(dtype=float) > 0
    return out


def commercial_fired(frame: pd.DataFrame, rules: RuleSet) -> pd.DataFrame:
    out = {}
    body = frame.body_clean
    tags = frame.hashtags_disclosure
    for r in rules.rules:
        hit = np.zeros(len(frame), bool)
        if r.get("hashtags"):
            wanted = set(r["hashtags"])
            hit |= np.array([any(h in wanted for h in (hs if hs is not None else [])) for hs in tags])
        hit |= _any_pattern(body, r.get("patterns", []))
        hit |= _any_count(frame, r.get("link_counts", []) + r.get("flags", []))
        for combo in r.get("combos", []):
            context = _any_count(frame, combo.get("link_counts", [])) | _any_pattern(
                body, combo.get("context_patterns", []))
            hit |= _any_pattern(body, combo["patterns"]) & context
        out[r["name"]] = hit
    return pd.DataFrame(out, index=frame.index)


def language_fired(texts: pd.Series, rules: RuleSet) -> pd.DataFrame:
    shares = np.array([script_shares(t) for t in texts.fillna("")]).reshape(len(texts), 3)
    dev, lat, oth = shares[:, 0], shares[:, 1], shares[:, 2]
    letters = np.array([bool(regex.search(r"\p{L}", t)) for t in texts.fillna("")], bool)
    out = {}
    for r in rules.rules:
        hit = np.ones(len(texts), bool)
        hit &= ~letters if r.get("no_letters") else letters
        if "min_other_indic" in r:
            hit &= oth >= r["min_other_indic"]
        if "min_devanagari" in r:
            hit &= dev >= r["min_devanagari"]
        if "max_devanagari" in r:
            hit &= dev < r["max_devanagari"]
        if "min_latin" in r:
            hit &= lat >= r["min_latin"]
        out[r["name"]] = hit
    return pd.DataFrame(out, index=texts.index)


def first_match(fired: pd.DataFrame, order: list[str], kept: set[str]) -> np.ndarray:
    names = np.full(len(fired), NO_RULE, dtype=object)
    for name in order:
        if name not in kept:
            continue
        free = names == NO_RULE
        names[free & fired[name].to_numpy()] = name
    return names


def override(model_scores: np.ndarray, names: np.ndarray, rules: RuleSet, labels: list[str]):
    """Rules decide where a kept rule fired (one-hot, RULE), the model elsewhere (MODEL)."""
    fired = names != NO_RULE
    out = np.asarray(model_scores, dtype=float).copy()
    idx = {lab: i for i, lab in enumerate(labels)}
    for i in np.flatnonzero(fired):
        out[i] = 0.0
        out[i, idx[rules.label_of(names[i])]] = 1.0
    return out, np.where(fired, "RULE", "MODEL")
