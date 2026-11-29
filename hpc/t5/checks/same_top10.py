"""same_top10: the global search returns the same top 10 as on the baseline index (P2 gate).

    cd backend
    DATABASE_URL=<.../bb_t5_base_*> C:/bb_t5_runtimes/worker_py312/Scripts/python \
        ../hpc/t5/checks/same_top10.py [--ref-db bb_t5_throwaway_e5] [--tamper] [--report out.json]

For each of the 200 fixed synthetic queries in ref/search_queries_200.json, runs the app's
SearchService (E5 fd1525a9 query vector, RRF of semantic and keyword ranks, every kind, the
strict path: every document must have a current vector) on the target database (DATABASE_URL)
and on the reference (default bb_t5_throwaway_e5, the baseline rebuild), both READ ONLY, and
compares the top-10 ids:
  same            identical lists;
  tie-order       the lists differ only at ranks whose RRF scores are equal (|diff| <= 1e-9):
                  reported separately, not a failure;
  different       anything else: FAIL.
The query vectors are encoded once and shared; documents and stored vectors are read once per
database. --tamper negates the stored vector of the reference's best semantic match for the
first query in the target's copy (the deliberate-fail demo). The root .env stays hidden (flow
harness). Ids are never printed: examples show sha256(id)[:16].
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

HERE = Path(__file__).resolve().parent
T5 = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(T5 / "flows"))

from common import creator_key, git_sha, guarded_url, read_only_url  # noqa: E402

QUERIES = HERE / "ref" / "search_queries_200.json"
TOP = 10
TIE = 1e-9


def with_db(url: str, name: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path="/" + name))


def memoise_lexical():
    """The same keyword score as app.services.search.lexical_score, with each text's and
    query's normalised word set computed once (the check runs 200 queries x 1,924 documents
    twice; the scores are unchanged)."""
    import re

    import app.services.search as search

    norm = search._normalise
    words: dict = {}
    titles: dict = {}
    queries: dict = {}

    def lexical_score(query: str, title: str, text: str) -> float:
        q = queries.get(query)
        if q is None:
            q = queries[query] = (set(re.findall(r"\w+", norm(query))), norm(query))
        if not q[0]:
            return 0.0
        key = (title, text)
        w = words.get(key)
        if w is None:
            w = words[key] = set(re.findall(r"\w+", norm(f"{title}\n{text}")))
        t = titles.get(title)
        if t is None:
            t = titles[title] = norm(title)
        return len(q[0] & w) / len(q[0]) + 2 * float(q[1] in t)

    original = search.lexical_score
    search.lexical_score = lexical_score
    return original


def run_queries(url: str, queries: list[str], encoder, tamper: bool = False,
                original=None) -> dict:
    import numpy as np
    from app.schemas.search import SearchRequest
    from app.services.search import SearchService
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(read_only_url(url))
    out: dict = {}
    try:
        with Session(engine) as db:
            svc = SearchService(db, encoder)
            docs = svc.repository.documents(kinds=None)
            matrix, version = svc.index.read(docs)
            if tamper:
                matrix = matrix.copy()
                i = int(np.argmax(matrix @ encoder.query(queries[0])))
                matrix[i] = -matrix[i]
            if original is not None:  # the memoised score equals the app's on 5 queries
                import app.services.search as search

                for q in queries[:5]:
                    for d in docs:
                        if search.lexical_score(q, d.title, d.text) != original(
                                q, d.title, d.text):
                            raise SystemExit("memoised lexical_score differs from the app's")
            svc.repository.documents = lambda kinds=None: docs
            svc.index.read = lambda _docs: (matrix, version)
            for q in queries:
                r = svc.search(SearchRequest(q=q, limit=TOP + 5))
                out[q] = [(h.kind.value, str(h.id), float(h.rank_score)) for h in r.items]
            out["__documents__"] = len(docs)
    finally:
        engine.dispose()
    return out


def classify(ref: list, new: list) -> str:
    a, b = ref[:TOP], new[:TOP]
    if [x[:2] for x in a] == [x[:2] for x in b]:
        return "same"
    if len(a) == len(b) and all(abs(x[2] - y[2]) <= TIE for x, y in zip(a, b, strict=True)):
        return "tie-order"
    return "different"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ref-db", default="bb_t5_throwaway_e5")
    p.add_argument("--tamper", action="store_true")
    p.add_argument("--report", type=Path)
    a = p.parse_args(argv)
    url = guarded_url()
    ref_url = guarded_url(with_db(url, a.ref_db))
    queries = json.loads(QUERIES.read_text(encoding="utf-8"))["queries"]

    import harness as H

    started = time.perf_counter()
    run_dir = H.REPO / "profiles" / "flows" / "same_top10"
    run_dir.mkdir(parents=True, exist_ok=True)
    env = H.prepare_env(url, run_dir, "http://127.0.0.1:9")
    H.import_app(env)
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings

    original = memoise_lexical()
    encoder = E5SearchEncoder(settings.search_model_path)
    cache: dict = {}
    encode_query = encoder.query
    encoder.query = lambda text: cache[text] if text in cache else cache.setdefault(
        text, encode_query(text))
    ref = run_queries(ref_url, queries, encoder, original=original)
    new = run_queries(url, queries, encoder, tamper=a.tamper)
    counts = {"same": 0, "tie-order": 0, "different": 0}
    examples = []
    for i, q in enumerate(queries):
        kind = classify(ref[q], new[q])
        counts[kind] += 1
        if kind != "same" and len(examples) < 8:
            examples.append({"query_index": i, "class": kind,
                             "ref": [creator_key(x[1]) for x in ref[q][:TOP]],
                             "new": [creator_key(x[1]) for x in new[q][:TOP]]})
    result = {"check": "same_top10", "target_db": urlsplit(url).path.lstrip("/"),
              "ref_db": a.ref_db, "queries": len(queries), "top": TOP,
              "documents_ref": ref["__documents__"], "documents_new": new["__documents__"],
              **counts, "tie_tolerance": TIE, "examples": examples,
              "tampered": "first query's best semantic match negated" if a.tamper else None,
              "seconds": round(time.perf_counter() - started, 1), "git_sha": git_sha()}
    result["ok"] = (counts["different"] == 0
                    and ref["__documents__"] == new["__documents__"])
    text = json.dumps(result, indent=2)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"same_top10: {'PASS' if result['ok'] else 'FAIL'}"
          f" ({counts['same']} same, {counts['tie-order']} tie-order, "
          f"{counts['different']} different)")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
