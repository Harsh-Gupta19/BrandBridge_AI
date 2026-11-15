"""Adapters preserve saved preprocessing and native model.predict tie behaviour."""

from __future__ import annotations

import json
from typing import Any, Protocol

from .catalog import Catalog


class Predictor(Protocol):
    device: str

    def predict(self, captions: list[str]) -> list[dict[str, Any]]: ...
    def unload(self) -> None: ...


class CandidateAdapter:
    """Loaded only inside a disposable worker, never at server startup."""

    def __init__(
        self,
        catalog: Catalog,
        key: str,
        device: str = "cpu",
        *,
        minimum_available_ram_bytes: int | None = 2800 * 1024 * 1024,
        inference_batch_size: int = 1,
    ):
        if inference_batch_size < 1:
            raise ValueError("Inference batch size must be positive")
        self.inference_batch_size = inference_batch_size
        catalog.verify(key)
        self.candidate = catalog.candidate(key)
        self.paths = catalog.paths(key)
        self.method = self.candidate["method_id"]
        if "_01_" not in self.method and minimum_available_ram_bytes is not None:
            import psutil

            if psutil.virtual_memory().available < minimum_available_ram_bytes:
                raise ValueError(
                    "Less than 2.8 GB available RAM for a large encoder; close other heavy apps and retry explicitly"
                )
        self.device = "cpu"
        self.encoder = self.model = self.tokenizer = self.classifier = None
        self.artifact = self.bundle = None
        if "_01_" in self.method:
            from app.ml.inference.category_classification import load_artifact

            self.artifact = load_artifact(self.paths["model"])
            self.classifier = self.artifact["pipeline"]
        elif "_02_" in self.method:
            import joblib

            from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.config import (
                EncoderConfig,
            )
            from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
                E5Encoder,
            )

            self.bundle = json.loads(self.paths["bundle"].read_text())
            config = EncoderConfig.model_validate(self.bundle["encoder_config"]).model_copy(
                update={
                    "device": device,
                    "batch_size": inference_batch_size,
                    "local_files_only": True,
                    "model_cache_dir": str(self.paths["encoder_weights"].parent.parents[2]),
                }
            )
            self.encoder = E5Encoder(
                config,
                local_snapshot=str(self.paths["encoder_snapshot"])
                if "encoder_snapshot" in self.paths
                else None,
            )
            self.classifier = joblib.load(self.paths["model"])
            self.device = self.encoder.device
        elif "_03_" in self.method:
            from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.inference import (
                load_bundle,
            )

            self.model, self.tokenizer, self.bundle, self.device = load_bundle(
                self.paths["bundle"], device
            )
        else:
            # Existing loader verifies all adapted files; missing encoder is never replaced.
            from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.stages import (
                load_bundle,
            )

            if device == "auto":
                import torch

                device = "mps" if torch.backends.mps.is_available() else "cpu"
            self.classifier, self.encoder, self.bundle = load_bundle(self.paths["bundle"], device)
            self.encoder.config = self.encoder.config.model_copy(
                update={"batch_size": inference_batch_size}
            )
            self.device = self.encoder.device
        if self.classifier is not None:
            if list(self.classifier.classes_) != self.candidate["trained_class_order"]:
                raise ValueError("Loaded classifier label order differs from frozen register")

    def predict(self, captions: list[str]) -> list[dict[str, Any]]:
        lengths = [None] * len(captions)
        if "_01_" in self.method:
            from app.ml.inference.category_classification import predict_captions

            rows = predict_captions(self.artifact, captions)
            score_type = (
                "linear_svm_decision_margin"
                if "linear_svm" in self.candidate["candidate_id"]
                else "logistic_regression_predicted_class_probability"
            )
        elif self.encoder is not None:
            from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
                encoder_input,
            )

            inputs = [encoder_input(x) for x in captions]
            lengths = self.encoder.lengths(inputs)
            vectors = self.encoder.encode(inputs)
            # Preserve sklearn predict, including ties. Do not replace with proba argmax.
            predicted = self.classifier.predict(vectors)
            probabilities = self.classifier.predict_proba(vectors)
            rows = [
                {
                    "category": str(label),
                    "probabilities": dict(
                        zip(self.classifier.classes_, map(float, values), strict=True)
                    ),
                }
                for label, values in zip(predicted, probabilities, strict=True)
            ]
            score_type = "logistic_regression_predicted_class_probability"
        else:
            from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.inference import (
                predict_captions,
            )
            from app.ml.training.category_classification.text import clean_caption

            lengths = list(
                map(
                    len,
                    self.tokenizer([clean_caption(x) for x in captions], truncation=False)[
                        "input_ids"
                    ],
                )
            )
            rows = predict_captions(
                self.model,
                self.tokenizer,
                self.bundle,
                captions,
                self.device,
                batch_size=self.inference_batch_size,
            )
            score_type = "transformer_softmax_score"
        results = []
        for row, length in zip(rows, lengths, strict=True):
            original = row["category"]
            scores = row.get("probabilities", row.get("decision_scores", {}))
            results.append(
                {
                    "original_predicted_category": original,
                    "native_score": scores.get(original),
                    "score_type": score_type,
                    "token_count": length,
                    "truncated": None if length is None else length > 512,
                    "actual_device": self.device,
                }
            )
        return results

    def synchronize(self) -> None:
        if self.encoder is not None:
            self.encoder.synchronize()
        elif self.device in {"mps", "cuda"}:
            from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.runtime import (
                synchronize,
            )

            synchronize(self.device)

    def unload(self) -> None:
        """Drop references; actual memory release is guaranteed only by worker exit."""
        self.encoder = self.model = self.tokenizer = self.classifier = self.artifact = None
