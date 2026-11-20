"""Read-only Output02 bridge; reuse existing E5 vectors, never fit or encode here."""

import hashlib
import json
import os
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CapturedEncoder:
    """Viewer-local tap of the unchanged encoder's successful live calls."""

    def __init__(self, encoder):
        self.encoder = encoder
        self.vectors = OrderedDict()

    def lengths(self, texts):
        return self.encoder.lengths(texts)

    def encode(self, texts):
        vectors = self.encoder.encode(texts)
        for text, vector in zip(texts, vectors, strict=True):
            key = hashlib.sha256(text.encode()).hexdigest()
            self.vectors[key] = vector.tolist()
            self.vectors.move_to_end(key)
            while len(self.vectors) > 512:
                self.vectors.popitem(last=False)
        return vectors


class CommercialAdapter:
    def __init__(self, python, selection):
        self.python = str(Path(python).resolve())
        root = Path(selection).resolve()
        if not Path(self.python).is_file():
            raise ValueError("Output02 interpreter is missing")
        from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import (
            verified,
        )

        verified(root)
        chosen = json.loads((root / "selection.json").read_text())
        bundle = (root / chosen["selected_bundle"]).resolve()
        if not bundle.is_relative_to(root) or chosen["winner"] != "lr_full":
            raise ValueError("Viewer requires the explicitly selected full LR bundle")
        digest = hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()
        if digest != chosen["selected_manifest_sha256"]:
            raise ValueError("Output02 selection identity mismatch")
        metadata = json.loads((bundle / "bundle.json").read_text())
        if metadata["model"] != "lr" or metadata["variant"] != "full":
            raise ValueError("Output02 requires rules plus full-feature LR")
        self.bundle = str(bundle)
        self.version = metadata["model_version"]
        self.preprocessing = json.loads((bundle / "preprocessing.json").read_text())
        self.embedding_revision = metadata["config"]["embedding"]["revision"]

    @classmethod
    def from_env(cls):
        python = os.environ.get("OUTPUT02_PYTHON")
        selection = os.environ.get("OUTPUT02_SELECTION_DIR")
        if not python and not selection:
            return None
        if not python or not selection:
            raise ValueError(
                "Set OUTPUT02_PYTHON and OUTPUT02_SELECTION_DIR explicitly"
            )
        return cls(python, selection)

    def predict_batch(self, records):
        process = subprocess.run(
            [self.python, str(Path(__file__).resolve()), "--worker", self.bundle],
            input=json.dumps(records, ensure_ascii=False),
            text=True,
            capture_output=True,
            check=False,
            timeout=120,
            cwd=ROOT,
            env={
                "PATH": os.defpath,
                "PYTHONPATH": str(ROOT),
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
            },
        )
        if process.returncode:
            raise RuntimeError(
                "Output02 inference unavailable; verify pinned bundle/runtime"
            )
        result = json.loads(process.stdout)
        if len(result) != len(records):
            raise ValueError("Output02 row alignment mismatch")
        return result


def worker(path, inputs):
    import numpy as np

    from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
        validate_vectors,
    )
    from experiments.output_02.brandbridge_output02.artifacts import load_bundle
    from experiments.output_02.brandbridge_output02.features import (
        prepare_record,
        scalar_features,
    )
    from experiments.output_02.brandbridge_output02.inference import predict
    from experiments.output_02.brandbridge_output02.rules import evaluate

    bundle, asset = load_bundle(path)

    class Vector:
        def lookup(self, row):
            raw = row["_input"]
            actual = hashlib.sha256(row["_pre"]["model_text"].encode()).hexdigest()
            if raw.get("model_text_hash") != actual:
                raise ValueError("Embedding input hash mismatch")
            vector = np.asarray(raw["embedding"], dtype=np.float32)
            validate_vectors(vector[None, :], 1)
            return vector

    output = []
    for raw in inputs:
        try:
            if raw.get("caption") is not None and not isinstance(raw["caption"], str):
                raise ValueError("Invalid caption")
            row = {
                k: raw.get(k) for k in ("post_id", "creator_id", "caption", "hashtags")
            }
            row["split"] = "viewer"
            pre = prepare_record(row, asset)
            tab, flags = scalar_features(pre, bundle["config"])
            rule = evaluate(pre, raw.get("platform_paid_partnership"), bundle["config"])
            rule.evidence["flags"] = {k: v for k, v in flags.items() if v}
            if rule.class_id is None and raw.get("embedding") is None:
                output.append(
                    {
                        "status": "pending",
                        "reason": "No matching E5 vector available; no encoding was requested",
                    }
                )
                continue
            row.update(_pre=pre, _tabular=tab, _rule=rule, _input=raw)
            result = predict(bundle, [row], Vector())[0]
            result.update(
                status="completed",
                embedding_origin=raw.get("embedding_origin")
                if rule.class_id is None
                else "not_required",
            )
            output.append(result)
        except (ValueError, TypeError, KeyError):
            output.append(
                {
                    "status": "failed",
                    "error_code": "invalid_commercial_input_or_embedding",
                }
            )
    return output


if __name__ == "__main__":
    try:
        print(
            json.dumps(
                worker(sys.argv[2], json.load(sys.stdin)),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    except Exception:  # noqa: BLE001 -- worker boundary never exposes inputs or credentials.
        raise SystemExit(1) from None
