"""What the pair engine returns: features, the pair result and the ``components`` contract stored
in match_scores.components (Matching v3.1 design §8).

Layer rule: Pydantic only; no SQLAlchemy.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Feature(BaseModel):
    """One scored signal, always in 0-1. ``contribution`` is ``weight x value``; a missing signal
    carries the neutral prior as its value and confidence 0, and its weight is not moved."""

    model_config = ConfigDict(frozen=True)

    name: str
    raw: float | str | None = None  # the measured value before scaling; None when missing
    value: float = Field(ge=0, le=1)
    weight: float = Field(ge=0, le=1)
    contribution: float
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = []
    note: str | None = None  # why it is missing, or how it was read


class EvidenceItem(BaseModel):
    """A fact shown with the score; one match_evidence row when the result is stored."""

    model_config = ConfigDict(frozen=True)

    id: str  # stable for the same pair and fact
    kind: str  # SEMANTIC | CLUSTER | PRICE | REACH | ENGAGEMENT | PREFERENCE | ... | INFO
    label: str
    value_text: str | None = None
    value_numeric: float | None = None
    source: str | None = None  # oauth | public | creator | brand
    source_table: str | None = None
    source_id: UUID | None = None


class Versions(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule: str
    rule_config_sha256: str
    scoring: str
    scoring_config_sha256: str
    gate: str
    feature: str
    budget: str
    followers: str
    taxonomy: str
    encoder: str  # name@revision
    encoder_revision: str
    campaign_representation_version: str | None = None
    content_model_ids: list[str] = []
    # reach_fit / engagement percentiles: over which creators, and how many had a count
    pool: str = "none"
    pool_size: int = 0
    run_id: str | None = None


class Coverage(BaseModel):
    """Sum of weight x confidence per side: how much of the score rests on real evidence."""

    model_config = ConfigDict(frozen=True)

    brand: float
    creator: float


class Gate(BaseModel):
    model_config = ConfigDict(frozen=True)

    threshold: float
    state: str  # PASS | BELOW
    discover: str | None = None  # "badge" (unlikely to accept) when below the gate
    opportunities: str | None = None  # "demote" (worth a look) when below the gate


class Price(BaseModel):
    model_config = ConfigDict(frozen=True)

    band: str
    ask: float | None = None
    budget: float | None = None
    limit: float | None = None
    overrun_inr: float | None = None
    overrun_pct: float | None = None
    strict: bool = False


class Components(BaseModel):
    """match_scores.components."""

    model_config = ConfigDict(frozen=True)

    versions: Versions
    brand: list[Feature] = []
    creator: list[Feature] = []
    coverage: Coverage | None = None
    gate: Gate | None = None
    price: Price | None = None
    rules: dict[str, list[str]]  # PASS / REVIEW / FAIL / SKIPPED -> rule codes
    content: dict[str, Any]  # {"used": bool, "reason": str, ...}
    info: list[dict[str, Any]] = []  # notes shown as information; never part of a score


class PairResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    campaign_id: UUID
    creator_id: UUID
    status: str  # ELIGIBLE | REVIEW | EXCLUDED
    eligibility_status: str  # PASS | REVIEW_REQUIRED | FAIL (match_scores.eligibility_status)
    scored: bool
    brand_side_score: float | None = None  # Sb
    creator_side_score: float | None = None  # Sc
    reciprocal_score: float | None = None  # Sr
    semantic_score: float | None = None  # profile similarity, 0-1
    objective: str | None = None  # match_scores.scoring_profile
    components: Components
    evidence: list[EvidenceItem] = []
