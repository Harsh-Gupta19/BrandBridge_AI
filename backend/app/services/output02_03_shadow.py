"""Default-off local shadow orchestration; no activation and no source-field writes."""

import logging
import os
import threading
from collections import Counter
from functools import lru_cache
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.output01_inputs import prepare_input, source_input_hash
from app.core.output01_shadow_config import guard_database, shadow_enabled
from app.ml.inference.output01_ac_assets import selection_lock
from app.ml.inference.output02_03_assets import version
from app.repositories.output01_storage_repo import Output01StorageRepository
from app.services.output01_shadow import load_policy
from app.services.output01_storage import ac_candidate_registration
from app.services.output02_03_storage import AuxiliaryStorageService

log = logging.getLogger(__name__)


def enabled(output):
    return os.environ.get("OUTPUT" + output + "_SHADOW_ENABLED", "false").lower() in (
        "true",
        "1",
        "yes",
    )


@lru_cache(maxsize=2)
def runtime_once(output):
    from app.ml.inference.output02_03 import AuxiliaryRuntime

    return AuxiliaryRuntime.from_env(output)


def classify_batch(
    db,
    items,
    platforms,
    output,
    model_version,
    policy,
    *,
    runtime_factory=runtime_once,
    allow_encode=True,
):
    service = AuxiliaryStorageService(db)
    if model_version != version(output):
        raise ValueError("Exact frozen model version required")
    counts = Counter(selected=len(items))
    ids = [r.id for r in items]
    saved = service.repo.saved(output, model_version, ids)
    pmap, emap = ({}, {})
    if output == "02":
        pmap, emap = service.repo.dependencies(
            ids,
            ac_candidate_registration("local://existing-ac").model_version,
            selection_lock()["encoder_revision"],
        )
    records = []
    hashes = {}
    dependencies = {}
    for item in items:
        if not policy.allowed(item):
            counts["scope_excluded"] += 1
            continue
        h = source_input_hash(item.caption, item.metrics_json)
        if (item.id, h) in saved:
            counts["same_hash_skipped"] += 1
            continue
        record = {
            "content_item_id": str(item.id),
            "input_index": len(records),
            "caption": item.caption,
            "stored_hashtags": (item.metrics_json or {}).get("hashtags"),
        }
        if output == "02":
            p, e = pmap.get((item.id, h)), emap.get((item.id, h))
            if p is None:
                counts["missing_current_output01_prediction"] += 1
                continue
            if e is None and allow_encode and p.status == "completed":
                # The sole encoder path is the existing pinned Output01 runtime.
                from app.services.output01_shadow import (
                    _runtime_lock,
                )
                from app.services.output01_shadow import (
                    runtime_once as output01_runtime,
                )

                pre = prepare_input(item.caption, item.metrics_json)
                if not pre["gate_unclear"]:
                    with _runtime_lock:
                        rt = output01_runtime()
                        vector = rt.encoder.encode([pre["model_text"]])[0]
                    repo = Output01StorageRepository(db)
                    new_id = repo.insert_embedding(
                        {
                            "content_item_id": item.id,
                            "input_hash": h,
                            "encoder_id": "intfloat/multilingual-e5-small",
                            "encoder_revision": selection_lock()["encoder_revision"],
                            "embedding": vector.tolist(),
                        }
                    )
                    if new_id is not None:
                        from app.models.output01_storage import ContentItemEmbedding

                        e = db.get(ContentItemEmbedding, new_id)
                    else:
                        _, values = service.repo.dependencies(
                            [item.id], p.model_version, selection_lock()["encoder_revision"]
                        )
                        e = values.get((item.id, h))
                    counts["fallback_encoded"] += 1
            if e is None:
                counts["missing_current_embedding"] += 1
                continue
            record.update(
                embedding=[float(v) for v in e.embedding],
                embedding_model_text_hash=prepare_input(item.caption, item.metrics_json)[
                    "model_text_hash"
                ],
            )
            dependencies[item.id] = (p, e)
            counts["stored_embedding_reused"] += 1
        hashes[item.id] = h
        records.append(record)
    if not records:
        return dict(counts)
    try:
        runtime = runtime_factory(output)
        predictions = runtime.predict_batch(records)
        for i, row in enumerate(predictions):
            if row.input_index != i or row.content_item_id != records[i]["content_item_id"]:
                raise ValueError("Runtime identity mismatch")
            counts[row.status] += 1
        stored = service.persist(output, predictions, hashes, dependencies)
        counts["processed"] += stored["inserted"]
        counts["same_hash_skipped"] += stored["skipped"]
    except Exception:
        db.rollback()
        raise
    return dict(counts)


def after_account_sync(db, account_id, *, submit=None):
    """One post-commit job preserves Output01→Output02 dependency ordering."""
    from app.services.content_pipeline import enabled as pipeline_enabled
    from app.services.content_pipeline import enqueue_after_sync

    if pipeline_enabled():
        return enqueue_after_sync(db, account_id)
    if not (shadow_enabled() or enabled("02") or enabled("03")):
        return {"status": "disabled"}
    try:
        url = db.get_bind().engine.url.render_as_string(hide_password=False)
        guard_database(url, allow_test=True)
        ids = Output01StorageRepository(db).account_content_ids(account_id)
        if not ids:
            return {"status": "empty"}

        def job():
            engine = None
            try:
                engine = sa.create_engine(url, hide_parameters=True)
                with Session(engine, expire_on_commit=False) as session:
                    policy = load_policy()
                    if shadow_enabled():
                        from app.services.output01_shadow import after_sync

                        after_sync(session, ids, submit=lambda f: f(), policy=policy)
                    for output in ("03", "02"):
                        if not enabled(output):
                            continue
                        try:
                            service = AuxiliaryStorageService(session)
                            service.register(output, os.environ["OUTPUT" + output + "_BUNDLE_DIR"])
                            pairs = Output01StorageRepository(session).items_with_platform(
                                ids,
                                allowed_creators=[
                                    UUID(i) for i in policy.creators - policy.excluded_creators
                                ],
                                excluded_posts=[
                                    UUID(i) for i in policy.posts.intersection(str(v) for v in ids)
                                ],
                            )
                            outcome = classify_batch(
                                session,
                                [p for p, _ in pairs],
                                {
                                    p.id: str(
                                        platform.value if hasattr(platform, "value") else platform
                                    )
                                    for p, platform in pairs
                                },
                                output,
                                version(output),
                                policy,
                            )
                            log.info("Output%s shadow counts: %s", output, outcome)
                        except Exception as exc:
                            session.rollback()
                            log.warning(
                                "Output%s shadow skipped (%s); provider sync preserved",
                                output,
                                type(exc).__name__,
                            )
            except Exception as exc:
                log.warning("Content shadow job skipped (%s)", type(exc).__name__)
            finally:
                if engine is not None:
                    engine.dispose()

        if submit:
            submit(job)
        else:
            threading.Thread(target=job, name="content-shadow", daemon=True).start()
        return {"status": "queued"}
    except Exception as exc:
        log.warning("Content shadow scheduling skipped (%s)", type(exc).__name__)
        return {"status": "skipped", "error_type": type(exc).__name__}
