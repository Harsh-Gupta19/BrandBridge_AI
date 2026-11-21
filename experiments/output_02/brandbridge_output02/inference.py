"""Rule precedence and classifier decisions preserve genuine probabilities and uncertainty."""

from __future__ import annotations

import numpy as np

from .config import CLASSES
from .features import matrix, prepare_record, scalar_features
from .rules import evaluate


def combine(
    row: dict,
    prob: np.ndarray | None,
    thresholds: dict,
    config: dict,
    model_version: str,
) -> dict:
    rule = row["_rule"]
    raw_class = None
    raw_probability = None
    suppressed = False
    if rule.class_id is not None:
        label = rule.class_id
        band = "low" if label == 3 else "high"
        source = "RULE"
        reason = rule.rule_name
        review = rule.needs_review
        probabilities = {}
    else:
        p = np.asarray(prob, dtype=float)
        if (
            p.shape != (4,)
            or not np.isfinite(p).all()
            or np.any(p < 0)
            or not np.isclose(p.sum(), 1)
        ):
            raise ValueError("Invalid classifier probability distribution")
        top = int(p.argmax())
        raw_class = CLASSES[top]
        raw_probability = float(p[top])
        source = "MODEL"
        probabilities = dict(zip(CLASSES, p.tolist(), strict=True))
        label = 3
        band = "low"
        reason = "raw_top_organic"
        review = False
        if top != 3:
            policy = thresholds[CLASSES[top]]
            if p[top] >= policy["high"]["threshold"]:
                label = top
                band = "high"
                reason = "classifier_high"
            elif p[top] >= policy["medium"]["threshold"]:
                label = top
                band = "medium"
                reason = "classifier_medium"
                review = True
            else:
                reason = "suppressed_non_organic"
                suppressed = True
                review = True
    compatibility = (
        "ORGANIC"
        if label == 3
        else "SPONSORED"
        if label in (0, 1) and band == "high"
        else "UNKNOWN"
    )
    return {
        "post_id": row["post_id"],
        "creator_id": row["creator_id"],
        "split": row["split"],
        "gate_unclear": row["_pre"]["gate_unclear"],
        "rule_fired": rule.class_id is not None,
        "rule_name": rule.rule_name,
        "commercial_intent": CLASSES[label],
        "ci_probs": probabilities,
        "confidence_band": band,
        "needs_review": review,
        "organic_or_sponsored": compatibility,
        "evidence": rule.evidence,
        "label_source": source,
        "true_commercial_intent": CLASSES[row["_target"]]
        if row.get("_source") == "hand" and row.get("_target") is not None
        else None,
        "model_version": model_version,
        "embedding_version": config["embedding"]["revision"],
        "taxonomy_version": config["taxonomy_version"],
        "raw_top_class": raw_class,
        "raw_top_probability": raw_probability,
        "decision_reason": reason,
        "suppressed_non_organic": suppressed,
        "rule_matches": rule.matches,
        "label_provenance": row.get("_provenance", {}),
        "preprocessing_version": "output01_preprocess_v1",
        "rule_version": config["rule_version"],
        "threshold_version": config["threshold_version"],
        "identity_component_id": row.get("identity_component_id", row["creator_id"]),
        "language_group": row.get("language_group") or "unknown",
        "has_hashtags": bool(row["_pre"]["hashtags"]),
    }


def predict(bundle: dict, records: list[dict], cache=None) -> list[dict]:
    routed = [r for r in records if r["_rule"].class_id is None]
    probabilities = {}
    if routed:
        x = matrix(routed, bundle["variant"], cache)
        p = bundle["estimator"].predict_proba(x)
        if list(bundle["estimator"].classes_) != [0, 1, 2, 3]:
            raise ValueError("Estimator class-order mismatch")
        probabilities = {r["post_id"]: v for r, v in zip(routed, p, strict=True)}
    return [
        combine(
            r,
            probabilities.get(r["post_id"]),
            bundle["thresholds"],
            bundle["config"],
            bundle["model_version"],
        )
        for r in records
    ]


def prepare_inference(
    records: list[dict], asset: dict, config: dict, member: dict
) -> list[dict]:
    result = []
    seen = set()
    assignments = {r["creator_id"]: r for r in member.values()}
    for raw in records:
        row = dict(raw)
        if (
            not isinstance(row.get("post_id"), str)
            or not row.get("creator_id")
            or row["post_id"] in seen
        ):
            raise ValueError("Unique post and creator IDs required")
        seen.add(row["post_id"])
        known = member.get(row["post_id"])
        if known is None:
            known = assignments.get(row["creator_id"])
            if known is None:
                raise ValueError(
                    "New creator requires an explicit non-Test membership policy; no role is inferred"
                )
            known = dict(known, reason="")
        if row.get("split") and row["split"] not in (
            "inference",
            known["split"],
            "test",
            "external_unseen",
            "protected",
            "test_only",
        ):
            raise ValueError("Inference may not change the frozen creator split")
        if known["split"] == "test" or row.get("split", "") in (
            "test",
            "external_unseen",
            "protected",
            "test_only",
        ):
            raise ValueError("Held-out/external Test inference forbidden")
        if any(
            p
            for reason in (row.get("reason", ""), known.get("reason", ""))
            for p in reason.split(";")
            if p and p != "gate_unclear"
        ):
            raise ValueError("Quarantine/source exclusion forbids inference")
        if row["creator_id"] != known["creator_id"]:
            raise ValueError("Creator identity conflict")
        row.update(
            split=known["split"], identity_component_id=known["identity_component_id"]
        )
        pre = prepare_record(row, asset)
        tab, flags = scalar_features(pre, config)
        rule = evaluate(pre, row.get("platform_paid_partnership"), config)
        rule.evidence["flags"] = {k: v for k, v in flags.items() if v}
        row.update(
            _pre=pre,
            _tabular=tab,
            _rule=rule,
            _source="unknown",
            _target=None,
            _provenance={},
        )
        result.append(row)
    return result
