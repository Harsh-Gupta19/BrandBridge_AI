"""HY matching readiness: what must be true before MATCHING_HY_ENABLED is switched on. Read only.

    cd backend
    python -m scripts.matching_hy_readiness                                   # coverage report
    python -m scripts.matching_hy_readiness --pools 20                        # + Gate 2 on real pools
    python -m scripts.matching_hy_readiness --compare-parser <run folder> --limit 529

The report (counts and shares only; no ids, names or text):
- the flags, and whether the content models HY was validated on are the active ones;
- posts of discoverable creators: with a current COMPLETED v1.1 Output01 row, with a commercial
  intent row, with a stored query vector of the pinned encoder; creators with >= 3 such vectors;
- confirmed campaigns per objective; AWARENESS ones with content requirements, with a current
  requirement vector, and where the requirements came from;
- ``--pools N``: for N confirmed AWARENESS campaigns, the share of eligible-pool pairs with the sub
  and best_post components present (Matching v3 Gate 2 needed >= 0.80 each) and with no posts;
- ``--compare-parser``: campaign_parser_v2 on the annotated briefs against their guide-v2.1
  annotations, per field: exact set agreement, mean Jaccard, precision and recall. This calls the
  LLM once per campaign (cost) and writes nothing, not even the AI log.

Ready = the models are active, every coverage share is at least the threshold, and (when run) every
pool passes Gate 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, true

from scripts._matching_eval import Deps

THRESHOLD = 0.80


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pools", type=int, default=0)
    p.add_argument("--compare-parser", type=Path, default=None)
    p.add_argument("--limit", type=int, default=None)
    return p


def share(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def coverage(session) -> dict[str, Any]:
    from app.core import content_policy
    from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
    from app.models.creator_content_item import CreatorContentItem
    from app.models.creator_profile import CreatorProfile
    from app.models.model_version import ModelVersion
    from app.services import content_alignment as ca

    names = {v: t for t, v in ca.HY_MODELS.items()}
    models = {names[m.model_version]: m for m in session.scalars(
        select(ModelVersion).where(ModelVersion.model_version.in_(list(names))))}
    discoverable = select(CreatorProfile.id).where(CreatorProfile.is_discoverable == true())
    posts = session.scalar(select(func.count()).select_from(CreatorContentItem)
                           .where(CreatorContentItem.creator_id.in_(discoverable))) or 0

    def with_row(output_type: str, completed: bool) -> int:
        model = models.get(output_type)
        if model is None:
            return 0
        stmt = select(func.count(func.distinct(ContentItemPrediction.content_item_id))).where(
            ContentItemPrediction.model_version_id == model.id,
            ContentItemPrediction.is_current == true(),
            ContentItemPrediction.creator_id.in_(discoverable))
        if completed:
            stmt = stmt.where(ContentItemPrediction.status == "COMPLETED")
        return session.scalar(stmt) or 0

    vectors = (select(ContentItemEmbedding.creator_id,
                      func.count(func.distinct(ContentItemEmbedding.content_item_id)).label("n"))
               .join(ModelVersion, ModelVersion.id == ContentItemEmbedding.model_version_id)
               .where(ContentItemEmbedding.is_current == true(),
                      ContentItemEmbedding.embedding_role == "query",
                      ContentItemEmbedding.creator_id.in_(discoverable),
                      ModelVersion.encoder_name == content_policy.ENCODER_NAME,
                      ModelVersion.encoder_revision == content_policy.ENCODER_REVISION)
               .group_by(ContentItemEmbedding.creator_id)).subquery()
    with_vectors = session.scalar(select(func.coalesce(func.sum(vectors.c.n), 0))) or 0
    creators_3 = session.scalar(select(func.count()).select_from(vectors).where(vectors.c.n >= 3)) or 0
    creators = session.scalar(select(func.count()).select_from(discoverable.subquery())) or 0
    active = {t: bool(m.is_active) for t, m in models.items()}
    return {
        "hy_models": {t: {"registered": t in models, "active": active.get(t, False)}
                      for t in ca.HY_MODELS},
        "hy_models_active": all(active.get(t) for t in ca.HY_MODELS),
        "discoverable_creators": creators, "posts": posts,
        "posts_v11_output01_completed": share(with_row("OUTPUT01", True), posts),
        "posts_v11_commercial": share(with_row("COMMERCIAL_INTENT", False), posts),
        "posts_with_query_vector": share(with_vectors, posts),
        "creators_with_3_vectors": share(creators_3, creators),
    }


def campaigns(session) -> dict[str, Any]:
    from app.core import content_policy
    from app.models.campaign import Campaign
    from app.models.campaign_requirement import CampaignRequirement
    from app.services import campaign_content_requirements as ccr

    rows = session.execute(select(Campaign.objective, CampaignRequirement)
                           .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
                           .where(Campaign.confirmed_at.is_not(None))).all()
    by_objective = Counter(str(o or "NONE") for o, _ in rows)
    aw = [r for o, r in rows if str(o or "").upper() == "AWARENESS"]
    sources = Counter(((r.extraction_confidence or {}).get("content") or {}).get("source") or "none"
                      for r in aw)
    with_fields = sum(any(getattr(r, f) for f in ccr.FIELDS) for r in aw)
    with_vector = sum(r.requirement_embedding is not None
                      and r.requirement_encoder_revision == content_policy.ENCODER_REVISION
                      and r.requirement_text_hash == ccr.text_hash(ccr.requirement_text(r))
                      for r in aw)
    return {"confirmed_by_objective": dict(sorted(by_objective.items())),
            "awareness": len(aw), "awareness_with_content_requirements": share(with_fields, len(aw)),
            "awareness_with_current_vector": share(with_vector, len(aw)),
            "awareness_requirement_sources": dict(sorted(sources.items()))}


def pools(session, n: int) -> dict[str, Any]:
    from app.core.matching.config import load_matching_config
    from app.models.campaign import Campaign
    from app.services.pair_scoring import PairScoringService

    service = PairScoringService(session, config=load_matching_config("scoring-v3"))
    ids = list(session.scalars(select(Campaign.id).where(
        Campaign.confirmed_at.is_not(None), func.upper(Campaign.objective) == "AWARENESS")
        .order_by(Campaign.id).limit(n)))
    facts = service._eligibility.campaign_facts(ids)
    out = {"campaigns": 0, "not_available": Counter(), "passing_gate_2": 0, "pairs": 0,
           "sub": 0, "best_post": 0, "no_posts": 0}
    for cid in ids:
        if cid not in facts:
            out["not_available"]["not confirmed or not loadable"] += 1
            continue
        aligned, reason = service.campaign_alignment(facts[cid])
        if aligned is None:
            out["not_available"][reason] += 1
            continue
        out["campaigns"] += 1
        values = list(aligned.values())
        sub = sum(a.components.get("sub") is not None for a in values)
        best = sum(a.components.get("best_post") is not None for a in values)
        out["pairs"] += len(values)
        out["sub"] += sub
        out["best_post"] += best
        out["no_posts"] += sum(a.no_posts for a in values)
        if values and sub / len(values) >= THRESHOLD and best / len(values) >= THRESHOLD:
            out["passing_gate_2"] += 1
    pairs = out["pairs"]
    return {"campaigns": out["campaigns"], "not_available": dict(out["not_available"]),
            "passing_gate_2": out["passing_gate_2"], "pool_pairs": pairs,
            "sub_present": share(out["sub"], pairs), "best_post_present": share(out["best_post"], pairs),
            "no_posts": share(out["no_posts"], pairs)}


def compare_parser(folder: Path, limit: int | None, model: Any = None,
                   route_for: Any = None) -> dict[str, Any]:
    """campaign_parser_v2 on each annotated brief vs its annotation (per field)."""
    from app.ai.chains.base import DEFAULT_MODEL
    from app.ai.chains.campaign_content import parse_campaign_content
    from app.services import campaign_content_requirements as ccr
    from scripts.backfill_campaign_requirements import read_annotations

    annotations = list(read_annotations(folder).items())[:limit]
    fields = [f for f in ccr.FIELDS if f != "formats_not_wanted"]
    stats = {f: Counter() for f in fields}
    failed = 0
    for cid, entry in annotations:
        inputs = entry["inputs"]
        expected, _, _ = ccr.check_values(ccr.from_annotation(entry["record"]),
                                          inputs.get("languages") or [])
        context = {"objective": str(inputs.get("objective") or ""),
                   "platforms": ", ".join(inputs.get("platforms") or []),
                   "deliverables": ", ".join(inputs.get("content_types") or []),
                   "deal_type": str(inputs.get("collaboration_model") or ""),
                   "required_languages": ", ".join(inputs.get("languages") or []),
                   "declared_categories": ", ".join(inputs.get("declared_category_ids") or [])}
        run = parse_campaign_content(inputs.get("brief") or "", context=context,
                                     vocabulary=ccr.vocabulary(),
                                     route=route_for(cid) if route_for else None,
                                     model=model if model is not None else DEFAULT_MODEL)
        if run.output is None:
            failed += 1
            continue
        got, _, _ = ccr.check_values(ccr.from_draft(run.output), inputs.get("languages") or [])
        for f in fields:
            a, b = set(expected[f]), set(got[f])
            s = stats[f]
            s["n"] += 1
            s["exact"] += a == b
            s["jaccard_x1000"] += round(1000 * (len(a & b) / len(a | b) if a | b else 1.0))
            s["tp"] += len(a & b)
            s["fp"] += len(b - a)
            s["fn"] += len(a - b)
    per_field = {}
    for f, s in stats.items():
        per_field[f] = {"campaigns": s["n"], "exact": share(s["exact"], s["n"]),
                        "mean_jaccard": round(s["jaccard_x1000"] / 1000 / s["n"], 4) if s["n"] else None,
                        "precision": share(s["tp"], s["tp"] + s["fp"]),
                        "recall": share(s["tp"], s["tp"] + s["fn"])}
    return {"annotated": len(annotations), "parser_failed": failed, "per_field": per_field}


def run(args: argparse.Namespace, deps: Deps, model: Any = None) -> dict[str, Any]:
    import app.models  # noqa: F401  (registers every mapper)
    from app.core.config import settings

    host, port, path = deps.target()
    report: dict[str, Any] = {
        "target": f"{host}:{port}{path}",
        "flags": {"MATCHING_HY_ENABLED": settings.matching_hy_enabled,
                  "CAMPAIGN_CONTENT_REQUIREMENTS_ENABLED": settings.campaign_content_requirements_enabled,
                  "AI_CHAINS_ENABLED": settings.ai_chains_enabled}}
    with deps.session() as session:
        report["content"] = coverage(session)
        report["campaigns"] = campaigns(session)
        if args.pools:
            report["pools"] = pools(session, args.pools)
        if args.compare_parser is not None:
            route_for = None
            if model is None:
                from uuid import UUID

                from app.ai.routing import Subjects
                from app.services.ai_data_router import DataRouter

                router = DataRouter(session)

                def route_for(cid: str):
                    return router.route(Subjects.of(campaigns=[UUID(cid)]))

            report["parser_vs_annotations"] = compare_parser(args.compare_parser, args.limit,
                                                             model, route_for)
        session.rollback()  # read only
    content, camp = report["content"], report["campaigns"]
    checks = [content["hy_models_active"]] + [
        (v or 0) >= THRESHOLD for v in (content["posts_v11_output01_completed"],
                                        content["posts_with_query_vector"],
                                        camp["awareness_with_content_requirements"],
                                        camp["awareness_with_current_vector"])]
    if "pools" in report:
        checks.append(report["pools"]["campaigns"] > 0
                      and report["pools"]["passing_gate_2"] == report["pools"]["campaigns"])
    report["ready"] = all(checks)
    return report


def main(argv: list[str] | None = None, deps: Deps | None = None, model: Any = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps, model)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(0 if main().get("ready") else 1)
