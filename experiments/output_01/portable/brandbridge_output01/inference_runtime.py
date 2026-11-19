"""No-DB, no-download Output01 preprocessing, rule gate and frozen batch inference."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from pathlib import Path

import numpy as np
from pydantic import ValidationError

from . import inference_bundle as assets
from .embedding_cache import validate_vectors
from .head_hierarchy import constrain, predictions
from .inference_schema import InputRecord, Output01Row
from .preprocessing import prepare, sha
from .schema import HEADS

KINDS = {
    "category": "category",
    "subcategory": "subcategory",
    "subject_tags": "subject_tag",
    "editorial_format": "editorial_format",
    "intent": "intent",
}


def _load_backend(root, device, metadata):
    from .embedding_runtime import FrozenE5

    return FrozenE5(root, device, metadata, max_length=128)


def _load_head(root, descriptor, labels, parents):
    path = Path(root) / descriptor["model_filename"]
    if descriptor["model_kind"] == "mlp":
        import torch

        from .head_mlp import MultiTaskMLP, mlp_logits

        bundle = torch.load(path, map_location="cpu", weights_only=True)
        model = MultiTaskMLP({h: len(labels[h]) for h in HEADS}).float().eval()
        model.load_state_dict(bundle["state_dict"])
        raw = lambda x: mlp_logits(model, x, "cpu")
        logits = True
    elif descriptor["model_kind"] == "lr":
        import joblib

        from .head_baselines import baseline_probabilities

        bundle = joblib.load(path)
        raw = lambda x: baseline_probabilities(bundle, x)
        logits = False
    else:
        raise ValueError("unsupported head model kind")
    thresholds = json.loads((Path(root) / "thresholds.json").read_text())
    if (
        bundle["labels"] != labels
        or bundle["thresholds"] != thresholds
        or any(not np.array_equal(bundle["parents"][h], v) for h, v in parents.items())
    ):
        raise ValueError("head labels/ownership/threshold identity mismatch")
    available = {h: bool(bundle["status"][h]["available"]) for h in HEADS}
    if not all(available.values()):
        raise ValueError("selected primary head unavailable")
    return lambda x: constrain(raw(x), labels, parents, available, logits=logits)


class Output01Bundle:
    """Verified local assets; encoder/head construction is lazy and never downloads."""

    def __init__(
        self,
        root,
        encoder_root,
        descriptor,
        taxonomy,
        labels,
        parents,
        reference,
        device,
        batch_size,
    ):
        self.root, self.encoder_root = Path(root), Path(encoder_root)
        self.descriptor, self.taxonomy, self.labels, self.parents, self.reference = (
            descriptor,
            taxonomy,
            labels,
            parents,
            reference,
        )
        self.device, self.batch_size = device, batch_size
        self.asset = json.loads((self.root / "preprocessing.json").read_text())
        self.thresholds = json.loads((self.root / "thresholds.json").read_text())
        self.terms = {(t["kind"], t["id"]): t for t in taxonomy["terms"]}
        self.names = {
            h: [self.canonical(h, i) for i in ids] for h, ids in labels.items()
        }
        self.backend = None
        self.head = None

    def canonical(self, h, identifier):
        term = self.terms[(KINDS[h], identifier)]
        if h == "subcategory":
            return (
                self.terms[("category", term["parent_id"])]["name"]
                + " > "
                + term["name"]
            )
        return term["name"]

    def _truth(self, record):
        known = {}
        masks = {}
        status = {}
        values = {}
        ids = {}
        for h in HEADS:
            value = getattr(record, "true_" + h)
            multi = h in ("subject_tags", "editorial_format")
            observed = record.true_label_known.get(h, value is not None and value != [])
            if not observed:
                if value not in (None, []):
                    raise ValueError("annotation provided with unknown mask")
                if h in record.true_label_masks:
                    raise ValueError("unknown annotation cannot have observation mask")
                values[h], ids[h], known[h], masks[h], status[h] = (
                    None,
                    [],
                    False,
                    None,
                    "unknown",
                )
                continue
            if multi and value is None:
                raise ValueError("known multilabel requires explicit [] or labels")
            raw = value if multi else [] if value is None else [value]
            converted = []
            for v in raw:
                if h == "category" and v == "Unclear":
                    converted.append("Unclear")
                    continue
                if v in self.labels[h]:
                    converted.append(v)
                elif v in self.names[h]:
                    converted.append(self.labels[h][self.names[h].index(v)])
                else:
                    raise ValueError("true annotation outside current taxonomy")
            if len(set(converted)) != len(converted):
                raise ValueError("duplicate true labels")
            ids[h] = converted
            values[h] = (
                [v if h == "subject_tags" else self.canonical(h, v) for v in converted]
                if multi
                else None
                if not converted
                else "Unclear"
                if converted[0] == "Unclear"
                else self.canonical(h, converted[0])
            )
            known[h] = True
            status[h] = "known" if converted else "known_empty"
            k = len(self.labels[h])
            if h == "category" and converted == ["Unclear"]:
                allowed = np.zeros(k, bool)
            elif not multi and not converted:
                # Assessed absence skips a single-label head; it is no class negative.
                allowed = np.zeros(k, bool)
            elif h in self.parents:
                parent = ids.get("category", [])
                parent_index = (
                    self.labels["category"].index(parent[0])
                    if parent and parent[0] in self.labels["category"]
                    else -1
                )
                allowed = (self.parents[h] < 0) | (self.parents[h] == parent_index)
            else:
                allowed = np.ones(k, bool) if converted or multi else np.zeros(k, bool)
            if any(
                v in self.labels[h] and not allowed[self.labels[h].index(v)]
                for v in converted
            ):
                raise ValueError("true label/parent ownership conflict")
            mask = record.true_label_masks.get(h, allowed.tolist())
            if len(mask) != k or np.any(np.asarray(mask) & ~allowed):
                raise ValueError("invalid true annotation element mask")
            if any(
                v in self.labels[h] and not mask[self.labels[h].index(v)]
                for v in converted
            ):
                raise ValueError("true positive missing observation mask")
            masks[h] = mask
        return {
            **{"true_" + h: values[h] for h in HEADS},
            "true_label_known": known,
            "true_label_masks": masks,
            "annotation_status": status,
        }

    def _base(self, index, raw, run_id):
        d = self.descriptor
        return {
            "input_index": index,
            "post_id": raw.get("post_id")
            if isinstance(raw, dict) and isinstance(raw.get("post_id"), str)
            else None,
            "creator_id": raw.get("creator_id")
            if isinstance(raw, dict) and isinstance(raw.get("creator_id"), str)
            else None,
            "record_status": "invalid_input",
            "head_execution_status": dict.fromkeys(HEADS, "not_executed"),
            "annotation_status": dict.fromkeys(HEADS, "unknown"),
            "true_label_known": dict.fromkeys(HEADS, False),
            "true_label_masks": dict.fromkeys(HEADS, None),
            "run_id": d["run_id"],
            "prediction_run_id": run_id,
            "model_version": d["model_version"],
            "taxonomy_version": d["taxonomy_version"],
            "taxonomy_id": d["taxonomy_id"],
            "embedding_version": d["embedding_version"],
            "preprocessing_version": d["preprocessing_version"],
            "runtime_version": d["runtime_version"],
        }

    def predict_batch(self, records, *, prediction_run_id=None):
        if not isinstance(records, list):
            raise TypeError("records must be an ordered list")
        run_id = (
            "prediction_" + uuid.uuid4().hex
            if prediction_run_id is None
            else prediction_run_id
        )
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("prediction_run_id must be nonempty")
        duplicates = Counter(
            r.get("post_id")
            for r in records
            if isinstance(r, dict) and isinstance(r.get("post_id"), str)
        )
        rows = []
        pending = []
        for index, raw in enumerate(records):
            row = self._base(index, raw, run_id)
            try:
                record = InputRecord.model_validate(raw)
                if duplicates[record.post_id] > 1:
                    raise ValueError("duplicate input post_id")
                row.update(self._truth(record))
                pre = prepare(record.caption, record.stored_hashtags, self.asset)
                row.update(
                    {
                        k: pre[k]
                        for k in (
                            "body",
                            "model_text",
                            "gate_unclear",
                            "ht_total",
                            "ht_reach",
                            "ht_disclosure",
                            "ht_marketplace",
                            "ht_commercial",
                        )
                    }
                )
                row.update(
                    post_id=record.post_id,
                    creator_id=record.creator_id,
                    split=record.split,
                    input_hash=sha(pre["model_text"]),
                    gate_reason="no_unicode_letter_after_gate_cleanup"
                    if pre["gate_unclear"]
                    else None,
                )
                if pre["gate_unclear"]:
                    row.update(
                        record_status="gated",
                        label_source="RULE",
                        category="Unclear",
                        subcategory=None,
                        subject_tags=[],
                        subject_tag_probs={},
                        editorial_format=[],
                        editorial_format_ids=[],
                        editorial_format_probs={},
                    )
                else:
                    pending.append(index)
            except (ValidationError, ValueError, TypeError):
                row.update(
                    record_status="invalid_input",
                    error_code="invalid_record",
                    error_message="Input identity, text, hashtags or annotation contract is invalid.",
                )
            rows.append(row)
        for start in range(0, len(pending), self.batch_size):
            indices = pending[start : start + self.batch_size]
            texts = [rows[i]["model_text"] for i in indices]
            try:
                if self.backend is None:
                    self.backend = _load_backend(
                        self.encoder_root, self.device, self.reference["metadata"]
                    )
                lengths = self.backend.lengths(texts)
                if len(lengths) != len(indices) or any(
                    not isinstance(v, (int, np.integer)) or v < 0 for v in lengths
                ):
                    raise ValueError("invalid tokenizer lengths")
                for i, length in zip(indices, lengths, strict=True):
                    rows[i].update(
                        token_count_before_truncation=int(length),
                        tokens_used=min(int(length), 128),
                        truncated=bool(length > 128),
                    )
                for i in indices:
                    rows[i]["encoder_input_used"] = True
                x = np.asarray(self.backend.encode(texts))
                validate_vectors(x, len(indices))
                for i in indices:
                    rows[i].update(embedding_status="executed", encoder_input_used=True)
            except Exception as exc:  # noqa: BLE001 -- preserve each failed input as an explicit unclassified row.
                for i in indices:
                    rows[i].update(
                        record_status="failed",
                        embedding_status="failed",
                        error_code="embedding_failed",
                        error_message=f"Encoder inference failed ({type(exc).__name__}); no classification was emitted.",
                    )
                continue
            try:
                if self.head is None:
                    self.head = _load_head(
                        self.root, self.descriptor, self.labels, self.parents
                    )
                p = self.head(x)
                for h in HEADS:
                    if (
                        p[h].shape != (len(indices), len(self.labels[h]))
                        or not np.isfinite(p[h]).all()
                        or np.any((p[h] < 0) | (p[h] > 1))
                    ):
                        raise ValueError("invalid head probabilities")
                predicted = predictions(p, self.thresholds, self.labels)
                decoded = [self._decode(j, p, predicted) for j in range(len(indices))]
                for i, result in zip(indices, decoded, strict=True):
                    rows[i].update(result)
            except Exception as exc:  # noqa: BLE001 -- preserve each failed input as an explicit unclassified row.
                for i in indices:
                    rows[i].update(
                        record_status="failed",
                        error_code="head_prediction_failed",
                        error_message=f"Head inference failed ({type(exc).__name__}); no classification was emitted.",
                        head_execution_status=dict.fromkeys(HEADS, "failed"),
                    )
        return [Output01Row.model_validate(row) for row in rows]

    def _decode(self, i, p, pred):
        c = int(pred["category"][i])
        if c < 0:
            raise ValueError("missing category output")
        sub = int(pred["subcategory"][i])
        intent = int(pred["intent"][i])
        tag_indices = np.flatnonzero(pred["subject_tags"][i]).tolist()
        style_indices = sorted(
            np.flatnonzero(pred["editorial_format"][i]).tolist(),
            key=lambda j: (
                -p["editorial_format"][i, j],
                self.labels["editorial_format"][j],
            ),
        )
        if sub >= 0 and self.parents["subcategory"][sub] != c:
            raise ValueError("invalid predicted subcategory parent")
        if any(self.parents["subject_tags"][j] not in (-1, c) for j in tag_indices):
            raise ValueError("invalid returned tag ownership")
        order = sorted(
            range(len(self.labels["category"])),
            key=lambda j: (-p["category"][i, j], self.labels["category"][j]),
        )[:3]
        status = dict.fromkeys(HEADS, "executed")
        if sub < 0:
            status["subcategory"] = "unavailable"
        if intent < 0:
            status["intent"] = "unavailable"
        return {
            "record_status": "completed" if sub >= 0 and intent >= 0 else "partial",
            "label_source": "MODEL",
            "head_execution_status": status,
            "category": self.names["category"][c],
            "category_id": self.labels["category"][c],
            "category_confidence": float(p["category"][i, c]),
            "category_top3": [
                {"label": self.names["category"][j], "prob": float(p["category"][i, j])}
                for j in order
            ],
            "subcategory": self.names["subcategory"][sub] if sub >= 0 else None,
            "subcategory_id": self.labels["subcategory"][sub] if sub >= 0 else None,
            "subcategory_confidence": float(p["subcategory"][i, sub])
            if sub >= 0
            else None,
            "subject_tags": [self.labels["subject_tags"][j] for j in tag_indices],
            "subject_tag_probs": {
                self.labels["subject_tags"][j]: float(p["subject_tags"][i, j])
                for j in tag_indices
            },
            "editorial_format": [
                self.names["editorial_format"][j] for j in style_indices
            ],
            "editorial_format_ids": [
                self.labels["editorial_format"][j] for j in style_indices
            ],
            "editorial_format_probs": {
                self.names["editorial_format"][j]: float(p["editorial_format"][i, j])
                for j in style_indices
            },
            "intent": self.names["intent"][intent] if intent >= 0 else None,
            "intent_id": self.labels["intent"][intent] if intent >= 0 else None,
            "intent_confidence": float(p["intent"][i, intent]) if intent >= 0 else None,
            "needs_review": bool(
                float(p["category"][i, c]) < 0.50 or sub < 0 or intent < 0
            ),
        }


def load_bundle(root, *, encoder_root, device="cpu", batch_size=64):
    if device not in ("cpu", "cuda"):
        raise ValueError("choose explicit cpu or cuda; no fallback")
    if (
        not isinstance(batch_size, int)
        or isinstance(batch_size, bool)
        or not 1 <= batch_size <= 256
    ):
        raise ValueError("batch_size must be 1..256")
    b, tax, labels, parents, reference = assets.validate_bundle(root)
    assets.check_encoder(encoder_root, reference["metadata"])
    return Output01Bundle(
        root, encoder_root, b, tax, labels, parents, reference, device, batch_size
    )


def predict_batch(bundle, records, *, prediction_run_id=None):
    if not isinstance(bundle, Output01Bundle):
        raise TypeError("use a loaded Output01Bundle")
    return bundle.predict_batch(records, prediction_run_id=prediction_run_id)
