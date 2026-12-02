"""Which scoring weights matching uses: the ACTIVE match_ranker model, else scoring-v1.

A match_ranker row names its scoring file through ``model_version`` = ``<scoring name>@<sha12>``
(e.g. ``scoring-v2@9f2c8675de31``) and pins the file's bytes with ``manifest_sha256``. The
engine uses that file from ``app/core/matching/config/`` only when the row is active and the
file's SHA-256 equals the registered one; otherwise (no active row, unknown file, changed file)
it uses scoring-v1 and logs why. Rollback = retire the active row (scripts/match_ranker.py).

Registering, activating and retiring rows: scripts/match_ranker.py (a person types the phrase).
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from sqlalchemy.orm import Session

from app.core.matching.config import (
    CONFIG_DIR,
    DEFAULT_SCORING_NAME,
    MatchingConfig,
    MatchingConfigError,
    ScoringConfig,
    load_matching_config,
)
from app.models.model_version import ModelVersion
from app.repositories.match_ranker_repo import MatchRankerRepository

log = logging.getLogger(__name__)


class MatchRankerError(ValueError):
    """A registration or activation that is not allowed; nothing was changed."""


@dataclass(frozen=True)
class Resolved:
    config: MatchingConfig
    source: str  # "active <model_version>" | "default scoring-v1"
    reason: str | None = None  # why the default was used


def scoring_name(model_version: str) -> str:
    return model_version.split("@", 1)[0]


def resolve(row: ModelVersion | None, directory: Path | None = None) -> Resolved:
    """Pure apart from reading the config files: the active row's scoring file, else v1."""
    default = load_matching_config(None, directory)
    if row is None:
        return Resolved(default, f"default {DEFAULT_SCORING_NAME}", "no active match_ranker")
    name = scoring_name(row.model_version)
    try:
        config = load_matching_config(name, directory)
    except MatchingConfigError as error:
        return Resolved(default, f"default {DEFAULT_SCORING_NAME}",
                        f"active {row.model_version}: {error}")
    if not row.manifest_sha256 or config.files["scoring"].sha256 != row.manifest_sha256:
        return Resolved(default, f"default {DEFAULT_SCORING_NAME}",
                        f"active {row.model_version}: {name}.yaml is not the registered file")
    return Resolved(config, f"active {row.model_version}")


HY_BASE = "scoring-v2"  # HY is validated on top of these weights only
HY_SCORING = "scoring-v3"


def with_hybrid(config: MatchingConfig, enabled: bool,
                directory: Path | None = None) -> MatchingConfig:
    """MATCHING_HY_ENABLED: scoring-v2 active -> scoring-v3 (scoring-v2 + the HY brand side for
    its objectives). Any other active scoring file stays as it is (logged): HY was validated on
    scoring-v2's weights only."""
    if not enabled:
        return config
    if config.scoring.version != HY_BASE:
        log.warning("MATCHING_HY_ENABLED is on but %s is active, not %s: HY is not applied",
                    config.scoring.version, HY_BASE)
        return config
    return load_matching_config(HY_SCORING, directory)


def active_matching_config(db: Session) -> MatchingConfig:
    from app.core.config import settings

    resolved = resolve(MatchRankerRepository(db).active())
    if resolved.reason and resolved.reason != "no active match_ranker":
        log.warning("matching uses %s: %s", resolved.source, resolved.reason)
    return with_hybrid(resolved.config, settings.matching_hy_enabled)


# ---- registering and activating (scripts/match_ranker.py) -----------------------------------


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_scoring_file(path: Path) -> tuple[ScoringConfig, str]:
    raw = path.read_bytes()
    try:
        return ScoringConfig.model_validate(yaml.safe_load(raw)), hashlib.sha256(raw).hexdigest()
    except Exception as error:  # noqa: BLE001 - any invalid file is refused the same way
        raise MatchRankerError(f"{path.name} is not a valid scoring file: {error}") from error


class MatchRankerService:
    def __init__(self, db: Session, config_dir: Path | None = None) -> None:
        self._db = db
        self._rows = MatchRankerRepository(db)
        self._dir = Path(config_dir) if config_dir is not None else CONFIG_DIR

    def show(self) -> dict[str, Any]:
        active = self._rows.active()
        return {
            "rows": [{"model_version": r.model_version, "status": r.status,
                      "is_active": r.is_active, "manifest_sha256": r.manifest_sha256,
                      "note": (r.metrics or {}).get("note"),
                      "approved_at": r.approved_at, "retired_at": r.retired_at}
                     for r in self._rows.all()],
            "engine_uses": resolve(active, self._dir).source,
        }

    def register(self, path: Path, *, note: str, artifact_path: str,
                 report_uri: str | None = None) -> ModelVersion:
        scoring, sha = read_scoring_file(path)
        model_version = f"{scoring.version}@{sha[:12]}"
        if self._rows.by_version(model_version) is not None:
            raise MatchRankerError(f"{model_version} is already registered")
        learned = scoring.learned_from or {}
        date = learned.get("trained_on_date") or learned.get("date")
        return self._rows.add(
            model_version=model_version,
            algorithm=("nonneg_logreg_l2+hand_creator" if "hand" in str(
                learned.get("creator_side", "")) else "nonneg_logreg_l2"),
            feature_version=scoring.feature_version,
            trained_at=(datetime.fromisoformat(str(date)).replace(tzinfo=UTC) if date
                        else datetime.now(UTC)),
            train_rows=learned.get("n_brand"),
            metrics={"note": note, "learned_from": learned},
            artifact_path=artifact_path, manifest_sha256=sha, validation_report_uri=report_uri)

    def activate(self, model_version: str, approved_by: UUID) -> ModelVersion:
        """Make one registered row active (the previous active one is retired). Its scoring file
        must be in the config folder with the registered SHA-256."""
        row = self._rows.by_version(model_version)
        if row is None:
            raise MatchRankerError(f"{model_version} is not registered")
        if row.status == "retired":
            raise MatchRankerError(f"{model_version} is retired; register it again")
        path = self._dir / f"{scoring_name(model_version)}.yaml"
        if not path.is_file() or file_sha256(path) != row.manifest_sha256:
            raise MatchRankerError(
                f"{path.name} in the config folder is not the registered file of {model_version}")
        now = datetime.now(UTC)
        current = self._rows.active()
        if current is not None and current.id != row.id:
            self._retire(current, now)
            self._rows.flush()  # one active row per task (unique index)
        row.status, row.is_active = "active", True
        row.approved_by, row.approved_at, row.activated_at = approved_by, now, now
        self._rows.flush()
        return row

    def retire(self, model_version: str) -> ModelVersion:
        """Rollback: retire a row; with no active row matching uses scoring-v1."""
        row = self._rows.by_version(model_version)
        if row is None:
            raise MatchRankerError(f"{model_version} is not registered")
        self._retire(row, datetime.now(UTC))
        self._rows.flush()
        return row

    @staticmethod
    def _retire(row: ModelVersion, now: datetime) -> None:
        row.status, row.is_active, row.retired_at = "retired", False, now

    def commit(self) -> None:
        self._db.commit()
