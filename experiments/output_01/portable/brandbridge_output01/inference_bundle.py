"""Portable selected-head assets and explicitly staged pinned encoder references."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

from .embedding_cache import atomic_json, canonical, publish
from .embedding_runtime import MODEL_FILES, MODEL_ID, REVISION, WEIGHTS_SHA256
from .head_data import taxonomy_info
from .reader import digest, verify_package
from .val_io import copy_sealed, fingerprint, seal, separate_outputs, verified

HEAD_FILES = (
    "__init__.py",
    "schema.py",
    "reader.py",
    "embedding_cache.py",
    "head_data.py",
    "head_baselines.py",
    "head_hierarchy.py",
    "head_metrics.py",
    "head_mlp.py",
    "head_training.py",
    "head_predict.py",
    "head_cli.py",
)
FILES = (
    *HEAD_FILES,
    "preprocessing.py",
    "embedding_runtime.py",
    "val_io.py",
    "inference_schema.py",
    "inference_bundle.py",
    "inference_runtime.py",
    "inference_cli.py",
)
RUNTIME_PINS = {
    "torch": "2.6.0",
    "transformers": "4.48.3",
    "tokenizers": "0.21.0",
    "huggingface-hub": "0.28.1",
    "safetensors": "0.5.3",
    "numpy": "2.2.6",
    "pyarrow": "26.0.1",
    "regex": "2026.11.9",
    "PyYAML": "6.0.3",
    "psutil": "7.2.2",
    "scikit-learn": "1.6.1",
    "scipy": "1.15.3",
    "joblib": "1.4.2",
    "threadpoolctl": "3.6.0",
    "pydantic": "2.14.3",
}


def implementation_hashes():
    return {n: digest(Path(__file__).parent / n) for n in FILES}


def encoder_metadata(metadata):
    if (
        metadata.get("model_id") != MODEL_ID
        or metadata.get("encoder_revision") != REVISION
        or metadata.get("tokenizer_revision") != REVISION
        or set(metadata.get("files", {})) != set(MODEL_FILES)
        or metadata["files"]["model.safetensors"]["sha256"] != WEIGHTS_SHA256
    ):
        raise ValueError("encoder metadata differs from the frozen pinned identity")
    return metadata


def check_encoder(root, metadata):
    encoder_metadata(metadata)
    root = Path(root)
    for n, info in metadata["files"].items():
        if (
            Path(n).name != n
            or digest(root / n) != info["sha256"]
            or (root / n).stat().st_size != info["bytes"]
        ):
            raise ValueError("staged encoder/tokenizer checksum mismatch")


def package_bundle(selected, training_package, output_root):
    """Package selected weights/metadata only; no inference, Test, DB or download."""
    selected, training_package = Path(selected), Path(training_package)
    separate_outputs(output_root, output_root, [selected, training_package])
    verified(selected)
    training = verify_package(training_package)
    s = json.loads((selected / "selection_manifest.json").read_text())
    if (
        s["role"] != "selected_by_post_threshold_validation_point_score"
        or not s["winner"]["selectable"]
        or s["winner"]["failures"]
        or s["model_changed"]
        or s["thresholds_refitted"]
    ):
        raise ValueError("requires intact Validation-selected winner")
    source = s["validation_identity"]
    if (
        digest(training_package / "manifest.json")
        != s["source_binding"]["references"]["package_manifest_sha256"]
    ):
        raise ValueError("wrong frozen preprocessing/label package")
    for field, n in (
        ("taxonomy_sha256", "taxonomy.json"),
        ("preprocessing_sha256", "preprocessing.json"),
        ("annotation_contract_sha256", "label_availability.json"),
    ):
        if training["files"][n]["sha256"] != source[field]:
            raise ValueError("asset identity differs from selection")
    hashes = implementation_hashes()
    if s["source_binding"]["code_sha256"] != {n: hashes[n] for n in HEAD_FILES}:
        raise ValueError("original head implementation changed")
    with zipfile.ZipFile(selected / "inference_code.zip") as z:
        if set(z.namelist()) != {"brandbridge_output01/" + n for n in HEAD_FILES}:
            raise ValueError("selected head code allowlist mismatch")
        if any(
            hashlib.sha256(z.read("brandbridge_output01/" + n)).hexdigest() != hashes[n]
            for n in HEAD_FILES
        ):
            raise ValueError("selected head code checksum mismatch")
    with zipfile.ZipFile(training_package / "code_bundle.zip") as z:
        if (
            hashlib.sha256(z.read("brandbridge_output01/preprocessing.py")).hexdigest()
            != hashes["preprocessing.py"]
        ):
            raise ValueError("frozen preprocessing implementation changed")
    model = s["training_model_generation"]["model_filename"]
    if (
        Path(model).name != model
        or digest(selected / model) != s["identity"]["model_sha256"]
        or digest(selected / "thresholds.json") != s["identity"]["thresholds_sha256"]
    ):
        raise ValueError("selected weights/threshold mismatch")
    tax = json.loads((selected / "taxonomy.json").read_text())
    # Step 6 reserialized the same taxonomy with atomic_json. Its sealed file
    # hash differs from the original pretty-printed training asset. Both files
    # remain checksum-verified above; compare full JSON content, not formatting.
    training_tax = json.loads((training_package / "taxonomy.json").read_text())
    if canonical(tax) != canonical(training_tax):
        raise ValueError(
            "selected taxonomy content differs from frozen training taxonomy"
        )
    labels, parents = taxonomy_info(tax)
    job = source["encoder_cache_identity"]
    encoder_metadata(job["encoder"])
    expected = {
        "dimension": 384,
        "dtype": "float32",
        "pooling": "attention_mask_mean",
        "normalization": "l2",
        "max_length": 128,
    }
    if any(job["settings"].get(k) != v for k, v in expected.items()):
        raise ValueError("unsupported frozen embedding settings")
    if (
        job.get("implementation", {}).get("embedding_runtime.py")
        != hashes["embedding_runtime.py"]
    ):
        raise ValueError("frozen encoder implementation changed")
    thresholds = json.loads((selected / "thresholds.json").read_text())
    for h in ("subject_tags", "editorial_format"):
        t = np.asarray(thresholds[h], float)
        if (
            t.shape != (len(labels[h]),)
            or not np.isfinite(t).all()
            or np.any((t < 0.05) | (t > 0.95))
            or not np.allclose(t * 20, np.round(t * 20))
        ):
            raise ValueError("invalid frozen threshold asset")
    identity = {
        "selected_manifest_sha256": digest(selected / "manifest.json"),
        "source_taxonomy_sha256": source["taxonomy_sha256"],
        "selected_taxonomy_sha256": digest(selected / "taxonomy.json"),
        "taxonomy_semantic_sha256": fingerprint(tax),
        "preprocessing_sha256": source["preprocessing_sha256"],
        "runtime_code_sha256": hashes,
        "requirements": RUNTIME_PINS,
    }
    version = "output01_inference_v1_" + fingerprint(identity)[:24]
    destination = Path(output_root) / version
    if destination.exists():
        verified(destination)
        return destination
    destination.mkdir(parents=True, exist_ok=False)
    for src, name in (
        (selected / model, model),
        (selected / "thresholds.json", "thresholds.json"),
        (selected / "taxonomy.json", "taxonomy.json"),
        (selected / "config.json", "training_config.json"),
        (selected / "selection_manifest.json", "selection_manifest.json"),
        (training_package / "preprocessing.json", "preprocessing.json"),
        (training_package / "label_availability.json", "label_availability.json"),
    ):
        publish(src, destination / name)
    atomic_json(
        destination / "label_maps.json",
        {"labels": labels, "parents": {h: v.tolist() for h, v in parents.items()}},
    )
    atomic_json(
        destination / "encoder_reference.json",
        {
            "metadata": job["encoder"],
            "settings": expected,
            "explicit_encoder_root_required": True,
            "download_at_inference": False,
        },
    )
    descriptor = {
        "version": version,
        "schema_version": "output01_inference_rows_v1",
        "model_filename": model,
        "model_kind": s["source_binding"]["kind"],
        "model_version": s["selection_id"],
        "run_id": s["winner"]["run_id"],
        "taxonomy_version": tax["display_version"],
        "taxonomy_id": tax["taxonomy_id"],
        "preprocessing_version": "output01_preprocess_v1",
        "embedding_version": "frozen_e5_"
        + fingerprint({"encoder": job["encoder"], "settings": expected})[:24],
        "runtime_version": "output01_portable_" + fingerprint(hashes)[:24],
        "review_threshold": 0.5,
        "review_calibrated": False,
        "source_identity": identity,
        "requirements": RUNTIME_PINS,
        "model_parameters_changed": False,
        "thresholds_refitted": False,
    }
    atomic_json(destination / "bundle.json", descriptor)
    from .inference_schema import InputRecord, Output01Row

    atomic_json(destination / "input_schema.json", InputRecord.model_json_schema())
    atomic_json(destination / "output01_schema.json", Output01Row.model_json_schema())
    (destination / "requirements-runtime.lock.txt").write_text(
        "\n".join(k + "==" + v for k, v in RUNTIME_PINS.items()) + "\n"
    )
    with zipfile.ZipFile(
        destination / "runtime_code.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for n in FILES:
            z.write(Path(__file__).parent / n, "brandbridge_output01/" + n)
    seal(
        destination,
        {
            "kind": "portable_output01_inference_bundle",
            "version": version,
            "source_identity": identity,
        },
    )
    verified(destination)
    return destination


def validate_bundle(root):
    root = Path(root)
    verified(root)
    b = json.loads((root / "bundle.json").read_text())
    if b["source_identity"]["runtime_code_sha256"] != implementation_hashes():
        raise ValueError("inference runtime code mismatch")
    s = json.loads((root / "selection_manifest.json").read_text())
    if (
        digest(root / b["model_filename"]) != s["identity"]["model_sha256"]
        or digest(root / "thresholds.json") != s["identity"]["thresholds_sha256"]
    ):
        raise ValueError("frozen model/threshold identity mismatch")
    if sys.version_info[:2] not in ((3, 11), (3, 12)):
        raise ValueError("use pinned Python3.11/3.12")
    for n, v in b["requirements"].items():
        if importlib.metadata.version(n) != v:
            raise ValueError("runtime dependency mismatch: " + n)
    taxonomy = json.loads((root / "taxonomy.json").read_text())
    labels, parents = taxonomy_info(taxonomy)
    maps = json.loads((root / "label_maps.json").read_text())
    if maps != {
        "labels": labels,
        "parents": {h: v.tolist() for h, v in parents.items()},
    }:
        raise ValueError("label maps/ownership mismatch")
    ref = json.loads((root / "encoder_reference.json").read_text())
    encoder_metadata(ref["metadata"])
    return b, taxonomy, labels, parents, ref


def stage_encoder(bundle, output_root, *, source_root=None, allow_download=False):
    """Explicit staging only. Prediction/load_bundle never invokes this function."""
    separate_outputs(
        output_root,
        output_root,
        [bundle, *([source_root] if source_root is not None else [])],
    )
    verified(bundle)
    metadata = encoder_metadata(
        json.loads((Path(bundle) / "encoder_reference.json").read_text())["metadata"]
    )
    if source_root is None:
        if allow_download is not True:
            raise ValueError("explicit source_root or --allow-download required")
        from .embedding_runtime import download_pinned

        source_root, downloaded = download_pinned(
            Path(output_root) / "download_cache", allow_download=True
        )
        if downloaded["files"] != metadata["files"]:
            raise ValueError("download differs from frozen encoder metadata")
    elif allow_download:
        raise ValueError("choose offline source staging OR explicit download")
    check_encoder(source_root, metadata)
    destination = Path(output_root) / ("encoder_" + REVISION)
    if destination.exists():
        verified(destination)
        check_encoder(destination, metadata)
        return destination
    separate_outputs(destination, destination, [bundle, source_root])
    local = Path(output_root) / ("encoder_stage_" + fingerprint(metadata)[:24])
    local.mkdir(parents=True, exist_ok=False)
    for name in MODEL_FILES:
        publish(Path(source_root) / name, local / name)
    atomic_json(local / "encoder_reference.json", metadata)
    seal(local, {"kind": "pinned_frozen_encoder", "revision": REVISION})
    copy_sealed(local, destination)
    return destination
