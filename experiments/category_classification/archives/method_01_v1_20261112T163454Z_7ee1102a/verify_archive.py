"""Verify copied archive checksums and sampled reloads; no training or new evaluation."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent

def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def checksums():
    rows = (ROOT / "CHECKSUMS.sha256").read_text().splitlines()
    listed = set()
    for row in rows:
        expected, name = row.split("  ", 1)
        path = ROOT / name
        if not path.resolve().is_relative_to(ROOT.resolve()) or path.is_symlink():
            raise ValueError("Unsafe archive checksum path")
        if sha(path) != expected:
            raise ValueError("Archive checksum mismatch: " + name)
        listed.add(name)
    actual = {str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and p.name != "CHECKSUMS.sha256" and "__pycache__" not in p.parts}
    if listed != actual:
        raise ValueError("Checksum inventory differs from archive files")
    return len(listed)

def reload_check():
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(ROOT / "payload/reproduction/source/backend"))
    from app.ml.inference.category_classification import load_artifact, prediction_scores
    from app.ml.training.category_classification import text as custom_text
    from app.ml.training.category_classification.config import digest
    if not Path(custom_text.__file__).resolve().is_relative_to(ROOT):
        raise ValueError("Reload must use the archived custom preprocessing code")
    manifest = json.loads((ROOT / "archive_manifest.json").read_text())
    dataset = pd.read_parquet(ROOT / manifest["shared"]["dataset_path"], columns=["post_id", "creator_role", "split", "included"])
    if not dataset.creator_role.eq("pool").all():
        raise ValueError("Protected records detected in archive dataset")
    dev_ids = set(dataset.loc[dataset.included & dataset.split.eq("Development"), "post_id"])
    models = {}; reference_ids = None; reference_features = None
    for key, metadata in manifest["models"].items():
        artifact = load_artifact(ROOT / metadata["pipeline_path"])
        pipeline = artifact["pipeline"]
        if type(pipeline.named_steps["classifier"]).__name__ != metadata["classifier_class"]:
            raise ValueError("Unexpected classifier identity")
        labels = list(pipeline.classes_)
        if labels != manifest["taxonomy"]["labels"]:
            raise ValueError("Category ordering mismatch")
        if artifact["dataset_hash"] != manifest["fingerprints"]["dataset_sha256"] or artifact["split_hash"] != manifest["fingerprints"]["split_sha256"]:
            raise ValueError("Model/data fingerprint mismatch")
        saved = pd.read_parquet(ROOT / metadata["predictions_path"])
        if set(saved.post_id) != dev_ids or saved.post_id.duplicated().any():
            raise ValueError("Prediction membership differs from saved Development assignments")
        selected = saved.assign(_order=saved.post_id.map(lambda value: digest(["archive_integrity_v1", 42, str(value)]))).sort_values(["_order", "post_id"]).head(16)
        sample_ids = selected.post_id.tolist()
        if reference_ids is None:
            reference_ids = sample_ids
        elif reference_ids != sample_ids:
            raise ValueError("Model integrity checks must use identical deterministic posts")
        texts = selected.original_caption.tolist()
        predicted = pipeline.predict(texts)
        if not np.array_equal(predicted, selected.predicted_category):
            raise ValueError("Archived model predictions differ from original evidence")
        kind, scores = prediction_scores(pipeline, texts)
        if kind != metadata["score_type"]:
            raise ValueError("Wrong native output type")
        prefix = "probability" if kind == "probabilities" else "decision_score"
        columns = [f"{prefix}__{label}" for label in labels]
        if [c for c in saved if c.startswith(prefix + "__")] != columns:
            raise ValueError("Saved native score column order differs from classes_")
        np.testing.assert_allclose(scores, selected[columns].to_numpy(), rtol=1e-8, atol=1e-10)
        if key == "linear_svm" and any(c.startswith("probability__") for c in saved):
            raise ValueError("SVM margins must not be labelled probabilities")
        features = pipeline.named_steps["tfidf"].transformer_list
        if reference_features is None:
            reference_features = features
        else:
            for (left_name, left), (right_name, right) in zip(reference_features, features, strict=True):
                if left_name != right_name or left.vocabulary_ != right.vocabulary_:
                    raise ValueError("Fitted feature vocabularies differ")
                np.testing.assert_array_equal(left.idf_, right.idf_)
        models[key] = {"sample_count": len(selected), "sample_post_id_fingerprint": digest(sample_ids), "predictions_match": True, "native_scores_match": True, "class_order_verified": True, "score_type": kind}
    return {"status": "passed", "scope": "archive copy checks and deterministic 16-post reload integrity, not a model evaluation or statistical-validity audit", "archived_custom_code_used": True, "custom_module": str(Path(custom_text.__file__).relative_to(ROOT)), "models": models, "learned_vocabularies_and_IDF_identical": True, "database_access": False, "training": False, "test_evaluation": False}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reload-only", action="store_true", help="Used only while building an archive before checksum finalisation")
    args = parser.parse_args()
    count = None if args.reload_only else checksums()
    result = reload_check()
    result["archive_files_checksum_verified"] = count
    print(json.dumps(result, indent=2))
