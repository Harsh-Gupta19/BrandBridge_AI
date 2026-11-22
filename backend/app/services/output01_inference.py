"""Inference-only service adapter; marketplace persistence remains a future decision."""

from __future__ import annotations

from typing import Any, Generic, Protocol, TypeVar

RowT = TypeVar("RowT")


class Output01Predictor(Protocol[RowT]):
    def predict_batch(self, records: list[dict[str, Any]]) -> list[RowT]: ...


class Output01InferenceService(Generic[RowT]):  # noqa: UP046 -- preserve Python3.11 portable compatibility.
    """Injected optional predictor, with no transaction, SQL, routes or model downloads."""

    def __init__(self, predictor: Output01Predictor[RowT]):
        self._predictor = predictor

    def predict_batch(self, records: list[dict[str, Any]]) -> list[RowT]:
        return self._predictor.predict_batch(records)
