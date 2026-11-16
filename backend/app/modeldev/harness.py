"""The experiment harness, database part: run a retrieval variant on the work database and
record it.

    python scripts/run_experiment.py --variant semantic --split train

Reads the work database (``WORK_DATABASE_URL``; the writable restore of freeze v1, never
Supabase): the split views (``splits.train_campaigns`` ...), the confirmed requirements, the
current campaign and creator vectors, rate cards and languages. Labels are the ``weak-v1``
rubric (``app.ml.evaluation.weak_labels``). Candidates are the 1,475 pool creators
(``splits.trainable_creators``); test-only creators are never labelled. The test split needs
``allow_test=True`` and is for the final numbers only.

Writes one ``experiment_runs`` row per run and appends a row to
``docs/ml/report/retrieval_runs.md`` so the report grows as experiments run.
"""

from __future__ import annotations

import json
import logging
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.work_session import WorkSessionLocal
from app.ml.evaluation.harness import Evaluation, evaluate_rankings
from app.ml.evaluation.weak_labels import (
    RUBRIC_VERSION,
    CampaignNeed,
    CreatorFacts,
    campaign_need,
    category_overlap_ranking,
    creator_facts,
    grades_for,
)
from app.models.experiment_run import ExperimentRun

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
REPORT_TABLE = ROOT / "docs" / "ml" / "report" / "retrieval_runs.md"
SPLIT_STRATEGY = "brand-grouped-v2"
DATASET_VERSION = "freeze-v2"  # same rows and split as v1 (splits_v1.json); work DB restored from v2
SPLIT_VIEWS = {
    "train": "splits.train_campaigns",
    "validation": "splits.validation_campaigns",
    "test": "splits.test_campaigns",
}


class TestSplitError(PermissionError):
    """The test split was requested without allow_test=True."""


@dataclass
class CampaignRow:
    need: CampaignNeed
    title: str
    source_text: str
    vector: np.ndarray | None  # the current camp-r1 query vector (None when not built)


@dataclass
class CreatorRow:
    facts: CreatorFacts
    source_text: str
    vector: np.ndarray
    followers: float


@dataclass
class Dataset:
    split: str
    campaigns: list[CampaignRow]
    creators: list[CreatorRow]

    @property
    def grades(self) -> dict[Any, dict[Any, int]]:
        facts = [c.facts for c in self.creators]
        return {c.need.campaign_id: grades_for(c.need, facts) for c in self.campaigns}


def _vec(value: Any) -> np.ndarray:
    if isinstance(value, str):
        return np.asarray(json.loads(value), dtype=np.float32)
    return np.asarray(list(value), dtype=np.float32)


def load_dataset(db: Session, split: str, *, allow_test: bool = False) -> Dataset:
    if split == "test" and not allow_test:
        raise TestSplitError("The test split is for the final numbers only: pass allow_test=True.")
    view = SPLIT_VIEWS[split]
    campaigns: list[CampaignRow] = []
    rows = db.execute(
        text(f"""
        SELECT c.id, c.title, c.creator_categories::text, q.category, q.preferred_categories::text,
               q.platforms::text, q.languages::text, r.source_text, r.embedding::text
        FROM {view} c
        JOIN campaign_requirements q ON q.campaign_id = c.id AND q.confirmed_at IS NOT NULL
        LEFT JOIN campaign_representations r
          ON r.campaign_id = c.id AND r.is_current AND r.embedding_role = 'query'
        ORDER BY c.created_at, c.id
        """)
    )
    for cid, title, ccats, cat, pref, plats, langs, source, vector in rows:
        need = campaign_need(
            cid,
            category=cat,
            preferred_categories=json.loads(pref or "[]"),
            creator_categories=json.loads(ccats or "[]"),
            platforms=json.loads(plats or "[]"),
            languages=json.loads(langs or "[]"),
        )
        campaigns.append(
            CampaignRow(
                need=need,
                title=title,
                source_text=source or "",
                vector=_vec(vector) if vector else None,
            )
        )
    creators: list[CreatorRow] = []
    rows = db.execute(
        text("""
        SELECT p.id, p.categories::text, p.languages::text, cr.source_text,
               cr.overall_embedding::text,
               (SELECT coalesce(json_agg(DISTINCT platform::text), '[]')
                  FROM rate_card_items i WHERE i.creator_id = p.id AND i.active) AS platforms,
               (SELECT coalesce(max(s.followers), 0)
                  FROM social_accounts a JOIN social_metric_snapshots s ON s.social_account_id = a.id
                 WHERE a.profile_id = p.id) AS followers
        FROM splits.trainable_creators p
        JOIN creator_representations cr ON cr.creator_id = p.id AND cr.is_current
        ORDER BY p.id
        """)
    )
    for pid, cats, langs, source, vector, platforms, followers in rows:
        facts = creator_facts(
            pid,
            categories=json.loads(cats or "[]"),
            rate_platforms=json.loads(platforms) if isinstance(platforms, str) else platforms,
            languages=json.loads(langs or "[]"),
        )
        creators.append(
            CreatorRow(
                facts=facts,
                source_text=source or "",
                vector=_vec(vector),
                followers=float(followers or 0),
            )
        )
    logger.info("%s: %d campaigns, %d pool creators", split, len(campaigns), len(creators))
    return Dataset(split=split, campaigns=campaigns, creators=creators)


# ---- retrievers: campaign -> ranked creator ids -----------------------------------------

Retriever = Callable[[Dataset, CampaignRow], Sequence[Any]]


def rank_by_cosine(
    query: np.ndarray, matrix: np.ndarray, ids: Sequence[Any], top_n: int
) -> list[Any]:
    """Unit vectors in, so the dot product is the cosine. Ties broken by position."""
    scores = matrix @ query
    order = np.argsort(-scores, kind="stable")[:top_n]
    return [ids[i] for i in order]


def semantic_retriever(top_n: int) -> Retriever:
    def run(data: Dataset, campaign: CampaignRow) -> list[Any]:
        if campaign.vector is None:
            return []
        matrix = np.stack([c.vector for c in data.creators])
        ids = [c.facts.creator_id for c in data.creators]
        return rank_by_cosine(campaign.vector, matrix, ids, top_n)

    return run


def category_retriever(top_n: int) -> Retriever:
    def run(data: Dataset, campaign: CampaignRow) -> list[Any]:
        followers = {c.facts.creator_id: c.followers for c in data.creators}
        ranked = category_overlap_ranking(
            campaign.need, [c.facts for c in data.creators], tiebreak=followers
        )
        return ranked[:top_n]

    return run


def random_retriever(top_n: int, seed: int = 7) -> Retriever:
    def run(data: Dataset, campaign: CampaignRow) -> list[Any]:
        rng = random.Random(f"{seed}:{campaign.need.campaign_id}")
        ids = [c.facts.creator_id for c in data.creators]
        rng.shuffle(ids)
        return ids[:top_n]

    return run


RETRIEVERS: dict[str, Callable[[int], Retriever]] = {
    "semantic": semantic_retriever,
    "category": category_retriever,
    "random": random_retriever,
}


# ---- running and recording ---------------------------------------------------------------


@dataclass
class RunResult:
    variant: str
    split: str
    evaluation: Evaluation
    notes: str

    @property
    def metrics(self) -> dict[str, float]:
        return self.evaluation.summary


def run_variant(
    data: Dataset,
    variant: str,
    retriever: Retriever,
    *,
    k: int = 5,
    top_n: int = 75,
    notes: str = "",
) -> RunResult:
    rankings = {c.need.campaign_id: retriever(data, c) for c in data.campaigns}
    evaluation = evaluate_rankings(rankings, data.grades, k=k, top_n=top_n)
    return RunResult(variant=variant, split=data.split, evaluation=evaluation, notes=notes)


def record(
    db: Session, result: RunResult, *, model_version: str | None, write_report: bool = True
) -> ExperimentRun:
    """One experiment_runs row and one line in the report table."""
    row = ExperimentRun(
        run_name=f"retrieval-{result.split}",
        variant=result.variant[:48],
        dataset_version=DATASET_VERSION,
        feature_version=None,
        model_version=model_version[:32] if model_version else None,
        split_strategy=SPLIT_STRATEGY,
        metrics={
            **result.metrics,
            "k": result.evaluation.k,
            "top_n": result.evaluation.top_n,
            "rubric": RUBRIC_VERSION,
        },
        notes=result.notes or None,
    )
    db.add(row)
    db.commit()
    if write_report:
        append_report_row(result, model_version)
    return row


def append_report_row(result: RunResult, model_version: str | None) -> None:
    REPORT_TABLE.parent.mkdir(parents=True, exist_ok=True)
    k, top_n = result.evaluation.k, result.evaluation.top_n
    if not REPORT_TABLE.exists():
        REPORT_TABLE.write_text(
            "# Retrieval runs\n\n"
            "Appended by `scripts/run_experiment.py` and `scripts/compare_encoders.py`; one row "
            f"per run. Labels: rubric `{RUBRIC_VERSION}` (structured requirements only). "
            "Candidates: the 1,475 pool creators. `skipped` = campaigns with no relevant "
            "creator under the rubric.\n\n"
            "| when (UTC) | split " + Evaluation.table_header(k, top_n)[1:] + " skipped | model |\n"
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|\n",
            encoding="utf-8",
        )
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
    body = result.evaluation.table_row(result.variant)[1:-1]  # strip outer pipes
    line = f"| {stamp} | {result.split} |{body} | {int(result.metrics.get('skipped', 0))} | {model_version or ''} |\n"
    with REPORT_TABLE.open("a", encoding="utf-8") as f:
        f.write(line)


def run(
    variants: Sequence[str],
    split: str,
    *,
    k: int = 5,
    top_n: int = 75,
    allow_test: bool = False,
    notes: str = "",
) -> list[RunResult]:
    results: list[RunResult] = []
    with WorkSessionLocal() as db:
        data = load_dataset(db, split, allow_test=allow_test)
        # Every variant is scored on the same campaigns: the ones with a stored camp-r1 vector
        # (published campaigns), so the rows of a table are comparable.
        without = [c for c in data.campaigns if c.vector is None]
        data.campaigns = [c for c in data.campaigns if c.vector is not None]
        logger.info(
            "%s: %d campaigns with a vector are scored; %d confirmed campaigns without one are left out",
            split,
            len(data.campaigns),
            len(without),
        )
        encoder_version = db.execute(
            text(
                "SELECT representation_version FROM campaign_representations WHERE is_current LIMIT 1"
            )
        ).scalar()
        for variant in variants:
            retriever = RETRIEVERS[variant](top_n)
            result = run_variant(data, variant, retriever, k=k, top_n=top_n, notes=notes)
            record(db, result, model_version=encoder_version if variant == "semantic" else None)
            results.append(result)
            logger.info("%s/%s: %s", split, variant, json.dumps(result.metrics))
    return results
