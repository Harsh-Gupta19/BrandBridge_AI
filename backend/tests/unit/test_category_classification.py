"""Offline fixtures: leakage, Unicode, saved split reuse, selection and local reports."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("matplotlib")

from app.ml.evaluation.category_classification import evaluate, write_report
from app.ml.evaluation.category_diagnostics import nutrition_diagnostics
from app.ml.inference.category_classification import (
    load_artifact,
    predict_captions,
    prediction_scores,
)
from app.ml.training.category_classification.category_classification_method_01_TF_IDF.model import (
    build_pipeline,
    candidates,
)
from app.ml.training.category_classification.config import METHOD, ExperimentConfig, SourceConfig
from app.ml.training.category_classification.dataset import (
    assign_splits,
    load_dataset,
    prepare_frame,
    save_dataset,
)
from app.ml.training.category_classification.runner import run_experiment
from app.ml.training.category_classification.text import clean_caption, unicode_tokens
from app.repositories.category_dataset_repo import POOL_QUERY, read_frozen_pool


@pytest.fixture
def rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "post_id": f"{category}{i}",
                "creator_id": f"{category}{i}",
                "caption": f"{word} {i} <script>alert('x')</script>",
                "category": category,
                "creator_role": "pool",
                "data_provenance": "SYNTHETIC",
            }
            for category, word in [("food", "खाना recipe"), ("travel", "घूमना travel")]
            for i in range(8)
        ]
    )


def configuration(tmp_path: Path, **kwargs) -> ExperimentConfig:
    return ExperimentConfig(
        output_root=str(tmp_path / "outputs"), dataset_dir=str(tmp_path / "dataset"), **kwargs
    )


def test_unicode_cleaning_and_tokenization() -> None:
    caption = "  हिंदी  mein #खाना https://example.com @chef 👩🏽‍🍳 🇮🇳 1️⃣ !!!  "
    cleaned = clean_caption(caption)
    assert cleaned == "हिंदी mein #खाना BBURL BBMENTION 👩🏽‍🍳 🇮🇳 1️⃣ !!!"
    assert unicode_tokens(cleaned) == [
        "हिंदी",
        "mein",
        "#खाना",
        "BBURL",
        "BBMENTION",
        "👩🏽‍🍳",
        "🇮🇳",
        "1️⃣",
    ]
    assert unicode_tokens("!!! ...") == []
    assert unicode_tokens("hello खाना 👨‍👩‍👧‍👦", include_emoji=False) == ["hello", "खाना"]
    assert clean_caption("cafe\u0301\n नमस्ते") == "café नमस्ते"
    assert clean_caption("") == ""


def test_protected_data_and_conflicting_duplicates(rows, tmp_path) -> None:
    additions = pd.DataFrame(
        [
            {
                **rows.iloc[0].to_dict(),
                "post_id": "protected",
                "creator_id": "heldout",
                "creator_role": "test_only",
                "caption": "secret test caption",
            },
            {**rows.iloc[0].to_dict(), "post_id": "duplicate", "creator_id": "linked"},
            {**rows.iloc[1].to_dict(), "post_id": "conflict", "category": "travel"},
            {**rows.iloc[2].to_dict(), "post_id": "blank", "caption": " "},
            {**rows.iloc[3].to_dict(), "post_id": "unlabelled", "category": None},
        ]
    )
    frame, audit = prepare_frame(pd.concat([rows, additions]), configuration(tmp_path))
    assert "protected" not in set(frame.post_id)
    assert "secret test caption" not in frame.original_caption.tolist()
    assert audit["non_pool_records_not_retained"] == 1
    assert audit["conflicting_caption_groups"] == 1
    assert "exact_duplicate" in frame.exclusion_reason.tolist()
    assert "missing_or_blank_caption" in frame.exclusion_reason.tolist()
    assert "missing_or_blank_label" in frame.exclusion_reason.tolist()
    for column in ["creator_id", "group_id", "caption_hash"]:
        assert not set(frame.loc[frame.split == "Train", column]) & set(
            frame.loc[frame.split == "Development", column]
        )


def test_identity_groups_and_deterministic_reuse(rows, tmp_path) -> None:
    rows["identity_group"] = rows.creator_id
    rows.loc[0:1, "identity_group"] = "same-person"
    config = configuration(tmp_path)
    destination = Path(config.dataset_dir)
    save_dataset(rows, destination, config, {"fixture": True})
    frame, metadata, audit = load_dataset(destination)
    assigned = frame.set_index("post_id").split
    assert assigned.iloc[0] == assigned.iloc[1]
    assert metadata["split_hash"]
    assert audit["training_allowed"]
    assert set(frame.split) == {"Train", "Development"}
    eligible = frame[frame.included]
    assert assign_splits(eligible, config).tolist() == eligible.split.tolist()
    with pytest.raises(FileExistsError):
        save_dataset(rows, destination, config, {})
    (destination / "split_manifest.csv").write_text("tampered")
    with pytest.raises(ValueError, match="fingerprint"):
        load_dataset(destination)


@pytest.mark.parametrize("mode", ["word", "character", "word_plus_character"])
def test_train_only_features_and_roundtrip(mode, tmp_path) -> None:
    config = configuration(tmp_path, feature_mode=mode)
    settings = {**candidates(config, tune=False)[0], "min_df": 1}
    model = build_pipeline(config, settings)
    model.fit(
        ["food खाना", "food recipe", "travel घूमना", "travel tour"],
        ["food", "food", "travel", "travel"],
    )
    features = model.named_steps["tfidf"]
    names = features.get_feature_names_out()
    before = names.copy()
    assert not any("zzheldoutzz" in name for name in names)
    if mode == "word":
        vocabulary = features.vocabulary_.copy()
        idf = features.idf_.copy()
    model.predict(["zzheldoutzz unseen Development"])
    np.testing.assert_array_equal(before, features.get_feature_names_out())
    if mode == "word":
        assert features.vocabulary_ == vocabulary
        np.testing.assert_array_equal(idf, features.idf_)
    artifact = {"pipeline": model, "labels": list(model.classes_), "method_id": METHOD}
    path = tmp_path / "pipeline.joblib"
    joblib.dump(artifact, path)
    restored = load_artifact(path)
    assert predict_captions(restored, ["खाना recipe"]) == predict_captions(
        artifact, ["खाना recipe"]
    )


@pytest.mark.parametrize(
    "labels", [["food", "food", "travel", "travel"], ["food", "food", "travel", "tech"]]
)
def test_svm_native_scores_roundtrip_and_no_probabilities(tmp_path, labels) -> None:
    config = configuration(tmp_path, model_type="linear_svm")
    parameters = {**candidates(config, tune=False)[0], "min_df": 1, "max_iter": 5000}
    model = build_pipeline(config, parameters)
    text = ["food खाना", "food recipe", "travel घूमना", "tech devices"]
    model.fit(text, labels)
    kind, scores = prediction_scores(model, text)
    assert kind == "decision_scores" and scores.shape == (4, len(model.classes_))
    assert not hasattr(model, "predict_proba")
    with pytest.raises(ValueError, match="unavailable for uncalibrated"):
        nutrition_diagnostics(model, pd.DataFrame(), seed=42)
    np.testing.assert_array_equal(model.classes_[scores.argmax(axis=1)], model.predict(text))
    artifact = {
        "pipeline": model,
        "labels": list(model.classes_),
        "method_id": METHOD,
        "model_type": "linear_svm",
        "score_type": "decision_scores",
    }
    joblib.dump(artifact, tmp_path / "svm.joblib")
    result = predict_captions(load_artifact(tmp_path / "svm.joblib"), ["food recipe"])
    assert "decision_scores" in result[0] and "probabilities" not in result[0]
    assert result == predict_captions(artifact, ["food recipe"])


def test_svm_run_persists_decision_scores_and_labels(rows, tmp_path) -> None:
    config = configuration(tmp_path, model_type="linear_svm", search={"C": [0.1, 0.5]})
    config.fixed["max_iter"] = 5000
    save_dataset(rows, Path(config.dataset_dir), config, {"fixture": True})
    directory = run_experiment(config, tune=True, command=["fixture-only-svm"])
    predictions = pd.read_parquet(directory / "predictions.parquet")
    artifact = load_artifact(directory / "pipeline.joblib")
    assert not any(column.startswith("probability__") for column in predictions)
    assert [c for c in predictions if c.startswith("decision_score__")] == [
        f"decision_score__{label}" for label in artifact["labels"]
    ]
    assert artifact["model_type"] == "linear_svm" and artifact["score_type"] == "decision_scores"
    metrics = json.loads((directory / "metrics.json").read_text())
    assert metrics["score_type"] == "decision_scores" and metrics["model_type"] == "linear_svm"
    assert "uncalibrated margins, not probabilities" in (directory / "report.html").read_text()
    for i in range(2):
        candidate = pd.read_parquet(directory / f"candidate_{i:03d}_predictions.parquet")
        assert not any(column.startswith("probability__") for column in candidate)


def test_metrics_fixed_labels_and_creator_average() -> None:
    data = pd.DataFrame({"category": ["a", "a", "b"], "creator_id": ["one", "one", "two"]})
    metrics, table, matrix = evaluate(data, ["a", "b", "b"], ["a", "b", "missing"])
    assert metrics["accuracy"] == pytest.approx(2 / 3)
    assert metrics["creator_average_accuracy"] == pytest.approx(0.75)
    assert metrics["macro_f1"] == pytest.approx(4 / 9)
    assert table.iloc[2].support == 0
    assert matrix.shape == (3, 3)


def test_grid_is_bounded_and_source_has_no_fallback(tmp_path, monkeypatch) -> None:
    config = configuration(tmp_path, max_candidates=1)
    with pytest.raises(ValueError, match="exceeds"):
        candidates(config, tune=True)
    monkeypatch.delenv("BB_CATEGORY_DB_PASSWORD", raising=False)
    monkeypatch.setenv("DATABASE_URL", "application-must-never-be-read")
    with pytest.raises(ValueError, match="no application DB fallback"):
        read_frozen_pool(SourceConfig())
    assert "r.role = 'pool'" in POOL_QUERY
    assert "campaign" not in POOL_QUERY


def test_explicit_candidates_are_ordered_bounded_and_exclusive(tmp_path) -> None:
    config = configuration(tmp_path, search={}, candidate_list=[{}, {"C": 0.25}, {"min_df": 1}])
    settings = candidates(config, tune=True)
    assert [row["C"] for row in settings] == [1.0, 0.25, 1.0]
    assert [row["min_df"] for row in settings] == [2, 2, 1]
    assert len(candidates(config, tune=False)) == 1
    config.max_candidates = 2
    with pytest.raises(ValueError, match="exceeds"):
        candidates(config, tune=True)
    config.max_candidates = 8
    config.search = {"C": [1.0]}
    with pytest.raises(ValueError, match="search must be empty"):
        candidates(config, tune=True)
    config.search = {}
    config.candidate_list = []
    with pytest.raises(ValueError, match="nonempty"):
        candidates(config, tune=True)
    config.candidate_list = [{"unknown": 2}]
    with pytest.raises(ValueError, match="Unsupported"):
        candidates(config, tune=True)


def test_complete_fixture_run_and_html_escaping(rows, tmp_path) -> None:
    config = configuration(tmp_path)
    save_dataset(rows, Path(config.dataset_dir), config, {"fixture": True})
    directory = run_experiment(config, tune=True, command=["fixture-only"])
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["status"] == "complete"
    assert manifest["evaluation_split"] == "Development"
    assert not manifest["refit_train_plus_development"]
    assert len(pd.read_csv(directory / "tuning_results.csv")) == 2
    for index in range(2):
        candidate = json.loads((directory / f"candidate_{index:03d}_metrics.json").read_text())
        assert candidate["converged"]
        assert candidate["evaluation_split"] == "Development"
        assert "SYNTHETIC" in candidate["by_record_provenance"]
        assert (directory / f"candidate_{index:03d}_pipeline.joblib").exists()
        saved = pd.read_parquet(directory / f"candidate_{index:03d}_predictions.parquet")
        assert set(saved.post_id) == set(pd.read_parquet(directory / "predictions.parquet").post_id)
    assert (directory / "report.html").exists()
    assert "<script>" not in (directory / "report.html").read_text()
    predictions = pd.read_parquet(directory / "predictions.parquet")
    snapshot = pd.read_parquet(Path(config.dataset_dir) / "dataset.parquet")
    assert set(predictions.post_id) == set(snapshot.loc[snapshot.split == "Development", "post_id"])
    assert (directory.parent / "comparison_register" / f"{directory.name}.json").exists()


def test_unconverged_candidate_is_not_selected(rows, tmp_path) -> None:
    config = configuration(tmp_path)
    config.fixed["max_iter"] = 1
    save_dataset(rows, Path(config.dataset_dir), config, {"fixture": True})
    with pytest.raises(ValueError, match="No converged candidate"):
        run_experiment(config, tune=False, command=["fixture-only"])
    manifest_path = next(Path(config.output_root).glob("*/manifest.json"))
    assert json.loads(manifest_path.read_text())["status"] == "failed"
    table = pd.read_csv(manifest_path.parent / "tuning_results.csv")
    assert table.iloc[0].status == "unconverged"
    assert "ConvergenceWarning" in table.iloc[0].warnings


def test_error_table_escapes_captions(tmp_path) -> None:
    data = pd.DataFrame({"category": ["a", "b"], "creator_id": ["one", "two"]})
    metrics, table, matrix = evaluate(data, ["b", "a"], ["a", "b"])
    predictions = pd.DataFrame(
        {
            "post_id": ["1", "2"],
            "creator_id": ["one", "two"],
            "original_caption": ["<script>alert(1)</script>", "खाना 😋"],
            "true_category": ["a", "b"],
            "predicted_category": ["b", "a"],
            "correctness": [False, False],
        }
    )
    write_report(
        tmp_path,
        {"selected": metrics, "majority_baseline": metrics, "runtime": {}},
        table,
        matrix,
        predictions,
        pd.DataFrame([{"status": "converged"}]),
        {"splits": {}},
        {},
        ["fixture-only"],
        10,
    )
    report = (tmp_path / "report.html").read_text()
    assert "&lt;script&gt;" in report
    assert "<script>" not in report
    assert "खाना 😋" in report


def test_unknown_roles_and_single_group_fail_closed(rows, tmp_path) -> None:
    config = configuration(tmp_path)
    rows.loc[0, "creator_role"] = "unknown"
    with pytest.raises(ValueError, match="Unknown creator role"):
        prepare_frame(rows, config)
    rows["creator_role"] = "pool"
    rows["identity_group"] = "same-person"
    with pytest.raises(ValueError, match="independent groups"):
        prepare_frame(rows, config)


def test_failed_candidate_is_recorded_and_cannot_win(rows, tmp_path) -> None:
    config = configuration(tmp_path, search={"C": [-1.0, 1.0]})
    save_dataset(rows, Path(config.dataset_dir), config, {"fixture": True})
    directory = run_experiment(config, tune=True, command=["fixture-only"])
    leaderboard = pd.read_csv(directory / "tuning_results.csv")
    assert leaderboard.status.tolist() == ["failed", "converged"]
    metrics = json.loads((directory / "metrics.json").read_text())
    assert metrics["selected_candidate_id"] == 1


def test_reader_uses_read_only_and_pool_query(monkeypatch, rows) -> None:
    """Simulate schema inspection without any network or database dependency."""
    from app.repositories import category_dataset_repo as repository

    class Cursor:
        query = ""
        calls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, query):
            self.query = query
            self.calls.append(query)

        def fetchone(self):
            if "transaction_read_only" in self.query:
                return {"transaction_read_only": "on"}
            if "protected_identity_links" in self.query:
                return {"protected_identity_links": 0}
            if "orphan_posts" in self.query:
                return {"orphan_posts": 0}
            return {"server_version": "fixture postgres"}

        def fetchall(self):
            if "information_schema" in self.query:
                return [
                    {
                        "table_schema": name.split(".")[0],
                        "table_name": name.split(".")[1],
                        "column_name": column,
                    }
                    for name, columns in repository.FIELDS.items()
                    for column in columns
                ]
            if "SELECT DISTINCT role" in self.query:
                return [{"role": "pool"}, {"role": "test_only"}]
            if "labelled_posts" in self.query:
                return [{"role": "pool", "labelled_posts": len(rows)}]
            assert self.query == POOL_QUERY
            return rows.to_dict("records")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def cursor(self):
            return Cursor()

    def connect(**kwargs):
        assert kwargs["host"] == "127.0.0.1" and kwargs["port"] == 5433
        assert kwargs["user"] == "trainer"
        assert "default_transaction_read_only=on" in kwargs["options"]
        return Connection()

    monkeypatch.setenv("BB_CATEGORY_DB_PASSWORD", "fixture-not-a-secret")
    monkeypatch.setattr(repository.psycopg, "connect", connect)
    frame, metadata = read_frozen_pool(SourceConfig())
    assert len(frame) == len(rows)
    assert metadata["transaction_read_only"]
    assert Cursor.calls[0] == "SET TRANSACTION READ ONLY"
    assert "fixture-not-a-secret" not in json.dumps(metadata)
    assert "pair_labels" not in " ".join(Cursor.calls)
