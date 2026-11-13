"""Check archived bytes, cache alignment and saved classifier outputs; no training/Test."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    files = {}
    for path in ROOT.rglob("*"):
        if "__pycache__" in path.parts or path.name == "CHECKSUMS.sha256":
            continue
        if path.is_symlink() and not path.resolve().is_relative_to(ROOT):
            raise ValueError("External archive symlink: " + str(path))
        if path.is_file():
            files[str(path.relative_to(ROOT))] = path
    return files


def verify(skip_inventory=False):
    count = None
    if not skip_inventory:
        expected = dict(
            line.split("  ", 1)[::-1]
            for line in (ROOT / "CHECKSUMS.sha256").read_text().splitlines()
        )
        actual = inventory()
        if set(expected) != set(actual):
            raise ValueError("Archive file inventory differs")
        for name, path in actual.items():
            if sha(path) != expected[name]:
                raise ValueError("Checksum mismatch: " + name)
        count = len(actual)
    manifest = json.loads((ROOT / "archive_manifest.json").read_text())
    repo = ROOT / manifest["repository_copy"]
    sys.path.insert(0, str(repo / "backend"))
    import joblib
    import numpy as np
    import pandas as pd
    from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
        load_vectors,
    )
    from app.ml.training.category_classification.data_contract import verified_captions
    from threadpoolctl import threadpool_limits

    data, _, audit = verified_captions(
        repo / manifest["dataset_dir"],
        manifest["dataset_sha256"],
        manifest["split_sha256"],
    )
    cache = repo / manifest["embedding_cache"]
    vectors, mapping, cache_manifest = load_vectors(cache, data.post_id.tolist())
    assert len(vectors) == 33694 and set(mapping.split) == {"Train", "Development"}
    assert mapping.split.tolist() == data.split.tolist()
    models = {}
    with threadpool_limits(limits=1):
        for name, relative in manifest["runs"].items():
            run = repo / relative
            recorded = json.loads((run / "manifest.json").read_text())
            assert recorded["status"] == "complete"
            for filename, checksum in recorded["artifacts"].items():
                assert sha(run / filename) == checksum, filename
            bundle = json.loads((run / "inference_bundle_manifest.json").read_text())
            assert sha(run / bundle["classifier_path"]) == bundle["classifier_sha256"]
            classifier = joblib.load(run / bundle["classifier_path"])
            labels = json.loads((run / bundle["label_map_path"]).read_text())
            assert labels == list(classifier.classes_) == audit["category_vocabulary"]
            assert bundle["encoder_config"]["revision"] == manifest["encoder_revision"]
            assert (repo / bundle["encoder_config"]["model_cache_dir"]).is_dir()
            predictions = pd.read_parquet(run / "predictions.parquet")
            assert set(predictions.post_id) == set(
                data.loc[data.split.eq("Development"), "post_id"]
            )
            values, _, _ = load_vectors(cache, predictions.post_id.tolist())
            batch = 128
            predicted = np.concatenate(
                [
                    classifier.predict(values[i : i + batch])
                    for i in range(0, len(values), batch)
                ]
            )
            proba = np.concatenate(
                [
                    classifier.predict_proba(values[i : i + batch])
                    for i in range(0, len(values), batch)
                ]
            )
            assert np.array_equal(predicted, predictions.predicted_category.to_numpy())
            np.testing.assert_allclose(
                proba,
                predictions[["probability__" + label for label in labels]].to_numpy(),
                rtol=1e-5,
                atol=1e-6,
            )
            models[name] = {
                "saved_development_outputs_match": True,
                "posts_checked": len(predictions),
                "artifact_files_verified": len(recorded["artifacts"]),
            }
    return {
        "status": "passed",
        "archive_files_verified": count,
        "dataset_raw_hash_verified": True,
        "split_raw_hash_verified": True,
        "eligible_posts": len(data),
        "cache_key": cache_manifest["cache_key"],
        "cache_chunks": len(cache_manifest["chunks"]),
        "cache_finite_float32_unit_vectors_verified": True,
        "models": models,
        "training": False,
        "test_access": False,
        "database_access": False,
        "scope": "Byte/copy/cache alignment and saved-output reload integrity; no new performance evaluation or statistical-validity claim",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-check",
        action="store_true",
        help="Builder only: verify payload before final checksum inventory exists",
    )
    args = parser.parse_args()
    print(json.dumps(verify(args.build_check), indent=2))
