"""Versioned matching configuration: every number that filters or ranks comes from a YAML file.

Three files in ``app/core/matching/config/`` (a plain data directory, not a package):

    eligibility-v4.yaml   the rules R1..R13 and what each outcome means
    scoring-v1.yaml       hand weights: brand side per campaign objective, creator side, content fit
    gate.yaml             the creator-side gate

``load_matching_config()`` reads and validates them once (cached). Each file carries its
``version`` (which must equal the file name) and the SHA-256 of its raw bytes; ``combined_sha256``
covers all three, so a score can store exactly which configuration produced it.

Validation fails loudly (``MatchingConfigError``) when: a file is missing, repeats a key or names
another version; an objective's weights do not sum to 1 (tolerance 1e-9) or a weight is negative;
the objectives are not exactly the campaign objectives; a rule code is unknown, missing or does
not match its key; or an ``R14`` / ``AUDIENCE`` entry appears (removed on 24 Nov 2026: no audience
demographics are stored).
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.schemas.campaign import CampaignObjective

CONFIG_DIR = Path(__file__).with_name("config")
ELIGIBILITY_NAME = "eligibility-v4"
DEFAULT_SCORING_NAME = "scoring-v1"
GATE_FILE = "gate"  # gate.yaml; its version is inside the file (gate-v1)

OBJECTIVES = tuple(o.value for o in CampaignObjective)
RULE_CODES = (
    "GEOGRAPHY", "PLATFORM", "CONTENT_TYPE", "LANGUAGE", "BUDGET", "CREATOR_BLOCK", "AVAILABILITY",
    "FOLLOWERS", "COMPETITOR", "DEAL_MODEL", "CONTENT_RULES", "EXCLUSIVITY", "WORKLOAD",
)  # R1..R13 in this order
BRAND_COMPONENTS = (
    "content_fit", "category_fit", "reach_fit", "engagement", "cluster_engagement",
    "authenticity", "budget_fit",
)
CREATOR_COMPONENTS = (
    "category_pref", "pay_fit", "deal_model_fit", "rules_fit", "values_fit", "workload_fit",
    "brand_pref",
)
SUM_TOLERANCE = 1e-9
_RULE_KEY = re.compile(r"^R(\d+)_([A-Z_]+)$")
_REMOVED = re.compile(r"^R14(_|$)|AUDIENCE", re.IGNORECASE)


class MatchingConfigError(ValueError):
    """A matching config file is missing or invalid."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _weights(values: dict[str, float], expected: tuple[str, ...], what: str) -> dict[str, float]:
    if set(values) != set(expected):
        raise ValueError(f"{what}: components must be exactly {list(expected)}, got {sorted(values)}")
    negative = sorted(k for k, v in values.items() if v < 0)
    if negative:
        raise ValueError(f"{what}: negative weight for {negative}")
    total = math.fsum(values.values())
    if abs(total - 1.0) > SUM_TOLERANCE:
        raise ValueError(f"{what}: weights sum to {total!r}, not 1")
    return values


# ---- eligibility ----------------------------------------------------------------------------


class RuleConfig(BaseModel):
    """One rule: its code and mode are checked; its other settings are kept as written."""

    model_config = ConfigDict(frozen=True, extra="allow")

    code: str
    mode: Literal["hard", "soft"]

    @property
    def settings(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class EligibilityConfig(_Model):
    version: str
    evaluate_all_rules: bool
    status_from_outcomes: dict[str, str]
    rules: dict[str, RuleConfig]

    @model_validator(mode="after")
    def _rules_are_r1_to_r13(self) -> EligibilityConfig:
        seen: list[str] = []
        for key, rule in self.rules.items():
            if _REMOVED.search(key) or _REMOVED.search(rule.code):
                raise ValueError(f"{key}: R14 / AUDIENCE was removed and must not be configured")
            match = _RULE_KEY.match(key)
            if rule.code not in RULE_CODES:
                raise ValueError(f"{key}: unknown rule code {rule.code!r}")
            number = RULE_CODES.index(rule.code) + 1
            if not match or int(match.group(1)) != number or match.group(2) != rule.code:
                raise ValueError(f"{key}: expected key R{number}_{rule.code} for code {rule.code}")
            seen.append(rule.code)
        missing = [c for c in RULE_CODES if c not in seen]
        if missing:
            raise ValueError(f"rules missing: {missing}")
        return self

    def rule(self, code: str) -> RuleConfig:
        for rule in self.rules.values():
            if rule.code == code:
                return rule
        raise KeyError(code)


# ---- scoring --------------------------------------------------------------------------------


class SimilarityRescale(_Model):
    low: float = Field(ge=0, le=1)
    high: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _low_below_high(self) -> SimilarityRescale:
        if not self.low < self.high:
            raise ValueError(f"similarity_rescale: low {self.low} must be below high {self.high}")
        return self


class ClusterSettings(_Model):
    """content_fit: how the best content cluster, the profile and the category share combine."""

    best_cluster: float = Field(ge=0)
    profile_sim: float = Field(ge=0)
    category_share: float = Field(ge=0)
    intent_fit: float = Field(ge=0)
    only_when_models_active: bool

    @model_validator(mode="after")
    def _sums_to_one(self) -> ClusterSettings:
        total = math.fsum((self.best_cluster, self.profile_sim, self.category_share,
                           self.intent_fit))
        if abs(total - 1.0) > SUM_TOLERANCE:
            raise ValueError(f"content_fit: weights sum to {total!r}, not 1")
        return self


class MissingValuePolicy(_Model):
    default_prior: float = Field(ge=0, le=1)
    reach_and_engagement_prior: str
    confidence_when_missing: float = Field(ge=0, le=1)
    reweight: Literal["never"]


class CategoryRelatedness(_Model):
    """How close two taxonomy category values are; read by app.core.taxonomy.normalise.related."""

    same_category: float = Field(ge=0, le=1)
    same_subcategory: float = Field(ge=0, le=1)
    sibling_subcategories: float = Field(ge=0, le=1)  # two subcategories of one category
    otherwise: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> CategoryRelatedness:
        if not self.otherwise <= self.sibling_subcategories <= self.same_category:
            raise ValueError(
                "category_relatedness: otherwise <= sibling_subcategories <= same_category"
            )
        return self


def taxonomy_intents() -> tuple[str, ...]:
    """The intent ids of the shared taxonomy file, "unclear" left out."""
    from app.core import taxonomy  # light; read lazily like the relatedness values

    return tuple(t["id"] for t in taxonomy.load()["terms"]
                 if t.get("kind") == "intent" and t["id"] != "unclear")


class IntentSettings(_Model):
    """Output01 intent in content_fit: the objective's wanted distribution and the brief words."""

    min_posts: int = Field(ge=1)
    word_boost: float = Field(ge=0, le=1)
    unknown_objective: str
    objectives: dict[str, dict[str, float]]
    brief_words: dict[str, list[str]]

    @model_validator(mode="after")
    def _known_ids_and_sums(self) -> IntentSettings:
        known = set(taxonomy_intents())
        if set(self.objectives) != set(OBJECTIVES):
            raise ValueError(f"intent.objectives must be exactly {list(OBJECTIVES)}")
        if self.unknown_objective not in self.objectives:
            raise ValueError("intent.unknown_objective must be one of the objectives")
        for objective, shares in self.objectives.items():
            unknown = set(shares) - known
            if unknown:
                raise ValueError(f"intent.objectives.{objective}: unknown intents {sorted(unknown)}")
            if any(v < 0 for v in shares.values()) or abs(math.fsum(shares.values()) - 1) > 1e-9:
                raise ValueError(f"intent.objectives.{objective}: shares must sum to 1")
        unknown = set(self.brief_words) - known
        if unknown:
            raise ValueError(f"intent.brief_words: unknown intents {sorted(unknown)}")
        return self


class RulesFit(_Model):
    """rules_fit from rule R11: its value when R11 passes or asks for a review; SKIPPED is missing."""

    r11_pass: float = Field(ge=0, le=1)
    r11_review: float = Field(ge=0, le=1)
    r11_skipped: Literal["missing"]


class ValuesFit(_Model):
    available: bool
    note: str


class HybridSettings(_Model):
    """HY (scoring-v3; docs/matching/hy_matching.md): for these objectives the brand side is
    ``b0_share`` x the objective's brand side (weights rescaled to sum 1, read with content models
    off: content_fit = profile similarity) + ``ca_share`` x content alignment."""

    b0_share: float = Field(ge=0, le=1)
    ca_share: float = Field(ge=0, le=1)
    objectives: tuple[str, ...]
    b0_content: Literal["profile_only"]

    @model_validator(mode="after")
    def _check(self) -> HybridSettings:
        if abs(self.b0_share + self.ca_share - 1.0) > SUM_TOLERANCE:
            raise ValueError("hybrid: b0_share + ca_share must be 1")
        unknown = set(self.objectives) - set(OBJECTIVES)
        if not self.objectives or unknown:
            raise ValueError(f"hybrid.objectives: unknown or empty {sorted(unknown)}")
        return self


class ScoringConfig(_Model):
    version: str
    feature_version: str
    similarity_rescale: SimilarityRescale
    missing_value_policy: MissingValuePolicy
    content_fit: ClusterSettings
    brand_side: dict[str, dict[str, float]]  # objective -> component -> weight
    creator_side: dict[str, float]
    category_relatedness: CategoryRelatedness
    rules_fit: RulesFit
    values_fit: ValuesFit
    intent: IntentSettings
    # Pay below the creator's minimum does not cap Sc. Measured 2 Dec 2026: capping would lower
    # 33,854 of 242,295 pairs (14%), move 11,205 out of the top 200, 303 of 534 campaigns.
    # Product decision pending.
    combine: Literal["harmonic"]
    # scoring-v2 and later (Phase 9): where learned weights came from (dataset hash, n, date,
    # metrics, status). Hand-weighted files have none.
    learned_from: dict[str, Any] | None = None
    # scoring-v3 (HY): the hybrid brand side for some objectives; None = plain weighted sums.
    hybrid: HybridSettings | None = None

    @model_validator(mode="before")
    @classmethod
    def _ignore_retired_cap(cls, data: Any) -> Any:
        """``creator_hard_boundary_cap`` (0.2) is still written in scoring-v1.yaml and
        scoring-v2.yaml but nothing reads it any more. It is dropped here, not deleted from the
        files: a file's sha256 is the identity of the registered model version (scoring-v2@<sha>),
        so editing the file would orphan the active weights row."""
        if isinstance(data, dict) and "creator_hard_boundary_cap" in data:
            return {k: v for k, v in data.items() if k != "creator_hard_boundary_cap"}
        return data

    @field_validator("brand_side")
    @classmethod
    def _brand_side(cls, value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        if set(value) != set(OBJECTIVES):
            raise ValueError(
                f"brand_side: objectives must be exactly {list(OBJECTIVES)}, got {sorted(value)}"
            )
        for objective, weights in value.items():
            if any(_REMOVED.search(k) for k in weights):
                raise ValueError(f"brand_side.{objective}: audience components were removed")
            _weights(weights, BRAND_COMPONENTS, f"brand_side.{objective}")
        return value

    @field_validator("creator_side")
    @classmethod
    def _creator_side(cls, value: dict[str, float]) -> dict[str, float]:
        if any(_REMOVED.search(k) for k in value):
            raise ValueError("creator_side: audience components were removed")
        return _weights(value, CREATOR_COMPONENTS, "creator_side")

    def brand_weights(self, objective: CampaignObjective | str) -> dict[str, float]:
        return dict(self.brand_side[CampaignObjective(objective).value])


# ---- gate -----------------------------------------------------------------------------------


class GateConfig(_Model):
    version: str
    creator_side_gate: float = Field(ge=0, le=1)
    opportunities_below_gate: Literal["demote"]
    discover_below_gate: Literal["badge"]


# ---- the loaded set -------------------------------------------------------------------------


class ConfigFile(_Model):
    """Where one part of the configuration came from."""

    file: str
    version: str
    sha256: str  # of the raw file bytes


class MatchingConfig(_Model):
    eligibility: EligibilityConfig
    scoring: ScoringConfig
    gate: GateConfig
    files: dict[str, ConfigFile]  # eligibility | scoring | gate
    combined_sha256: str

    @property
    def versions(self) -> dict[str, str]:
        return {part: f.version for part, f in self.files.items()}


class _UniqueKeyLoader(yaml.SafeLoader):
    """safe_load, but a repeated key is an error (YAML would silently keep the last one)."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=deep) for k, _ in node.value]
        repeated = sorted({str(k) for k in keys if keys.count(k) > 1})
        if repeated:
            raise yaml.constructor.ConstructorError(
                None, None, f"repeated key(s) {repeated}", node.start_mark
            )
        return super().construct_mapping(node, deep=deep)


def _read(path: Path, model: type[BaseModel], version: str | None) -> tuple[Any, ConfigFile]:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise MatchingConfigError(f"cannot read matching config {path.name}: {error}") from error
    try:
        data = yaml.load(raw, Loader=_UniqueKeyLoader)  # a SafeLoader subclass
        if not isinstance(data, dict):
            raise ValueError("the file must be a mapping")
        parsed = model.model_validate(data)
    except (yaml.YAMLError, ValidationError, ValueError) as error:
        raise MatchingConfigError(f"{path.name} is invalid: {error}") from error
    if version is not None and parsed.version != version:
        raise MatchingConfigError(f"{path.name} declares version {parsed.version!r}, not {version!r}")
    info = ConfigFile(file=path.name, version=parsed.version, sha256=hashlib.sha256(raw).hexdigest())
    return parsed, info


@lru_cache(maxsize=8)
def load_matching_config(name: str | None = None, directory: Path | None = None) -> MatchingConfig:
    """The validated configuration. ``name`` picks the scoring file (default ``scoring-v1``);
    ``directory`` is for tests. Cached per (name, directory): the files are read once."""
    base = Path(directory) if directory is not None else CONFIG_DIR
    scoring_name = name or DEFAULT_SCORING_NAME
    eligibility, e = _read(base / f"{ELIGIBILITY_NAME}.yaml", EligibilityConfig, ELIGIBILITY_NAME)
    scoring, s = _read(base / f"{scoring_name}.yaml", ScoringConfig, scoring_name)
    gate, g = _read(base / f"{GATE_FILE}.yaml", GateConfig, None)
    files = {"eligibility": e, "scoring": s, "gate": g}
    combined = hashlib.sha256(
        "\n".join(f"{part}:{f.version}:{f.sha256}" for part, f in files.items()).encode()
    ).hexdigest()
    return MatchingConfig(
        eligibility=eligibility, scoring=scoring, gate=gate, files=files, combined_sha256=combined
    )
