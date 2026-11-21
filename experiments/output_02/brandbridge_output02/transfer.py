"""Minimal manual Colab upload: Train/validation only, allowlisted code, no database."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
    atomic_npy,
)
from experiments.output_01.portable.brandbridge_output01.embeddings import identity_for
from experiments.output_01.portable.brandbridge_output01.reader import (
    digest,
    verify_package,
)
from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import seal

from .artifacts import code_bundle
from .cache import Cache
from .data import auxiliary, load_dataset, membership


def prepare_upload(config: dict, output: Path, repo: Path) -> Path:
    inp = config["inputs"]
    for key in (
        "training_package",
        "membership_csv",
        "hand_labels_csv",
        "train_cache",
        "validation_cache",
    ):
        value = inp.get(key)
        paths = value if isinstance(value, list) else [value]
        if not value or not all(path and Path(path).exists() for path in paths):
            raise ValueError("Upload requires actual input: " + key)
    if output.exists():
        raise ValueError("Upload ZIP exists; no overwrite")
    verify_package(inp["training_package"])
    members = membership(inp["membership_csv"])
    allowed = {
        i: r for i, r in members.items() if r["split"] in ("train", "validation")
    }
    rows, _, _ = load_dataset(config)
    needed = [
        r for r in rows if r["_train"] or (r["_eval"] and r["_rule"].class_id is None)
    ]
    cache = Cache({s: inp[s + "_cache"] for s in ("train", "validation")}, config)
    with tempfile.TemporaryDirectory(prefix="output02_upload_") as tmp:
        root = Path(tmp)
        package = root / "train_validation"
        package.mkdir()
        for split in ("train", "validation"):
            shutil.copyfile(
                Path(inp["training_package"]) / (split + ".parquet"),
                package / (split + ".parquet"),
            )
        seal(
            package,
            {
                "origin_output01_manifest_sha256": digest(
                    Path(inp["training_package"]) / "manifest.json"
                ),
                "partitions": ["train", "validation"],
            },
        )
        with (root / "membership.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(next(iter(allowed.values()))))
            writer.writeheader()
            writer.writerows(allowed.values())
        with (
            Path(inp["hand_labels_csv"]).open(newline="") as source,
            (root / "hand_labels.csv").open("w", newline="") as dest,
        ):
            reader = csv.DictReader(source)
            writer = csv.DictWriter(dest, fieldnames=reader.fieldnames)
            writer.writeheader()
            for row in reader:
                if row["post_id"] in allowed:
                    writer.writerow(row)
        resolved = copy.deepcopy(config)
        resolved["inputs"].update(
            training_package="train_validation",
            membership_csv="membership.csv",
            hand_labels_csv="hand_labels.csv",
            preprocessing_asset="code/experiments/output_01/configs/preprocessing_v1.json",
            weak_labels_file=None,
            weak_labels_sheet=None,
        )
        if inp.get("weak_labels_file"):
            rows = [
                r
                for i, r in auxiliary(
                    inp["weak_labels_file"], inp.get("weak_labels_sheet")
                ).items()
                if i in allowed
            ]
            fields = [
                "post_id",
                "commercial_intent_status",
                "commercial_intent_weak",
                "platform_paid_partnership",
                "weak_label_provenance",
            ]
            with (root / "auxiliary.csv").open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows({k: r.get(k) for k in fields} for r in rows)
            resolved["inputs"]["weak_labels_file"] = "auxiliary.csv"
        for split in ("train", "validation"):
            destination = root / "caches" / split
            destination.mkdir(parents=True)
            selected = [r for r in needed if r["split"] == split]
            index = [
                {
                    "post_id": r["post_id"],
                    "input_hash": hashlib.sha256(
                        r["_pre"]["model_text"].encode()
                    ).hexdigest(),
                    "split": split,
                    "embedding_index": j,
                    "status": "encoded_input",
                    "preprocessing_version": "output01_preprocess_v1",
                }
                for j, r in enumerate(selected)
            ]
            paths = inp[split + "_cache"]
            source = Path(paths[0] if isinstance(paths, list) else paths)
            template = json.loads((source / "job.json").read_text())
            job = identity_for(
                index, index, template["settings"], template["encoder"], split
            )
            array = (
                np.stack([cache.lookup(r) for r in selected])
                if selected
                else np.empty((0, 384), dtype=np.float32)
            )
            atomic_npy(destination / "embeddings.npy", array)
            atomic_json(destination / "job.json", job)
            (destination / "index.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in index)
            )
            files = {
                p.name: {"bytes": p.stat().st_size, "sha256": digest(p)}
                for p in destination.iterdir()
            }
            atomic_json(
                destination / "complete.json",
                {
                    "state": "complete",
                    "rows": len(selected),
                    "identity": job,
                    "files": files,
                },
            )
            resolved["inputs"][split + "_cache"] = "caches/" + split
        resolved["inputs"]["frozen_membership_sha256"] = inp.get(
            "frozen_membership_sha256"
        ) or digest(inp["membership_csv"])
        resolved["outputs"]["root"] = "outputs"
        (root / "config.yaml").write_text(json.dumps(resolved, indent=2) + "\n")
        shutil.copyfile(
            repo / "experiments/output_02/requirements.txt", root / "requirements.txt"
        )
        code_bundle(repo, root / "code.zip")
        seal(
            root,
            {
                "experiment": "output_02_method_01_RULES_CLASSIFIER",
                "no_test_data": True,
                "source_membership_sha256": digest(inp["membership_csv"]),
            },
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(root))
    output.with_suffix(output.suffix + ".sha256").write_text(digest(output) + "\n")
    return output
