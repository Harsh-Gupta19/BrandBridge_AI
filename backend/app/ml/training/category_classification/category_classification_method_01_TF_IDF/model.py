"""Build pickle-safe scikit-learn pipelines and bounded explicit candidate grids."""

from __future__ import annotations

from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import ParameterGrid
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from app.ml.training.category_classification.config import ExperimentConfig
from app.ml.training.category_classification.text import CaptionCleaner, WordTokenizer

PARAMETERS = {
    "feature_mode",
    "word_ngram_range",
    "char_ngram_range",
    "min_df",
    "max_df",
    "max_features",
    "sublinear_tf",
    "C",
    "class_weight",
    "max_iter",
}


def candidates(config: ExperimentConfig, *, tune: bool) -> list[dict[str, Any]]:
    """Bound candidate count before materialising/fitting; no implicit cross-validation."""
    explicit = config.candidate_list
    if explicit is not None and (not explicit or config.search):
        raise ValueError("candidate_list must be nonempty and search must be empty")
    unknown = (
        set(config.fixed)
        | set(config.search)
        | {key for override in (explicit or []) for key in override}
    ) - PARAMETERS
    if unknown:
        raise ValueError(f"Unsupported hyperparameters: {sorted(unknown)}")
    # Explicit lists preserve author order and avoid a Cartesian explosion.
    grid = (
        explicit if tune and explicit is not None else ParameterGrid(config.search if tune else {})
    )
    if len(grid) > config.max_candidates:
        raise ValueError(
            f"Planned {len(grid)} candidates exceeds max_candidates={config.max_candidates}"
        )
    return [
        {"feature_mode": config.feature_mode, **config.fixed, **parameters} for parameters in grid
    ]


def build_pipeline(config: ExperimentConfig, parameters: dict[str, Any]) -> Pipeline:
    """All learned transforms fit within this pipeline on Train captions only."""
    shared = {k: parameters[k] for k in ["min_df", "max_df", "max_features", "sublinear_tf"]}
    shared["lowercase"] = config.cleaning.lowercase
    word = TfidfVectorizer(
        **shared,
        analyzer="word",
        token_pattern=None,
        tokenizer=WordTokenizer(config.cleaning.include_emoji),
        ngram_range=tuple(parameters["word_ngram_range"]),
    )
    character = TfidfVectorizer(
        **shared,
        analyzer="char",
        ngram_range=tuple(parameters["char_ngram_range"]),
    )
    mode = parameters["feature_mode"]
    if mode not in {"word", "character", "word_plus_character"}:
        raise ValueError("Unknown feature mode")
    features = (
        FeatureUnion([("word", word), ("character", character)])
        if mode == "word_plus_character"
        else word
        if mode == "word"
        else character
    )
    classifier = (
        LinearSVC(
            C=parameters["C"],
            class_weight=parameters["class_weight"],
            max_iter=parameters["max_iter"],
            random_state=config.seed,
            dual="auto",
        )
        if config.model_type == "linear_svm"
        else LogisticRegression(
            C=parameters["C"],
            class_weight=parameters["class_weight"],
            max_iter=parameters["max_iter"],
            random_state=config.seed,
            solver="lbfgs",
        )
    )
    return Pipeline(
        [("cleaning", CaptionCleaner()), ("tfidf", features), ("classifier", classifier)]
    )
