"""Result schema v2: one PostResult of bundles v1.1 -> the stored rows of OUTPUT01,
COMMERCIAL_INTENT and LANGUAGE (content_item_predictions; no migration needed).

Every field a reader uses today keeps its name and type (summary builder: label, sublabel,
result.subject_tags, result.editorial_formats, result.intent, result.sponsored_candidate; review
export and storage checks: the same). New: per-dimension abstain, component and calibrated
scores. Kept although nothing reads them yet: commercial `probabilities`, language
`script_shares` and `iso_codes`.

- OUTPUT01: category from C1 via S2 (component C1); label_score = the calibrated marginal.
  An abstained label is stored with `abstain: true` (the label is kept). Gated captions (no
  letters after cleanup) are status GATED, label `unclear`, decided by the gate rule.
- COMMERCIAL_INTENT: points at the OUTPUT01 row of the same post (the caller sets
  dependency_prediction_id). sponsored_candidate and confidence_band follow Output02's meaning:
  band high = a rule decided or the calibrated confidence >= τ; medium = 0.60 <= confidence < τ;
  low otherwise. SPONSORED = brand_sponsored or affiliate_marketplace at band high; ORGANIC =
  organic; UNKNOWN otherwise (self_promotion, or a lower band).
- LANGUAGE: sublabel = Output03's script label (Latin, Devanagari, Other Indic, Mixed, None) from
  Output03's own `lang_text` + `script_evidence` (frozen method_01 constants); `iso_codes` from
  Output03's `iso_output` for the decided language group.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.ml.inference.content_bundles.runtime import GATE_LABEL, PostResult

SCHEMA_VERSION = "content_bundle_result_v2"
MEDIUM_BAND = 0.60
SPONSORED_LABELS = ("brand_sponsored", "affiliate_marketplace")
LANGUAGE_CLASSES = ("english", "hinglish", "hindi", "other_indian_languages_and_dialects", "unclear")
# Output03's frozen script constants (experiments/output_03/configs/method_01.yaml).
SCRIPT_CONFIG = {
    "majority_share": 0.60,
    "script_ranges": {
        "Latin": [[65, 90], [97, 122], [192, 591]],
        "Devanagari": [[2304, 2431], [43232, 43263]],
        "Bengali": [[2432, 2559]], "Gurmukhi": [[2560, 2687]], "Gujarati": [[2688, 2815]],
        "Odia": [[2816, 2943]], "Tamil": [[2944, 3071]], "Telugu": [[3072, 3199]],
        "Kannada": [[3200, 3327]], "Malayalam": [[3328, 3455]],
        "Arabic": [[1536, 1791], [1872, 1919]],
    },
    "other_indic": ["Arabic", "Bengali", "Gujarati", "Gurmukhi", "Kannada", "Malayalam", "Odia",
                    "Tamil", "Telugu"],
}


@lru_cache(maxsize=1)
def _output03():
    from app.ml.inference.repository_path import ensure_experiments_importable

    ensure_experiments_importable()
    from experiments.output_03.brandbridge_output03 import rules, text

    return text, rules


def _scored(labels, scores) -> list[dict[str, Any]]:
    return [{"id": lab, "score": round(float(s), 6)} for lab, s in zip(labels, scores, strict=True)]


def output01(r: PostResult) -> dict[str, Any]:
    """PredictionIn fields for OUTPUT01 (without ids and input_hash)."""
    f = r.final
    if r.gate_unclear:
        return {"status": "GATED", "label": GATE_LABEL, "label_score": None, "sublabel": None,
                "decided_by": "RULE", "rule_name": "gate_unclear",
                "result": {"schema": SCHEMA_VERSION, "gate_reason": "no_letters_after_cleanup",
                           "truncated": r.preprocess["truncated"],
                           "original_token_count": r.preprocess["body_tokens"]}}
    cat, sub, intent = f["category"], f["subcategory"], f["intent"]
    flags = [f"{d}_abstain" for d in ("category", "subcategory", "intent") if f[d]["abstain"]]
    return {
        "status": "COMPLETED", "label": cat["label"], "label_score": cat["confidence"],
        "sublabel": sub["label"], "decided_by": "MODEL", "rule_name": None,
        "result": {
            "schema": SCHEMA_VERSION,
            "category_top3": cat["top3"],
            "category_abstain": cat["abstain"],
            "category_rule": "S2_subcategory_first",
            "subcategory_score": sub["confidence"],
            "subcategory_abstain": sub["abstain"],
            "subject_tags": _scored(f["subject_tags"]["labels"], f["subject_tags"]["scores"]),
            "editorial_formats": _scored(f["editorial_format"]["labels"], f["editorial_format"]["scores"])[:2],
            "intent": {"id": intent["label"], "score": intent["confidence"]},
            "intent_abstain": intent["abstain"],
            "components": {d: f[d]["component"] for d in ("category", "subcategory", "subject_tags",
                                                         "editorial_format", "intent")},
            "truncated": r.preprocess["truncated"],
            "original_token_count": r.preprocess["body_tokens"],
            "review_flags": flags,
        },
    }


def confidence_band(decided_by: str, confidence: float, tau: float) -> str:
    if decided_by == "RULE" or confidence >= tau:
        return "high"
    return "medium" if confidence >= MEDIUM_BAND else "low"


def sponsored_candidate(label: str, band: str) -> str:
    if label == "organic":
        return "ORGANIC"
    return "SPONSORED" if label in SPONSORED_LABELS and band == "high" else "UNKNOWN"


def commercial(r: PostResult, tau: float) -> dict[str, Any]:
    c = r.final["commercial_intent"]
    band = confidence_band(c["decided_by"], c["confidence"], tau)
    return {
        "status": "COMPLETED", "label": c["label"], "label_score": c["confidence"],
        "sublabel": None, "decided_by": c["decided_by"], "rule_name": c["rule_name"],
        "result": {
            "schema": SCHEMA_VERSION,
            "confidence_band": band,
            "sponsored_candidate": sponsored_candidate(c["label"], band),
            "needs_review": bool(c["abstain"] or band != "high"),
            "probabilities": {k: round(v, 6) for k, v in c["calibrated"].items()},
            "abstain": c["abstain"],
            "component": c["component"],
        },
    }


def language(r: PostResult, caption: str | None) -> dict[str, Any]:
    text_mod, rules_mod = _output03()
    lang = r.final["language"]
    evidence = text_mod.script_evidence(text_mod.lang_text(caption or ""), SCRIPT_CONFIG)
    class_id = LANGUAGE_CLASSES.index(lang["label"])
    iso, iso_source, provisional, iso_note = rules_mod.iso_output(class_id, evidence)
    reasons = []
    if lang["label"] == "unclear":
        reasons.append("unclear")
    if lang["abstain"]:
        reasons.append("abstain_below_tau")
    if evidence["unrecognised_letter_count"]:
        reasons.append("unsupported_script_evidence")
    if evidence["dominant_other_script_tie"] or evidence["script"] == "Mixed":
        reasons.append("ambiguous_script_evidence")
    if provisional:
        reasons.append("provisional_iso_mapping")
    return {
        "status": "COMPLETED", "label": lang["label"], "label_score": lang["confidence"],
        "sublabel": evidence["script"], "decided_by": lang["decided_by"],
        "rule_name": lang["rule_name"],
        "result": {
            "schema": SCHEMA_VERSION,
            "iso_codes": list(iso),
            "iso_mapping": {"source": iso_source, "provisional": bool(provisional), "note": iso_note},
            "label_source": lang["decided_by"],
            "script_shares": {k: round(float(v), 6) for k, v in evidence["script_shares"].items()},
            "dominant_other_script": evidence["dominant_other_script"],
            "review_reason": ";".join(reasons),
            "abstain": lang["abstain"],
            "component": lang["component"],
        },
    }
