"""Feature-matrix cache: one parquet per generation (and content off), so later phases re-score without
recomputing features.

Rows: the usable labelled train / validation pairs (v4, v5 non-EXCLUDED), the labelled test pairs by
keys only (no labels joined), and every same-split pair of the validation and test campaigns (held-out
creators excluded; M25). Columns: keys, label sources, eligibility status and its failing / review
rules, the 14 features x (value, confidence, missing), Sb, Sc, Sr, gate pass, coverage, the creator's
view (in_sample / clean / none), objective, followers (for exposure), whether both vectors are in the
production index (M34), a tie-break order (the harness breaks ties by creator id) and the config hash.
Creators appear by pseudonymised id only.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq

from app.core.matching.config import BRAND_COMPONENTS, CREATOR_COMPONENTS

BRAND_FEATURES = tuple(BRAND_COMPONENTS)
CREATOR_FEATURES = tuple(CREATOR_COMPONENTS)
FEATURES = BRAND_FEATURES + CREATOR_FEATURES
NONE_VIEW = "none"
EXCLUDED = "EXCLUDED"


def _schema() -> pa.Schema:
    fields = [("split", pa.string()), ("campaign_id", pa.string()), ("creator_pid", pa.string()),
              ("tie_order", pa.int64()), ("label_sources", pa.string()), ("view", pa.string()),
              ("in_production_index", pa.bool_()), ("status", pa.string()), ("failing_rules", pa.string()),
              ("review_rules", pa.string()), ("objective", pa.string()), ("followers", pa.float64()),
              ("scored", pa.bool_()), ("sb", pa.float64()), ("sc", pa.float64()), ("sr", pa.float64()),
              ("gate_pass", pa.bool_()), ("coverage_brand", pa.float64()), ("coverage_creator", pa.float64())]
    for name in FEATURES:
        fields += [(f"{name}__value", pa.float64()), (f"{name}__confidence", pa.float64()),
                   (f"{name}__missing", pa.bool_())]
    return pa.schema(fields + [("generation", pa.string()), ("config_sha256", pa.string())])


SCHEMA = _schema()


@dataclass(frozen=True)
class PairKey:
    """What the cache records about a pair besides its scores."""

    creator_pid: str
    tie_order: int
    label_sources: str
    view: str
    in_production_index: bool


@dataclass(frozen=True)
class CampaignPlan:
    """One campaign and the creators to score for it."""

    split: str
    campaign_id: UUID
    creators: tuple[UUID, ...]
    keys: Mapping[UUID, PairKey] = field(default_factory=dict)


def rule_codes(eligibility: Any, outcome: str) -> str:
    """The codes of the rules with this outcome (FAIL / REVIEW), sorted and joined by ';'."""
    return ";".join(sorted({o.code for o in eligibility.outcomes if o.outcome.value == outcome}))


def followers(pair_input: Any) -> float | None:
    """Followers of the creator's best account on the campaign's platforms (the harness's popularity)."""
    from app.services.pair_engine import best_account

    account = best_account(pair_input.pair.creator, pair_input.pair.campaign.platforms)
    return float(account.followers) if account is not None and account.followers is not None else None


def feature_columns(result: Any) -> dict[str, Any]:
    """value / confidence / missing (confidence 0, as the harness reads it) for each of the 14 features."""
    out: dict[str, Any] = {}
    found = {f.name: f for f in [*result.components.brand, *result.components.creator]} if result.scored else {}
    for name in FEATURES:
        f = found.get(name)
        out[f"{name}__value"] = None if f is None else float(f.value)
        out[f"{name}__confidence"] = None if f is None else float(f.confidence)
        out[f"{name}__missing"] = None if f is None else f.confidence == 0
    return out


def pair_row(split: str, campaign_id: UUID, key: PairKey, pair_input: Any, eligibility: Any, result: Any,
             generation: str, config_sha256: str) -> dict[str, Any]:
    """One cache row from the engine's result and the eligibility outcome."""
    gate = result.components.gate if result.scored else None
    coverage = result.components.coverage if result.scored else None
    return {"split": split, "campaign_id": str(campaign_id), "creator_pid": key.creator_pid,
            "tie_order": key.tie_order, "label_sources": key.label_sources, "view": key.view,
            "in_production_index": key.in_production_index, "status": eligibility.status.value,
            "failing_rules": rule_codes(eligibility, "FAIL"), "review_rules": rule_codes(eligibility, "REVIEW"),
            "objective": result.objective, "followers": followers(pair_input), "scored": bool(result.scored),
            "sb": result.brand_side_score, "sc": result.creator_side_score, "sr": result.reciprocal_score,
            "gate_pass": None if gate is None else gate.state == "PASS",
            "coverage_brand": None if coverage is None else coverage.brand,
            "coverage_creator": None if coverage is None else coverage.creator,
            **feature_columns(result), "generation": generation, "config_sha256": config_sha256}


def campaign_plans(splits: Mapping[str, Sequence[str]], labelled: Mapping[tuple[str, str], set[str]],
                   pools: Mapping[str, Sequence[str]], pool_splits: Sequence[str],
                   key_for: Callable[[str, str, str], PairKey]) -> list[CampaignPlan]:
    """Per campaign: its labelled creators, plus the same-split pool for the pool splits; sorted.

    `splits`: split -> campaign ids; `labelled`: (campaign, creator) -> label sources; `pools`:
    split -> creator ids (held-out already removed); `key_for(split, campaign, creator)` -> PairKey."""
    by_campaign: dict[str, set[str]] = defaultdict(set)
    for campaign, creator in labelled:
        by_campaign[campaign].add(creator)
    plans = []
    for split in sorted(splits):
        for campaign in sorted(splits[split]):
            creators = set(by_campaign.get(campaign, set()))
            if split in pool_splits:
                creators |= set(pools.get(split, ()))
            if not creators:
                continue
            ordered = tuple(sorted(creators))
            plans.append(CampaignPlan(split, UUID(campaign), tuple(UUID(c) for c in ordered),
                                      {UUID(c): key_for(split, campaign, c) for c in ordered}))
    return plans


def tie_orders(creator_ids: Iterable[str]) -> dict[str, int]:
    """The position of each creator id in sorted order (the harness's tie-break, without the ids)."""
    return {cid: i for i, cid in enumerate(sorted(set(creator_ids)))}


@dataclass
class CacheWriters:
    """One open parquet writer per generation."""

    folder: Path
    writers: dict[str, pq.ParquetWriter] = field(default_factory=dict)
    rows: dict[str, int] = field(default_factory=dict)

    def write(self, generation: str, rows: Sequence[Mapping[str, Any]]) -> None:
        """Append rows to the generation's file."""
        if not rows:
            return
        if generation not in self.writers:
            self.writers[generation] = pq.ParquetWriter(self.folder / f"features_{generation}.parquet", SCHEMA,
                                                        compression="zstd")
            self.rows[generation] = 0
        self.writers[generation].write_table(pa.Table.from_pylist(list(rows), schema=SCHEMA))
        self.rows[generation] += len(rows)

    def close(self) -> None:
        """Close every file."""
        for writer in self.writers.values():
            writer.close()


def campaign_rows(plan: CampaignPlan, generation: str, prepared: Any, results: Mapping[UUID, Any],
                  config_sha256: str) -> list[dict[str, Any]]:
    """Rows of one campaign for one generation (creators missing from the loaded facts are skipped)."""
    return [pair_row(plan.split, plan.campaign_id, plan.keys[cid], prepared.inputs[cid], prepared.run.pairs[cid],
                     results[cid], generation, config_sha256)
            for cid in plan.creators if cid in results]


def read_cache(path: Path) -> list[dict[str, Any]]:
    """All rows of a cache file."""
    return pq.read_table(Path(path), schema=SCHEMA).to_pylist()


CATEGORY_SCHEMA = pa.schema([("split", pa.string()), ("campaign_id", pa.string()), ("creator_pid", pa.string()),
                             ("category_fit_summary__value", pa.float64()), ("category_fit_summary__missing", pa.bool_())])


def summary_category_fit(pair_input: Any, summary: Mapping[str, Any] | None, prior: float) -> tuple[float, bool]:
    """(value, missing) of the engine's category_fit with the creator's categories taken from her content
    summary's `content_areas` (MQ3); a missing value takes the prior, as the engine does."""
    from dataclasses import replace

    from app.services.pair_engine import PairEngine

    areas = list((summary or {}).get("content_areas") or [])
    signal = PairEngine._category_fit(pair_input.pair, replace(pair_input.scoring, creator_categories=areas))
    return (prior, True) if signal.value is None else (min(1.0, max(0.0, float(signal.value))), False)


def category_rows(plan: CampaignPlan, prepared: Any, content: Mapping[UUID, Any], prior: float,
                  results: Mapping[UUID, Any]) -> list[dict[str, Any]]:
    """MQ3 side rows: the summary-based category_fit of the scored creators of one campaign."""
    out = []
    for cid in plan.creators:
        if cid not in results or not results[cid].scored:
            continue
        entry = content.get(cid)
        value, missing = summary_category_fit(prepared.inputs[cid], entry.summary if entry else None, prior)
        out.append({"split": plan.split, "campaign_id": str(plan.campaign_id), "creator_pid": plan.keys[cid].creator_pid,
                    "category_fit_summary__value": value, "category_fit_summary__missing": missing})
    return out


def limit_plans(plans: Sequence[CampaignPlan], n: int | None) -> list[CampaignPlan]:
    """The first n plans taken round-robin over the splits (a measurement sample), or all."""
    if n is None:
        return list(plans)
    by_split: dict[str, list[CampaignPlan]] = defaultdict(list)
    for plan in plans:
        by_split[plan.split].append(plan)
    out: list[CampaignPlan] = []
    while len(out) < n and any(by_split.values()):
        for split in sorted(by_split):
            if by_split[split] and len(out) < n:
                out.append(by_split[split].pop(0))
    return out


def cache_counts(path: Path) -> list[dict[str, Any]]:
    """Rows per split, label source group and view (pairs labelled by no source count as 'pool')."""
    table = pq.read_table(Path(path), columns=["split", "label_sources", "view", "scored"]).to_pydict()
    counts: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for split, sources, view, scored in zip(table["split"], table["label_sources"], table["view"], table["scored"],
                                            strict=True):
        key = (split, sources or "pool", view)
        counts[key][0] += 1
        counts[key][1] += int(bool(scored))
    return [{"split": s, "label_sources": src, "view": v, "rows": n, "scored": k}
            for (s, src, v), (n, k) in sorted(counts.items())]


def build_run(plans: Sequence[CampaignPlan], load: Callable[[UUID, Sequence[UUID]], Any],
              generations: Mapping[str, Mapping[UUID, Any] | None], vectors: Any, creator_key: Mapping[UUID, str],
              matching_config: Any, runs_root: Path, config: Any, *, limit: int | None = None,
              inputs: Sequence[Path] = ()) -> Path:
    """Build the caches of every generation in one pass over the campaigns; returns the run folder.
    `inputs` (label file, splits file, ...) are hashed into the run record."""
    import json
    import time

    from app.ml.training.matching_experiment import gate
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import peak_rss_mb, require_free_disk, stage
    from app.services.matching_evaluation import config_hash

    harness = config.harness
    chosen = limit_plans(plans, limit)
    digest = config_hash(matching_config)
    seconds: dict[str, float] = defaultdict(float)
    pairs: dict[str, int] = defaultdict(int)
    skipped: list[str] = []
    category: dict[str, list[dict[str, Any]]] = {}
    prior = matching_config.scoring.missing_value_policy.default_prior
    with start_run(runs_root, "features_cache", config, inputs=inputs) as run:
        require_free_disk(runs_root, config.disk.min_free_gb)
        writers = CacheWriters(run.folder)
        with stage("build", run.timings) as t:
            for plan in chosen:
                start = time.perf_counter()
                loaded = load(plan.campaign_id, plan.creators)
                seconds[f"load:{plan.split}"] += time.perf_counter() - start
                if loaded is None:
                    skipped.append(f"{plan.split}:{plan.campaign_id}")
                    continue
                for name, content in generations.items():
                    if name in harness.gold_generations and plan.split not in harness.gold_splits:
                        continue
                    start = time.perf_counter()
                    prepared = gate.prepare(loaded, content=content, vectors=vectors, creator_key=creator_key,
                                            config=matching_config, r4_mode=harness.r4_language_shares,
                                            language_map=harness.language_map)
                    ids = [c for c in plan.creators if c in prepared.inputs]
                    results = gate.score(prepared, matching_config, ids)
                    rows = campaign_rows(plan, name, prepared, results, digest)
                    writers.write(name, rows)
                    if harness.category_variants and content is not None:
                        category.setdefault(name, []).extend(category_rows(plan, prepared, content, prior, results))
                    seconds[f"score:{name}:{plan.split}"] += time.perf_counter() - start
                    pairs[f"score:{name}:{plan.split}"] += len(rows)
                t.items += len(plan.creators)
        writers.close()
        for name, rows in category.items():
            pq.write_table(pa.Table.from_pylist(rows, schema=CATEGORY_SCHEMA), run.folder / f"category_{name}.parquet",
                           compression="zstd")
        files = sorted([*run.folder.glob("features_*.parquet"), *run.folder.glob("category_*.parquet")])
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {
            "campaigns": len(chosen), "skipped": skipped, "limit": limit, "config_sha256": digest,
            "rows": dict(writers.rows), "peak_rss_mb": round(peak_rss_mb(), 1),
            "files": {f.name: {"bytes": f.stat().st_size, "sha256": sha256_file(f)} for f in files},
            "stage_seconds": {k: round(v, 2) for k, v in sorted(seconds.items())},
            "pairs_per_second": {k: round(pairs[k] / seconds[k], 1) for k in sorted(pairs) if seconds[k] > 0},
            "counts": {f.name: cache_counts(f) for f in files if f.name.startswith("features_")}}
        (run.folder / "report.json").write_text(json.dumps(run.metrics, indent=2, sort_keys=True) + "\n")
        run.outputs = files
    return run.folder


def content_by_creator(folder: Path, creator_content_config: Any, pid_to_id: Mapping[str, UUID]) -> dict[UUID, Any]:
    """A generation's summaries and clusters keyed by creator id (creators unknown to the map are left out)."""
    from app.ml.training.matching_experiment.content_rebuild.creator_content import read_generation
    from app.ml.training.matching_experiment.gate import CreatorContentInput

    return {pid_to_id[pid]: CreatorContentInput(summary, clusters)
            for pid, (summary, clusters) in read_generation(folder, creator_content_config).items() if pid in pid_to_id}
