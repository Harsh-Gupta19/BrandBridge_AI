"""Read-only current-revision coverage, source agreement and private review exports."""

import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from app.core.output01_inputs import source_input_hash
from app.ml.inference.output01_ac_assets import selection_lock
from app.ml.inference.output02_03_assets import version
from app.repositories.output02_03_repo import AuxiliaryRepository
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction
from app.services.output01_storage import ac_candidate_registration


def source_language(metrics):
    raw = metrics.get("language_group") or metrics.get("caption_language")
    mapping = {
        "english": "English",
        "en": "English",
        "hindi": "Hindi",
        "hi": "Hindi",
        "hinglish": "Hinglish",
        "other_indian_languages_and_dialects": "Other Indian languages & dialects",
        "other indian languages & dialects": "Other Indian languages & dialects",
        "unclear": "Unclear",
    }
    return mapping.get(raw.strip().lower()) if isinstance(raw, str) else None


def audit(db, policy, root, *, review_size=300):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    repo = AuxiliaryRepository(db)
    meta = repo.identity_metadata()
    allowed = []
    excluded = 0
    for row in meta:
        item = SimpleNamespace(
            id=row.id,
            creator_id=row.creator_id,
            metrics_json={"output01_shadow_role": row.role or "pool"},
        )
        if policy.allowed(item):
            allowed.append(row.id)
        else:
            excluded += 1
    allowed_set = set(allowed)
    reports = {
        o: {
            "eligible": 0,
            "covered": 0,
            "missing_current": 0,
            "status_counts": Counter(),
            "class_counts": Counter(),
            "by_platform": defaultdict(Counter),
            "by_output01_category": defaultdict(Counter),
            "agreement": Counter(),
        }
        for o in ("02", "03")
    }
    for output in reports:
        saved = repo.prediction_ids(output, version(output))
        if set(saved) - allowed_set:
            raise ValueError("Predictions outside allowed non-Test scope")
        model = repo.model(version(output))
        if model is None or model.status != "candidate":
            raise ValueError("Both model registrations must remain candidates")
        if output == "02" and model.metrics_json.get("validation_status") != "not_human_reviewed":
            raise ValueError("Commercial validation guard marker changed")
    rng = random.Random(42)
    pools = {o: defaultdict(list) for o in reports}
    seen = {o: Counter() for o in reports}
    counts = {
        "source_scope_excluded_metadata_only": excluded,
        "allowed_posts": len(allowed),
        "dependency_mismatches": 0,
        "band_mapping_mismatches": 0,
        "test_accessed": False,
        "external_unseen_accessed": False,
        "accuracy_evaluation": False,
        "read_only": True,
    }
    for offset in range(0, len(allowed), 512):
        ids = allowed[offset : offset + 512]
        maps = {o: repo.rows_for_ids(o, version(o), ids) for o in reports}
        pmap, emap = repo.dependencies(
            ids,
            ac_candidate_registration("local://existing-ac").model_version,
            selection_lock()["encoder_revision"],
        )
        for item, platform in repo.source_rows(ids):
            h = source_input_hash(item.caption, item.metrics_json)
            key = (item.id, h)
            parent, embedding = pmap.get(key), emap.get(key)
            category = (
                parent.category_id
                if parent is not None and parent.category_id
                else "no_current_category"
            )
            platform = str(platform.value if hasattr(platform, "value") else platform or "unknown")
            for output, report in reports.items():
                eligible = output == "03" or (parent is not None and embedding is not None)
                p = maps[output].get(key)
                if eligible:
                    report["eligible"] += 1
                    report["covered" if p is not None else "missing_current"] += 1
                elif output == "02":
                    report.setdefault("dependency_ineligible", Counter())[
                        "no_current_prediction" if parent is None else "no_current_embedding"
                    ] += 1
                if p is None:
                    continue
                schema = CommercialPrediction if output == "02" else LanguagePrediction
                schema.model_validate(p.payload)
                report["status_counts"][p.status] += 1
                if p.error_code:
                    report.setdefault("error_code_counts", Counter())[p.error_code] += 1
                label = p.commercial_intent if output == "02" else p.language_group
                report["class_counts"][label or "failed_no_label"] += 1
                report["by_platform"][platform][label or "failed_no_label"] += 1
                report["by_output01_category"][category][label or "failed_no_label"] += 1
                if output == "02":
                    if p.dependency_prediction_id != (
                        parent.id if parent else None
                    ) or p.dependency_embedding_id != (embedding.id if embedding else None):
                        counts["dependency_mismatches"] += 1
                    report.setdefault("band_counts", Counter())[p.confidence_band or "none"] += 1
                    report.setdefault("decided_by_counts", Counter())[p.decided_by or "none"] += 1
                    report.setdefault("candidate_mapping_counts", Counter())[
                        p.organic_or_sponsored_candidate or "none"
                    ] += 1
                    prior = (item.organic_or_sponsored or "UNKNOWN").upper()
                    if prior in ("SPONSORED", "ORGANIC"):
                        report["agreement"]["known_source"] += 1
                        report["agreement"]["matches"] += prior == p.organic_or_sponsored_candidate
                        report["agreement"]["unresolved_prediction"] += (
                            p.organic_or_sponsored_candidate == "UNKNOWN"
                        )
                    else:
                        report["agreement"]["unknown_source_excluded"] += 1
                    stratum = (
                        platform,
                        label or "failed",
                        p.confidence_band or "none",
                        p.decided_by or "none",
                    )
                else:
                    report.setdefault("script_counts", Counter())[
                        p.script or "failed_no_script"
                    ] += 1
                    report.setdefault("script_by_platform", defaultdict(Counter))[platform][
                        p.script or "failed_no_script"
                    ] += 1
                    if p.status == "completed":
                        report.setdefault("completed_iso_code_counts", Counter()).update(
                            p.iso_languages
                        )
                    prior = source_language(item.metrics_json or {})
                    if prior:
                        report["agreement"]["known_source"] += 1
                        report["agreement"]["matches"] += prior == p.language_group
                    else:
                        report["agreement"]["missing_or_unmapped_source_excluded"] += 1
                    stratum = (platform, label or "failed", p.script or "none", p.status)
                seen[output][stratum] += 1
                pool = pools[output][stratum]
                value = {
                    "post_id": str(item.id),
                    "creator_id": str(item.creator_id),
                    "platform": platform,
                    "input_hash": h,
                    "status": p.status,
                    "label": label,
                    "script": getattr(p, "script", None),
                    "confidence_band": getattr(p, "confidence_band", None),
                    "decided_by": getattr(p, "decided_by", getattr(p, "label_source", None)),
                    "score": p.score,
                    "needs_review": p.needs_review,
                    "model_version": p.model_version,
                    "error_code": p.error_code,
                }
                if len(pool) < review_size:
                    pool.append(value)
                else:
                    j = rng.randrange(seen[output][stratum])
                    if j < review_size:
                        pool[j] = value
        db.expunge_all()
    for output, report in reports.items():
        report["coverage"] = report["covered"] / report["eligible"] if report["eligible"] else None
        agreement = report["agreement"]
        agreement.setdefault("known_source", 0)
        agreement.setdefault("matches", 0)
        agreement["agreement"] = (
            agreement["matches"] / agreement["known_source"] if agreement["known_source"] else None
        )
        report["agreement_reference"] = (
            "Agreement with supplied source metadata, not accuracy; unknown/unmapped source excluded"
        )
        if output == "02":
            n = sum(report["status_counts"].values())
            report["sponsored_candidate_share"] = (
                report.get("candidate_mapping_counts", {}).get("SPONSORED", 0) / n if n else None
            )
        report["mix_denominators"] = (
            "Class/script counts include all persisted statuses; failed has no label. ISO code counts use completed language rows and can overlap."
        )
        rows = []
        for pool in pools[output].values():
            rng.shuffle(pool)
        keys = sorted(pools[output])
        while len(rows) < review_size:
            added = False
            for key in keys:
                if pools[output][key] and len(rows) < review_size:
                    rows.append(pools[output][key].pop())
                    added = True
            if not added:
                break
        ids = [__import__("uuid").UUID(r["post_id"]) for r in rows]
        captions = {str(item.id): item.caption for item, _ in repo.source_rows(ids)}
        fields = [
            "post_id",
            "creator_id",
            "platform",
            "input_hash",
            "caption",
            "status",
            "label",
            "script",
            "confidence_band",
            "decided_by",
            "score",
            "needs_review",
            "error_code",
            "model_version",
            "human_label",
            "review_notes",
        ]
        path = root / ("output" + output + "_review_300.csv")
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    dict(row, caption=captions[row["post_id"]], human_label="", review_notes="")
                )
        report["review_export"] = {
            "path": str(path.resolve()),
            "rows": len(rows),
            "seed": 42,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "stratification": "Round-robin across observed class/platform/band-or-script/status strata with per-stratum reservoir sampling; not a random accuracy estimate",
        }
    counts["outputs"] = reports
    counts["passed"] = not (
        counts["dependency_mismatches"]
        or counts["band_mapping_mismatches"]
        or any(r["missing_current"] for r in reports.values())
    )
    (root / "verification_and_summary.json").write_text(json.dumps(counts, indent=2) + "\n")
    with (root / "distribution_counts.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["output", "dimension", "group", "label", "count"])
        for output, report in reports.items():
            for dimension in (
                "status_counts",
                "class_counts",
                "band_counts",
                "decided_by_counts",
                "script_counts",
                "candidate_mapping_counts",
                "error_code_counts",
            ):
                for label, n in report.get(dimension, {}).items():
                    writer.writerow([output, dimension, "all", label, n])
            for dimension in ("by_platform", "by_output01_category", "script_by_platform"):
                for group, values in report.get(dimension, {}).items():
                    for label, n in values.items():
                        writer.writerow([output, dimension, group, label, n])
    return counts
