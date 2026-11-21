"""Phase4 deterministic current-revision creator summaries; local shadow only."""

import hashlib
import json
from collections import Counter
from types import SimpleNamespace

from app.core import taxonomy
from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import guard_database
from app.ml.inference.output02_03_assets import version
from app.repositories.content_analysis_repo import ContentAnalysisRepository
from app.schemas.content_analysis import CreatorContentAnalysisOut
from app.services.output01_storage import ac_candidate_registration

POLICY = "creator_all_outputs_v1"
EVIDENCE_SHARE_PERCENT = 20  # a category/ISO code counts as evidence at >= 20% of completed posts
OUTPUTS = ("01", "02", "03")


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def selected_versions():
    return {
        "01": ac_candidate_registration("local://selected-ac").model_version,
        "02": version("02"),
        "03": version("03"),
    }


def distribution(values, denominator):
    counts = Counter(values)
    return {
        "denominator": denominator,
        "labels": [
            {
                "id": name,
                "count": count,
                "percentage": 100 * count / denominator if denominator else None,
            }
            for name, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        ],
    }


def summarize(records):
    """Only completed rows enter mixes; each head reports its own observed count."""
    outputs = {}
    for output in ("01", "02", "03"):
        rows = [r[output] for r in records]
        statuses = Counter((r or {}).get("status", "pending") for r in rows)
        completed = [r for r in rows if r and r["status"] == "completed"]
        mix = {
            "total_posts": len(records),
            "status_counts": dict(statuses),
            "completed_posts": len(completed),
            "coverage": len(completed) / len(records) if records else None,
            "human_corrected_heads": sum(r.get("_human_count", 0) for r in completed),
        }
        fields = {
            "01": ["category", "subcategory", "subject_tags", "editorial_format", "intent"],
            "02": ["commercial_intent"],
            "03": ["language_group", "script", "iso_languages"],
        }[output]
        for field in fields:
            observed = [r[field] for r in completed if field in r and r[field] is not None]
            labels = []
            for value in observed:
                labels.extend(sorted(set(value)) if isinstance(value, list) else [value])
            mix[field] = distribution(labels, len(observed))
            if field in ("subject_tags", "editorial_format", "iso_languages"):
                mix[field]["multilabel_shares_can_overlap"] = True
                mix[field]["known_empty_posts"] = sum(not v for v in observed)
        if output == "02":
            n = sum(
                r.get("confidence_band") == "high"
                and r.get("commercial_intent") in ("brand_sponsored", "affiliate_marketplace")
                for r in completed
            )
            mix["high_band_sponsored"] = {
                "count": n,
                "denominator": len(completed),
                "percentage": 100 * n / len(completed) if completed else None,
                "meaning": "Model/rule candidate, not proof of payment; human class corrections do not upgrade the original confidence band.",
            }
            mix["confidence_bands"] = dict(
                Counter(r.get("confidence_band", "unknown") for r in completed)
            )
        outputs[output] = mix
    return {
        "policy_version": POLICY,
        "population": "All allowed current posts, all connected supported platforms, all time; no confidence filtering",
        "label_basis": "Current selected-model outputs with current same-model, same-input human corrections where present",
        "outputs": outputs,
        "minimum_posts_for_summary": 10,
        "sufficient_support": {o: v["completed_posts"] >= 10 for o, v in outputs.items()},
        "product_matching_activated": False,
        "iso_warning": "ISO codes overlap and may be provisional; not verified campaign eligibility.",
    }


def typed_evidence(summary):
    """Typed matching evidence derived from a summary (also used by the storage copy)."""
    outputs = summary["outputs"]
    first, commercial, language = outputs["01"], outputs["02"], outputs["03"]

    def strong(mix, *, drop=()):
        return [
            label["id"]
            for label in mix["labels"]
            if label["id"] not in drop
            and label["percentage"] is not None
            and label["percentage"] >= EVIDENCE_SHARE_PERCENT
        ]

    band = commercial.get("high_band_sponsored") or {}
    percentage = band.get("percentage")
    return {
        "posts_analysed": first["completed_posts"],
        "evidence_category_ids": strong(first["category"], drop=("unclear",)),
        "evidence_iso_codes": strong(language["iso_languages"], drop=("und",)),
        "sponsored_share": round(percentage / 100, 4) if percentage is not None else None,
        "sufficient_support": bool(summary["sufficient_support"]["01"]),
    }


def materialize(item, maps, reviews):
    h = source_input_hash(item.caption, item.metrics_json)
    result = {}
    evidence = [str(item.id), h]
    for output in ("01", "02", "03"):
        p = maps[output].get((item.id, h))
        if not p:
            result[output] = None
            continue
        evidence.append(str(p.id))
        row = {"status": p.status, "_human_count": 0}
        reviewed_fields = set()
        if output == "01":
            row.update(
                category=p.category_id,
                subcategory=p.subcategory_id,
                intent=p.intent_id,
                subject_tags=[v["id"] for v in p.subject_tags],
                editorial_format=[v["id"] for v in p.editorial_formats],
            )
        elif output == "02":
            row.update(commercial_intent=p.commercial_intent_id, confidence_band=p.confidence_band)
        else:
            row.update(
                language_group=p.language_group_id, script=p.script, iso_languages=list(p.iso_codes)
            )
        for review in sorted(reviews.get(item.id, []), key=lambda r: str(r.id)):
            if (
                review.prediction_table == "output" + output
                and review.prediction_id == p.id
                and review.input_hash == h
            ):
                field = {
                    "category": "category",
                    "subcategory": "subcategory",
                    "intent": "intent",
                }.get(review.head, review.head)
                if field in row:
                    row[field] = review.label_value
                    reviewed_fields.add(field)
                    row["_human_count"] += 1
                    evidence.append(str(review.id))
                    if field == "language_group":
                        # Preserve original codes as evidence, never contradict a reviewed group.
                        row["iso_languages"] = (
                            None
                            if review.label_value == "other_indian_languages_and_dialects"
                            else taxonomy.iso_codes(review.label_value)
                        )
        if output == "01" and row.get("category") != p.category_id:
            # A parent correction cannot certify the old model's dependent labels.
            for field in ("subcategory", "subject_tags"):
                if field not in reviewed_fields:
                    row[field] = None
        result[output] = row
    return result, evidence


class ContentAggregateService:
    def __init__(self, db, policy):
        self.db = db
        self.repo = ContentAnalysisRepository(db)
        self.policy = policy
        self.versions = selected_versions()
        self.contract = digest({"policy": POLICY, "models": self.versions})

    def collect(self, creator_id):
        meta = self.repo.item_metadata(creator_id)
        ids = [
            r.id
            for r in meta
            if self.policy.allowed(
                SimpleNamespace(
                    id=r.id,
                    creator_id=r.creator_id,
                    metrics_json={"output01_shadow_role": r.role or "pool"},
                )
            )
        ]
        if (
            str(creator_id) not in self.policy.creators
            or str(creator_id) in self.policy.excluded_creators
        ):
            raise ValueError("Creator outside approved processing scope")
        items = self.repo.items(creator_id, ids)
        maps = self.repo.predictions(ids, self.versions)
        reviews = {}
        for r in self.repo.reviews(ids):
            reviews.setdefault(r.content_item_id, []).append(r)
        records = []
        evidence = []
        for item in items:
            row, identity = materialize(item, maps, reviews)
            records.append(row)
            evidence.append(identity)
        return summarize(records), digest(evidence)

    def refresh(self, creator_id):
        guard_database(
            self.db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        from sqlalchemy.engine import Engine

        if not self.db.in_transaction() and isinstance(self.db.get_bind(), Engine):
            self.db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        # An externally managed transaction (e.g. test fixture) owns its isolation.
        self.repo.lock_creator(creator_id)
        summary, input_digest = self.collect(creator_id)
        model_ids = [self.repo.model_id(self.versions[o]) for o in OUTPUTS]
        if any(m is None for m in model_ids):
            raise ValueError("Register all three models before summarising")
        identity = self.repo.save_snapshot(
            {
                "creator_id": creator_id,
                "contract_hash": self.contract,
                "input_digest": input_digest,
                "policy_version": POLICY,
                "model_version_ids": model_ids,
                "summary": summary,
                **typed_evidence(summary),
            }
        )
        self.db.commit()
        return {
            "inserted": identity is not None,
            "snapshot_id": str(identity) if identity else None,
            "posts": summary["outputs"]["01"]["total_posts"],
        }

    def read(self, user, creator_id):
        from app.services.creator import CreatorForbiddenError, CreatorNotFoundError

        profile = self.repo.profile(creator_id)
        if profile is None:
            raise CreatorNotFoundError(str(creator_id))
        if profile.user_id != user.id:
            raise CreatorForbiddenError(str(creator_id))
        import os

        if os.getenv("CONTENT_AGGREGATES_ENABLED", "false").lower() != "true":
            return CreatorContentAnalysisOut(creator_id=creator_id, status="disabled")
        guard_database(
            self.db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        snapshot = self.repo.latest(creator_id, self.contract)
        if snapshot is None:
            return CreatorContentAnalysisOut(creator_id=creator_id, status="pending")
        if self.policy is None:
            from app.services.content_scope import processing_policy

            self.policy = processing_policy(self.db)
        _, current = self.collect(creator_id)
        matching = self.repo.matching_snapshot(creator_id, self.contract, current)
        if matching is not None:
            snapshot = matching
        stale = current != snapshot.input_digest
        names = self.repo.model_versions(snapshot.model_version_ids)
        return CreatorContentAnalysisOut(
            creator_id=creator_id,
            status="stale" if stale else "ready",
            snapshot_id=snapshot.id,
            computed_at=snapshot.computed_at,
            stale=stale,
            policy_version=snapshot.policy_version,
            model_versions={
                o: names[m] for o, m in zip(OUTPUTS, snapshot.model_version_ids, strict=True)
            },
            summary=snapshot.summary,
            posts_analysed=snapshot.posts_analysed,
            evidence_category_ids=list(snapshot.evidence_category_ids),
            evidence_iso_codes=list(snapshot.evidence_iso_codes),
            sponsored_share=float(snapshot.sponsored_share)
            if snapshot.sponsored_share is not None
            else None,
            sufficient_support=snapshot.sufficient_support,
        )
