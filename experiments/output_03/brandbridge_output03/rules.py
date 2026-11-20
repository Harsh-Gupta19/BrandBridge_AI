"""Requested language routing and explicitly provisional ISO compatibility."""

import numpy as np

ISO_SCRIPT = {
    "Bengali": "bn",
    "Gurmukhi": "pa",
    "Gujarati": "gu",
    "Odia": "or",
    "Tamil": "ta",
    "Telugu": "te",
    "Kannada": "kn",
    "Malayalam": "ml",
    "Arabic": "ur",
}


def route(row):
    if row["gate_unclear"]:
        return 4, "gate_unclear", []
    if row["script"] == "None":
        return 4, "no_letters", []
    if row["script"] == "Other Indic":
        return 3, "other_indic_script", []
    if row["script"] == "Devanagari":
        allowed = [2, 3] if row.get("routing_version") == "legacy_v1" else [1, 2, 3]
        return None, "", allowed
    return None, "", [0, 1, 2, 3]


def constrain(probabilities, allowed):
    raw = np.asarray(probabilities, dtype=float)
    if raw.shape != (4,) or not np.isfinite(raw).all() or (raw < 0).any():
        raise ValueError("Invalid four-class probabilities")
    result = np.zeros(4)
    result[allowed] = raw[allowed]
    total = result.sum()
    zero = total <= np.finfo(float).tiny
    if zero:
        result[allowed] = 1 / len(allowed)
    else:
        result /= total
    return result, bool(zero)


def iso_output(class_id, row):
    if class_id == 4:
        return [], "rule_unclear", False, ""
    if class_id in (0, 1, 2):
        return (
            {0: ["en"], 1: ["hi", "en"], 2: ["hi"]}[class_id],
            "product_group_compatibility",
            False,
            (
                "Hinglish mapping is a product convention, not proof of both languages"
                if class_id == 1
                else ""
            ),
        )
    if row["dominant_other_script_tie"]:
        return (
            ["und"],
            "unresolved_script_tie",
            True,
            "Tied scripts; language unresolved; und is not ISO-639-1",
        )
    script = row["dominant_other_script"]
    if row["script"] == "Other Indic" and script in ISO_SCRIPT:
        return (
            [ISO_SCRIPT[script]],
            "provisional_script_compatibility",
            True,
            (
                "Arabic script does not prove Urdu"
                if script == "Arabic"
                else "Script does not verify language or campaign eligibility"
            ),
        )
    return (
        ["und"],
        "unresolved_dialect_or_script",
        True,
        "Language undetermined; und is not ISO-639-1",
    )
