"""Persistent pinned CPU worker. No database, encoder, fitting or threshold tuning."""

import json
import sys

from app.core import taxonomy
from app.ml.inference.output02_03_assets import selection, verify, version
from app.schemas.output02_03 import (
    AuxiliaryInput,
    CommercialPrediction,
    LanguagePrediction,
    valid_vector,
)


def load(output, path):
    verify(output, path)
    if output == "03":
        from experiments.output_03.brandbridge_output03.inference import load_bundle

        return load_bundle(path)
    from experiments.output_02.brandbridge_output02.artifacts import load_bundle

    return load_bundle(path)


def base_row(output, model, raw, index):
    return {
        "content_item_id": raw.get("content_item_id")
        if isinstance(raw, dict) and isinstance(raw.get("content_item_id"), str)
        else None,
        "input_index": raw.get("input_index", index)
        if isinstance(raw, dict)
        and type(raw.get("input_index", index)) is int
        and raw.get("input_index", index) >= 0
        else index,
        "model_version": version(output),
        "taxonomy_version": "v1.0",
        "preprocessing_version": "output01_preprocess_v1"
        if output == "02"
        else model.config["preprocessing_version"],
        "output_schema_version": "output" + output + "_shadow_v1",
    }


def predict_commercial(model, inputs):
    import hashlib

    import numpy as np
    from experiments.output_02.brandbridge_output02.features import prepare_record, scalar_features
    from experiments.output_02.brandbridge_output02.inference import predict as commercial_predict
    from experiments.output_02.brandbridge_output02.rules import evaluate

    bundle, asset = model
    results = [None] * len(inputs)
    prepared = []
    vectors = {}
    bases = {}
    for index, raw in enumerate(inputs):
        base = base_row("02", model, raw, index)
        bases[str(index)] = base
        try:
            parsed = AuxiliaryInput.model_validate(raw)
            row = {
                "post_id": str(index),
                "creator_id": "shadow",
                "caption": parsed.caption,
                "hashtags": parsed.stored_hashtags,
                "split": "shadow",
            }
            pre = prepare_record(row, asset)
            rule = evaluate(pre, parsed.platform_paid_partnership, bundle["config"])
            code = None
            if rule.class_id is None:
                if not valid_vector(parsed.embedding):
                    code = "missing_or_invalid_embedding"
                elif (
                    hashlib.sha256(pre["model_text"].encode()).hexdigest()
                    != parsed.embedding_model_text_hash
                ):
                    code = "embedding_input_mismatch"
            if code:
                results[index] = CommercialPrediction(
                    **base, status="failed", error_code=code
                ).model_dump(mode="json")
                continue
            tab, flags = scalar_features(pre, bundle["config"])
            rule.evidence["flags"] = {k: v for k, v in flags.items() if v}
            row.update(_pre=pre, _tabular=tab, _rule=rule)
            vectors[str(index)] = parsed.embedding
            prepared.append(row)
        except Exception:  # noqa: BLE001 -- row boundary isolates malformed data.
            results[index] = CommercialPrediction(
                **base, status="failed", error_code="invalid_input_or_inference_failed"
            ).model_dump(mode="json")

    class Vectors:
        def lookup(self, row):
            return np.asarray(vectors[row["post_id"]], dtype=np.float32)

    try:
        predictions = commercial_predict(bundle, prepared, Vectors())
    except Exception:  # noqa: BLE001 -- retry individually without affecting siblings.
        predictions = []
        for row in prepared:
            try:
                predictions.extend(commercial_predict(bundle, [row], Vectors()))
            except Exception:  # noqa: BLE001 -- typed row failure.
                results[int(row["post_id"])] = CommercialPrediction(
                    **bases[row["post_id"]], status="failed", error_code="head_prediction_failed"
                ).model_dump(mode="json")
    for prediction in predictions:
        i = prediction["post_id"]
        decided = (
            "GATE_DEFAULT"
            if prediction["decision_reason"] == "gate_unclear_default"
            else prediction["label_source"]
        )
        evidence = dict(
            prediction["evidence"],
            raw_top_class=prediction["raw_top_class"],
            raw_top_probability=prediction["raw_top_probability"],
            decision_reason=prediction["decision_reason"],
            suppressed_non_organic=prediction["suppressed_non_organic"],
        )
        results[int(i)] = CommercialPrediction(
            **bases[i],
            status="gated" if decided == "GATE_DEFAULT" else "completed",
            commercial_intent=taxonomy.to_id("commercial_intent", prediction["commercial_intent"]),
            confidence_band=prediction["confidence_band"],
            score=prediction["raw_top_probability"],
            decided_by=decided,
            rule_name=prediction["rule_name"],
            organic_or_sponsored_candidate=prediction["organic_or_sponsored"],
            needs_review=prediction["needs_review"],
            evidence=evidence,
            probabilities={
                taxonomy.to_id("commercial_intent", k): v for k, v in prediction["ci_probs"].items()
            },
        ).model_dump(mode="json")
    return results


def predict(output, model, inputs):
    if output == "02":
        return predict_commercial(model, inputs)
    results = []
    for index, raw in enumerate(inputs):
        base = base_row(output, model, raw, index)
        try:
            parsed = AuxiliaryInput.model_validate(raw)
            row = {
                "post_id": str(index),
                "creator_id": "shadow",
                "caption": parsed.caption,
                "hashtags": parsed.stored_hashtags,
            }
            p = model.predict_batch([row])[0]
            group = taxonomy.to_id("language", p["language_group"])
            value = LanguagePrediction(
                **base,
                status="gated" if group == "unclear" else "completed",
                language_group=group,
                script=p["script"],
                iso_languages=p["iso_languages"],
                score=p["language_confidence"],
                label_source=p["label_source"],
                rule_name=p["rule_name"] or None,
                needs_review=p["needs_review"],
                evidence={
                    "script_shares": p["script_shares"],
                    "review_reason": p["review_reason"],
                    "iso_mapping_warning": p["iso_mapping_warning"],
                },
            )
        except Exception:  # noqa: BLE001 -- per-row inference failure, no caption logging.
            value = LanguagePrediction(
                **base, status="failed", error_code="invalid_input_or_inference_failed"
            )
        results.append(value.model_dump(mode="json"))
    return results


def main():
    output, path = sys.argv[1:3]
    try:
        model = load(output, path)
        print(
            json.dumps(
                {"ready": True, "model_version": version(output), "task": selection(output)["task"]}
            ),
            flush=True,
        )
        for line in sys.stdin:
            print(
                json.dumps(
                    predict(output, model, json.loads(line)), allow_nan=False, ensure_ascii=False
                ),
                flush=True,
            )
    except Exception:  # noqa: BLE001 -- no caption/credential data crosses the process boundary.
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
