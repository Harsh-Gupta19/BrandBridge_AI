"""MQ8 facts pass (content off, one read-only database pass): each campaign's slice attributes, and for every
labelled train / validation pair the engine's reason for each missing feature, with the absent budget inputs.

Rows stay local (campaign ids, pseudonymised creators); reports aggregate them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq

CAMPAIGN_SCHEMA = pa.schema([("split", pa.string()), ("campaign_id", pa.string()), ("objective", pa.string()),
                             ("vertical", pa.string()), ("platforms", pa.string()), ("languages", pa.string())])
MISSING_SCHEMA = pa.schema([("split", pa.string()), ("campaign_id", pa.string()), ("creator_pid", pa.string()),
                            ("label_sources", pa.string()), ("feature", pa.string()), ("reason", pa.string())])
UNKNOWN = "unknown"


def joined(values: Sequence[Any]) -> str:
    """Sorted, de-duplicated, upper-cased values joined by '+' ('none' when empty)."""
    kept = sorted({str(v).strip().upper() for v in values if v and str(v).strip()})
    return "+".join(kept) if kept else "none"


def campaign_row(split: str, campaign_id: UUID, campaign: Any) -> dict[str, Any]:
    """The slice attributes of one campaign (objective, the brand's vertical, platforms, required languages)."""
    return {"split": split, "campaign_id": str(campaign_id), "objective": campaign.objective or UNKNOWN,
            "vertical": (campaign.brand_vertical or UNKNOWN), "platforms": joined(campaign.platforms),
            "languages": joined(campaign.languages).lower()}


def budget_reason(pair: Any) -> str:
    """Which input is absent when budget_fit is missing: the campaign's budget per creator, or (price unknown)
    the creator's INR rates for what the campaign asks."""
    from app.services import eligibility_v4 as rules

    creator, campaign = pair.creator, pair.campaign
    if campaign.max_rate_inr is None:
        return "no budget per creator on the campaign"
    if not [r for r in creator.rates if r.currency.upper() == "INR"]:
        return "price unknown: the creator has no INR rate"
    price, _ = rules.package_for(creator, campaign)
    if price is not None:
        return "budget input not usable"
    if campaign.deliverables:
        return "price unknown: no rate or bundle for the confirmed deliverables"
    return "price unknown: no rate for the campaign's platforms / content types"


def missing_rows(split: str, campaign_id: UUID, creator_pid: str, label_sources: str, pair: Any,
                 result: Any) -> list[dict[str, Any]]:
    """One row per missing feature of a scored pair, with the engine's note (budget_fit: the absent input)."""
    if not result.scored:
        return []
    out = []
    for comp in [*result.components.brand, *result.components.creator]:
        if comp.confidence != 0:
            continue
        reason = budget_reason(pair) if comp.name == "budget_fit" else (getattr(comp, "note", None) or UNKNOWN)
        out.append({"split": split, "campaign_id": str(campaign_id), "creator_pid": creator_pid,
                    "label_sources": label_sources, "feature": comp.name, "reason": reason})
    return out


def run_folder(plans: Sequence[Any], load: Callable[[UUID, Sequence[UUID]], Any], vectors: Any,
               creator_key: dict[UUID, str], matching_config: Any, runs_root: Path, config: Any,
               inputs: Sequence[Path] = ()) -> Path:
    """Campaign attributes and missing-feature reasons for the plans (content off, R4 off); returns the run folder."""
    import json
    from collections import Counter

    from app.ml.training.matching_experiment import gate
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    campaigns, missing, skipped = [], [], 0
    with start_run(runs_root, "phase7_facts", config, inputs=inputs) as run:
        require_free_disk(runs_root, config.disk.min_free_gb)
        with stage("facts", run.timings) as t:
            for plan in plans:
                loaded = load(plan.campaign_id, plan.creators)
                if loaded is None:
                    skipped += 1
                    continue
                campaigns.append(campaign_row(plan.split, plan.campaign_id, loaded.campaign))
                prepared = gate.prepare(loaded, content=None, vectors=vectors, creator_key=creator_key,
                                        config=matching_config)
                ids = [c for c in plan.creators if c in prepared.inputs and plan.keys[c].label_sources]
                for cid, result in gate.score(prepared, matching_config, ids).items():
                    key = plan.keys[cid]
                    missing += missing_rows(plan.split, plan.campaign_id, key.creator_pid, key.label_sources,
                                            prepared.inputs[cid].pair, result)
                t.items += len(ids)
        pq.write_table(pa.Table.from_pylist(campaigns, schema=CAMPAIGN_SCHEMA), run.folder / "campaigns.parquet",
                       compression="zstd")
        pq.write_table(pa.Table.from_pylist(missing, schema=MISSING_SCHEMA), run.folder / "missing.parquet",
                       compression="zstd")
        run.metrics = {"campaigns": len(campaigns), "skipped": skipped, "missing_rows": len(missing),
                       "by_feature": dict(sorted(Counter(r["feature"] for r in missing).items()))}
        (run.folder / "report.json").write_text(json.dumps(run.metrics, indent=2, sort_keys=True) + "\n")
        run.outputs = [run.folder / "campaigns.parquet", run.folder / "missing.parquet"]
    return run.folder
