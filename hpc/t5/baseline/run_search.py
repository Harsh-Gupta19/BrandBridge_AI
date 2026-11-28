"""Baseline: full search-index rebuild with E5 fd1525a9 on a clone, in the worker environment.

    cd backend
    DATABASE_URL=<bb_t5_base_* clone> C:/bb_t5_runtimes/worker_py312/Scripts/python \
        ../hpc/t5/baseline/run_search.py --label d_search

The same call as scripts/search_index.py rebuild after its confirmation phrase:
SearchIndexService(session, E5SearchEncoder(SEARCH_MODEL_PATH)).rebuild(). Settings are isolated
from .env exactly as in the flow harness. Spans (search.rebuild, search.split, encode counters)
go to profiles/spans/<run_id>.jsonl; on top, the harness accumulates per document type (no span
per document): documents, encode seconds, save seconds, commits, commit seconds. Writes
hpc/t5/reports/data/<label>.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

T5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T5 / "flows"))
import harness as H  # noqa: E402

DATA = T5 / "reports" / "data"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    a = p.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    db_name = urlsplit(url).path.lstrip("/")
    if not db_name.startswith("bb_t5_base_"):
        raise SystemExit("run_search.py writes vectors: only on a bb_t5_base_* clone")
    H.check_clone(url)
    run_dir = H.REPO / "profiles" / "flows" / db_name
    run_dir.mkdir(parents=True, exist_ok=True)
    started_import = time.perf_counter()
    env = H.prepare_env(url, run_dir, "http://127.0.0.1:9")
    H.import_app(env)
    import sentence_transformers  # noqa: F401  (before the frozen clock: see ml_step.py)
    import torch  # noqa: F401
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
    with frozen_date(date.fromisoformat(pin["as_of_date"])), SessionLocal() as db:
        encoder = E5SearchEncoder(settings.search_model_path)
        service = SearchIndexService(db, encoder)
        enc_documents, save, commit = encoder.documents, service.representations.save, db.commit

        def documents(docs, *args, **kwargs):
            kind = getattr(docs[0].kind, "value", str(docs[0].kind)) if docs else "?"
            current_kind["kind"] = kind
            t = time.perf_counter()
            try:
                return enc_documents(docs, *args, **kwargs)
            finally:
                per[kind]["encode_s"] += time.perf_counter() - t
                per[kind]["documents"] += len(docs)
                per[kind]["chars"] += sum(len(d.text) for d in docs)

        def timed_save(*args, **kwargs):
            t = time.perf_counter()
            try:
                return save(*args, **kwargs)
            finally:
                per[current_kind["kind"]]["save_s"] += time.perf_counter() - t

        def timed_commit():
            t = time.perf_counter()
            try:
                return commit()
            finally:
                per[current_kind["kind"]]["commits"] += 1
                per[current_kind["kind"]]["commit_s"] += time.perf_counter() - t

        encoder.documents, service.representations.save, db.commit = (documents, timed_save,
                                                                       timed_commit)
        model_t = time.perf_counter()
        encoder._load_model()  # load the weights once, timed apart from the first document
        model_s = time.perf_counter() - model_t
        t0 = time.perf_counter()
        with spans.span("baseline.search_rebuild", label=a.label):
            result = service.rebuild()
        wall = time.perf_counter() - t0
    spans.flush()
    kinds = {}
    for kind, v in per.items():
        n = v["documents"] or 1
        kinds[kind] = {k: round(x, 3) for k, x in v.items()}
        kinds[kind]["s_per_document"] = round((v["encode_s"] + v["save_s"] + v["commit_s"]) / n, 4)
        kinds[kind]["texts_per_s"] = round(v["documents"] / v["encode_s"], 3) if v["encode_s"] else None
    total_docs = sum(v["documents"] for v in per.values())
    total_enc = sum(v["encode_s"] for v in per.values())
    out = {"label": a.label, "run_id": rid, "database": db_name, "result": result,
           "wall_s": round(wall, 3), "import_s": round(import_s, 3),
           "model_load_s": round(model_s, 3), "documents_encoded": int(total_docs),
           "encode_s": round(total_enc, 3),
           "texts_per_s": round(total_docs / total_enc, 3) if total_enc else None,
           "commits": int(sum(v["commits"] for v in per.values())),
           "encoder_revision": getattr(encoder, "revision", None),
           "per_kind": kinds, "torch_threads": torch.get_num_threads()}
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                                   encoding="utf-8")
    print(json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
