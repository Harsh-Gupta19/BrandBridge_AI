"""B1 smoke: the linear chunker against the exact one on step g's 200 synthetic PDFs (no database).

    cd backend
    C:/bb_t5_runtimes/worker_py312/Scripts/python ../hpc/t5/p13/chunk_bench.py --label p13_chunk_bench

1. Estimate bound: for every run of 1..20 consecutive sentences in every section, the linear
   estimate (count(passage prefix + title prefix + first sentence) + each further sentence's own
   count) against the exact count of the rendered chunk; the largest |estimate - exact| must be
   <= chunk.LINEAR_MARGIN for the linear path to make the same decisions.
2. Scaling: each document's pages repeated 1x, 2x, 4x (the same text, so longer sections), chunked
   by the exact and the linear path: seconds and tokenizer calls, and identical chunk lists.
Texts never leave the process; the report holds counts and seconds only. The E5 fd1525a9
tokenizer is loaded without the model weights. Writes reports/data/<label>.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T5 / "flows"))
import harness as H  # noqa: E402

DATA = T5 / "reports" / "data"
DEAD = "postgresql+psycopg://t5:dead@127.0.0.1:1/bb_t5_dead"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--limit", type=int, default=200)
    a = p.parse_args()
    run_dir = H.REPO / "profiles" / "flows" / "p13_chunk_bench"
    run_dir.mkdir(parents=True, exist_ok=True)
    H.import_app(H.prepare_env(DEAD, run_dir, "http://127.0.0.1:9"))
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.ai.rag import chunk as C
    from app.ai.rag.extract import ExtractedDoc, extract_pdf
    from app.core.config import settings

    encoder = E5SearchEncoder(settings.search_model_path)
    calls = {"n": 0}

    def count(text: str) -> int:
        calls["n"] += 1
        return encoder.count_tokens(text)

    root = Path(settings.bb_data)
    entries = json.loads((root / "product_docs" / "manifest.json").read_text(encoding="utf-8"))
    entries = sorted(entries["files"], key=lambda e: e["pdf_path"])[: a.limit]
    docs = []
    for e in entries:
        path = root / e["pdf_path"]
        if path.is_file():
            docs.append(extract_pdf(path.read_bytes(), e["product_name"][:255]))

    # 1. estimate bound over runs of consecutive sentences
    worst, windows, over = 0, 0, 0
    hist: dict[int, int] = {}
    for doc in docs:
        for section in C._merge_short(C._sections(doc), encoder.count_tokens):
            prefix = (f"{doc.title} — {section.title}: " if section.title
                      else f"{doc.title}: ")
            units = section.units
            own = [encoder.count_tokens(u.text) for u in units]
            for i in range(len(units)):
                head = encoder.count_tokens(C.PASSAGE_PREFIX + prefix + units[i].text)
                est = head
                for j in range(i, min(len(units), i + 20)):
                    if j > i:
                        est += own[j]
                    exact = encoder.count_tokens(C.PASSAGE_PREFIX + prefix
                                                 + C._render(units[i:j + 1]))
                    d = abs(est - exact)
                    hist[d] = hist.get(d, 0) + 1
                    worst = max(worst, d)
                    over += d > C.LINEAR_MARGIN
                    windows += 1

    # 2. scaling and identity
    scaling = []
    for k in (1, 2, 4):
        scaled = [ExtractedDoc(d.title, [p for _ in range(k) for p in d.pages], d.source)
                  for d in docs]
        row = {"scale": k}
        outs = {}
        for name, linear in (("exact", False), ("linear", True)):
            calls["n"] = 0
            t = time.perf_counter()
            outs[name] = [C.chunk(d, count, 300, 50, linear=linear) for d in scaled]
            row[f"{name}_s"] = round(time.perf_counter() - t, 3)
            row[f"{name}_tokenizer_calls"] = calls["n"]
        row["chunks"] = sum(len(x) for x in outs["exact"])
        row["identical"] = outs["exact"] == outs["linear"]
        row["speedup"] = round(row["exact_s"] / row["linear_s"], 2) if row["linear_s"] else None
        scaling.append(row)
        print(json.dumps(row))
    out = {"label": a.label, "documents": len(docs), "margin": C.LINEAR_MARGIN,
           "bound": {"windows": windows, "max_abs_diff": worst, "over_margin": over,
                     "hist": dict(sorted(hist.items()))},
           "scaling": scaling}
    (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "scaling"}))
    return 0 if all(r["identical"] for r in scaling) and over == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
