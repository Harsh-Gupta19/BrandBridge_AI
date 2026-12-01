"""same_stored: what generate-all --apply writes is unchanged.

    cd backend
    DATABASE_URL=<.../bb_t5_checks> .venv/Scripts/python ../hpc/t5/checks/same_stored.py dump
    DATABASE_URL=<.../bb_t5_checks> .venv/Scripts/python ../hpc/t5/checks/same_stored.py compare

Runs generate-all --apply --yes-local on the pinned subset at the pin's as_of date, then reads
(READ ONLY) what it stored for those campaigns:
  match_scores BRAND_TO_CREATOR   the campaign's top 200 ELIGIBLE rows
  match_scores CREATOR_TO_BRAND   each creator's top-3 rows (on the subset's campaigns)
  match_campaign_summaries        counts (JSON), top-20 Sr, the exclusion list
Scores compare at 5 dp (Numeric(6,5), so exact); components / evidence / exclusions JSON compare
as sha256 of canonical JSON with the run-specific keys (run_id, computed_at) removed; the row id,
run_id and computed_at are not compared (new on every run).

T5_CHECK_STABLE_IDS=1 masks representation row ids (any rebuild makes new ones).
T5_CHECK_TOL=<tol> (default off = exact; P2a, rebuilt search indexes only): the stored values
computed from search vectors (TOL_SLOTS and the comment above it) compare within <tol>, every
other field exact, final_rank exact (a rank change fails); needs a reference dumped in the same
mode (ref/e5/same_stored_tol.parquet). The report adds rows compared / differing, max abs diff
and rank changes. --tamper moves one score by 1e-3 in this mode.

Writes only to a CLONE of the throwaway (bb_t5_checks*, made by `make_checks_db.sh`), so the
throwaway keeps manifest 49291dad. Refused on any other database.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import run_generate_all, safe_report
from common import Spec, app_db, creator_key, guarded_url, load_pin, run_cli, sha256_text, subset
from guard import assert_safe_db

SPEC = Spec(name="same_stored", keys=("campaign_id", "creator_key", "direction"),
            floats=("sb", "sc", "sr", "structured", "semantic"), tol=5e-6,
            gates="M3 (writes: COPY, summary), anything that changes stored rows")
CHECKS_DB_PREFIX = "/bb_t5_checks"
VOLATILE = {"run_id", "computed_at"}


def canonical(value) -> str:
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in VOLATILE}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    return sha256_text(json.dumps(strip(value), sort_keys=True, default=str))


def _f(x):
    return None if x is None else round(float(x), 5)


REP_TABLES = {"creator_representations", "campaign_representations", "brand_representations"}


def stable_ids(components, evidence):
    """T5_CHECK_STABLE_IDS=1 (P2, search rebuilds): a rebuild gives every vector a new row id
    (uuid4), and an evidence item's id is uuid5(pair, kind, label, table, source_id). So mask
    the source id where the source is a representation row, re-derive each evidence id from
    the masked item, map the old ids inside components to the new ones, and sort the items (the
    stored order breaks ties by id). Every value (scores, raw cosine, labels, texts) is still
    compared exactly. Stored items use the compact keys of match_repo.EVIDENCE_KEYS."""
    if not evidence:
        return components, evidence
    remap, items = {}, []
    for item in evidence:
        it = dict(item)
        table = it.get("st", it.get("source_table"))
        for key in ("s", "source_id"):
            if table in REP_TABLES and it.get(key):
                it[key] = "<representation row>"
        new = sha256_text(json.dumps({k: v for k, v in it.items() if k not in ("i", "id")},
                                     sort_keys=True, default=str))[:32]
        for key in ("i", "id"):
            if it.get(key):
                remap[str(it[key])] = new
                it[key] = new
        items.append(it)

    def sub(v):
        if isinstance(v, dict):
            return {k: sub(x) for k, x in v.items()}
        if isinstance(v, list):
            return [sub(x) for x in v]
        return remap.get(v, v) if isinstance(v, str) else v

    items.sort(key=lambda it: json.dumps(it, sort_keys=True, default=str))
    return sub(components), items


# T5_CHECK_TOL (P2a, rebuilt search indexes only): the stored values computed from the search
# vectors (creator_representations.overall_embedding, campaign_representations.embedding, read by
# PairScoringService._vector) compare within the tolerance; everything else stays exact. From the
# code (app/services/pair_engine.py unless noted):
#   semantic_score                       profile.value                       score, line 473
#   brand_side_score                     fsum of brand contributions incl. content_fit, line 462
#   reciprocal_score                     reciprocal(s_brand, s_creator)      line 464
#   components.content.profile_sim.raw / .value   cosine + rescale        _profile_sim 536, 420
#   components.content.best_cluster_similarity    cosine(cluster, campaign vector) 591, 613
#   components.brand[content_fit].raw / .value / .contribution          _content_fit, _features
#   evidence k=SEMANTIC n (raw profile cosine)                            _profile_sim 540
#   evidence k=CLUSTER n (best cluster cosine)                            _content_fit 609
#   match_campaign_summaries.top_scores  best reciprocal scores  match_storage.summary_counts 139
# Not on the list (exact): creator_side_score, structured_score, final_rank, every other field.
TOL_SLOTS = ("v_profile_raw", "v_profile_value", "v_cluster_sim", "v_cf_raw", "v_cf_value",
             "v_cf_contribution", "v_ev_semantic", "v_ev_cluster")
MASK = "<within tolerance>"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def split_vector_fields(components, evidence):
    """(components, evidence) with the listed vector-derived numbers replaced by MASK, and
    {slot: value} for them (None where absent)."""
    import copy

    comp, ev = copy.deepcopy(components) or {}, copy.deepcopy(evidence) or []
    slots = dict.fromkeys(TOL_SLOTS)
    content = comp.get("content") if isinstance(comp, dict) else None
    if isinstance(content, dict):
        prof = content.get("profile_sim")
        if isinstance(prof, dict):
            for key, slot in (("raw", "v_profile_raw"), ("value", "v_profile_value")):
                if _num(prof.get(key)):
                    slots[slot], prof[key] = float(prof[key]), MASK
        if _num(content.get("best_cluster_similarity")):
            slots["v_cluster_sim"] = float(content["best_cluster_similarity"])
            content["best_cluster_similarity"] = MASK
    for feature in (comp.get("brand") or []) if isinstance(comp, dict) else []:
        if feature.get("name") == "content_fit":
            for key, slot in (("raw", "v_cf_raw"), ("value", "v_cf_value"),
                              ("contribution", "v_cf_contribution")):
                if _num(feature.get(key)):
                    slots[slot], feature[key] = float(feature[key]), MASK
    for item in ev:
        kind = item.get("k", item.get("kind"))
        key = "n" if "n" in item else "value_numeric"
        if kind in ("SEMANTIC", "CLUSTER") and _num(item.get(key)):
            slot = "v_ev_semantic" if kind == "SEMANTIC" else "v_ev_cluster"
            slots[slot], item[key] = float(item[key]), MASK
    return comp, ev, slots


def tolerance() -> float | None:
    raw = os.environ.get("T5_CHECK_TOL", "").strip()
    return float(raw) if raw else None


def stored_rows(url: str, campaign_ids: list[str]) -> list[dict]:
    stable = os.environ.get("T5_CHECK_STABLE_IDS") == "1"
    tol = tolerance()
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    rows = []
    with engine.connect() as conn:
        conn.execute(sa.text("SET TRANSACTION READ ONLY"))
        scores = conn.execute(sa.text("""
            SELECT campaign_id::text, creator_id::text, direction, eligibility_status::text,
                   brand_side_score, creator_side_score, reciprocal_score, structured_score,
                   semantic_score, final_rank, feature_version, model_version,
                   representation_version, scoring_profile, components, evidence
            FROM match_scores WHERE campaign_id::text = ANY(:ids)"""),
            {"ids": campaign_ids}).all()
        for s in scores:
            components, evidence, slots = s[14], s[15], {}
            if tol is not None:  # mask before the ids: an evidence id hashes its value
                components, evidence, slots = split_vector_fields(components, evidence)
            if stable:
                components, evidence = stable_ids(components, evidence)
            rows.append({"campaign_id": s[0], "creator_key": creator_key(s[1]),
                         "direction": s[2], "eligibility_status": s[3], "sb": _f(s[4]),
                         "sc": _f(s[5]), "sr": _f(s[6]), "structured": _f(s[7]),
                         "semantic": _f(s[8]), "final_rank": s[9],
                         "versions": f"{s[10]}|{s[11]}|{s[12]}|{s[13]}",
                         "components_sha": canonical(components),
                         "evidence_sha": canonical(evidence),
                         "evidence_n": len(s[15] or []), "summary": None, **slots})
        summaries = conn.execute(sa.text("""
            SELECT campaign_id::text, counts, top_scores, exclusions
            FROM match_campaign_summaries WHERE campaign_id::text = ANY(:ids)"""),
            {"ids": campaign_ids}).all()
        for s in summaries:
            top = [_f(x) for x in s[2] or []]
            summary = {"counts": s[1]} if tol is not None else {"counts": s[1], "top_scores": top}
            extra = {"top_scores": json.dumps(top)} if tol is not None else {}
            rows.append({"campaign_id": s[0], "creator_key": "*", "direction": "SUMMARY",
                         "summary": json.dumps(summary, sort_keys=True), **extra,
                         # the exclusion list (FAIL/REVIEW pairs by rule), as a digest
                         "components_sha": canonical(s[3]), "evidence_sha": "",
                         "evidence_n": 0})
        conn.rollback()
    engine.dispose()
    return rows


def build(args):
    """generate-all --apply on the pinned subset (checks clone only), then read the stored rows."""
    import pandas as pd

    url = guarded_url()
    _, _, path = assert_safe_db(url)
    if not path.startswith(CHECKS_DB_PREFIX):
        raise SystemExit(f"same_stored writes; it runs only on a {CHECKS_DB_PREFIX}* clone, "
                         f"not {path}")
    pin = load_pin(args.pin)
    ids = subset(pin, args.campaigns)
    with app_db(url, read_only=False) as target:
        report, _ = run_generate_all(ids, pin["as_of_date"], apply=True, keep=False)
    if report.get("not_live"):
        raise SystemExit(f"pinned campaigns not live at {pin['as_of_date']}: {report['not_live']}")
    df = pd.DataFrame(stored_rows(url, ids))
    df["final_rank"] = df["final_rank"].astype("Int64")
    counts = df["direction"].value_counts().to_dict()
    return df, {"target": target, "as_of_date": pin["as_of_date"], "campaigns": ids,
                "rows_by_direction": counts, "run": safe_report(report)}


def tolerance_spec(tol: float) -> Spec:
    """Tolerance mode: the vector-derived scores and slots within ``tol``; sc, structured,
    final_rank and every hash exact; top_scores (a list) compared by ``tolerance_post``."""
    return Spec(name=SPEC.name, keys=SPEC.keys, floats=("sb", "sr", "semantic", *TOL_SLOTS),
                tol=tol, gates="P2a: rebuilt search index (batched vectors) only",
                meta={"ignore": ("top_scores",), "tamper_delta": 1e-3})


def tolerance_post(tol: float):
    def post(old, new, result) -> None:
        import pandas as pd

        keys = list(SPEC.keys)
        both = old.merge(new, on=keys, how="inner", suffixes=("_ref", "_new"))
        cols = [c for c in ("sb", "sr", "semantic", *TOL_SLOTS) if f"{c}_ref" in both]
        diffs = pd.DataFrame({c: (pd.to_numeric(both[f"{c}_ref"])
                                  - pd.to_numeric(both[f"{c}_new"])).abs() for c in cols})
        top_bad = top_n = 0
        top_max = 0.0
        if "top_scores_ref" in both:
            for a, b in zip(both["top_scores_ref"], both["top_scores_new"], strict=True):
                if not isinstance(a, str) or not isinstance(b, str):
                    continue
                ta, tb = json.loads(a), json.loads(b)
                top_n += 1
                if len(ta) != len(tb):
                    top_bad += 1
                    continue
                d = max((abs(x - y) for x, y in zip(ta, tb, strict=True)), default=0.0)
                top_max = max(top_max, d)
                top_bad += int(d > tol + 1e-12)
        rank_changes = int(result["mismatches"].get("final_rank", 0))
        filled = diffs.fillna(0)
        result["tolerance"] = {
            "tol": tol, "fields": cols + ["top_scores"],
            "rows_compared": int(len(both)),
            "rows_differing": int((filled > 0).any(axis=1).sum()),
            "rows_beyond_tol": int((filled > tol + 1e-12).any(axis=1).sum()),
            "max_abs_diff": float(filled.max().max()) if len(filled) else 0.0,
            "max_abs_diff_by_field": {c: float(filled[c].max()) for c in cols},
            "top_scores_summaries": top_n, "top_scores_beyond_tol": top_bad,
            "top_scores_max_abs_diff": top_max, "rank_changes": rank_changes}
        if top_bad or rank_changes:
            result["ok"] = False

    return post


if __name__ == "__main__":
    TOL = tolerance()
    if TOL is None:
        sys.exit(run_cli(SPEC, build))
    sys.exit(run_cli(tolerance_spec(TOL), build, post=tolerance_post(TOL)))
