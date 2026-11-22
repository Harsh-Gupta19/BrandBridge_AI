"""Optional offline A+C runtime; frozen training functions reused, no SQL or fitting."""

from __future__ import annotations

import time
from pathlib import Path

from pydantic import ValidationError

from ...core import content_policy as policy
from ...schemas.output01_ac import HEADS, CaptionInput, CaptionPrediction
from .output01_ac_assets import Output01InitializationError, digest, selection_lock, verify_assets
from .repository_path import ensure_experiments_importable


def _dependencies():
    # Never imported by the base application merely importing its adapter/service.
    ensure_experiments_importable()
    import numpy as np
    import torch
    from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
        MODEL_ID,
        REVISION,
        FrozenE5,
    )
    from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare

    # One encoder for Output01 and search: the frozen helper must load exactly the policy pin.
    if (MODEL_ID, REVISION) != (policy.ENCODER_NAME, policy.ENCODER_REVISION):
        raise Output01InitializationError(
            "encoder_pin_mismatch", "Frozen Output01 encoder differs from app.core.content_policy."
        )
    from experiments.output_01.portable_v13.brandbridge_output01_v13.head_hierarchy import (
        constrain,
        predictions,
    )
    from experiments.output_01.portable_v13.brandbridge_output01_v13.head_mlp import MultiTaskMLP

    return np, torch, FrozenE5, prepare, constrain, predictions, MultiTaskMLP


def load_ac_bundle(bundle_root, encoder_root, *, device="cpu", batch_size=64):
    """Verify pinned selected artifacts before loading any tensors; no network fallback."""
    if device not in ("cpu", "cuda") or type(batch_size) is not int or not 1 <= batch_size <= 256:
        raise Output01InitializationError(
            "invalid_runtime_config", "Choose cpu or explicit cuda, batch_size1..256."
        )
    lock = selection_lock()
    metadata = verify_assets(bundle_root, encoder_root, lock=lock)
    try:
        repo = Path(__file__).resolve().parents[4]
        for name, sha in lock["source_code_sha256"].items():
            if digest(repo / name) != sha:
                raise Output01InitializationError(
                    "source_code_mismatch",
                    "Frozen inference helper changed; review parity before loading.",
                )
        np, torch, FrozenE5, prepare, constrain, predictions, MLP = _dependencies()
        if device == "cuda" and not torch.cuda.is_available():
            raise Output01InitializationError(
                "device_unavailable", "Explicit CUDA requested but unavailable; no CPU fallback."
            )
        c = metadata["config"]
        models = {}
        for epoch, info in c["models"].items():
            state = torch.load(
                Path(bundle_root) / info["file"], map_location="cpu", weights_only=True
            )
            if state["epoch"] != int(epoch):
                raise ValueError("checkpoint epoch mismatch")
            model = MLP({h: len(ids) for h, ids in c["labels"].items()})
            model.load_state_dict(state["state_dict"], strict=True)
            models[int(epoch)] = model.to(device).float().eval()
            for p in model.parameters():
                p.requires_grad_(False)
        encoder = FrozenE5(encoder_root, device, metadata["encoder_reference"], max_length=128)
        return ACRuntime(
            metadata,
            encoder,
            models,
            np,
            torch,
            prepare,
            constrain,
            predictions,
            device,
            batch_size,
        )
    except Output01InitializationError:
        raise
    except ImportError as exc:
        raise Output01InitializationError(
            "ml_dependencies_missing",
            "Install the pinned optional ML runtime and make repository portable modules importable.",
        ) from exc
    except Exception as exc:  # noqa: BLE001 -- preserve typed initialization boundary, never misclassify.
        raise Output01InitializationError(
            "asset_load_failed",
            f"Cannot initialize offline selected runtime ({type(exc).__name__}).",
        ) from exc


class ACRuntime:
    def __init__(
        self,
        metadata,
        encoder,
        models,
        np,
        torch,
        prepare,
        constrain,
        predictions,
        device,
        batch_size,
    ):
        self.metadata = metadata
        self.config = metadata["config"]
        self.encoder = encoder
        self.models = models
        self.np = np
        self.torch = torch
        self.prepare = prepare
        self.constrain = constrain
        self.predictions = predictions
        self.device = device
        self.batch_size = batch_size
        self.parents = {h: np.asarray(v) for h, v in self.config["parents"].items()}
        self.names = {
            h: {e["id"]: e["requested"] for e in metadata["taxonomy"]["label_indexes"][k]}
            for h, k in [
                ("category", "category"),
                ("subcategory", "subcategory"),
                ("subject_tags", "subject_tag"),
                ("editorial_format", "editorial_format"),
                ("intent", "intent"),
            ]
        }

    def _base(self, index, raw):
        identity = raw.get("content_item_id") if isinstance(raw, dict) else None
        return {
            "input_index": index,
            "content_item_id": identity if isinstance(identity, str) else None,
            "status": "failed",
            "error_code": "invalid_input",
            "head_execution_status": dict.fromkeys(HEADS, "not_executed"),
            "model_version": self.metadata["model_version"],
            "preprocessing_version": self.metadata["preprocessing"]["version"],
            "unavailable_tags": self.config["thresholds"]["_suppressed_subject_tag_ids"],
            "timing_ms": 0.0,
        }

    def _probabilities(self, x):
        np, torch = self.np, self.torch
        if (
            x.dtype != np.float32
            or x.ndim != 2
            or x.shape[1] != 384
            or not np.isfinite(x).all()
            or not np.allclose(np.linalg.norm(x, axis=1), 1, atol=1e-4)
        ):
            raise ValueError("invalid embedding contract")
        raw = {}
        with torch.inference_mode(), torch.autocast(device_type=self.device, enabled=False):
            batch = torch.as_tensor(np.array(x, copy=True), device=self.device, dtype=torch.float32)
            for epoch, model in self.models.items():
                trunk = model.trunk(batch)
                for h, info in self.config["heads"].items():
                    if info["epoch_zero_based"] == epoch:
                        raw[h] = model.heads[h](trunk).cpu().numpy().astype(np.float32, copy=False)
        p = self.constrain(
            raw, self.config["labels"], self.parents, self.config["available"], logits=True
        )
        if any(
            p[h].shape != (len(x), len(self.config["labels"][h]))
            or not np.isfinite(p[h]).all()
            or np.any((p[h] < 0) | (p[h] > 1))
            for h in HEADS
        ):
            raise ValueError("invalid head probabilities")
        return p

    def _decode(self, p, pred, i):
        labels = self.config["labels"]
        np = self.np

        def label(h, j):
            if j < 0:
                raise ValueError("missing primary label")
            name = self.names[h][labels[h][j]]
            return {"id": labels[h][j], "name": name, "score": float(p[h][i, j])}

        cat = int(pred["category"][i])
        sub = int(pred["subcategory"][i])
        intent = int(pred["intent"][i])
        if sub < 0 or self.parents["subcategory"][sub] != cat:
            raise ValueError("subcategory parent conflict")
        tags = np.flatnonzero(pred["subject_tags"][i]).tolist()
        if any(self.parents["subject_tags"][j] not in (-1, cat) for j in tags):
            raise ValueError("tag parent conflict")
        if any(
            labels["subject_tags"][j] in self.config["thresholds"]["_suppressed_subject_tag_ids"]
            for j in tags
        ):
            raise ValueError("suppressed tag emitted")
        formats = sorted(
            np.flatnonzero(pred["editorial_format"][i]).tolist(),
            key=lambda j: (-p["editorial_format"][i, j], labels["editorial_format"][j]),
        )
        if len(formats) > 2:
            raise ValueError("format cap violated")
        top = sorted(
            range(len(labels["category"])),
            key=lambda j: (-p["category"][i, j], labels["category"][j]),
        )[:3]
        result = {
            "category": label("category", cat),
            "category_top3": [label("category", j) for j in top],
            "subcategory": label("subcategory", sub),
            "intent": label("intent", intent),
            "subject_tags": [label("subject_tags", j) for j in tags],
            "editorial_format": [label("editorial_format", j) for j in formats],
        }
        result["review_flags"] = [
            h + "_score_below_0.50_uncalibrated"
            for h in ("category", "subcategory", "intent")
            if result[h]["score"] < 0.5
        ]
        return result

    def predict_batch(self, records):
        if not isinstance(records, list):
            raise TypeError("records must be an ordered list")
        rows = []
        pending = []
        for i, raw in enumerate(records):
            if isinstance(raw, CaptionInput):
                raw = raw.model_dump()
            row = self._base(i, raw)
            start = time.perf_counter()
            try:
                parsed = CaptionInput.model_validate(raw)
                pre = self.prepare(
                    parsed.caption, parsed.stored_hashtags, self.metadata["preprocessing"]
                )
                row["error_code"] = None
                if pre["gate_unclear"]:
                    row.update(
                        status="gated",
                        category={"id": "unclear", "name": "Unclear", "score": None},
                        gate_reason="no_unicode_letter_after_gate_cleanup",
                    )
                else:
                    pending.append((i, pre["model_text"]))
            except (ValidationError, ValueError, TypeError):
                row["error_code"] = "invalid_input"
            row["timing_ms"] = (time.perf_counter() - start) * 1000
            rows.append(row)

        def infer(items, retry=True):
            started = time.perf_counter()
            stage = "embedding"
            try:
                texts = [text for _, text in items]
                lengths = self.encoder.lengths(texts)
                if len(lengths) != len(items) or any(
                    type(n) not in (int, self.np.int64, self.np.int32) or n < 0 for n in lengths
                ):
                    raise ValueError("bad token lengths")
                for (i, _), n in zip(items, lengths, strict=True):
                    rows[i].update(original_token_count=int(n), truncated=int(n) > 128)
                x = self.encoder.encode(texts)
                stage = "heads"
                p = self._probabilities(x)
                pred = self.predictions(p, self.config["thresholds"], self.config["labels"])
                # Decode all before accepting, so errors never leave partially valid results.
                decoded = [self._decode(p, pred, j) for j in range(len(items))]
                elapsed = (time.perf_counter() - started) * 1000 / len(items)
                for (i, _), result in zip(items, decoded, strict=True):
                    if rows[i]["truncated"]:
                        result["review_flags"].append("truncated_at_128_tokens")
                    rows[i].update(
                        result,
                        status="completed",
                        error_code=None,
                        head_execution_status=dict.fromkeys(HEADS, "executed"),
                        timing_ms=rows[i]["timing_ms"] + elapsed,
                    )
            except Exception:  # noqa: BLE001 -- isolate failed inference rows, never invent a label.
                if retry and len(items) > 1:
                    for item in items:
                        infer([item], retry=False)
                else:
                    for i, _ in items:
                        rows[i].update(
                            status="failed",
                            error_code="embedding_failed"
                            if stage == "embedding"
                            else "head_prediction_failed",
                            head_execution_status=dict.fromkeys(
                                HEADS, "not_executed" if stage == "embedding" else "failed"
                            ),
                            timing_ms=rows[i]["timing_ms"] + (time.perf_counter() - started) * 1000,
                        )

        for start in range(0, len(pending), self.batch_size):
            infer(pending[start : start + self.batch_size])
        return [CaptionPrediction.model_validate(r) for r in rows]
