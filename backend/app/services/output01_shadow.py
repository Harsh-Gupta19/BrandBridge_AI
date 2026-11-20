"""Local-only, candidate-only shadow worker. No activation, aggregation or provider calls."""

import hashlib
import json
import logging
import os
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

from app.core.output01_inputs import prepare_input, source_input_hash
from app.core.output01_shadow_config import DEV_ROOT, guard_database, shadow_enabled
from app.schemas.output01_storage import PredictionStorageItem
from app.services.output01_storage import Output01StorageService, ac_candidate_registration

log = logging.getLogger(__name__)
_runtime_lock = threading.Lock()


class ScopePolicy:
    def __init__(self, values):
        self.creators = set(values["allowed_creator_ids"])
        self.excluded_creators = set(values.get("excluded_creator_ids", []))
        self.posts = set(values.get("excluded_post_ids", []))

    def allowed(self, item):
        role = (item.metrics_json or {}).get("output01_shadow_role", "pool")
        return (
            str(item.creator_id) in self.creators
            and str(item.creator_id) not in self.excluded_creators
            and str(item.id) not in self.posts
            and role == "pool"
        )


def load_policy():
    return ScopePolicy(json.loads((DEV_ROOT / "exclusion_policy.json").read_text()))


class CaptureEncoder:
    """Captures exact successful vectors; bounded hash cache uses only identical model text."""

    def __init__(self, base):
        self.base = base
        self.vectors = {}
        self.cache = OrderedDict()
        self.encoded = 0
        self.hits = 0
        self.frozen = {}
        self.frozen_hits = 0

    def lengths(self, texts):
        return self.base.lengths(texts)

    def encode(self, texts):
        import numpy as np

        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        for key in keys:
            if key in self.frozen and key not in self.cache:
                self.cache[key] = self.frozen[key]
                self.frozen_hits += 1
        missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in self.cache}
        if missing:
            vectors = self.base.encode(list(missing.values()))
            self.encoded += len(missing)
            for k, v in zip(missing, vectors, strict=True):
                self.cache[k] = v.copy()
        self.hits += len(texts) - len(missing)
        result = np.stack([self.cache[k] for k in keys]).astype(np.float32, copy=False)
        for k, v in zip(keys, result, strict=True):
            self.vectors[k] = v.copy()
            self.cache.move_to_end(k)
        while len(self.cache) > 4096:
            self.cache.popitem(last=False)
        return result


@lru_cache(maxsize=1)
def runtime_once():
    from app.ml.inference.output01 import Output01Adapter

    bundle = os.environ.get("OUTPUT01_BUNDLE_DIR")
    encoder = os.environ.get("OUTPUT01_ENCODER_DIR")
    if not bundle or not encoder:
        raise ValueError("Explicit offline bundle/encoder paths required")
    adapter = Output01Adapter.load_ac(Path(bundle), Path(encoder), device="cpu", batch_size=64)
    rt = adapter._runtime
    rt.encoder = CaptureEncoder(rt.encoder)
    cache_root = os.environ.get("OUTPUT01_VERIFIED_CACHE_ROOT")
    if cache_root:
        from app.services.output01_cache import load_verified_caches

        membership = os.environ.get("OUTPUT01_FROZEN_MEMBERSHIP")
        if not membership:
            raise ValueError("Explicit membership metadata required for cache reuse")
        rt.encoder.frozen, reports = load_verified_caches(
            cache_root,
            membership,
            rt.metadata["encoder_reference"],
            allowed_post_ids=set(
                json.loads((DEV_ROOT / "exclusion_policy.json").read_text())["allowed_post_ids"]
            ),
        )
        log.info("Verified non-Test cache reuse: %s", json.dumps(reports))
    return rt


def classify_batch(
    db,
    items,
    platforms,
    version,
    policy,
    *,
    runtime_factory=runtime_once,
    threshold=0.5,
    seed="output01_shadow_v1",
):
    guard_database(db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True)
    service = Output01StorageService(db)
    model = service.repo.model(version)
    if model is None or model.status != "candidate":
        raise ValueError("Shadow persistence requires registered candidate; never activates")
    result = {
        "selected": len(items),
        "scope_excluded": 0,
        "same_hash_skipped": 0,
        "processed": 0,
        "completed": 0,
        "gated": 0,
        "failed": 0,
        "queue_added": 0,
        "truncated": 0,
        "language_counts": {},
        "language_truncated": {},
    }
    selected = []
    metadata = []
    existing = service.repo.saved_revisions(version, [item.id for item in items])
    for item in items:
        if not policy.allowed(item) or platforms.get(item.id, "").lower() not in (
            "instagram",
            "youtube",
        ):
            result["scope_excluded"] += 1
            continue
        input_hash = source_input_hash(item.caption, item.metrics_json)
        if (item.id, input_hash) in existing:
            result["same_hash_skipped"] += 1
            continue
        try:
            model_hash = prepare_input(item.caption, item.metrics_json)["model_text_hash"]
        except (ValueError, TypeError):
            model_hash = None
        selected.append(item)
        metadata.append((input_hash, model_hash))
    if not selected:
        result["queue_added"] = service.populate_review_queue(
            version,
            score_threshold=threshold,
            seed=seed,
            content_item_ids=[item.id for item in items if policy.allowed(item)],
        )
        return result
    # No model is loaded for already processed, excluded or dry-run rows.
    with _runtime_lock:
        try:
            rt = runtime_factory()
        except Exception as exc:
            result.update(
                batch_skipped="runtime_initialization_failed", error_type=type(exc).__name__
            )
            log.warning(
                "Output01 shadow batch skipped: runtime initialization failed (%s)",
                type(exc).__name__,
            )
            return result
        if hasattr(rt.encoder, "vectors"):
            rt.encoder.vectors.clear()
        records = [
            {
                "content_item_id": str(p.id),
                "caption": p.caption,
                "platform": platforms[p.id],
                "stored_hashtags": (p.metrics_json or {}).get("hashtags"),
            }
            for p in selected
        ]
        rows = rt.predict_batch(records)
        if len(rows) != len(selected):
            raise ValueError("Runtime row alignment failure")
        writes = []
        for i, (item, row, hashes) in enumerate(zip(selected, rows, metadata, strict=True)):
            input_hash, model_hash = hashes
            if row.input_index != i or row.content_item_id != str(item.id):
                raise ValueError("Runtime identity mismatch")
            vector = rt.encoder.vectors.get(model_hash) if row.status == "completed" else None
            writes.append(
                PredictionStorageItem(
                    prediction=row,
                    input_hash=input_hash,
                    embedding=vector.tolist() if vector is not None else None,
                )
            )
            result[row.status] += 1
            result["truncated"] += row.truncated is True
            language = (
                (item.metrics_json or {}).get("language_group")
                or (item.metrics_json or {}).get("caption_language")
                or "unknown"
            )
            if not isinstance(language, str):
                language = "unknown"
            result["language_counts"][language] = result["language_counts"].get(language, 0) + 1
            result["language_truncated"][language] = result["language_truncated"].get(
                language, 0
            ) + (row.truncated is True)
        stored = service.persist_batch(version, writes)
        if hasattr(rt.encoder, "vectors"):
            rt.encoder.vectors.clear()
    result["processed"] = stored.inserted
    result["same_hash_skipped"] += stored.skipped
    result["queue_added"] = service.populate_review_queue(
        version, score_threshold=threshold, seed=seed, content_item_ids=[p.id for p in selected]
    )
    return result


def after_sync(db, content_item_ids, *, submit=None, policy=None, runtime_factory=runtime_once):
    """Called after adapter commit; flag-off is a no-op, failures never propagate to sync."""
    if not shadow_enabled():
        return {"status": "disabled"}
    try:
        url = db.get_bind().engine.url.render_as_string(hide_password=False)
        guard_database(url, allow_test=True)
        ids = list(dict.fromkeys(str(i) for i in content_item_ids))
        if not ids:
            return {"status": "empty"}

        def job():
            engine = None
            try:
                engine = sa.create_engine(url)
                factory = sessionmaker(engine, expire_on_commit=False)
                with factory() as session:
                    selected_policy = policy or load_policy()
                    reg = ac_candidate_registration("gdrive://1QdZDfI2wj7E74trOhoDZckZZCdct-rqA")
                    service = Output01StorageService(session)
                    service.register_model(reg)
                    pairs = service.repo.items_with_platform(
                        [UUID(i) for i in ids],
                        allowed_creators=[
                            UUID(i)
                            for i in selected_policy.creators - selected_policy.excluded_creators
                        ],
                        excluded_posts=[UUID(i) for i in selected_policy.posts.intersection(ids)],
                    )
                    result = classify_batch(
                        session,
                        [x[0] for x in pairs],
                        {
                            x[0].id: str(x[1].value if hasattr(x[1], "value") else x[1])
                            for x in pairs
                        },
                        reg.model_version,
                        selected_policy,
                        runtime_factory=runtime_factory,
                        threshold=float(os.environ.get("OUTPUT01_REVIEW_SCORE_THRESHOLD", ".5")),
                        seed=os.environ.get("OUTPUT01_REVIEW_SEED", "output01_shadow_v1"),
                    )
                    log.info("Output01 shadow sync result: %s", json.dumps(result))
            except Exception as exc:
                log.warning("Output01 shadow job skipped (%s); sync unchanged", type(exc).__name__)
            finally:
                if engine is not None:
                    engine.dispose()

        if submit is not None:
            submit(job)
        else:
            # Same stdlib daemon-thread pattern already used by the local category console.
            threading.Thread(target=job, name="output01-shadow", daemon=True).start()
        return {"status": "queued", "items": len(ids)}
    except Exception as exc:
        log.warning("Output01 shadow scheduling skipped (%s); sync unchanged", type(exc).__name__)
        return {"status": "skipped", "error_type": type(exc).__name__}


def after_account_sync(db, account_id):
    """Adapter post-commit boundary: disabled is zero SQL, and errors cannot fail sync."""
    if not shadow_enabled():
        return {"status": "disabled"}
    try:
        guard_database(
            db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        ids = Output01StorageService(db).repo.account_content_ids(account_id)
        return after_sync(db, ids)
    except Exception as exc:
        log.warning("Output01 shadow hook skipped (%s); sync unchanged", type(exc).__name__)
        return {"status": "skipped", "error_type": type(exc).__name__}
