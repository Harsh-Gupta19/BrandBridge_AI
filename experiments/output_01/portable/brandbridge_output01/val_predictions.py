"""Persist/recover final validation probabilities without fitting or encoder access."""

from __future__ import annotations

import importlib.metadata
import json
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import regex

from .embedding_cache import atomic_json
from .head_data import load_split, taxonomy_info
from .head_hierarchy import constrain, predictions
from .reader import digest, verify_package
from .schema import HEADS
from .val_io import committed_run, copy_sealed, event, fingerprint, seal, verified


def _recover_validation(run, package, validation_cache, local_root, output_root):
    """One explicit migration for Step5 runs lacking saved row-level predictions."""
    run = Path(run)
    meta, artifacts = committed_run(run)
    binding = meta["binding"]
    for name, expected_hash in binding.get("code_sha256", {}).items():
        path = Path(__file__).parent / name
        if (
            Path(name).name != name
            or not path.is_file()
            or digest(path) != expected_hash
        ):
            raise ValueError(
                "CPU recovery requires original head implementation; not a silent code migration"
            )
    for distribution, expected in binding.get("versions", {}).items():
        if importlib.metadata.version(distribution) != expected:
            raise ValueError(
                "CPU recovery library version differs from the saved head environment: "
                + distribution
            )
    manifest = verify_package(package)
    refs = binding["references"]
    if (
        digest(Path(package) / "manifest.json") != refs["package_manifest_sha256"]
        or manifest["files"]["validation.parquet"]["sha256"]
        != refs["validation"]["label_parquet_sha256"]
    ):
        raise ValueError("annotation/population source differs from saved training run")
    required = (
        "membership_train_validation.csv",
        "taxonomy.json",
        "label_availability.json",
        "preprocessing.json",
    )
    hashes = {name: manifest["files"][name]["sha256"] for name in required}
    tax = json.loads((Path(package) / "taxonomy.json").read_text())
    data = load_split(package, validation_cache, "validation", tax)
    if data["reference"] != refs["validation"]:
        raise ValueError("validation cache/source identity differs from saved run")
    kind = binding["kind"]
    model_name = "lr_bundle.joblib" if kind == "lr" else "mlp_bundle.pt"
    for name in (model_name, "selection.json", "thresholds.json"):
        if name not in artifacts:
            raise ValueError("completed run lacks final model/selection/thresholds")
    source = {
        "run_id": run.name,
        "kind": kind,
        "model_sha256": digest(artifacts[model_name]),
        "historical_selection_sha256": digest(artifacts["selection.json"]),
        "thresholds_sha256": digest(artifacts["thresholds.json"]),
        "references": refs,
        "encoder_cache_identity": json.loads(
            (Path(validation_cache) / "job.json").read_text()
        ),
        "annotation_contract_sha256": hashes["label_availability.json"],
        "preprocessing_sha256": hashes["preprocessing.json"],
        "split_membership_sha256": hashes["membership_train_validation.csv"],
        "taxonomy_sha256": hashes["taxonomy.json"],
        "generation_origin": "CPU_regenerated_from_saved_final_heads_no_refitting",
        "inference_implementation": {
            name: digest(Path(__file__).parent / name)
            for name in (
                "head_hierarchy.py",
                "head_predict.py",
                "head_mlp.py",
                "val_predictions.py",
            )
        },
    }
    ident = fingerprint(source)
    destination = Path(output_root) / "predictions" / (run.name + "_" + ident[:12])
    if destination.exists():
        verified(destination)
        return destination
    local = Path(local_root) / ("predictions_" + ident)
    local.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    try:
        # Heavy fitting/encoder code is never used; only final saved heads are loaded.
        if kind == "lr":
            import joblib

            from .head_baselines import baseline_probabilities

            bundle = joblib.load(artifacts[model_name])
            raw = baseline_probabilities(bundle, data["x"])
            logits = False
        elif kind == "mlp":
            import torch

            from .head_mlp import MultiTaskMLP, mlp_logits

            torch.set_num_threads(min(4, max(1, torch.get_num_threads())))
            bundle = torch.load(
                artifacts[model_name], map_location="cpu", weights_only=True
            )
            model = (
                MultiTaskMLP({h: len(data["labels"][h]) for h in HEADS}).float().eval()
            )
            model.load_state_dict(bundle["state_dict"])
            raw = mlp_logits(model, data["x"], "cpu")
            logits = True
        else:
            raise ValueError("only LR or MLP final heads supported")
        if bundle["labels"] != data["labels"]:
            raise ValueError("bundle taxonomy output order mismatch")
        thresholds = json.loads(artifacts["thresholds.json"].read_text())
        if thresholds != bundle["thresholds"]:
            raise ValueError("weights/threshold artifact mismatch")
        available = {h: bool(bundle["status"][h]["available"]) for h in HEADS}
        probabilities = constrain(
            raw, data["labels"], data["parents"], available, logits=logits
        )
        oracle = constrain(
            raw,
            data["labels"],
            data["parents"],
            available,
            logits=logits,
            oracle_parent=data["y"]["category"],
        )
        extra = pq.read_table(
            Path(package) / "validation.parquet",
            columns=["post_id", "raw_caption", "hashtags", "language_group"],
        ).to_pylist()
        extra = {r["post_id"]: r for r in extra}
        persist_predictions(
            local,
            data,
            probabilities,
            oracle,
            thresholds,
            available,
            source,
            extra,
            tax,
        )
        atomic_json(
            local / "historical_selection.json",
            json.loads(artifacts["selection.json"].read_text()),
        )
        atomic_json(local / "run_binding.json", binding)
        atomic_json(
            local / "model_source.json",
            {
                "run_directory": str(run.resolve()),
                "generation_manifest_sha256": digest(
                    run / json.loads((run / "latest.json").read_text())["manifest"]
                ),
                "model_filename": model_name,
                "model_sha256": source["model_sha256"],
                "source_artifacts": {
                    k: str(v.resolve())
                    for k, v in artifacts.items()
                    if k
                    in (
                        model_name,
                        "thresholds.json",
                        "taxonomy.json",
                        "run_binding.json",
                    )
                },
                "inference_seconds": time.perf_counter() - started,
                "device": "cpu",
                "original_unsaved_GPU_probabilities_not_claimed_bitwise_identical": True,
            },
        )
        seal(
            local,
            {
                "kind": "validation_predictions",
                "contract": source,
                "rows": len(data["rows"]),
            },
        )
        copy_sealed(local, destination)
        event(
            output_root,
            "predictions_completed",
            {
                "run_id": run.name,
                "directory": str(destination),
                "manifest_sha256": digest(destination / "manifest.json"),
            },
        )
        return destination
    except Exception as exc:
        event(
            output_root,
            "predictions_failed",
            {
                "run_id": run.name,
                "exception": type(exc).__name__,
                "message": str(exc)
                if isinstance(exc, ValueError)
                else "recovery failed; source artifact remains unchanged",
            },
        )
        exc._validation_event_recorded = True
        raise


def persist_predictions(
    root, data, p, oracle, thresholds, available, source, extra, taxonomy
):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    predicted = predictions(p, thresholds, data["labels"])
    rows = []
    for i, row in enumerate(data["rows"]):
        meta = extra[row["post_id"]]
        words = len(
            regex.findall(r"[\p{L}\p{N}][\p{L}\p{M}\p{N}_]*", meta["raw_caption"] or "")
        )
        record = {
            k: row[k]
            for k in (
                "post_id",
                "creator_id",
                "identity_component_id",
                "split",
                "input_hash",
            )
        }
        record.update(
            language=meta["language_group"]
            if meta["language_group"] is not None
            else "unknown",
            original_hashtags_present=bool(meta["hashtags"]),
            word_bucket="<=5" if words <= 5 else "6-20" if words <= 20 else ">20",
            raw_word_count=words,
        )
        for h in HEADS:
            record[h + "_truth"] = (
                data["y"][h][i].tolist()
                if h in ("subject_tags", "editorial_format")
                else int(data["y"][h][i])
            )
            record[h + "_probabilities"] = np.asarray(p[h][i], float).tolist()
            record[h + "_oracle_probabilities"] = np.asarray(
                oracle[h][i], float
            ).tolist()
            record[h + "_prediction"] = (
                predicted[h][i].tolist()
                if h in ("subject_tags", "editorial_format")
                else int(predicted[h][i])
            )
            record[h + "_observed_mask"] = data["mask"][h][i].tolist()
            for flag in ("eligible", "human", "weak", "cleaner"):
                record[h + "_" + flag] = bool(data[flag][h][i])
        record["category_confidence"] = (
            float(max(p["category"][i])) if available["category"] else None
        )
        record["needs_review_uncalibrated"] = (
            record["category_confidence"] is None
            or record["category_confidence"] < 0.50
        )
        rows.append(record)
    pq.write_table(
        pa.Table.from_pylist(rows), root / "predictions_val.parquet", compression="zstd"
    )
    atomic_json(
        root / "contract.json",
        {
            "version": "output01_validation_predictions_v1",
            "labels": data["labels"],
            "parents": {h: v.tolist() for h, v in data["parents"].items()},
            "thresholds": thresholds,
            "available": available,
            "source": source,
            "rows": len(rows),
            "caption_exported": False,
            "review_threshold": 0.50,
            "review_calibrated": False,
            "breakdown_definition": {
                "original_hashtags": "all merged caption/stored hashtags before reach/disclosure filtering; presence unaffected by dedup",
                "word_count": "Unicode letter/number tokens from original raw caption; includes hashtag words; no model-text truncation",
                "language": "supplied source only; null represented as unknown",
            },
        },
    )
    atomic_json(root / "taxonomy.json", taxonomy)


def read_predictions(path):
    root = Path(path)
    manifest = verified(root)
    contract = json.loads((root / "contract.json").read_text())
    rows = pq.read_table(root / "predictions_val.parquet").to_pylist()
    expected_labels, expected_parents = taxonomy_info(
        json.loads((root / "taxonomy.json").read_text())
    )
    if (
        contract["labels"] != expected_labels
        or contract["parents"] != {h: v.tolist() for h, v in expected_parents.items()}
        or set(contract["available"]) != set(HEADS)
    ):
        raise ValueError("incomplete/changed fixed taxonomy or ownership")
    for h in ("subject_tags", "editorial_format"):
        thresholds = np.asarray(contract["thresholds"][h], float)
        if (
            thresholds.shape != (len(expected_labels[h]),)
            or not np.isfinite(thresholds).all()
            or np.any((thresholds < 0.05) | (thresholds > 0.95))
            or not np.allclose(thresholds * 20, np.round(thresholds * 20))
        ):
            raise ValueError(
                "thresholds differ from the frozen Validation grid contract"
            )
    if any(
        not isinstance(r.get(k), str) or not r[k]
        for r in rows
        for k in ("post_id", "creator_id", "identity_component_id")
    ):
        raise ValueError("unknown creator/component IDs require quarantine")
    if (
        len(rows) != contract["rows"]
        or len({r["post_id"] for r in rows}) != len(rows)
        or any(r["split"] != "validation" for r in rows)
    ):
        raise ValueError("prediction rows incomplete/duplicated/not Validation")
    n = len(rows)
    expected_source = contract["source"].get("references", {}).get("validation", {})
    if expected_source.get("rows") != n or expected_source.get(
        "input_order_sha256"
    ) != fingerprint([(r["post_id"], r["input_hash"]) for r in rows]):
        raise ValueError(
            "prediction rows/order do not cover the frozen Validation population"
        )
    data = {
        "rows": rows,
        "split": "validation",
        "labels": contract["labels"],
        "parents": {h: np.array(v) for h, v in contract["parents"].items()},
        "y": {},
        "mask": {},
        "eligible": {},
        "human": {},
        "weak": {},
        "cleaner": {},
    }
    p = {}
    oracle = {}
    pred = {}
    for h in HEADS:
        k = len(data["labels"][h])
        multi = h in ("subject_tags", "editorial_format")
        data["y"][h] = np.asarray(
            [r[h + "_truth"] for r in rows], dtype=np.float64 if multi else np.int64
        )
        data["mask"][h] = np.asarray(
            [r[h + "_observed_mask"] for r in rows], bool
        ).reshape(n, k)
        for flag in ("eligible", "human", "weak", "cleaner"):
            data[flag][h] = np.asarray([r[h + "_" + flag] for r in rows], bool)
        p[h] = np.asarray([r[h + "_probabilities"] for r in rows], float).reshape(n, k)
        oracle[h] = np.asarray(
            [r[h + "_oracle_probabilities"] for r in rows], float
        ).reshape(n, k)
        pred[h] = np.asarray(
            [r[h + "_prediction"] for r in rows], dtype=bool if multi else int
        )
        if not np.isfinite(p[h]).all() or np.any((p[h] < 0) | (p[h] > 1)):
            raise ValueError("invalid saved probabilities")
        if multi:
            if (
                not np.isfinite(data["y"][h]).all()
                or not np.isin(data["y"][h], [0, 1]).all()
                or np.any(
                    (data["y"][h] > 0) & ~data["mask"][h] & data["eligible"][h][:, None]
                )
            ):
                raise ValueError("invalid/unknown multilabel observation targets")
        elif np.any(data["eligible"][h] & ((data["y"][h] < 0) | (data["y"][h] >= k))):
            raise ValueError("eligible single-label target is missing or invalid")
    expected = predictions(p, contract["thresholds"], data["labels"])
    if any(not np.array_equal(pred[h], expected[h]) for h in HEADS):
        raise ValueError("saved outputs do not match fixed thresholds/cap")
    return data, p, oracle, pred, contract, manifest


def recover_validation(run, package, validation_cache, local_root, output_root):
    from .val_io import separate_outputs

    separate_outputs(local_root, output_root, [run, package, validation_cache])
    try:
        return _recover_validation(
            run, package, validation_cache, local_root, output_root
        )
    except Exception as exc:
        if not getattr(exc, "_validation_event_recorded", False):
            event(
                output_root,
                "predictions_failed",
                {
                    "run_id": Path(run).name,
                    "exception": type(exc).__name__,
                    "message": str(exc)
                    if isinstance(exc, ValueError)
                    else "source/recovery preflight failed",
                },
            )
        raise
