"""Output02/03 runtime contracts with fixtures only; no real model or database access.

Ported from feature/mohit-work-2026-11-12 without the two after-sync shadow-hook tests (that hook
is not ported; the content-intelligence worker runs the models instead).
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.ml.inference.output02_03_assets import AuxiliaryInitializationError, verify, version
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction


def common(output):
    return {
        "input_index": 0,
        "model_version": version(output),
        "preprocessing_version": "fixture",
        "output_schema_version": "output" + output + "_shadow_v1",
    }


def test_lazy_import_has_no_model_frameworks():
    code = "import sys; import app.ml.inference.output02_03; assert not any(n in sys.modules for n in ['torch','transformers','sklearn','numpy','joblib'])"
    root = Path(__file__).resolve().parents[3]
    subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        env=dict(os.environ, PYTHONPATH=str(root / "backend") + os.pathsep + str(root)),
    )


def test_missing_and_corrupt_bundle_fail_initialization(tmp_path):
    with pytest.raises(AuxiliaryInitializationError):
        verify("02", tmp_path / "missing")
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(AuxiliaryInitializationError):
        verify("03", tmp_path)


def test_rules_have_no_scores_and_mapping_is_checked():
    base = dict(
        common("02"),
        status="gated",
        commercial_intent="organic",
        confidence_band="low",
        decided_by="GATE_DEFAULT",
        organic_or_sponsored_candidate="ORGANIC",
        needs_review=True,
    )
    assert CommercialPrediction(**base).score is None
    with pytest.raises(ValidationError):
        CommercialPrediction(**dict(base, score=1.0))
    with pytest.raises(ValidationError):
        CommercialPrediction(**dict(base, organic_or_sponsored_candidate="SPONSORED"))
    with pytest.raises(ValidationError):
        CommercialPrediction(**dict(base, status="failed"))
    with pytest.raises(ValidationError):
        CommercialPrediction(**dict(base, commercial_intent="Organic"))  # display names refused
    p = LanguagePrediction(
        **common("03"), status="gated", language_group="unclear", script="None", label_source="RULE"
    )
    assert p.score is None and p.iso_languages == []


def test_worker_bad_row_does_not_fail_language_siblings():
    from app.ml.inference.output02_03_worker import predict

    class Model:
        config = {"preprocessing_version": "fixture"}

        def predict_batch(self, rows):
            return [
                {
                    "language_group": "English",
                    "script": "Latin",
                    "iso_languages": ["en"],
                    "language_confidence": 0.8,
                    "label_source": "MODEL",
                    "rule_name": "",
                    "needs_review": False,
                    "script_shares": {},
                    "review_reason": "",
                    "iso_mapping_warning": "",
                }
            ]

    rows = predict(
        "03", Model(), [{"caption": "Fixture English"}, {"caption": 123}, {"caption": "Other text"}]
    )
    assert [r["status"] for r in rows] == ["completed", "failed", "completed"]
    assert [r["input_index"] for r in rows] == [0, 1, 2]
    assert rows[1]["language_group"] is None
