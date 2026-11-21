"""Versioned language contracts and explicit experiment configuration."""

from __future__ import annotations

import copy
from pathlib import Path

import yaml

METHOD = "output_03_method_01_SCRIPT_CHAR_TFIDF_LR"
CLASSES = [
    "English",
    "Hinglish",
    "Hindi",
    "Other Indian languages & dialects",
    "Unclear",
]
DETAIL = {"english": 0, "hinglish": 1, "hindi": 2, "other": 3, "unclear": 4}
GROUP = {
    "english": 0,
    "hinglish": 1,
    "hindi": 2,
    "other_indian_languages_and_dialects": 3,
    "unclear": 4,
}
ISO = {
    "en": 0,
    "hi": 2,
    "hi-Latn": 1,
    **dict.fromkeys(
        [
            "bn",
            "te",
            "ta",
            "ml",
            "kn",
            "pa",
            "ur",
            "gu",
        ],
        3,
    ),
}
NUMERIC = [
    "Latin",
    "Devanagari",
    "other_indic",
    "hinglish_word_rate",
    "hinglish_word_count",
]
MIXING_NUMERIC = NUMERIC + [
    "devanagari_english_token_share",
    "devanagari_latin_sentence",
]


def numeric_names(config):
    return (
        MIXING_NUMERIC
        if config.get("feature_version") == "cross_script_v2"
        else NUMERIC
    )


ROOT = Path(__file__).resolve().parents[3]


def boolean(value, *, nullable=True):
    """Strict lexical booleans; notably 'false' is never truthy."""
    if value is None or value == "":
        if nullable:
            return None
        raise ValueError("Required boolean is missing")
    if isinstance(value, bool):
        return value
    if value in ("true", "TRUE", "yes", "YES", "1", 1):
        return True
    if value in ("false", "FALSE", "no", "NO", "0", 0):
        return False
    raise ValueError("Invalid boolean")


def load_config(path):
    c = yaml.safe_load(Path(path).read_text())
    if c["method"] != METHOD or c["classes"] != CLASSES:
        raise ValueError("Class/method contract mismatch")
    if c["C_candidates"] != [0.3, 1, 3] or c["majority_share"] != 0.60:
        raise ValueError("Supplied selection/script contract changed")
    if c["other_indic"] != sorted(c["other_indic"]) or set(c["other_indic"]) - set(
        c["script_ranges"]
    ):
        raise ValueError("Invalid script configuration")
    c["use_iso_labels"] = boolean(c["use_iso_labels"], nullable=False)
    for key in (
        "membership",
        "components",
        "preprocessing_asset",
        "workbook",
        "holder",
    ):
        c["inputs"][key] = str(Path(c["inputs"][key]).expanduser().resolve())
    return copy.deepcopy(c)
