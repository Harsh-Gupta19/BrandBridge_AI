"""Offline console fixtures: adapter stubs, no large models, database or network."""

from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.ml.inference.category_console import worker
from app.ml.inference.category_console.adapters import CandidateAdapter
from app.ml.inference.category_console.catalog import Catalog, resident
from app.ml.inference.category_console.service import ConsoleService
from app.ml.inference.category_console.storage import Store, csv_text, parse_csv
from app.ml.inference.category_console.web import create_app


class FakeCatalog:
    def __init__(self, path):
        self.path = path
        path.write_text("{}")
        original = Catalog()
        self.scenarios = original.scenarios
        self.candidates = {
            key: {"candidate_id": key, "run_id": "saved-run", "expected_artifact_sha256": {}}
            for key in ["good", "broken"]
        }

    def candidate(self, key):
        if key not in self.candidates:
            raise ValueError("Unknown registered candidate")
        return self.candidates[key]

    def map_prediction(self, original, scenario):
        return Catalog.map_prediction(self, original, scenario)

    def availability(self, key):
        return {"candidate_id": key, "reason": None, "artifacts_available": True}


class StubAdapter:
    device = "cpu"
    calls = []

    def __init__(self, catalog, key, device):
        if key == "broken":
            raise ValueError("Missing test encoder")

    def synchronize(self):
        pass

    def predict(self, captions):
        assert all(c.strip() for c in captions)
        self.calls.extend(captions)
        return [
            {
                "original_predicted_category": "food",
                "native_score": 0.7,
                "score_type": "logistic_regression_predicted_class_probability",
                "actual_device": "cpu",
                "token_count": 10,
                "truncated": False,
            }
            for _ in captions
        ]

    def unload(self):
        pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    catalog = FakeCatalog(tmp_path / "register.json")
    store = Store(tmp_path / "sessions")
    service = ConsoleService(store, catalog)
    monkeypatch.setattr(worker, "Catalog", lambda: catalog)
    monkeypatch.setattr(worker, "CandidateAdapter", StubAdapter)
    StubAdapter.calls = []
    return service, store, catalog


def session(store):
    rows = parse_csv('id,caption\nx,"Hello\nworld 😀"\nx,"आज घूमने चले"\nx,\n', "caption", "id")
    return store.create(rows, {"candidates": ["good", "broken"], "status": "running"})


def test_csv_identity_order_unicode_and_blanks(setup):
    service, store, catalog = setup
    key = session(store)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    rows = service.results(key, "original_23")["results"]
    assert [r["row_position"] for r in rows] == [0, 1, 2]
    assert len({r["row_id"] for r in rows}) == 3
    assert [r["user_id"] for r in rows] == ["x"] * 3
    assert rows[0]["original_caption"] == "Hello\nworld 😀"
    assert rows[1]["original_caption"] == "आज घूमने चले"
    assert rows[-1]["status"] == "skipped" and len(StubAdapter.calls) == 2


def test_scenario_remap_never_calls_model(setup):
    service, store, _ = setup
    key = session(store)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    before = len(StubAdapter.calls)
    first = service.results(key, "original_23")
    second = service.results(key, "reduced_11")
    assert first["results"][0]["mapped_category"] == "food"
    assert second["results"][0]["mapped_category"] == "food_nutrition"
    assert len(StubAdapter.calls) == before


def test_excluded_prediction_visible(setup):
    service, _, _ = setup
    mapped = service.catalog.map_prediction("parenting", "reduced_11")
    assert mapped["mapped_category"] is None
    assert mapped["mapping_status"] == "outside_reduced_taxonomy"
    assert "original prediction: parenting" in mapped["mapping_message"]


def test_partial_failure_preserves_prior_candidate(setup):
    service, store, _ = setup
    key = session(store)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    worker.execute(store.directory(key), "broken", 1, "cpu", 1)
    rows = service.results(key, "original_23")["results"]
    assert len(rows) == 6
    assert rows[0]["status"] == "success" and rows[1]["status"] == "error"
    assert rows[0]["row_id"] == rows[1]["row_id"]


def test_all_blank_never_loads_adapter(setup, monkeypatch):
    _, store, _ = setup
    key = store.create([{"position": 0, "user_id": None, "caption": "  "}], {})

    def fail(*_):
        raise AssertionError("Blank input loaded a model")

    monkeypatch.setattr(worker, "CandidateAdapter", fail)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    assert store.predictions(key)[0]["status"] == "skipped"


def test_cancellation_between_batches(setup, monkeypatch):
    service, store, _ = setup
    key = session(store)
    directory = store.directory(key)

    class Cancelling(StubAdapter):
        def predict(self, captions):
            result = super().predict(captions)
            (directory / "cancel").touch()
            return result

    monkeypatch.setattr(worker, "CandidateAdapter", Cancelling)
    worker.execute(directory, "good", 0, "cpu", 1)
    assert len(store.predictions(key)) == 1
    assert json.loads((directory / "worker_00.json").read_text())["status"] == "cancelled"


def test_reviews_separate_from_predictions(setup):
    service, store, _ = setup
    key = session(store)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    before = (store.directory(key) / "candidate_00.jsonl").read_bytes()
    row = store.predictions(key)[0]
    review = service.review(
        key,
        {
            "row_id": row["row_id"],
            "scenario_id": "reduced_11",
            "preferred_category": "travel",
            "note": "Ambiguous 😀",
            "reviewer": "Tester",
        },
    )
    assert review["caption_sha256"] == row["caption_sha256"]
    assert (store.directory(key) / "candidate_00.jsonl").read_bytes() == before
    assert len(store.reviews(key)) == 1


@pytest.mark.parametrize("value", ["=1+1", " +SUM(A1)", "@evil", "-1+2", "\t=cmd"])
def test_spreadsheet_escape(value):
    exported = csv_text([{"caption": value}])
    assert "'" + value in exported
    assert json.loads(json.dumps({"caption": value}, ensure_ascii=False))["caption"] == value


def test_no_arbitrary_candidate_paths_or_session_paths(setup):
    service, store, _ = setup
    with pytest.raises(ValueError):
        service.catalog.candidate("/tmp/model.joblib")
    with pytest.raises(ValueError):
        store.directory("../outside")


def test_single_blank_duplicate_candidates_and_limits(setup):
    service, _, _ = setup
    with pytest.raises(ValueError, match="nonblank"):
        service.submit(["good"], "cpu", "original_23", 1, caption=" ")
    with pytest.raises(ValueError, match="unique"):
        service.submit(["good", "good"], "cpu", "original_23", 1, caption="hi")
    with pytest.raises(ValueError, match="500"):
        parse_csv("caption\n" + "x\n" * 501, "caption", None)


def test_native_sklearn_predict_preserved_over_argmax():
    adapter = CandidateAdapter.__new__(CandidateAdapter)
    adapter.method = "category_classification_method_02_FROZEN_EMBEDDINGS"
    adapter.device = "cpu"

    class Encoder:
        def lengths(self, x):
            return [10] * len(x)

        def encode(self, x):
            return np.ones((len(x), 2))

    class Classifier:
        classes_ = ["food", "nutrition"]

        def predict(self, x):
            return np.array(["nutrition"] * len(x))

        def predict_proba(self, x):
            return np.array([[0.5, 0.5]] * len(x))

    adapter.encoder = Encoder()
    adapter.classifier = Classifier()
    row = adapter.predict(["Hello"])[0]
    assert row["original_predicted_category"] == "nutrition"
    assert row["native_score"] == 0.5
    assert row["score_type"] == "logistic_regression_predicted_class_probability"


def test_sparse_placeholder_not_read(tmp_path):
    p = tmp_path / "weights"
    p.touch()
    with p.open("wb") as f:
        f.truncate(2 * 1024 * 1024)
    assert not resident(p)


def test_routes_xss_is_data_and_cross_origin_rejected(setup):
    service, store, _ = setup
    client = TestClient(create_app(service))
    assert client.get("/").status_code == 200
    assert (
        client.get("/api/catalog", headers={"Origin": "https://other.example"}).status_code == 403
    )
    assert (
        client.post("/api/sessions", json={"caption": "", "candidates": ["good"]}).status_code
        == 400
    )
    payload = "</script><img src=x onerror=alert(1)> 😀"
    key = store.create([{"position": 0, "user_id": "x", "caption": payload}], {})
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    response = client.get(f"/api/sessions/{key}")
    assert response.status_code == 200
    assert response.json()["data"]["results"][0]["original_caption"] == payload
    assert "script-src" in response.headers["Content-Security-Policy"]


def test_missing_dependencies_status(monkeypatch):
    catalog = Catalog()
    monkeypatch.setattr(
        "app.ml.inference.category_console.catalog.importlib.util.find_spec", lambda _: None
    )
    assert (
        "Missing optional dependencies"
        in catalog.availability("method01_logistic_regression")["reason"]
    )


def test_console_active_scenario_and_no_repeat_inference(setup):
    service, store, _ = setup
    assert service.inventory()["active_scenarios"] == ["original_23", "reduced_12"]
    assert (
        service.catalog.map_prediction("lifestyle", "reduced_12")["mapped_category"] == "lifestyle"
    )
    assert (
        service.catalog.map_prediction("beauty", "reduced_12")["mapped_category"]
        == "beauty_fashion"
    )
    key = session(store)
    worker.execute(store.directory(key), "good", 0, "cpu", 1)
    count = len(StubAdapter.calls)
    service.results(key, "reduced_12")
    assert len(StubAdapter.calls) == count
