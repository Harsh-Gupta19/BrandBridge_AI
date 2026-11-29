"""same_vectors: every current search vector equals the baseline rebuild's (P2 gate).

    cd backend
    DATABASE_URL=<.../bb_t5_base_*> .venv/Scripts/python ../hpc/t5/checks/same_vectors.py \
        [--ref-db bb_t5_throwaway_e5] [--tamper] [--report out.json]

Reads (READ ONLY) the current passage vectors of every creator, brand and campaign from the
target database (DATABASE_URL) and from the reference database (default bb_t5_throwaway_e5: the
baseline's full rebuild with E5 fd1525a9, step d_search), on the same Postgres. PASS when:
  * the same documents have a current vector (kind + entity id), none missing, none extra;
  * every pair has cosine >= 0.9999;
  * every target vector is encoder revision fd1525a9 with the same representation version (same
    source text, encoder, recipe) as the reference.
--tamper rotates ONE target vector in memory before comparing (the deliberate-fail demo).
Entity ids are never printed: examples show sha256(id)[:16].
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import REPO, creator_key, git_sha, guarded_url, read_only_url  # noqa: E402

THRESHOLD = 0.9999
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
TABLES = {"creator": ("creator_representations", "creator_id", "overall_embedding"),
          "brand": ("brand_representations", "brand_id", "embedding"),
          "campaign": ("campaign_representations", "campaign_id", "embedding")}


def with_db(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path="/" + name))


def plain(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def load(url: str) -> dict:
    """{(kind, id): (vector, revision, version)} of the current passage rows."""
    import numpy as np
    import psycopg

    out = {}
    with psycopg.connect(plain(read_only_url(guarded_url(url)))) as conn:
        for kind, (table, key, col) in TABLES.items():
            rows = conn.execute(
                f"SELECT {key}::text, {col}::text, encoder_revision, representation_version "
                f"FROM {table} WHERE is_current AND embedding_role = 'passage'").fetchall()
            for entity, vec, rev, version in rows:
                out[(kind, entity)] = (np.array(json.loads(vec), dtype=np.float32), rev, version)
    return out


def compare(ref: dict, new: dict, max_examples: int = 5) -> dict:
    import numpy as np

    missing = sorted(set(ref) - set(new))
    extra = sorted(set(new) - set(ref))
    both = sorted(set(ref) & set(new))
    cos, low, rev_bad, ver_bad, examples = [], 0, 0, 0, []
    per_kind: dict = {}
    max_abs = 0.0
    for key in both:
        a, _, ver_a = ref[key]
        b, rev_b, ver_b = new[key]
        c = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
        cos.append(c)
        max_abs = max(max_abs, float(np.abs(a - b).max()))
        k = per_kind.setdefault(key[0], {"documents": 0, "min_cosine": 1.0, "bit_identical": 0})
        k["documents"] += 1
        k["min_cosine"] = min(k["min_cosine"], c)
        k["bit_identical"] += int(np.array_equal(a, b))
        bad = []
        if c < THRESHOLD:
            low += 1
            bad.append(f"cosine {c:.6f}")
        if rev_b != REVISION:
            rev_bad += 1
            bad.append("revision")
        if ver_b != ver_a:
            ver_bad += 1
            bad.append("representation_version")
        if bad and len(examples) < max_examples:
            examples.append({"kind": key[0], "entity_key": creator_key(key[1]), "why": bad})
    out = {"documents_ref": len(ref), "documents_new": len(new), "missing": len(missing),
           "extra": len(extra), "compared": len(both), "threshold": THRESHOLD,
           "min_cosine": min(cos) if cos else None,
           "mean_cosine": float(np.mean(cos)) if cos else None,
           "below_threshold": low, "max_abs_diff": max_abs,
           "bit_identical": sum(k["bit_identical"] for k in per_kind.values()),
           "revision_mismatch": rev_bad, "version_mismatch": ver_bad, "per_kind": per_kind,
           "examples": examples}
    out["ok"] = not (missing or extra or low or rev_bad or ver_bad) and bool(both)
    return out


def main(argv=None) -> int:
    import numpy as np

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ref-db", default="bb_t5_throwaway_e5")
    p.add_argument("--tamper", action="store_true")
    p.add_argument("--report", type=Path)
    a = p.parse_args(argv)
    url = guarded_url()
    ref_url = guarded_url(with_db(url, a.ref_db))
    ref, new = load(ref_url), load(url)
    tampered = None
    if a.tamper and new:
        key = sorted(new)[0]
        v, rev, ver = new[key]
        rot = np.roll(v, 1)
        new[key] = (rot / np.linalg.norm(rot), rev, ver)
        tampered = {"kind": key[0], "entity_key": creator_key(key[1]), "change": "roll by 1"}
    result = {"check": "same_vectors", "target_db": urlsplit(url).path.lstrip("/"),
              "ref_db": a.ref_db, **compare(ref, new), "tampered": tampered,
              "git_sha": git_sha()}
    text = json.dumps(result, indent=2, default=str)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"same_vectors: {'PASS' if result['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    _ = REPO
    raise SystemExit(main())
