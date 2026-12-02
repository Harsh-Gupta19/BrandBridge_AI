"""Content bundles v1.1 in shadow mode (D201-D205): registration as candidates, the candidate
catch-up job and the reproduction check.

- Nothing is activated here: rows are registered with status `candidate`; the old models stay
  active and keep serving summaries, screens and matching.
- The catch-up job writes ONLY content_item_predictions rows of the candidate versions, through
  ContentStorageService (taxonomy-checked, idempotent). It never touches the old runtime,
  content_item_embeddings, creator summaries, clusters or matching.
- Registration requires a passing reproduction report (100 % labels and abstain against the
  v1.1 reference) for the same bundle ids.
- No caption text is ever logged: counts, rates and error types only.
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import content_policy as policy
from app.core import taxonomy
from app.core.output01_inputs import source_input_hash
from app.ml.inference.content_bundles import schema_v2
from app.ml.inference.content_bundles.bundle import sha256
from app.repositories.content_shadow_repo import ContentShadowRepository
from app.services.content_storage import ContentStorageService, PredictionIn

logger = logging.getLogger(__name__)

TASKS = {"output01": "output01_caption", "commercial_intent": "output02_commercial_intent",
         "language": "output03_language"}
OUTPUT_TYPES = {"output01": "OUTPUT01", "commercial_intent": "COMMERCIAL_INTENT",
                "language": "LANGUAGE"}
ALGORITHMS = {"output01": "c1_lora_e5_small+s2_category",
              "commercial_intent": "a_tfidf_logreg+disclosure_rule",
              "language": "a_char_ngram_logreg+script_rule"}
REPORT_KIND = "content_bundles_v1_1_reproduction"
REVISION_PAGE = 1000  # posts per page of the edited-caption pass


class ShadowError(RuntimeError):
    """A shadow-mode step was refused (plain-language message; details in the log)."""


def model_version_name(name: str, bundle_id: str) -> str:
    return f"{name}-bundle-v1.1@{bundle_id[:12]}"


def versions_for(bundle_ids: dict[str, str]) -> dict[str, str]:
    return {name: model_version_name(name, bid) for name, bid in bundle_ids.items()}


# ---- reproduction check --------------------------------------------------------------------

SINGLE = ("category", "subcategory", "intent", "commercial_intent", "language")
MULTI = ("subject_tags", "editorial_format")


def reproduce(runtime, reference: Path, *, batch_size: int = 256,
              confidence_tolerance: float = 1e-4) -> dict[str, Any]:
    """Run the runtime over the reference pack (validation captions + the expected v1.1
    decisions from the experiment loader) and compare every decision. `passed` needs 100 %
    labels and abstain on every dimension, the same gate flags and confidences within tolerance."""
    import pandas as pd

    pack = pd.read_parquet(reference)
    meta = json.loads(Path(str(reference) + ".json").read_text())
    if meta.get("bundle_ids") != runtime.bundle_ids:
        raise ShadowError("The reference pack was made for other bundles.")
    if sha256(reference) != meta.get("sha256"):
        raise ShadowError("The reference pack differs from its recorded SHA-256.")
    stats: dict[str, Counter] = {d: Counter() for d in (*SINGLE, *MULTI, "gate")}
    max_conf_diff = dict.fromkeys(SINGLE, 0.0)
    t0 = time.perf_counter()
    for start in range(0, len(pack), batch_size):
        part = pack.iloc[start:start + batch_size]
        posts = [{"caption": c, "stored_hashtags": (list(h) if h is not None else None)}
                 for c, h in zip(part.caption, part.stored_hashtags, strict=True)]
        for res, (_, ref) in zip(runtime.predict_batch(posts), part.iterrows(), strict=True):
            stats["gate"]["same" if res.gate_unclear == bool(ref.gate_unclear) else "differ"] += 1
            for d in SINGLE:
                f = res.final[d]
                stats[d]["label"] += f["label"] == ref[f"{d}_label"]
                stats[d]["abstain"] += f["abstain"] == bool(ref[f"{d}_abstain"])
                stats[d]["decided_by"] += f["decided_by"] == ref[f"{d}_decided_by"]
                max_conf_diff[d] = max(max_conf_diff[d], abs(f["confidence"] - float(ref[f"{d}_confidence"])))
            for d in MULTI:
                stats[d]["labels"] += sorted(res.final[d]["labels"]) == sorted(list(ref[f"{d}_labels"]))
    n = len(pack)
    dims = {d: {k: v / n for k, v in stats[d].items()} | (
        {"confidence_max_abs_diff": max_conf_diff[d]} if d in SINGLE else {}) for d in (*SINGLE, *MULTI)}
    passed = (stats["gate"]["same"] == n
              and all(stats[d][k] == n for d in SINGLE for k in ("label", "abstain", "decided_by"))
              and all(stats[d]["labels"] == n for d in MULTI)
              and all(v <= confidence_tolerance for v in max_conf_diff.values()))
    return {"kind": REPORT_KIND, "posts": n, "passed": bool(passed), "dimensions": dims,
            "gate_same": stats["gate"]["same"] / n, "bundle_ids": runtime.bundle_ids,
            "reference_sha256": meta["sha256"], "seconds": round(time.perf_counter() - t0, 1),
            "lora": runtime.c1.lora, "checked_at": datetime.now(UTC).isoformat(timespec="seconds")}


# ---- registration ---------------------------------------------------------------------------


class ShadowRegistration:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ContentShadowRepository(db)

    def plan(self, bundles_dir: Path, manifests: dict[str, dict]) -> list[dict[str, Any]]:
        out = []
        for name, m in manifests.items():
            out.append({
                "model_version": model_version_name(name, m["bundle_id"]), "task": TASKS[name],
                "manifest_sha256": sha256(Path(bundles_dir) / name / "manifest.json"),
                "already_registered": self.repo.by_version(model_version_name(name, m["bundle_id"])) is not None,
            })
        return out

    def register(self, bundles_dir: Path, manifests: dict[str, dict], report: dict[str, Any],
                 report_uri: str | None) -> list[Any]:
        """Register the three bundles as CANDIDATE model versions (never active)."""
        bundle_ids = {n: m["bundle_id"] for n, m in manifests.items()}
        if report.get("kind") != REPORT_KIND or not report.get("passed"):
            raise ShadowError("The reproduction check has not passed; nothing was registered.")
        if report.get("bundle_ids") != bundle_ids:
            raise ShadowError("The reproduction report is for other bundles; nothing was registered.")
        rows = []
        for name, m in manifests.items():
            version = model_version_name(name, m["bundle_id"])
            if self.repo.by_version(version) is not None:
                raise ShadowError(f"{version} is already registered.")
            rows.append(self.repo.add_version(
                model_version=version, task=TASKS[name], status="candidate", is_active=False,
                algorithm=ALGORITHMS[name], feature_version="preprocess_v2",
                trained_at=datetime.fromisoformat(m["created_at"]), train_rows=None,
                metrics={"bundle_kind": m["kind"], "bundle_id": m["bundle_id"], "shadow": True,
                         "addendum_sha256": m.get("addendum_sha256"),
                         "reproduction": {"posts": report["posts"], "passed": True,
                                          "reference_sha256": report["reference_sha256"]},
                         "validation_status": "reproduced_on_validation"},
                artifact_path=f"bundles_v1_1/{name}",
                taxonomy_version=taxonomy.version(), output_schema_version=schema_v2.SCHEMA_VERSION,
                encoder_name=policy.ENCODER_NAME, encoder_revision=policy.ENCODER_REVISION,
                manifest_sha256=sha256(Path(bundles_dir) / name / "manifest.json"),
                unavailable_label_ids=[], validation_report_uri=report_uri,
            ))
        return rows

    def commit(self) -> None:
        self.db.commit()


# ---- catch-up -------------------------------------------------------------------------------


@dataclass
class CatchUpReport:
    posts: int = 0
    revised: int = 0
    rows_written: int = 0
    gated: int = 0
    failed: int = 0
    batches: int = 0
    errors: Counter = field(default_factory=Counter)
    seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        rate = self.posts / self.seconds if self.seconds else 0.0
        return {"posts": self.posts, "revised": self.revised, "rows_written": self.rows_written,
                "gated": self.gated,
                "failed": self.failed, "batches": self.batches, "errors": dict(self.errors),
                "seconds": round(self.seconds, 1), "posts_per_second": round(rate, 2)}


class ShadowCatchUp:
    """Scores posts that have no prediction of the candidate versions yet; idempotent."""

    def __init__(self, db: Session, runtime, *, batch_size: int = 64,
                 should_stop: Callable[[], bool] = lambda: False,
                 excluded_emails: Sequence[str] = (), excluded_splits: Sequence[str] = (),
                 only_emails: Sequence[str] | None = None,
                 only_profile_ids: Sequence[UUID] | None = None) -> None:
        self.db = db
        self.runtime = runtime
        lookup = ContentShadowRepository(db)
        excluded = lookup.profile_ids_for_emails(excluded_emails)
        only = None if only_emails is None else lookup.profile_ids_for_emails(only_emails)
        if only_emails is not None and not only:
            raise ShadowError("No creator or brand profile has these emails.")
        if only_profile_ids is not None:  # the on-demand worker: exactly these creators
            only = list(only_profile_ids)
        self.repo = ContentShadowRepository(db, excluded_profile_ids=excluded,
                                            excluded_splits=excluded_splits,
                                            only_profile_ids=only)
        self.storage = ContentStorageService(db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))
        self.batch_size = batch_size
        self.should_stop = should_stop
        names = versions_for(runtime.bundle_ids)
        rows = {r.model_version: r for r in self.repo.candidates(list(names.values()))}
        missing = [v for v in names.values() if v not in rows]
        if missing:
            raise ShadowError("These bundles are not registered as candidates: " + ", ".join(missing))
        self.versions = {name: rows[v] for name, v in names.items()}
        self.tau_commercial = runtime.decisions["commercial_intent"]["tau"]

    def status(self) -> dict[str, Any]:
        ids = {OUTPUT_TYPES[n]: v.id for n, v in self.versions.items()}
        return {**self.repo.counts(ids), "excluded_profiles": len(self.repo.excluded_profile_ids),
                "excluded_splits": self.repo.excluded_splits,
                "output01_missing_or_failed": self.repo.failed_or_missing(self.versions["output01"].id)}

    def run(self, *, limit: int | None = None, retry_failed: bool = False,
            revisions: bool = True) -> dict[str, Any]:
        """Pass 1: posts with no candidate row (or FAILED with retry_failed). Pass 2 (revisions):
        posts whose caption changed since their candidate row was written (the current
        source_input_hash differs from the row's input_hash, as in the old worker); they get a new
        current row and the old one stays as history."""
        report = CatchUpReport()
        t0 = time.perf_counter()
        out01 = self.versions["output01"].id
        after: UUID | None = None
        while not self._done(report, limit):
            size = self._size(report, limit)
            batch = self.repo.queue(out01, after=after, limit=size, retry_failed=retry_failed)
            if not batch:
                break
            after = batch[-1][0].id
            self._batch(batch, report)
            self._progress(report, t0)
        if revisions:
            after = None
            while not self._done(report, limit):
                page = self.repo.scored(out01, after=after, limit=REVISION_PAGE)
                if not page:
                    break
                after = page[-1][0].id
                edited = [(item, platform) for item, platform, digest in page
                          if source_input_hash(item.caption, item.metrics_json) != digest]
                for start in range(0, len(edited), self.batch_size):
                    if self._done(report, limit):
                        break
                    batch = edited[start:start + self._size(report, limit)]
                    self._batch(batch, report)
                    report.revised += len(batch)
                    self._progress(report, t0)
        report.seconds = time.perf_counter() - t0
        return report.as_dict()

    def _done(self, report: CatchUpReport, limit: int | None) -> bool:
        if self.should_stop():
            logger.info("content shadow catch-up: stop requested; stopping between batches")
            return True
        return limit is not None and report.posts >= limit

    def _size(self, report: CatchUpReport, limit: int | None) -> int:
        return self.batch_size if limit is None else min(self.batch_size, limit - report.posts)

    def _progress(self, report: CatchUpReport, t0: float) -> None:
        report.batches += 1
        report.seconds = time.perf_counter() - t0
        d = report.as_dict()
        logger.info("content shadow catch-up: %d posts (%d revised), %d rows, %d gated, %d failed, "
                    "%.2f posts/s", d["posts"], d["revised"], d["rows_written"], d["gated"],
                    d["failed"], d["posts_per_second"])

    def _batch(self, batch, report: CatchUpReport) -> None:
        posts = [{"caption": item.caption,
                  "stored_hashtags": (item.metrics_json or {}).get("hashtags")} for item, _ in batch]
        try:
            results = self.runtime.predict_batch(posts)
        except Exception as error:  # noqa: BLE001 -- the batch fails, the run goes on
            self.db.rollback()
            report.errors[type(error).__name__] += 1
            logger.exception("content shadow catch-up: a batch of %d posts failed", len(batch))
            for item, _ in batch:
                self._failed(item, type(error).__name__)
                report.failed += 1
            report.posts += len(batch)
            self.db.commit()
            return
        for (item, _), res in zip(batch, results, strict=True):
            try:
                with self.db.begin_nested():  # one post's failure never loses the batch
                    report.rows_written += self._record(item, res)
                report.gated += res.gate_unclear
            except Exception as error:  # noqa: BLE001
                report.errors[type(error).__name__] += 1
                report.failed += 1
                logger.warning("content shadow catch-up: one post failed (%s)", type(error).__name__)
                self._failed(item, type(error).__name__)
        report.posts += len(batch)
        self.db.commit()

    def _row(self, item, name: str, fields: dict[str, Any], dependency: UUID | None = None):
        return self.storage.record_prediction(PredictionIn(
            content_item_id=item.id, creator_id=item.creator_id,
            model_version_id=self.versions[name].id, output_type=OUTPUT_TYPES[name],
            input_hash=source_input_hash(item.caption, item.metrics_json),
            taxonomy_version=taxonomy.version(), dependency_prediction_id=dependency, **fields))

    def _record(self, item, res) -> int:
        out01, new1 = self._row(item, "output01", schema_v2.output01(res))
        _, new2 = self._row(item, "commercial_intent", schema_v2.commercial(res, self.tau_commercial),
                            dependency=out01.id)
        _, new3 = self._row(item, "language", schema_v2.language(res, item.caption))
        return int(new1) + int(new2) + int(new3)

    def _failed(self, item, error: str) -> None:
        """Mark the post FAILED. When even that fails (the database timed out again) the post is
        left without a row, so the next pass picks it up again; the run goes on either way."""
        try:
            with self.db.begin_nested():
                self.storage.record_prediction(PredictionIn(
                    content_item_id=item.id, creator_id=item.creator_id,
                    model_version_id=self.versions["output01"].id, output_type="OUTPUT01",
                    status="FAILED", input_hash=None, decided_by="MODEL", error_code=error[:80],
                    result={"schema": schema_v2.SCHEMA_VERSION}))
        except Exception as again:  # noqa: BLE001
            logger.warning("content shadow catch-up: could not mark a post failed (%s); "
                           "it stays in the queue", type(again).__name__)


# ---- v1.1 next to the active models (D206: test creators) -------------------------------------


def shadow_summary(db: Session, creator_id: UUID, *, now: datetime | None = None
                   ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The creator summary the v1.1 candidates would give, computed in memory from their stored
    rows (nothing is written). (None, {}) when v1.1 isn't registered or hasn't scored a post."""
    from app.ml.content.signals import summarise_creator
    from app.services.content_signals import ContentSignalsService

    versions = ContentShadowRepository(db).shadow_candidates()
    if len(versions) != len(TASKS):
        return None, {}
    signals = ContentSignalsService(db, model_ids=[v.id for v in versions])
    pairs, digest, models = signals.signals(creator_id)
    if not any(sig.status != "PENDING" for _, sig in pairs):
        return None, {}
    summary = summarise_creator([sig for _, sig in pairs], computed_at=now or datetime.now(UTC),
                                model_versions={t: m.id for t, m in models.items()}, digest=digest)
    return summary, models


COMPARE_FIELDS = {"category": "category", "language": "language_group",
                  "commercial_intent": "commercial_intent"}


def compare_creator(db: Session, creator_id: UUID, *, examples: int = 5) -> dict[str, Any]:
    """Old (active) vs v1.1 for one creator: both summaries and the posts where they disagree
    (post id and link only; no caption text)."""
    from app.ml.content.signals import summarise_creator
    from app.services.content_signals import ContentSignalsService

    old_pairs, old_digest, old_models = ContentSignalsService(db).signals(creator_id)
    old = summarise_creator([s for _, s in old_pairs], computed_at=datetime.now(UTC),
                            model_versions={t: m.id for t, m in old_models.items()},
                            digest=old_digest) if old_pairs else None
    new, _ = shadow_summary(db, creator_id)
    versions = ContentShadowRepository(db).shadow_candidates()
    new_pairs = dict((item.id, sig) for item, sig in ContentSignalsService(
        db, model_ids=[v.id for v in versions]).signals(creator_id)[0]) if versions else {}
    both = 0
    disagree: dict[str, list[dict[str, Any]]] = {k: [] for k in COMPARE_FIELDS}
    counts = Counter()
    for item, old_sig in old_pairs:
        new_sig = new_pairs.get(item.id)
        if new_sig is None or old_sig.status == "PENDING" or new_sig.status == "PENDING":
            continue
        both += 1
        for name, attr in COMPARE_FIELDS.items():
            a, b = getattr(old_sig, attr), getattr(new_sig, attr)
            if a != b:
                counts[name] += 1
                if len(disagree[name]) < examples:
                    url = next((item.metrics_json.get(k) for k in ("permalink", "video_url",
                                                                   "post_url")
                                if isinstance((item.metrics_json or {}).get(k), str)), None)
                    disagree[name].append({"item_id": str(item.id), "url": url,
                                           "old": a, "new": b})
    return {"creator_id": str(creator_id), "posts_compared": both,
            "agreement": {k: (round(1 - counts[k] / both, 4) if both else None)
                          for k in COMPARE_FIELDS},
            "old": old, "new": new, "disagreements": disagree}
