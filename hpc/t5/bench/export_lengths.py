"""Export ONLY the token-length histogram of the search documents, for the portable encoder
benchmark (encode_threads.py). Run once on the Topic 5 laptop; not part of the teammate zip.

    cd backend
    DATABASE_URL=<bb_t5_throwaway_e5 on 127.0.0.1> C:/bb_t5_runtimes/worker_py312/Scripts/python \
        ../hpc/t5/bench/export_lengths.py

Reads the same documents a search rebuild encodes (SearchIndexService.sources.documents(), the
date frozen at the workload pin), read-only (rolled back), and tokenizes each text with the
pinned E5 tokenizer (fd1525a9; the tokenizer files only, no model weights). Writes
hpc/t5/bench/search_lengths.json with a histogram of document token lengths in 16-token bins and
the totals that check it against the measured rebuild (after_p2a: 1,924 documents, 4,242 pieces,
1,343,770 real tokens). No text, no ids, no kinds, nothing else leaves the database.

The baseline spans record only per-rebuild totals, not per-document lengths, so the histogram
is computed here from the frozen copy instead.
"""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import date
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T5 / "flows"))
import harness as H  # noqa: E402

BIN = 16
WINDOW = 400  # the app's piece size (search_encoder._pieces)
OUT = Path(__file__).resolve().parent / "search_lengths.json"
CHECK = {"documents": 1924, "pieces": 4242, "real_tokens": 1343770}  # after_p2a_p2_rebuild_r1.json


def main() -> int:
    url = os.environ.get("DATABASE_URL", "")
    run_dir = H.REPO / "profiles" / "flows" / "bench_lengths"
    run_dir.mkdir(parents=True, exist_ok=True)
    env = H.prepare_env(url, run_dir, "http://127.0.0.1:9")
    H.import_app(env)
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.search import SearchIndexService
    from transformers import AutoTokenizer

    from hpc.t5.checks.common import frozen_date

    tok = AutoTokenizer.from_pretrained(str(settings.search_model_path), local_files_only=True)
    pin = json.loads((T5 / "flows" / "workload_pin.json").read_text(encoding="utf-8"))
    with frozen_date(date.fromisoformat(pin["as_of_date"])), SessionLocal() as db:
        docs = SearchIndexService(db, None).sources.documents()
        db.rollback()
        texts = [d.text for d in docs]
    lengths, pieces, real = [], 0, 0
    for text in texts:
        ids = tok.encode(text, add_special_tokens=False, verbose=False)
        lengths.append(len(ids))
        windows = [f"passage: {tok.decode(ids[i:i + WINDOW])}" for i in range(0, len(ids), WINDOW)] \
            or ["passage: "]
        pieces += len(windows)
        real += sum(len(x) for x in tok(windows, add_special_tokens=True, truncation=True,
                                        max_length=512)["input_ids"])
    hist: dict[int, int] = {}
    for n in lengths:
        hist[(n // BIN) * BIN] = hist.get((n // BIN) * BIN, 0) + 1
    out = {
        "what": "token-length histogram of the search documents (no text, no ids)",
        "tokenizer": "intfloat/multilingual-e5-small @ fd1525a9fd15316a2d503bf26ab031a61d056e98",
        "count_rule": "tokens of the document text, add_special_tokens=False (before the 400-token split)",
        "bin_tokens": BIN,
        "piece_tokens": WINDOW,
        "documents": len(lengths),
        "bins": [{"from": k, "to": k + BIN - 1, "documents": v} for k, v in sorted(hist.items())],
        "totals": {"tokens": sum(lengths), "pieces": pieces, "real_tokens_with_prefix_and_specials": real,
                   "mean_tokens": round(sum(lengths) / len(lengths), 1),
                   "max_bin_from": max(hist)},
        "check_vs_after_p2a": {k: {"measured": CHECK[k], "here": v} for k, v in
                               (("documents", len(lengths)), ("pieces", pieces),
                                ("real_tokens", real))},
        "source": "bb_t5_throwaway_e5 (frozen copy, date pinned 2026-11-28), read-only",
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.name}: {len(lengths)} documents, {len(hist)} bins of {BIN} tokens, "
          f"{pieces} pieces, {real} real tokens (after_p2a: {CHECK})")
    print("pieces per document (mean):", round(pieces / len(lengths), 2),
          "| pieces estimated from bins:", sum(max(1, math.ceil(n / WINDOW)) for n in lengths))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
