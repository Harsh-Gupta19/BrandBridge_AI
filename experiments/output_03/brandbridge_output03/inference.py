"""Portable offline batch inference; no database, encoder or network needed."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np

from experiments.output_01.portable.brandbridge_output01.val_io import verified

from .config import CLASSES
from .rules import constrain, iso_output, route
from .schema import CaptionInput, LanguageOutput
from .text import prepare_record


def predict_prepared(rows, features, model, config, version):
    routed = [i for i, r in enumerate(rows) if route(r)[0] is None]
    raw_probs = (
        model.predict_proba(features.transform([rows[i] for i in routed]))
        if routed
        else np.empty((0, 4))
    )
    if list(model.classes_) != [0, 1, 2, 3]:
        raise ValueError("Model class order must be 0..3")
    by_index = dict(zip(routed, raw_probs, strict=True))
    result = []
    for i, r in enumerate(rows):
        class_id, rule_name, allowed = route(r)
        probs, raw, zero = {}, {}, False
        if class_id is None:
            p, zero = constrain(by_index[i], allowed)
            class_id = int(np.argmax(p))
            probs = dict(zip(CLASSES[:4], p.tolist(), strict=True))
            raw = dict(zip(CLASSES[:4], by_index[i].tolist(), strict=True))
        confidence = max(probs.values()) if probs else None
        iso, mapping, provisional, warning = iso_output(class_id, r)
        reasons = []
        if class_id == 4:
            reasons.append("unclear_rule")
        if confidence is not None and confidence < config["review_threshold"]:
            reasons.append("model_confidence_below_0.60_uncalibrated")
        if zero:
            reasons.append("zero_allowed_probability_uniform_fallback")
        if r["unrecognised_letter_count"]:
            reasons.append("unsupported_script_evidence")
        if r["dominant_other_script_tie"] or r["script"] == "Mixed":
            reasons.append("ambiguous_script_evidence")
        if provisional:
            reasons.append("provisional_iso_mapping")
        row = {
            k: r.get(k)
            for k in [
                "post_id",
                "creator_id",
                "split",
                "raw_caption",
                "lang_text",
                "script",
                "script_shares",
                "dominant_other_script",
                "dominant_other_script_tie",
                "hinglish_word_rate",
                "hinglish_word_count",
                "devanagari_english_token_share",
                "devanagari_latin_sentence",
                "routing_version",
                "unrecognised_letter_count",
                "unrecognised_letter_share",
                "label_provenance",
                "identity_component_id",
            ]
        }
        row.update(
            language_group=CLASSES[class_id],
            language_probs=probs,
            raw_language_probs=raw,
            language_confidence=confidence,
            needs_review=bool(reasons),
            iso_languages=iso,
            label_source="RULE" if rule_name else "MODEL",
            rule_name=rule_name,
            true_language_group=CLASSES[r["target"]]
            if r.get("target") is not None
            else None,
            true_language_detail=r.get("language_detail"),
            primary_eligible=r.get("primary", False),
            model_version=version,
            taxonomy_version="v1.0",
            preprocessing_version=config["preprocessing_version"],
            script_rule_version=config["script_rule_version"],
            iso_mapping_version=config["iso_mapping_version"],
            iso_mapping_source=mapping,
            iso_mapping_provisional=provisional,
            iso_mapping_warning=warning,
            review_reason=";".join(reasons),
            model_confidence_review=confidence is not None
            and confidence < config["review_threshold"],
            iso_mapping_review=provisional,
            zero_allowed_probability=zero,
        )
        result.append(row)
    return result


class LanguagePredictor:
    def __init__(self, bundle):
        bundle = Path(bundle)
        verified(bundle)
        self.config = json.loads((bundle / "config.json").read_text())
        self.asset = json.loads((bundle / "preprocessing.json").read_text())
        # Joblib is trusted-code serialization: only load locally produced/verified bundles.
        saved = joblib.load(bundle / "model.joblib")
        self.features, self.model = saved["features"], saved["model"]
        self.version = saved["model_version"]

    def predict_batch(self, records: list[dict]) -> list[LanguageOutput]:
        seen = set()
        prepared = []
        for row in records:
            CaptionInput.model_validate(row)
            if (
                not isinstance(row.get("post_id"), str)
                or not row["post_id"]
                or row["post_id"] in seen
                or not row.get("creator_id")
            ):
                raise ValueError("Unique string post IDs and creator IDs required")
            seen.add(row["post_id"])
            prepared.append(prepare_record(row, self.config, self.asset))
        return predict_prepared(
            prepared, self.features, self.model, self.config, self.version
        )


def load_bundle(path):
    return LanguagePredictor(path)
