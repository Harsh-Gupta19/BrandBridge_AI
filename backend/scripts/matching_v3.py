"""Matching v3 CLI (thin; the logic is in app.ml.training.matching_v3).

    cd backend
    python -m scripts.matching_v3 p0-eligibility --splits-file <v1 splits_v1.json>   (read-only, local DB)
    python -m scripts.matching_v3 p0-sample --eligibility-run <run>
    python -m scripts.matching_v3 p0-requirements --sample-run <run>
    python -m scripts.matching_v3 p0-preregistration --sample-run <run>
    python -m scripts.matching_v3 p0-parity
    python -m scripts.matching_v3 p2-db --splits-file <v1 splits_v1.json> --sample-run <run>   (read-only, local DB)
    python -m scripts.matching_v3 p2 --sample-run <run> --requirements-run <run> --db-run <run> --eligibility-run <run>

Database access is read-only and local only; outputs go to private run folders under .local/evidence/matching_v3.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config():
    from app.ml.training.matching_experiment.runs import sha256_file
    from app.ml.training.matching_v3.config import V3Config

    c = V3Config()
    if sha256_file(REPO_ROOT / c.spec_file) != c.spec_sha256:
        raise SystemExit("the spec differs from v1.1 (R01)")
    return c


def _annotations(c) -> dict:
    import hashlib

    from app.ml.training.matching_v2.p2 import read_jsonl

    files = sorted((REPO_ROOT / c.annotation_run).glob("batch_*_annotations.jsonl"))
    h = hashlib.sha256()
    for f in files:
        h.update(f.read_bytes())
    if h.hexdigest() != c.annotations_concat_sha256:
        raise SystemExit("the derived campaign fields differ from the recorded inputs (R01)")
    inputs = {r["campaign_id"]: r for f in sorted((REPO_ROOT / c.annotation_run).glob("batch_*_input.jsonl"))
              for r in read_jsonl(f)}
    return {r["campaign_id"]: {"record": r, "inputs": inputs[r["campaign_id"]]} for f in files for r in read_jsonl(f)}


def _harness(splits_file: Path, campaigns: list[str]) -> tuple:
    """v1's harness for the campaigns against every creator with a profile: (config, context, plans). Files only."""
    from app.ml.training.campaign_annotation.config import GoldConfig
    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment.config import from_mapping, load_config, to_dict
    from app.ml.training.matching_experiment.content_rebuild.generations import creator_views
    from app.ml.training.matching_experiment.content_rebuild.oracle import load_gold
    from app.ml.training.matching_experiment.runs import sha256_file
    from scripts.matching_experiment import _harness_context
    from scripts.matching_v2 import V1_SEARCH_VECTORS

    if sha256_file(splits_file) != GoldConfig().splits_sha256:
        raise SystemExit("splits file differs from v1 splits_v1.json")
    base = load_config(None)
    config = from_mapping({**to_dict(base), "harness": {**to_dict(base.harness), "r4_language_shares": "mapped",
                                                        "pool_splits": ["v3"]}})
    ctx = _harness_context(config, splits_file, REPO_ROOT / V1_SEARCH_VECTORS)
    creators = sorted(cid for cid, _ in ctx["universe"]["creators"])
    views = creator_views(load_gold(config.oracle))
    order = fc.tie_orders(creators)

    def key_for(split, campaign, creator):  # the v1 PairKey (pseudonym, tie order, view); no label sources
        pid = ctx["pid"][creator]
        return fc.PairKey(pid, order[creator], "", views.get(pid, fc.NONE_VIEW), False)

    plans = fc.campaign_plans({"v3": campaigns}, {}, {"v3": creators}, ("v3",), key_for)
    return config, ctx, plans, creators


def p0_eligibility(args) -> dict:
    """The 13 production rules (R4 on the M36 mapping) for every annotated campaign against every creator with a profile
    (spec v1.1 section 5), through v1's own cache builder; then the budget-filter inputs. Read-only."""
    from uuid import UUID

    from sqlalchemy import text

    from app.ml.training.matching_experiment import features_cache as fc
    from scripts import _matching_experiment_db as edge
    from scripts.matching_v2 import V1_CREATOR_CONTENT, _read_only_local

    c = _config()
    campaigns = sorted(_annotations(c))
    splits_file = Path(args.splits_file)
    config, ctx, plans, creators = _harness(splits_file, campaigns)
    pid_to_id = {p: UUID(cid) for cid, p in ctx["pid"].items()}
    generations = {"off": None, "new": fc.content_by_creator(REPO_ROOT / V1_CREATOR_CONTENT / "new",
                                                             config.creator_content, pid_to_id)}
    runs = REPO_ROOT / c.evidence_dir / "runs"
    with _read_only_local() as db:
        folder = fc.build_run(plans, edge.campaign_loader(db, ctx["matching"]), generations, ctx["vectors"],
                              ctx["creator_key"], ctx["matching"], runs, config, limit=args.limit_campaigns,
                              inputs=[splits_file])
        floors = {str(r[0]): (float(r[1]) if r[1] is not None else None) for r in db.execute(text(
            "SELECT creator_id, min_rate_inr FROM creator_preferences"))}
        offers = {str(r[0]): {"max_rate_inr": float(r[1]) if r[1] is not None else None,
                              "budget_max": float(r[2]) if r[2] is not None else None}
                  for r in db.execute(text(
                      "SELECT c.id, r.max_rate_inr, c.budget_max FROM campaigns c "
                      "LEFT JOIN campaign_requirements r ON r.campaign_id = c.id WHERE c.id = ANY(CAST(:ids AS uuid[]))"),
                      {"ids": campaigns})}
    budget = {"floors_by_pid": {ctx["pid"][k]: v for k, v in floors.items() if k in ctx["pid"]}, "offers": offers}
    (folder / "budget_inputs.json").write_text(json.dumps(budget, indent=1) + "\n")
    return {"run": folder.name, "campaigns": len(campaigns), "creators": len(creators), "plans": len(plans)}


def p2_db(args) -> dict:
    """The 100 sampled campaigns against every creator, content off, in two conditions: warm (as stored) and cold
    (profile categories set to missing, spec section 8); plus production's price_check ask of every scored pair (DA).
    v1's loader and engine, unchanged. Read-only, local DB."""
    import time

    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment import gate
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v3.cold import cold_inputs
    from app.services.matching_evaluation import config_hash
    from scripts import _matching_experiment_db as edge
    from scripts.matching_v2 import _read_only_local

    c = _config()
    sample_file = Path(args.sample_run) / "sample_split.json"
    campaigns = sorted(e["campaign_id"] for e in json.loads(sample_file.read_text())["campaigns"])
    splits_file = Path(args.splits_file)
    config, ctx, plans, creators = _harness(splits_file, campaigns)
    plans = plans[:args.limit_campaigns] if args.limit_campaigns else plans
    matching = ctx["matching"]
    digest = config_hash(matching)
    asks: dict[str, dict[str, dict[str, float | None]]] = {"warm": {}, "cold": {}}
    skipped, seconds = [], {"load": 0.0, "score": 0.0}
    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p2_db", c, inputs=[splits_file, sample_file]) as run:
        writers = fc.CacheWriters(run.folder)
        with _read_only_local() as db:
            load = edge.campaign_loader(db, matching)
            for plan in plans:
                start = time.perf_counter()
                loaded = load(plan.campaign_id, plan.creators)
                seconds["load"] += time.perf_counter() - start
                if loaded is None:
                    skipped.append(str(plan.campaign_id))
                    continue
                start = time.perf_counter()
                for name, facts in (("warm", loaded), ("cold", cold_inputs(loaded))):
                    prepared = gate.prepare(facts, content=None, vectors=ctx["vectors"],
                                            creator_key=ctx["creator_key"], config=matching,
                                            r4_mode=config.harness.r4_language_shares,
                                            language_map=config.harness.language_map)
                    ids = [x for x in plan.creators if x in prepared.inputs]
                    results = gate.score(prepared, matching, ids)
                    writers.write(name, fc.campaign_rows(plan, "off", prepared, results, digest))
                    asks[name][str(plan.campaign_id)] = {
                        plan.keys[x].creator_pid: results[x].components.price.ask for x in ids if results[x].scored}
                seconds["score"] += time.perf_counter() - start
        writers.close()
        (run.folder / "asks.json").write_text(json.dumps(asks["warm"], indent=0, sort_keys=True) + "\n")
        files = [run.folder / f for f in ("features_warm.parquet", "features_cold.parquet", "asks.json")]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"campaigns": len(plans), "creators": len(creators), "skipped": skipped,
                       "rows": dict(writers.rows), "config_sha256": digest,
                       "asks_same_in_both_conditions": asks["warm"] == asks["cold"],
                       "seconds": {k: round(v, 1) for k, v in seconds.items()}}
        run.outputs = files
    return {"run": run.folder.name, **run.metrics}


def p2(args) -> dict:
    """CA for every pair of the 100 sampled campaigns' eligible pools, the five arms in both conditions, ranked lists,
    the cold-profile feature diff and the P2 report (spec v1.1 sections 6-8). Files only; no labels are read."""
    from collections import defaultdict

    import numpy as np
    import pyarrow.parquet as pq

    from app.core.matching.config import load_matching_config
    from app.ml.inference.content_encoder import PinnedContentEncoder
    from app.ml.training.content_understanding.taxonomy import load_taxonomy
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.search_vectors import check_vector
    from app.ml.training.matching_v2 import posts as po
    from app.ml.training.matching_v2.config import P2Config
    from app.ml.training.matching_v2.p2 import load_vectors, verify
    from app.ml.training.matching_v3 import arms
    from app.ml.training.matching_v3 import content_alignment as cam
    from app.ml.training.matching_v3 import eligibility as el
    from app.ml.training.matching_v3 import p2 as p2m
    from app.ml.training.matching_v3 import requirements as rq
    from app.ml.training.matching_v3.cold import feature_diff

    c = _config()
    v2c = P2Config()
    sample_run, req_run, db_run, elig_run = (Path(x) for x in (args.sample_run, args.requirements_run, args.db_run,
                                                               args.eligibility_run))
    hashes = {f"{f.parent.name}/{f.name}": verify(f) for f in (
        sample_run / "sample_split.json", req_run / "campaign_requirements.json", req_run / "requirement_vectors.npy",
        db_run / "features_warm.parquet", db_run / "features_cold.parquet", db_run / "asks.json",
        REPO_ROOT / v2c.posts_file, REPO_ROOT / v2c.vectors_file, REPO_ROOT / v2c.vector_index_file,
        REPO_ROOT / v2c.fallback_vectors_file, REPO_ROOT / v2c.fallback_index_file)}
    if sha256_file(REPO_ROOT / c.predictions_file) != c.predictions_sha256:
        raise SystemExit("the NEW-bundle predictions differ from the recorded inputs (R01)")
    hashes["predictions_new.parquet"] = c.predictions_sha256
    hashes["budget_inputs.json"] = sha256_file(elig_run / "budget_inputs.json")
    sample = json.loads((sample_run / "sample_split.json").read_text())["campaigns"]
    requirements = json.loads((req_run / "campaign_requirements.json").read_text())
    requirement_vectors = np.load(req_run / "requirement_vectors.npy")
    budget = json.loads((elig_run / "budget_inputs.json").read_text())
    offers = {cid: el.offer(o["max_rate_inr"], o["budget_max"]) for cid, o in budget["offers"].items()}
    asks = json.loads((db_run / "asks.json").read_text())
    features = {cond: pq.read_table(db_run / f"features_{cond}.parquet").to_pylist() for cond in p2m.CONDITIONS}

    print("posts ...", file=sys.stderr)
    table = pq.read_table(REPO_ROOT / c.predictions_file).to_pylist()
    posts = {pid: po.post_values(rows) for pid, rows in po.group_rows(table).items()}
    del table
    creator_of = {r["post_id"]: r["creator_pid"] for r in pq.read_table(
        REPO_ROOT / v2c.posts_file, columns=["post_id", "creator_pid"]).to_pylist()}
    by_creator = defaultdict(list)
    for pid in sorted(posts):
        by_creator[creator_of[pid]].append(pid)
    evidence = {k: cam.creator_evidence(posts[p] for p in ids) for k, ids in by_creator.items()}
    vectors, where = load_vectors(REPO_ROOT, v2c)
    post_vectors = {k: vectors[[where[p][2] for p in ids if posts[p]["status"] == "COMPLETED" and p in where]]
                    for k, ids in by_creator.items()}
    post_vectors = {k: v for k, v in post_vectors.items() if len(v)}

    ann = _annotations(c)
    names = {t["id"]: t["name"] for t in load_taxonomy()["terms"]}
    encoder = PinnedContentEncoder(REPO_ROOT / c.encoder_dir)
    gold_ids = sorted(cid for cid, r in requirements.items() if "gold" in r)
    gold_texts = {cid: rq.text(ann[cid]["inputs"], requirements[cid]["gold"], names) for cid in gold_ids}
    gold_vectors = {cid: check_vector(np.asarray(encoder.query(gold_texts[cid]), dtype=np.float32))
                    for cid in gold_ids}

    weights = arms.production_weights(load_matching_config("scoring-v2"))
    out = p2m.build(sample=sample, requirements=requirements, requirement_vectors=requirement_vectors,
                    gold_vectors=gold_vectors, features=features, asks=asks, floors=budget["floors_by_pid"],
                    offers=offers, evidence=evidence, post_vectors=post_vectors, weights=weights,
                    log=lambda m: print(m, file=sys.stderr))
    columns = [k for k in features["warm"][0] if k not in ("campaign_id", "creator_pid")]
    out["report"]["cold_feature_diff"] = feature_diff(features["warm"], features["cold"], columns)

    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p2", c,
                   inputs=[sample_run / "sample_split.json", req_run / "campaign_requirements.json",
                           db_run / "features_warm.parquet", db_run / "features_cold.parquet", db_run / "asks.json",
                           elig_run / "budget_inputs.json"]) as run:
        folder = run.folder
        p2m.write_parquet(out["pairs"], folder / "pairs_ca.parquet")
        p2m.write_parquet(out["ranked"], folder / "ranked_lists.parquet")
        (folder / "gold_requirements.json").write_text(json.dumps(
            {cid: {"text": gold_texts[cid], "row": i} for i, cid in enumerate(gold_ids)}, indent=1,
            ensure_ascii=False) + "\n")
        np.save(folder / "gold_requirement_vectors.npy", np.vstack([gold_vectors[x] for x in gold_ids]))
        report = {**out["report"], "encoder": {"name": encoder.name, "revision": encoder.revision,
                                               "recipe": encoder.recipe, "role": "query"},
                  "creators_with_post_vectors": len(post_vectors), "creators_with_posts": len(by_creator)}
        (folder / "p2_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        files = [folder / f for f in ("pairs_ca.parquet", "ranked_lists.parquet", "gold_requirements.json",
                                      "gold_requirement_vectors.npy", "p2_report.json")]
        (folder / "manifest.json").write_text(json.dumps({"kind": "matching_v3_p2", "inputs": hashes,
                                                          "files": [f.name for f in files]}, indent=2) + "\n")
        files.append(folder / "manifest.json")
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"gate_2": report["gate_2"], "pairs": report["pairs"]}
        run.outputs = files
    return {"run": folder.name, **run.metrics}


GOLD_SAMPLE = ".local/evidence/matching_v2/campaign_annotation/runs/gold_sample_20261201T074808Z_2b772fd8/gold_sample.json"


def _gold_ids() -> set[str]:
    return {c["campaign_id"] for c in json.loads((REPO_ROOT / GOLD_SAMPLE).read_text())["campaigns"]}


def p0_sample(args) -> dict:
    """Pool sizes (13 rules + budget filter) for all annotated campaigns; the seeded sample with replacements logged;
    Gate 1; the 40 / 60 split. Files only."""
    from collections import Counter

    import pyarrow.parquet as pq

    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v3 import eligibility as el
    from app.ml.training.matching_v3 import requirements as rq
    from app.ml.training.matching_v3 import sample as sm

    c = _config()
    ann = _annotations(c)
    elig = Path(args.eligibility_run)
    budget = json.loads((elig / "budget_inputs.json").read_text())
    offers = {cid: el.offer(o["max_rate_inr"], o["budget_max"]) for cid, o in budget["offers"].items()}
    rows = pq.read_table(elig / "features_new.parquet", columns=["campaign_id", "creator_pid", "status"]).to_pylist()
    counts = el.pool_counts([(r["campaign_id"], r["creator_pid"], r["status"]) for r in rows],
                            budget["floors_by_pid"], offers)
    gold = _gold_ids()
    campaigns = {cid: {"category": (v["inputs"].get("declared_category_ids") or ["none"])[0], "gold": cid in gold}
                 for cid, v in ann.items()}
    derived = {cid: rq.fields(v["record"], v["inputs"].get("declared_category_ids") or []) for cid, v in ann.items()}

    def usable(cid: str) -> str | None:
        if counts.get(cid, {}).get("eligible", 0) < c.min_pool:
            return f"eligible pool under {c.min_pool}"
        return rq.gate_1(derived[cid])

    chosen, log = sm.draw(campaigns, c.seed, c.sample_size, usable)
    split = sm.split(chosen, campaigns, c.seed, {True: c.validation_gold, False: c.validation - c.validation_gold})
    gate1 = {cid: rq.gate_1(derived[cid]) for cid in chosen}
    table = Counter((campaigns[cid]["category"], split[cid], "gold" if campaigns[cid]["gold"] else "non_gold")
                    for cid in chosen)
    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p0_sample", c, inputs=[elig / "features_new.parquet",
                                                                              elig / "budget_inputs.json"]) as run:
        doc = {"seed": c.seed, "campaigns": [{"campaign_id": cid, "split": split[cid], "gold": campaigns[cid]["gold"],
                                              "category": campaigns[cid]["category"]} for cid in chosen],
               "replacements": log}
        path = run.folder / "sample_split.json"
        path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
        (run.folder / "pool_counts.json").write_text(json.dumps(counts, indent=1, sort_keys=True) + "\n")
        files = [path, run.folder / "pool_counts.json"]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"pools_all": el.summary(counts, c.min_pool),
                       "pools_sample": el.summary({k: counts[k] for k in chosen}, c.min_pool),
                       "sample": len(chosen), "gold": sum(campaigns[x]["gold"] for x in chosen),
                       "split": dict(Counter(split.values())),
                       "replacements": len(log), "replacement_reasons": dict(Counter(r["reason"] for r in log)),
                       "gate_1_failures_in_sample": sum(v is not None for v in gate1.values()),
                       "gate_1_failures_all": sum(rq.gate_1(f) is not None for f in derived.values()),
                       "split_sha256": sha256_file(path),
                       "table": {f"{cat}/{sp}/{g}": n for (cat, sp, g), n in sorted(table.items())}}
        run.metrics["split_gold"] = {f"{a}/{'gold' if b else 'non_gold'}": n for (a, b), n in
                                     sorted(Counter((split[x], campaigns[x]["gold"]) for x in chosen).items())}
        run.outputs = files
    return {"run": run.folder.name, **run.metrics}


def p0_requirements(args) -> dict:
    """campaign_requirements.json (derived, gold where present, text, vector row, split) and the requirement-text
    vectors (v1 search encoder recipe, query role). Files only."""
    import numpy as np

    from app.ml.inference.content_encoder import PinnedContentEncoder
    from app.ml.training.content_understanding.taxonomy import load_taxonomy
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.search_vectors import check_vector
    from app.ml.training.matching_v3 import requirements as rq

    c = _config()
    ann = _annotations(c)
    sample = json.loads((Path(args.sample_run) / "sample_split.json").read_text())
    gold_marks = REPO_ROOT / c.gold_marks
    if sha256_file(gold_marks) != c.gold_marks_sha256:
        raise SystemExit("gold marks differ from the recorded inputs (R01)")
    gold = {cid: e["marks"] for cid, e in json.loads(gold_marks.read_text()).items()}
    names = {t["id"]: t["name"] for t in load_taxonomy()["terms"]}
    encoder = PinnedContentEncoder(REPO_ROOT / c.encoder_dir)
    out, vecs = {}, []
    for entry in sample["campaigns"]:
        cid = entry["campaign_id"]
        v = ann[cid]
        cats = v["inputs"].get("declared_category_ids") or []
        derived = rq.fields(v["record"], cats)
        item = {"derived": derived, "split": entry["split"], "text": rq.text(v["inputs"], derived, names),
                "text_vector_ref": len(vecs)}
        if cid in gold:
            item["gold"] = rq.fields(gold[cid], cats, rq.GOLD_KEYS)
        vecs.append(check_vector(np.asarray(encoder.query(item["text"]), dtype=np.float32)))
        out[cid] = item
    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p0_requirements", c,
                   inputs=[Path(args.sample_run) / "sample_split.json", gold_marks]) as run:
        (run.folder / "campaign_requirements.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
        np.save(run.folder / "requirement_vectors.npy", np.vstack(vecs).astype(np.float32))
        files = [run.folder / "campaign_requirements.json", run.folder / "requirement_vectors.npy"]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"campaigns": len(out), "with_gold": sum("gold" in x for x in out.values()),
                       "encoder": encoder.name, "encoder_revision": encoder.revision, "recipe": encoder.recipe,
                       "role": "query", "empty_fields": {k: sum(not x["derived"][k] for x in out.values())
                                                         for k in next(iter(out.values()))["derived"]},
                       "text_chars_median": sorted(len(x["text"]) for x in out.values())[len(out) // 2]}
        run.outputs = files
    return {"run": run.folder.name, **run.metrics}


V2_P4 = ".local/evidence/matching_v2/runs/p4_caches_20261201T143718Z_a4930041"
V2_P5 = ".local/evidence/matching_v2/runs/p5_20261201T145023Z_a4930041/p5.json"


def p0_parity(args) -> dict:
    """B0 in the v3 harness (production weights read from the config, rescored from cached features) reproduces v2's
    B0 on v2's validation labels and pools (no v3 budget filter). Every summary must equal v2's exactly."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    from app.core.matching.config import load_matching_config
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_v2 import p5 as m
    from app.ml.training.matching_v3 import arms

    weights = arms.production_weights(load_matching_config("scoring-v2"))
    t = pq.read_table(REPO_ROOT / V2_P4 / "features_B0.parquet")
    rows, ratings = m.with_v2_labels(t.filter(pc.equal(t["split"], "validation")).to_pylist())
    val_ratings = {k: v for k, v in ratings.items() if k[2] in m.SOURCES["combined"]}
    v3 = [dict(r, **arms.score_b0(r, weights)) if r["scored"] else r for r in rows]
    max_sr = max(abs(a["sr"] - b["sr"]) for a, b in zip(v3, rows, strict=True) if a["scored"])
    resamples = load_config(None).harness.resamples_validation
    _, summ = m.evaluate(v3, val_ratings, resamples)
    v2 = json.loads((REPO_ROOT / V2_P5).read_text())["steps"][0]["full"]["a"]  # B0 in "V1 vs B0"
    diffs = [f"{view}/{src}/{t_}" for view in summ for src in summ[view] for t_ in summ[view][src]
             if summ[view][src][t_] != v2[view][src][t_]]
    report = {"max_abs_sr_difference": max_sr, "exact": not diffs, "differing": diffs[:20],
              "b0_mutual_v3": summ["all"]["combined"]["ndcg_mutual"], "b0_mutual_v2": v2["all"]["combined"]["ndcg_mutual"]}
    if diffs:
        raise SystemExit("PARITY FAILED: " + json.dumps(report, default=str))
    return report


PREREG_FILE = "config/matching_v3_preregistration.json"
PREREG_V1_SHA256 = "0bf96240571c0ddd3ca6037652e0df997b2b9b33d5118725ac2032f6e7a60db8"  # version 1 (R01)


def p0_preregistration(args) -> dict:
    """config/matching_v3_preregistration.json: scope, CA, arms with the frozen feature mapping, eligibility, labels,
    evaluation, selection rule, seeds, split hash, gates, every input hash. File names only (no private paths)."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.matching_experiment.runs import sha256_file
    from app.ml.training.matching_v3 import arms

    c = _config()
    elig, sample, req = Path(args.eligibility_run), Path(args.sample_run), Path(args.requirements_run)
    sample_doc = json.loads((sample / "sample_split.json").read_text())
    prod = load_matching_config("scoring-v2")
    f = lambda path: {path.name: sha256_file(path)}  # noqa: E731
    doc = {
        "preregistration": "matching_v3", "version": 2, "date": "2026-12-02",
        "amendments": [{"id": "R03", "date": "2026-12-02", "before_any_label": True,
                        "previous_sha256": PREREG_V1_SHA256,
                        "changes": ["best_post: mean of the creator's top-3 post cosines (v2 S8 recipe, >= 3 posts), "
                                    "then the within-pool percentile; v1 said 'max cosine', which contradicted its "
                                    "own 'v2 S8 recipe'",
                                    "descriptive ablation CF1-NC (commercial removed from CA, the rest renormalised); "
                                    "not part of the selection rule",
                                    "cold profile stated exactly: creator_profiles.categories blanked; the profile / "
                                    "bio search vector (content_fit) is kept"]}],
        "spec": {"file": "MATCHING_V3_PLAN_SPEC.md", "version": "v1.1", "sha256": c.spec_sha256},
        "scope": {"in": ["RQ1", "RQ2", "RQ3", "RQ4", "RQ8", "gold-requirements check", "human mini set (100 pairs)"],
                  "deferred": ["RQ5 real creators", "RQ6 slates", "RQ7 LLM parser vs rule reader"]},
        "eligibility": {"rules": "the 13 production rules (eligibility-v4), content-on generation for statuses",
                        "d1_fix": "R4 through the M36 mapping (en -> english + hinglish; hi -> hindi + hinglish; "
                                  "regional codes -> other_indian_languages_and_dialects)",
                        "budget_filter": "drop when min_rate_inr > offer (max_rate_inr, else budget_max), no stretch; "
                                         "missing floor or no offer passes",
                        "pool": "all creators with a profile (1,648), no split restriction; ELIGIBLE or REVIEW after the "
                                "rules, then the budget filter", "min_pool": c.min_pool},
        "campaign_requirements": {
            "fields": ["categories (declared, as is)", "subcategories 0-3", "subject_tags 0-5", "formats_wanted 0-3",
                       "formats_not_wanted (empty: not derived)", "intents", "commercial_intents", "language_groups"],
            "primary": "derived, as annotated under guide v2.1 (no confidence or deal-type filter)",
            "gold": "requirements_gold for the 47 sampled gold campaigns",
            "text": "v2 arm C template with all 7 dimensions", "encoder": "v1 search recipe e5-search-400token-"
                                                                          "normalized-mean-v1, query role"},
        "content_alignment": {
            "shrink": "e(n) = min(1, n / 10); shrink(x) = e(n) x + (1 - e(n)) 0.5; n = 0 -> component missing",
            "components": {"sub": 0.30, "best_post": 0.25, "format": 0.15, "intent": 0.10, "commercial": 0.10,
                           "tags": 0.10},
            "best_post": "mean of the 3 highest cosines, requirement vector vs the creator's post vectors (v2 S8 "
                         "recipe, >= 3 posts, else missing), as a within-pool percentile (< 5 values -> missing)",
            "combination": "sum w c / sum w over present components; none present -> 0.5",
            "ablation_CF1_minus_FI": "format and intent removed, the rest renormalised",
            "descriptive_ablation_CF1_minus_commercial": "commercial removed, the rest renormalised; descriptive "
                                                         "only, not part of the selection rule",
            "not_in_CA": "language (a filter) and category (category_fit)"},
        "feature_mapping": {"RQ": list(arms.RQ), "AFF": list(arms.AFF), "OTHER": list(arms.OTHER),
                            "left_out_constant": list(arms.CONSTANT_LEFT_OUT),
                            "left_out_content_derived": ["cluster_engagement"],
                            "DA": "min(1, offered / ask); offered = max_rate_inr, else budget_max (no planned-creator-"
                                  "count field: that step dropped); ask = production price_check (rate-card price for "
                                  "the campaign's deliverables); either missing -> 0.5; P2 reports DA's distribution "
                                  "and flags > 80 % of pairs exactly 1",
                            "missing": "0.5 (v2 rule)"},
        "arms": {"combination": "Sr = harmonic(Sb, Sc); creator gate 0.5; same eligible pool",
                 "B0": {"brand": "production scoring-v2 per objective, unchanged", "creator": "production, unchanged",
                        "scoring_config": {prod.files["scoring"].file: prod.files["scoring"].sha256},
                        "brand_weights": {o: dict(w) for o, w in prod.scoring.brand_side.items()},
                        "creator_weights": dict(prod.scoring.creator_side)},
                 "CF1": {"brand": "0.65 CA + 0.15 category_fit + 0.10 RQ + 0.10 budget_fit",
                         "creator": "0.45 DA + 0.35 AFF + 0.20 OTHER"},
                 "CF2": {"brand": "0.75 CA + 0.15 category_fit + 0.10 RQ", "creator": "as CF1"},
                 "HY": {"brand": "0.65 x B0 brand weights (rescaled to sum 1) + 0.35 CA", "creator": "as B0"},
                 "objectives": "CF arms use one Sb formula for every objective; B0 and HY keep production's per-objective "
                               "weights"},
        "cold_profile": "profile category and subcategory fields (and what derives only from them) set to missing; "
                        "category_fit -> 0.5 for every arm; CA unchanged; every arm scored in both conditions; "
                        "implemented as creator_profiles.categories blanked, the profile / bio search vector kept "
                        "(R03)",
        "labels": {"pool_per_campaign": "union of each arm's top 10 in both conditions + random eligible fill to 20 "
                                        "(seed 20261202), cap 25 (top 10 of B0 and CF1 first, then round-robin by seed)",
                   "cards": "raw brief + derived requirements in words + confirmed logistics; creator v1 profile fields "
                            "+ 6 most recent captions by date; no A+C1 outputs, CA, scores, ranks or arm names",
                   "ratings": {"content_fit": "1-5, reduced card (no budget, rates, follower counts or location)",
                               "brand_overall": "1-5, full card", "creator_accept": "1-5, full card"},
                   "judges": {"A": "claude-opus-5-5 in Claude Code, batches of ~100, 5 % repeated for drift",
                              "B": "ChatGPT run by Mohit (JSONL + prompt export, imported and validated)"},
                   "prompt": "JUDGE_PROMPT_v3.md (hash recorded when written), 6 worked examples outside the sample",
                   "check_set": "100 validation pairs, seeded, stratified by B0 rank band; Judge A sealed first"},
        "gates": {"gate_1": "every sampled campaign has >= 1 category and >= 1 subcategory in derived; failures "
                            "replaced and logged",
                  "gate_3": {"metric": "quadratic-weighted kappa, Judge A vs Judge B, content_fit", "pass": 0.6,
                             "on_fail": "revise the prompt once, rerun the check set; still failing -> content_fit "
                                        "results labelled exploratory"}},
        "evaluation": {"main": "NDCG@10 per campaign over its labelled pool, gain = rating - 1; content_fit, "
                               "brand_overall, creator_accept",
                       "secondary": ["P@5 (share of top 5 rated >= 4)", "mean rating of the top 3",
                                     "rank of the best-rated creator"],
                       "ci": "paired campaign bootstrap, 2,000 resamples, seed 20261202, 95 %",
                       "views": ["per source (as in v2)", "per condition",
                                 "per campaign objective (descriptive; not part of the selection rule)"]},
        "selection_rule": ["content_fit NDCG gain CI lower bound > 0 (validation, X vs B0, normal condition)",
                           "brand_overall and creator_accept gains each with CI upper bound > 0",
                           "no source with a drop > 0.01 whose CI excludes 0",
                           "rules 1-3 hold for Judge A and for Judge B separately",
                           "rule 1 also holds in the cold-profile condition, or the cold gain is larger",
                           "several pass: largest content_fit gain (Judge A); tie (< 0.005) -> simpler arm CF2 > CF1 > HY",
                           "none pass: selected = B0; CF1 vs B0 still run on test, descriptive",
                           "test once: selected (or CF1) vs B0, both conditions, both judges; replicated = rules 1 "
                           "and 2 on test for Judge A"],
        "sample": {"seed": c.seed, "size": len(sample_doc["campaigns"]),
                   "gold": sum(x["gold"] for x in sample_doc["campaigns"]),
                   "split": {"validation": 40, "test": 60, "validation_gold": 20, "test_gold": 27},
                   "replacements": len(sample_doc["replacements"]),
                   "split_file_sha256": sha256_file(sample / "sample_split.json")},
        "inputs": {"derived_fields_concat_sha256": c.annotations_concat_sha256,
                   "gold_marks": c.gold_marks_sha256, "new_bundle_predictions": c.predictions_sha256,
                   "eligibility": {**f(elig / "features_new.parquet"), **f(elig / "features_off.parquet"),
                                   **f(elig / "budget_inputs.json")},
                   "pool_counts": f(sample / "pool_counts.json"),
                   "requirements": {**f(req / "campaign_requirements.json"), **f(req / "requirement_vectors.npy")}}}
    path = REPO_ROOT / PREREG_FILE
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return {"file": PREREG_FILE, "sha256": sha256_file(path)}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    e = sub.add_parser("p0-eligibility")
    e.add_argument("--splits-file", type=Path, required=True)
    e.add_argument("--limit-campaigns", type=int, default=None, help="smoke test only")
    sp = sub.add_parser("p0-sample")
    sp.add_argument("--eligibility-run", type=Path, required=True)
    rqp = sub.add_parser("p0-requirements")
    rqp.add_argument("--sample-run", type=Path, required=True)
    sub.add_parser("p0-parity")
    pd = sub.add_parser("p2-db")
    pd.add_argument("--splits-file", required=True)
    pd.add_argument("--sample-run", required=True)
    pd.add_argument("--limit-campaigns", type=int, default=None)
    p2p = sub.add_parser("p2")
    for name in ("--sample-run", "--requirements-run", "--db-run", "--eligibility-run"):
        p2p.add_argument(name, required=True)
    pr = sub.add_parser("p0-preregistration")
    pr.add_argument("--eligibility-run", type=Path, required=True)
    pr.add_argument("--sample-run", type=Path, required=True)
    pr.add_argument("--requirements-run", type=Path, required=True)
    a = p.parse_args(argv)
    fn = {"p0-eligibility": p0_eligibility, "p0-sample": p0_sample, "p0-requirements": p0_requirements,
          "p0-parity": p0_parity, "p2-db": p2_db, "p2": p2,
          "p0-preregistration": p0_preregistration}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
