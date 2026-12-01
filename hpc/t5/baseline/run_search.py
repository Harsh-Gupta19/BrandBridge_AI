"""Search-index rebuild with E5 fd1525a9 on a clone, in the worker environment (baseline step d,
P2 step p2, and the P2 smokes).

    cd backend
    DATABASE_URL=<bb_t5_base_* clone> C:/bb_t5_runtimes/worker_py312/Scripts/python \
        ../hpc/t5/baseline/run_search.py --label d_search
        [--subset 300 --encode-only]        encode a fixed subset without writing (P2 sweeps)
        [--replay-from bb_t5_throwaway_e5]  write the reference's vectors, no encoding (P2b)

Full rebuild (default): the same call as scripts/search_index.py rebuild after its confirmation
phrase: SearchIndexService(session, E5SearchEncoder(SEARCH_MODEL_PATH)).rebuild(). The P2 flags
(T5_SEARCH_BATCH, T5_SEARCH_BATCH_SIZE, T5_SEARCH_BULKWRITE, T5_SEARCH_WRITE_MODE,
T5_SEARCH_THREADS) come from the environment. Settings are isolated from .env exactly as in the
flow harness. Spans go to profiles/spans/<run_id>.jsonl; the harness accumulates per document
type: documents, encode seconds, save seconds, commits, commit seconds; and, when batching, the
pieces, encode calls (batches), batch fill (pieces / batch slots) and padding waste (1 - real
tokens / padded tokens). Process CPU (all threads) and peak RSS (Windows peak working set) are
read at the end. Writes hpc/t5/reports/data/<label>.json.

--subset N --encode-only: the N documents with the smallest sha256(kind:id) (a fixed mix of
kinds), encoded per document (T5_SEARCH_BATCH off) or batched, nothing written; the vectors are
compared with the reference database's (cosine).
--replay-from DB: an encoder that returns DB's stored current vectors (same name, revision and
recipe, so the same versions), so rebuild() runs the real write path with no encoding time.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

T5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T5 / "flows"))
import harness as H  # noqa: E402

DATA = T5 / "reports" / "data"
FLAGS = ("T5_SEARCH_BATCH", "T5_SEARCH_BATCH_SIZE", "T5_SEARCH_GROUP", "T5_SEARCH_BULKWRITE",
         "T5_SEARCH_WRITE_MODE", "T5_SEARCH_THREADS", "EMBED_THREADS")


def peak_rss_mb() -> float | None:
    """This process's peak working set (Windows; the worker venv has no psutil)."""
    if os.name != "nt":
        return None
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters),
                                          wintypes.DWORD]
    k.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    c = Counters()
    c.cb = ctypes.sizeof(c)
    if not k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
        return None
    return round(c.PeakWorkingSetSize / 2**20, 1)


def reference_vectors(url: str, ref_db: str) -> dict:
    """{(kind, id): float32 vector} of ref_db's current passage rows (read only)."""
    import numpy as np
    import psycopg

    sys.path.insert(0, str(T5 / "checks"))
    from same_vectors import TABLES, plain  # noqa: E402

    from hpc.t5.checks.common import guarded_url, read_only_url

    ref = guarded_url(urlunsplit(urlsplit(url)._replace(path="/" + ref_db)))
    out = {}
    with psycopg.connect(plain(read_only_url(ref))) as conn:
        for kind, (table, key, col) in TABLES.items():
            for entity, vec in conn.execute(
                    f"SELECT {key}::text, {col}::text FROM {table} "
                    "WHERE is_current AND embedding_role = 'passage'"):
                out[(kind, entity)] = np.array(json.loads(vec), dtype=np.float32)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--subset", type=int, default=0)
    p.add_argument("--encode-only", action="store_true")
    p.add_argument("--replay-from", default="")
    p.add_argument("--ref-db", default="bb_t5_throwaway_e5")
    a = p.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    db_name = urlsplit(url).path.lstrip("/")
    if not db_name.startswith("bb_t5_base_") and not a.encode_only:
        raise SystemExit("run_search.py writes vectors: only on a bb_t5_base_* clone")
    if not a.encode_only:
        H.check_clone(url)
    run_dir = H.REPO / "profiles" / "flows" / (db_name or "p2")
    run_dir.mkdir(parents=True, exist_ok=True)
    started_import = time.perf_counter()
    env = H.prepare_env(url, run_dir, "http://127.0.0.1:9")
    H.import_app(env)
    import numpy as np
    import sentence_transformers  # noqa: F401  (before the frozen clock: see ml_step.py)
    import torch

    from hpc.profiling import spans
    from hpc.t5 import instrument
    from hpc.t5.checks.common import frozen_date
    from hpc.t5.flows import win_compat

    instrument.apply(force=True)
    win_compat.apply()
    rid = spans.new_run_id(a.label.replace("_", "-"))
    spans.configure(enabled=True, run_id=rid)
    import_s = time.perf_counter() - started_import

    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.search import SearchIndexService

    per: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    current_kind = {"kind": "?"}
    pin = json.loads((T5 / "flows" / "workload_pin.json").read_text(encoding="utf-8"))
    extra: dict = {}
    cpu0 = time.process_time()
    with frozen_date(date.fromisoformat(pin["as_of_date"])), SessionLocal() as db:
        encoder = E5SearchEncoder(settings.search_model_path)
        if a.replay_from:
            vectors = reference_vectors(url, a.replay_from)

            def replay(docs, *args, **kwargs):
                return np.stack([vectors[(d.kind.value, str(d.id))] for d in docs])

            encoder.documents = replay
            encoder.documents_batched = replay
            encoder._load_model = lambda: None
        service = SearchIndexService(db, encoder)
        reps = service.representations
        enc_documents, save, commit = encoder.documents, reps.save, db.commit
        enc_batched = getattr(encoder, "documents_batched", None)  # P2a patch only
        save_many = reps.save_many

        def timed(fn, field):
            def wrapper(docs, *args, **kwargs):
                kind = getattr(docs[0].kind, "value", str(docs[0].kind)) if docs else "?"
                current_kind["kind"] = kind
                t = time.perf_counter()
                try:
                    return fn(docs, *args, **kwargs)
                finally:
                    per[kind][field] += time.perf_counter() - t
                    per[kind]["documents"] += len(docs)
                    per[kind]["chars"] += sum(len(d.text) for d in docs)
            return wrapper

        def timed_save(*args, **kwargs):
            t = time.perf_counter()
            try:
                return save(*args, **kwargs)
            finally:
                per[current_kind["kind"]]["save_s"] += time.perf_counter() - t

        def timed_save_many(*args, **kwargs):
            t = time.perf_counter()
            try:
                return save_many(*args, **kwargs)
            finally:
                per[current_kind["kind"]]["save_s"] += time.perf_counter() - t

        def timed_commit():
            t = time.perf_counter()
            try:
                return commit()
            finally:
                per[current_kind["kind"]]["commits"] += 1
                per[current_kind["kind"]]["commit_s"] += time.perf_counter() - t

        encoder.documents = timed(enc_documents, "encode_s")
        if enc_batched is not None:
            encoder.documents_batched = timed(enc_batched, "encode_s")
        reps.save, reps.save_many, db.commit = timed_save, timed_save_many, timed_commit
        model_t = time.perf_counter()
        encoder._load_model()  # load the weights once, timed apart from the first document
        model_s = time.perf_counter() - model_t
        t0 = time.perf_counter()
        if a.encode_only:
            docs = service.sources.documents()
            docs = sorted(docs, key=lambda d: hashlib.sha256(
                f"{d.kind.value}:{d.id}".encode()).hexdigest())[:a.subset or len(docs)]
            docs.sort(key=lambda d: (d.kind.value, str(d.id)))
            db.rollback()
            with spans.span("p2.encode_subset", label=a.label, documents=len(docs)):
                if getattr(settings, "t5_search_batch", False):  # P2a patch
                    got, k = [], 0
                    size = max(1, settings.t5_search_group)
                    while k < len(docs):  # the index's grouping: one kind, <= group size
                        j = k
                        while (j < len(docs) and j - k < size
                               and docs[j].kind == docs[k].kind):
                            j += 1
                        got.append(encoder.documents_batched(
                            docs[k:j], batch_size=settings.t5_search_batch_size,
                            stats=getattr(service, "batch_stats", {})))
                        k = j
                    got = np.concatenate(got)
                else:
                    got = np.concatenate([encoder.documents([d]) for d in docs])
            result = {"total": len(docs), "written": 0, "unchanged": 0, "encode_only": True}
            ref = reference_vectors(url, a.ref_db)
            cos = [float(np.dot(v, ref[(d.kind.value, str(d.id))]))
                   for d, v in zip(docs, got, strict=True)]
            extra["vs_reference"] = {"ref_db": a.ref_db, "min_cosine": min(cos),
                                     "mean_cosine": float(np.mean(cos)),
                                     "below_0_9999": sum(c < 0.9999 for c in cos),
                                     "bit_identical": sum(
                                         bool(np.array_equal(v, ref[(d.kind.value, str(d.id))]))
                                         for d, v in zip(docs, got, strict=True))}
        else:
            with spans.span("baseline.search_rebuild", label=a.label):
                result = service.rebuild()
        wall = time.perf_counter() - t0
    cpu_s = time.process_time() - cpu0
    spans.flush()
    kinds = {}
    for kind, v in per.items():
        n = v["documents"] or 1
        kinds[kind] = {k: round(x, 3) for k, x in v.items()}
        kinds[kind]["s_per_document"] = round((v["encode_s"] + v["save_s"] + v["commit_s"]) / n, 4)
        kinds[kind]["texts_per_s"] = round(v["documents"] / v["encode_s"], 3) if v["encode_s"] else None
    total_docs = sum(v["documents"] for v in per.values())
    total_enc = sum(v["encode_s"] for v in per.values())
    st = getattr(service, "batch_stats", {})
    batching = None
    if st.get("batches"):
        batching = {**st, "encode_calls": st["batches"],
                    "batch_fill_pct": round(100 * st["pieces"] / st["slots"], 2),
                    "padding_waste_pct": round(100 * (1 - st["real_tokens"] / st["padded_tokens"]),
                                               2),
                    "pieces_per_s": round(st["pieces"] / total_enc, 3) if total_enc else None}
    out = {"label": a.label, "run_id": rid, "database": db_name, "result": result,
           "wall_s": round(wall, 3), "import_s": round(import_s, 3),
           "model_load_s": round(model_s, 3), "documents_encoded": int(total_docs),
           "encode_s": round(total_enc, 3),
           "texts_per_s": round(total_docs / total_enc, 3) if total_enc else None,
           "docs_per_s": round(total_docs / wall, 3) if wall else None,
           "commits": int(sum(v["commits"] for v in per.values())),
           "save_s": round(sum(v["save_s"] for v in per.values()), 3),
           "commit_s": round(sum(v["commit_s"] for v in per.values()), 3),
           "encoder_revision": getattr(encoder, "revision", None),
           "per_kind": kinds, "torch_threads": torch.get_num_threads(),
           "process_cpu_s": round(cpu_s, 3), "peak_rss_mb": peak_rss_mb(),
           "batching": batching, "flags": {k: os.environ.get(k) for k in FLAGS},
           "mode": ("encode_only" if a.encode_only else
                    f"replay:{a.replay_from}" if a.replay_from else "rebuild"),
           "subset": a.subset or None, **extra}
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                          encoding="utf-8")
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
