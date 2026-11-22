"""Stub Output01/02/03 runtimes for the content-worker tests (no bundles, no ML packages).

They return the real runtime schemas (CaptionPrediction, CommercialPrediction,
LanguagePrediction), so the worker's mapping is tested against the shapes the staged models emit.
Captions steer the stub: "GATE" -> gated, "FAIL" -> failed, "yoga" -> health_and_wellness,
"sponsored" -> brand_sponsored; anything else is food_and_cooking / organic / english.
"""

from __future__ import annotations

import hashlib
from collections import Counter

import numpy as np

from app.core.output01_inputs import prepare_input
from app.schemas.output01_ac import HEADS, CaptionPrediction
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.content_worker import COMMERCIAL, LANGUAGE, OUTPUT01, CaptureEncoder

OUTPUT01_VERSION = ("output01_aligned_v13_" + "a" * 12 + "/aligned_" + "b" * 20 + "/per_head_"
                    + "c" * 24 + "@sha256:" + "d" * 64)
VERSIONS = {OUTPUT01: OUTPUT01_VERSION, COMMERCIAL: "stub/output02@sha256:" + "e" * 64,
            LANGUAGE: "stub/output03@sha256:" + "f" * 64}
TASKS = {OUTPUT01: "output01_caption", COMMERCIAL: "output02_commercial_intent",
         LANGUAGE: "output03_language"}


def unit_vector(text: str) -> np.ndarray:
    seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
    v = np.random.default_rng(seed).normal(size=384).astype(np.float32)
    return v / np.linalg.norm(v)


class StubEncoder:
    def __init__(self):
        self.encoded: list[str] = []

    def lengths(self, texts):
        return [len(t.split()) for t in texts]

    def encode(self, texts):
        self.encoded.extend(texts)
        return np.stack([unit_vector(t) for t in texts])


def _label(id_, score):
    return {"id": id_, "name": id_, "score": score}


class StubOutput01:
    def __init__(self):
        self.encoder = CaptureEncoder(StubEncoder())
        self.calls: list[list[dict]] = []

    def predict_batch(self, records):
        self.calls.append(records)
        rows, texts = [], []
        for i, r in enumerate(records):
            base = {"input_index": i, "content_item_id": r["content_item_id"],
                    "model_version": OUTPUT01_VERSION, "preprocessing_version": "stub",
                    "unavailable_tags": [], "timing_ms": 0.0}
            caption = r["caption"] or ""
            if "FAIL" in caption:
                rows.append(CaptionPrediction(**base, status="failed", error_code="embedding_failed",
                                              head_execution_status=dict.fromkeys(HEADS, "failed")))
                continue
            if "GATE" in caption:
                rows.append(CaptionPrediction(
                    **base, status="gated", gate_reason="no_unicode_letter_after_gate_cleanup",
                    category={"id": "unclear", "name": "Unclear", "score": None},
                    head_execution_status=dict.fromkeys(HEADS, "not_executed")))
                continue
            texts.append(prepare_input(r["caption"], {"hashtags": r["stored_hashtags"]})
                         ["model_text"])
            fit = "yoga" in caption.lower()
            cat = "health_and_wellness" if fit else "food_and_cooking"
            other = "food_and_cooking" if fit else "health_and_wellness"
            rows.append(CaptionPrediction(
                **base, status="completed", truncated=False, original_token_count=12,
                head_execution_status=dict.fromkeys(HEADS, "executed"),
                category=_label(cat, 0.91),
                category_top3=[_label(cat, 0.91), _label(other, 0.05), _label("travel", 0.02)],
                subcategory=_label("health_and_wellness__yoga_and_meditation" if fit
                                   else "food_and_cooking__recipes", 0.8),
                subject_tags=[_label("asana" if fit else "paneer", 0.7)],
                editorial_format=[_label("tutorial_and_how_to", 0.6)],
                intent=_label("teach", 0.66), review_flags=[]))
        if texts:
            self.encoder.encode(texts)
        return rows


class StubAuxiliary:
    def __init__(self, output: str):
        self.output = output
        self.calls: list[list[dict]] = []

    def predict_batch(self, records):
        self.calls.append(records)
        version = VERSIONS[COMMERCIAL if self.output == "02" else LANGUAGE]
        rows = []
        for r in records:
            base = {"input_index": r["input_index"], "content_item_id": r["content_item_id"],
                    "model_version": version, "preprocessing_version": "stub",
                    "output_schema_version": "output" + self.output + "_shadow_v1"}
            caption = r["caption"] or ""
            if "FAIL" in caption:
                cls = CommercialPrediction if self.output == "02" else LanguagePrediction
                rows.append(cls(**base, status="failed", error_code="stub_failure"))
            elif self.output == "02":
                sponsored = "sponsored" in caption.lower()
                rows.append(CommercialPrediction(
                    **base, status="completed",
                    commercial_intent="brand_sponsored" if sponsored else "organic",
                    confidence_band="high", decided_by="MODEL", score=0.83,
                    organic_or_sponsored_candidate="SPONSORED" if sponsored else "ORGANIC",
                    probabilities={"brand_sponsored": 0.83 if sponsored else 0.1,
                                   "organic": 0.1 if sponsored else 0.83}))
            else:
                rows.append(LanguagePrediction(
                    **base, status="completed", language_group="english", script="Latin",
                    iso_languages=["en"], label_source="MODEL", score=0.93,
                    evidence={"script_shares": {"Latin": 1.0}, "review_reason": ""}))
        return rows


class StubRuntimes:
    def __init__(self):
        self.o1 = StubOutput01()
        self.aux = {"02": StubAuxiliary("02"), "03": StubAuxiliary("03")}
        self.loaded = Counter()

    def version(self, output_type):
        return VERSIONS[output_type]

    def output01(self):
        self.loaded["01"] += 1
        return self.o1

    def auxiliary(self, output):
        self.loaded[output] += 1
        return self.aux[output]
