"""Shadow runtime contracts with fixtures only; no real model or database access."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.ml.inference.output02_03_assets import AuxiliaryInitializationError, verify, version
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.output02_03_shadow import after_account_sync, enabled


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


def test_shadow_flags_off_is_zero_calls(monkeypatch):
    for output in ("01", "02", "03"):
        monkeypatch.delenv("OUTPUT" + output + "_SHADOW_ENABLED", raising=False)
    assert not enabled("02") and not enabled("03")
    assert after_account_sync(object(), "unavailable") == {"status": "disabled"}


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


def test_shadow_hook_orders_dependencies_and_isolates_auxiliary_failure(monkeypatch):
    from types import SimpleNamespace

    from app.services import output01_shadow
    from app.services import output02_03_shadow as module

    events = []
    item_id = "fixture-id"
    monkeypatch.setenv("OUTPUT01_SHADOW_ENABLED", "true")
    for output in ("02", "03"):
        monkeypatch.setenv("OUTPUT" + output + "_SHADOW_ENABLED", "true")
        monkeypatch.setenv("OUTPUT" + output + "_BUNDLE_DIR", "fixture")

    class Repo:
        def __init__(self, db):
            pass

        def account_content_ids(self, account_id):
            return [item_id]

        def items_with_platform(self, ids, **kwargs):
            return [(SimpleNamespace(id=item_id), "INSTAGRAM")]

    class Session:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def rollback(self):
            events.append("rollback")

    class Service:
        def __init__(self, db):
            pass

        def register(self, output, path):
            events.append("register" + output)

    monkeypatch.setattr(module, "guard_database", lambda *a, **kw: None)
    monkeypatch.setattr(module, "Output01StorageRepository", Repo)
    monkeypatch.setattr(module, "Session", Session)
    monkeypatch.setattr(module, "AuxiliaryStorageService", Service)
    monkeypatch.setattr(
        module.sa, "create_engine", lambda *a, **kw: SimpleNamespace(dispose=lambda: None)
    )
    monkeypatch.setattr(
        module,
        "load_policy",
        lambda: SimpleNamespace(creators=set(), excluded_creators=set(), posts=set()),
    )
    monkeypatch.setattr(output01_shadow, "after_sync", lambda *a, **kw: events.append("01"))

    def classify(db, items, platforms, output, *args):
        events.append(output)
        if output == "03":
            raise RuntimeError("fixture failure")
        return {"processed": 1}

    monkeypatch.setattr(module, "classify_batch", classify)
    url = SimpleNamespace(render_as_string=lambda **kw: "fixture-local-only")
    db = SimpleNamespace(get_bind=lambda: SimpleNamespace(engine=SimpleNamespace(url=url)))
    assert module.after_account_sync(db, "account", submit=lambda job: job()) == {
        "status": "queued"
    }
    assert events == ["01", "register03", "03", "rollback", "register02", "02"]
