"""Matching v3 CLI (thin; the logic is in app.ml.training.matching_v3).

    cd backend
    python -m scripts.matching_v3 p0-eligibility --splits-file <v1 splits_v1.json>   (read-only, local DB)
    python -m scripts.matching_v3 p0-sample --eligibility-run <run>
    python -m scripts.matching_v3 p0-requirements --sample-run <run>
    python -m scripts.matching_v3 p0-preregistration --sample-run <run>
    python -m scripts.matching_v3 p0-parity
    python -m scripts.matching_v3 p2-db --splits-file <v1 splits_v1.json> --sample-run <run>   (read-only, local DB)
    python -m scripts.matching_v3 p2 --sample-run <run> --requirements-run <run> --db-run <run> --eligibility-run <run>
    python -m scripts.matching_v3 p3a-cards   (read-only, local DB)
    python -m scripts.matching_v3 p3a-judge --set dev|check --pass content|full [--batch N] --file <answer>
    python -m scripts.matching_v3 p3a-seal
    python -m scripts.matching_v3 p3a-chatgpt-export
    python -m scripts.matching_v3 p3a-chatgpt-import --content-file <path> --full-file <path> --model "<name>"
    python -m scripts.matching_v3 p3a-sheet
    python -m scripts.matching_v3 p3a-sheet-import --export <path>
    python -m scripts.matching_v3 p45-evaluate   (validation labels only)
    python -m scripts.matching_v3 p45-select --run <p45 run>
    python -m scripts.matching_v3 p7a-batches | p7a-judge ... | p7a-merge | p7a-chatgpt-export | p7a-chatgpt-import ...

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


P2_RUN = ".local/evidence/matching_v3/runs/p2_20261201T191347Z_a2203134"  # R03
P0_SAMPLE = ".local/evidence/matching_v3/runs/p0_sample_20261201T182607Z_a2203134"
P0_ELIGIBILITY = ".local/evidence/matching_v3/runs/features_cache_20261201T172005Z_204371ad"
JUDGE_DIR = ".local/evidence/matching_v3/judge"
LABEL_SEED = "20261202"
CHECK_BATCH = 25


def _outside_pools(c, sample_ids: set[str], ann: dict) -> dict[str, list[tuple[str, int]]]:
    """Eligible pools with warm B0 ranks for the annotated campaigns outside the sample that pass Gate 1 and have an
    eligible pool >= 15 (P0 content-off features, budget filter as in P2). Files only."""
    import pyarrow.parquet as pq

    from app.core.matching.config import load_matching_config
    from app.ml.training.matching_v3 import arms
    from app.ml.training.matching_v3 import eligibility as el
    from app.ml.training.matching_v3 import p2 as p2m
    from app.ml.training.matching_v3 import requirements as rq

    elig = REPO_ROOT / P0_ELIGIBILITY
    budget = json.loads((elig / "budget_inputs.json").read_text())
    offers = {cid: el.offer(o["max_rate_inr"], o["budget_max"]) for cid, o in budget["offers"].items()}
    weights = arms.production_weights(load_matching_config("scoring-v2"))
    keep = sorted(cid for cid, v in ann.items() if cid not in sample_ids
                  and rq.gate_1(rq.fields(v["record"], v["inputs"].get("declared_category_ids") or [])) is None)
    rows = pq.read_table(elig / "features_off.parquet", filters=[("campaign_id", "in", keep)]).to_pylist()
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["campaign_id"], []).append(r)
    out = {}
    for cid, rs in by.items():
        pool = p2m.pool(rs, budget["floors_by_pid"], offers.get(cid))
        if len(pool) < c.min_pool:
            continue
        ranked = p2m.ranked([{**r, **arms.score_b0(r, weights)} for r in pool])
        out[cid] = [(r["creator_pid"], n + 1) for n, r in enumerate(ranked)]
    return out


def p3a_cards(args) -> dict:
    """Candidate pools (spec section 9) from P2's ranked lists, the check set, judge development and worked-example
    pairs (campaigns outside the sample), and every card (reduced and full) from one READ ONLY pass. No labels."""
    from collections import Counter

    import pyarrow.parquet as pq
    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.content_understanding.taxonomy import load_taxonomy
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2.p2 import verify
    from app.ml.training.matching_v3 import cards as cd
    from app.ml.training.matching_v3 import labels as lb
    from app.ml.training.matching_v3 import requirements as rq
    from app.repositories.pair_card_repo import PairCardRepository
    from scripts.matching_experiment import _salt
    from scripts.matching_v2 import _read_only_local

    c = _config()
    ann = _annotations(c)
    p2_run, sample_run = REPO_ROOT / P2_RUN, REPO_ROOT / P0_SAMPLE
    verify(p2_run / "ranked_lists.parquet")
    verify(sample_run / "sample_split.json")
    sample = {e["campaign_id"]: e for e in json.loads((sample_run / "sample_split.json").read_text())["campaigns"]}
    lists: dict[str, dict[tuple[str, str], list[str]]] = {}
    for r in pq.read_table(p2_run / "ranked_lists.parquet",
                           columns=["condition", "campaign_id", "arm", "rank", "creator_pid"]).to_pylist():
        lists.setdefault(r["campaign_id"], {}).setdefault((r["arm"], r["condition"]), []).append((r["rank"], r["creator_pid"]))
    lists = {cid: {k: [p for _, p in sorted(v)] for k, v in per.items()} for cid, per in lists.items()}
    pools, pool_pairs = {}, []
    for cid in sorted(sample):
        per = lists[cid]
        b0_rank = {p: n + 1 for n, p in enumerate(per[("B0", "warm")])}
        pools[cid] = lb.candidate_pool(per, per[("B0", "warm")], LABEL_SEED, cid)
        pool_pairs += [{"campaign_id": cid, "creator_pid": x["creator_pid"], "split": sample[cid]["split"],
                        "gold": sample[cid]["gold"], "sources": x["sources"], "b0_rank": b0_rank[x["creator_pid"]]}
                       for x in pools[cid]]
    check = lb.check_set([p for p in pool_pairs if p["split"] == "validation"], f"{LABEL_SEED}-check")
    lb.rng(LABEL_SEED, "check-order").shuffle(check)
    outside = lb.outside_pairs(_outside_pools(c, set(sample), ann), f"{LABEL_SEED}-outside", 26)
    sets = {"check": [{**p, "pair_key": f"k{n:03d}"} for n, p in enumerate(check, 1)],
            "dev": [{**p, "pair_key": f"d{n:03d}"} for n, p in enumerate(outside[:20], 1)],
            "examples": [{**p, "pair_key": f"e{n:03d}"} for n, p in enumerate(outside[20:], 1)]}

    pairs = {(p["campaign_id"], p["creator_pid"]) for p in pool_pairs} | {
        (p["campaign_id"], p["creator_pid"]) for p in outside}
    campaign_ids = sorted({cid for cid, _ in pairs})
    wanted_pids = {pid for _, pid in pairs}
    salt = _salt()
    with _read_only_local() as db:
        all_ids = [str(r[0]) for r in db.execute(text("SELECT id::text FROM creator_profiles"))]
        id_of = {pseudonymise(cid, salt): cid for cid in all_ids}
        if not wanted_pids <= set(id_of):
            raise SystemExit("some pool creators have no profile")
        creator_ids = sorted(id_of[p] for p in wanted_pids)
        repo = PairCardRepository(db)
        campaigns, creators = repo.campaigns(campaign_ids), repo.creators(creator_ids)
        posts: dict[str, list[dict]] = {}
        for r in db.execute(text(
                "SELECT ci.id, ci.creator_id, ci.caption, ci.published_at, ci.media_type, sa.platform "
                "FROM creator_content_items ci LEFT JOIN social_accounts sa ON sa.id = ci.social_account_id "
                "WHERE ci.creator_id = ANY(CAST(:ids AS uuid[]))"), {"ids": creator_ids}).mappings():
            posts.setdefault(str(r["creator_id"]), []).append(
                {"post_id": str(r["id"]), "caption": r["caption"], "published_at": r["published_at"],
                 "format": r["media_type"], "platform": r["platform"]})
    missing = [p for p in pairs if p[0] not in campaigns or id_of[p[1]] not in creators]
    if missing:
        raise SystemExit(f"{len(missing)} pairs have no card facts")
    names = {t["id"]: t["name"] for t in load_taxonomy()["terms"]}
    reqs = {cid: rq.fields(ann[cid]["record"], ann[cid]["inputs"].get("declared_category_ids") or [])
            for cid in campaign_ids}
    cards = {f"{cid}|{pid}": cd.cards(campaigns[cid], creators[id_of[pid]], posts.get(id_of[pid], []), reqs[cid], names)
             for cid, pid in sorted(pairs)}

    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p3a_cards", c,
                   inputs=[p2_run / "ranked_lists.parquet", sample_run / "sample_split.json"]) as run:
        folder = run.folder
        (folder / "pools.json").write_text(json.dumps(pool_pairs, indent=0) + "\n")
        (folder / "sets.json").write_text(json.dumps(sets, indent=1) + "\n")
        (folder / "cards.json").write_text(json.dumps(cards, indent=0, ensure_ascii=False) + "\n")
        files = [folder / "pools.json", folder / "sets.json", folder / "cards.json"]
        for name in ("dev", "examples", "check"):
            chunks = [sets[name]] if name != "check" else [sets[name][i:i + CHECK_BATCH]
                                                          for i in range(0, len(sets[name]), CHECK_BATCH)]
            for n, chunk in enumerate(chunks, 1):
                for kind, label in (("content", "reduced"), ("full", "full")):
                    path = folder / (f"judge_{name}_{kind}" + (f"_{n}.txt" if name == "check" else ".txt"))
                    path.write_text("\n".join(cd.card_text(p["pair_key"],
                                                            cards[f"{p['campaign_id']}|{p['creator_pid']}"][label])
                                              for p in chunk), encoding="utf-8")
                    files.append(path)
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        recent = Counter(sum(1 for line in v["full"]["creator"].splitlines() if line.startswith("- [")) for v in cards.values())
        per_campaign = Counter(p["campaign_id"] for p in pool_pairs)
        run.metrics = {
            "pool_pairs_by_split": dict(Counter(p["split"] for p in pool_pairs)),
            "pool_size_per_campaign": {s: dict(sorted(Counter(per_campaign[cid] for cid in sample
                                                              if sample[cid]["split"] == s).items()))
                                       for s in ("validation", "test")},
            "fill_pairs": sum(p["sources"] == ["fill"] for p in pool_pairs),
            "capped_campaigns": sum(1 for cid in sample if len({x for k, v in lists[cid].items()
                                                                 if k[0] in lb.POOL_ARMS for x in v[:lb.TOP]}) > lb.CAP),
            "check_bands": dict(sorted(Counter(p["band"] for p in check).items())),
            "check_campaigns": len({p["campaign_id"] for p in check}),
            "check_creators": len({p["creator_pid"] for p in check}),
            "outside_bands": dict(sorted(Counter(p["band"] for p in outside).items())),
            "cards": len(cards), "recent_posts_per_card": dict(sorted(recent.items())),
            "card_chars_median": {k: sorted(len(v[k]["campaign"]) + len(v[k]["creator"]) for v in cards.values())[
                len(cards) // 2] for k in ("reduced", "full")}}
        run.outputs = files
    return {"run": folder.name, **run.metrics}


P3A_RUN = ".local/evidence/matching_v3/runs/p3a_cards_20261201T192516Z_a2203134"
JUDGE_PROMPT = "docs/ml/matching-v3/JUDGE_PROMPT_v3.md"
JUDGE_EXAMPLES = f"{JUDGE_DIR}/JUDGE_EXAMPLES_v3.md"
CHATGPT_BATCH = "chk1"
SHEET_ID = "v3_check_v1"


def _sets() -> dict:
    from app.ml.training.matching_v2.p2 import verify

    verify(REPO_ROOT / P3A_RUN / "sets.json")
    return json.loads((REPO_ROOT / P3A_RUN / "sets.json").read_text())


def _batch_keys(sets: dict, name: str, batch: int | None) -> set[str]:
    keys = [p["pair_key"] for p in sets[name]]
    if batch is None:
        return set(keys)
    return set(keys[(batch - 1) * CHECK_BATCH: batch * CHECK_BATCH])


def p3a_judge(args) -> dict:
    """Validate one Judge A answer (one pass, one batch; all or nothing) and store it with its SHA-256. Check-set
    answers go to the sealed folder and only counts are reported."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.matching_v3 import labels as lb

    sets = _sets()
    keys = _batch_keys(sets, args.set, args.batch)
    raw = Path(args.file).read_bytes()
    items = json.loads(raw.decode("utf-8"))
    errors = lb.answer_problems(items, args.pass_name, keys)
    if errors:
        raise SystemExit("refused: " + "; ".join(errors[:20]))
    out_dir = REPO_ROOT / JUDGE_DIR / ("sealed" if args.set == "check" else args.set)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{args.set}_{args.pass_name}" + (f"_{args.batch}" if args.batch else "")
    if list(out_dir.glob(f"judgeA_{tag}_*.json")):
        raise SystemExit(f"{tag} is already stored; a stored answer is never replaced")
    sha = hashlib.sha256(raw).hexdigest()
    target = out_dir / f"judgeA_{tag}_{sha[:12]}.json"
    target.write_bytes(raw)
    record = {"set": args.set, "pass": args.pass_name, "batch": args.batch, "file": target.name, "sha256": sha,
              "items": len(items), "model": "claude-opus-5-5", "stored_at": datetime.now(UTC).isoformat()}
    with (out_dir / "STORED.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps(record) + "\n")
    return {k: v for k, v in record.items()}


def p3a_seal(args) -> dict:
    """Merge Judge A's stored check-set answers (both passes, every batch) into one file and seal it: its SHA-256 is
    the seal. Only counts are reported, never ratings."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.matching_v3 import labels as lb

    sets = _sets()
    keys = _batch_keys(sets, "check", None)
    sealed = REPO_ROOT / JUDGE_DIR / "sealed"
    if (sealed / "SEAL.json").exists():
        raise SystemExit("Judge A's check set is already sealed")
    passes = {}
    for name in lb.PASSES:
        files = sorted(sealed.glob(f"judgeA_check_{name}_*.json"))
        items = [x for f in files for x in json.loads(f.read_text())]
        errors = lb.answer_problems(items, name, keys)
        if errors:
            raise SystemExit(f"{name}: " + "; ".join(errors[:10]))
        passes[name] = (items, [f.name for f in files])
    merged = lb.merge(passes["content"][0], passes["full"][0])
    body = json.dumps(merged, indent=1, ensure_ascii=False).encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    (sealed / f"judgeA_check_merged_{sha[:12]}.json").write_bytes(body)
    seal = {"seal_sha256": sha, "file": f"judgeA_check_merged_{sha[:12]}.json", "pairs": len(merged),
            "model": "claude-opus-5-5", "sources": {k: v[1] for k, v in passes.items()},
            "prompt_sha256": _file_sha(REPO_ROOT / JUDGE_PROMPT),
            "examples_sha256": _file_sha(REPO_ROOT / JUDGE_EXAMPLES),
            "sealed_at": datetime.now(UTC).isoformat()}
    (sealed / "SEAL.json").write_text(json.dumps(seal, indent=1) + "\n")
    return {k: v for k, v in seal.items() if k != "sources"}


def _file_sha(path: Path) -> str:
    from app.ml.training.matching_experiment.runs import sha256_file

    return sha256_file(path)


def _check_cards() -> list[tuple[str, dict]]:
    """(pair_key, {reduced, full}) of the check set, in its order, exactly as Judge A saw them."""
    from app.ml.training.matching_v2.p2 import verify

    verify(REPO_ROOT / P3A_RUN / "cards.json")
    cards = json.loads((REPO_ROOT / P3A_RUN / "cards.json").read_text())
    return [(p["pair_key"], cards[f"{p['campaign_id']}|{p['creator_pid']}"]) for p in _sets()["check"]]


CHATGPT_README = """# Matching v3 check set: ChatGPT (Judge B) files

Batch `{batch}` = the 100 check-set pairs, in two passes. Do pass 1 and pass 2 in two separate new chats.

## Pass 1 (content_fit)

1. Open a new chat with the model you want to use; note its exact name (e.g. "ChatGPT-6.2 Astra").
2. Upload (or paste) `{batch}_prompt.txt` and `{batch}_content_cards.jsonl`.
3. Send this message:

   > Follow the instructions in {batch}_prompt.txt. This is PASS 1. Each line of {batch}_content_cards.jsonl is one
   > content card. Rate every card and answer with one JSON list only, one object per card, keys exactly
   > pair_key, content_fit (integer 1-5), reason (one line, at most 300 characters). All 100 cards, each once.

4. Save the JSON list it returns as `{batch}_content_answer.json` (if it splits the answer, ask it to continue, and
   join the parts into one list).

## Pass 2 (brand_overall, creator_accept)

1. Open a second new chat with the same model.
2. Upload (or paste) `{batch}_prompt.txt` and `{batch}_full_cards.jsonl`.
3. Send this message:

   > Follow the instructions in {batch}_prompt.txt. This is PASS 2. Each line of {batch}_full_cards.jsonl is one
   > full card. Rate every card and answer with one JSON list only, one object per card, keys exactly
   > pair_key, brand_overall (integer 1-5), creator_accept (integer 1-5), reason (one line, at most 300
   > characters). All 100 cards, each once.

4. Save the JSON list as `{batch}_full_answer.json`.

## Shapes

- Pass 1 answer: `[{{"pair_key": "k001", "content_fit": 4, "reason": "..."}}, ...]`
- Pass 2 answer: `[{{"pair_key": "k001", "brand_overall": 3, "creator_accept": 4, "reason": "..."}}, ...]`

The importer checks both, rejects missing, unknown or repeated pairs and any value outside 1-5, and merges them into
one record per pair: `{{"pair_key": ..., "content_fit": 1-5, "brand_overall": 1-5, "creator_accept": 1-5,
"reason": "..."}}`.

## Import

Tell Claude Code where you saved the two files and the model name; it runs:

    cd backend
    python -m scripts.matching_v3 p3a-chatgpt-import --content-file <path> --full-file <path> --model "<model name>"

Files in this folder (SHA-256 in EXPORT_SHA256SUMS):
- `{batch}_prompt.txt`: the judge prompt `JUDGE_PROMPT_v3.md` verbatim, followed by its worked examples
  `JUDGE_EXAMPLES_v3.md` verbatim (the same instructions Judge A had)
- `{batch}_content_cards.jsonl`: 100 lines `{{"pair_key", "pass": "content", "card"}}`
- `{batch}_full_cards.jsonl`: 100 lines `{{"pair_key", "pass": "full", "card"}}`
"""


def p3a_chatgpt_export(args) -> dict:
    """Judge B (ChatGPT) files for the check set: prompt (verbatim), content and full card JSONL (pair keys only),
    README. Private folder."""
    from app.ml.training.matching_experiment.runs import sha256_file

    out = REPO_ROOT / JUDGE_DIR / "chatgpt"
    out.mkdir(parents=True, exist_ok=True)
    b = CHATGPT_BATCH
    if (out / f"{b}_prompt.txt").exists():
        raise SystemExit(f"batch {b} was already exported")
    prompt = (REPO_ROOT / JUDGE_PROMPT).read_text(encoding="utf-8")
    examples = (REPO_ROOT / JUDGE_EXAMPLES).read_text(encoding="utf-8")
    (out / f"{b}_prompt.txt").write_text(prompt + "\n\n" + examples, encoding="utf-8")
    items = _check_cards()
    for kind, label in (("content", "reduced"), ("full", "full")):
        (out / f"{b}_{kind}_cards.jsonl").write_text("".join(json.dumps(
            {"pair_key": k, "pass": kind, "card": f"CAMPAIGN\n{c[label]['campaign']}\n\nCREATOR\n{c[label]['creator']}"},
            ensure_ascii=False) + "\n" for k, c in items), encoding="utf-8")
    (out / "README.md").write_text(CHATGPT_README.format(batch=b), encoding="utf-8")
    files = [out / f"{b}_prompt.txt", out / f"{b}_content_cards.jsonl", out / f"{b}_full_cards.jsonl",
             out / "README.md"]
    sums = {f.name: sha256_file(f) for f in files}
    (out / "EXPORT_SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sums.items()))
    return {"folder": JUDGE_DIR + "/chatgpt", "pairs": len(items), "files": sums}


def p3a_chatgpt_import(args) -> dict:
    """Validate Judge B's two answers against the check set (all or nothing), merge them per pair, and store the
    merged file with its SHA-256 and the model name given. Only counts are reported."""
    return _chatgpt_import(CHATGPT_BATCH, _batch_keys(_sets(), "check", None), REPO_ROOT / JUDGE_DIR / "chatgpt",
                           args.content_file, args.full_file, args.model)


def _chatgpt_import(batch: str, keys: set[str], folder: Path, content_file: str, full_file: str, model: str) -> dict:
    """Validate a batch's two answers (all or nothing), merge them, store with SHA-256 and the model name."""
    import hashlib
    import re
    from datetime import UTC, datetime

    from app.ml.training.matching_v3 import labels as lb

    answers = {}
    raws = {}
    for name, path in (("content", content_file), ("full", full_file)):
        raw = Path(path).read_bytes()  # read only; the original file is never changed
        try:
            items = lb.parse_answer(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise SystemExit(f"{name}: not a JSON list ({exc})") from exc
        errors = lb.answer_problems(items, name, keys)
        if errors:
            raise SystemExit(f"{name} refused: " + "; ".join(errors[:20]))
        answers[name], raws[name] = items, raw
    if not model.strip():
        raise SystemExit("give the model name")
    merged = lb.merge(answers["content"], answers["full"])
    out = folder / "imports"
    out.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")
    if list(out.glob(f"{batch}_{slug}_merged_*.json")):
        raise SystemExit(f"batch {batch} is already imported for {model}")
    body = json.dumps(merged, indent=1, ensure_ascii=False).encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    for name, raw in raws.items():
        (out / f"{batch}_{slug}_{name}_{hashlib.sha256(raw).hexdigest()[:12]}.json").write_bytes(raw)
    (out / f"{batch}_{slug}_merged_{sha[:12]}.json").write_bytes(body)
    record = {"batch": batch, "model": model, "pairs": len(merged), "merged_sha256": sha,
              "answer_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in raws.items()},
              "imported_at": datetime.now(UTC).isoformat()}
    with (out / "IMPORTS.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps(record) + "\n")
    return record


P3B_DIR = f"{JUDGE_DIR}/p3b"


def _latest_import(batch: str, judge_dir: str = JUDGE_DIR) -> tuple[dict, list]:
    """The one stored ChatGPT import of a batch (its record and merged answers, SHA-256 checked); `judge_dir` holds
    the `chatgpt/imports` folder (the check set's, or the validation folder)."""
    folder = REPO_ROOT / judge_dir / "chatgpt" / "imports"
    records = [json.loads(line) for line in (folder / "IMPORTS.jsonl").read_text().splitlines() if line.strip()]
    records = [r for r in records if r["batch"] == batch]
    if len(records) != 1:
        raise SystemExit(f"expected one import of {batch}, found {len(records)}")
    rec = records[0]
    path = next(folder.glob(f"{batch}_*_merged_{rec['merged_sha256'][:12]}.json"))
    if _file_sha(path) != rec["merged_sha256"]:
        raise SystemExit(f"{path.name} does not match its recorded SHA-256")
    return rec, json.loads(path.read_text())


def p3b_gate3(args) -> dict:
    """Verify Judge A's seal (the stored merged file and a fresh merge of the batch answers), record the unsealing,
    and compute Gate 3 (Judge A vs Judge B per question). Aggregates only; the largest content_fit disagreements are
    written to the private folder."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.matching_v3 import labels as lb
    from app.ml.training.matching_v3 import p3b

    sealed = REPO_ROOT / JUDGE_DIR / "sealed"
    seal = json.loads((sealed / "SEAL.json").read_text())
    passes = {name: [x for f in seal["sources"][name] for x in json.loads((sealed / f).read_text())]
              for name in lb.PASSES}
    remerged = json.dumps(lb.merge(passes["content"], passes["full"]), indent=1, ensure_ascii=False).encode("utf-8")
    problems = p3b.seal_problems(seal, _file_sha(sealed / seal["file"]), hashlib.sha256(remerged).hexdigest())
    if problems:
        raise SystemExit("seal broken: " + "; ".join(problems))
    unsealed = sealed / "UNSEALED.json"
    if not unsealed.exists():
        unsealed.write_text(json.dumps({"seal_sha256": seal["seal_sha256"], "verified": True,
                                        "unsealed_at": datetime.now(UTC).isoformat()}, indent=1) + "\n")
    a = p3b.by_key(json.loads((sealed / seal["file"]).read_text()))
    rec, b_items = _latest_import(CHATGPT_BATCH)
    b = p3b.by_key(b_items)
    keys = sorted(_batch_keys(_sets(), "check", None))
    gate = p3b.gate_3(a, b, keys)
    out = REPO_ROOT / P3B_DIR
    out.mkdir(parents=True, exist_ok=True)
    result = {"seal_sha256": seal["seal_sha256"], "seal_verified": True, "judge_b_model": rec["model"],
              "judge_b_merged_sha256": rec["merged_sha256"], **gate}
    (out / "gate3.json").write_text(json.dumps(result, indent=1) + "\n")
    (out / "gate3_disagreements.json").write_text(json.dumps(
        [{**d, "reason_a": a[d["pair_key"]]["reason"], "reason_b": b[d["pair_key"]]["reason"]}
         for d in p3b.largest_disagreements(a, b)], indent=1, ensure_ascii=False) + "\n")
    return result


def p3b_budget_cards(args) -> dict:
    """Budget-blindness check, step 1: 20 check-set pairs whose brief states a rupee amount (otherwise the content
    card cannot change), spread over the B0 rank bands; every amount x10 or x0.1 (alternating); writes the changed
    content cards as one Judge A batch. No ratings are read."""
    import re as _re

    from app.ml.training.matching_v3 import cards as cd
    from app.ml.training.matching_v3 import p3b

    cards = dict(_check_cards())
    check = _sets()["check"]
    structured = sum(bool(_re.search(r"(max rate|budget) ₹", v["reduced"]["campaign"].split("Brief:", 1)[0]))
                     for v in cards.values())
    stated = [p for p in check if p3b.has_brief_amount(cards[p["pair_key"]]["reduced"]["campaign"])]
    keys = p3b.budget_sample(stated, f"{LABEL_SEED}-budget")
    factors = p3b.budget_factors(keys)
    changed = {k: p3b.budget_cards(cards[k]["reduced"], cards[k]["full"], factors[k]) for k in keys}
    out = REPO_ROOT / P3B_DIR / "budget"
    out.mkdir(parents=True, exist_ok=True)
    batch = out / "judge_budget_content.txt"
    batch.write_text("\n".join(cd.card_text(k, changed[k]["reduced"]) for k in keys), encoding="utf-8")
    meta = {"keys": keys, "factors": factors, "batch_sha256": _file_sha(batch),
            "amounts_changed": {k: v["amounts_changed"] for k, v in changed.items()}}
    (out / "budget_plan.json").write_text(json.dumps(meta, indent=1) + "\n")
    return {"check_pairs": len(check), "content_cards_with_a_budget_or_rate_line": structured,
            "check_pairs_whose_brief_states_an_amount": len(stated), "sample": len(keys),
            "sample_bands": dict(sorted(__import__("collections").Counter(
                p["band"] for p in check if p["pair_key"] in keys).items())),
            "amounts_changed_on_content_cards": sum(v["amounts_changed"]["reduced"] for v in changed.values()),
            "batch": str(batch.relative_to(REPO_ROOT)), "batch_sha256": meta["batch_sha256"]}


def p3b_budget_import(args) -> dict:
    """Budget-blindness check, step 2: validate Judge A's content_fit on the changed cards, store it with its SHA-256,
    and compare with Judge A's sealed content_fit (mean absolute change < 0.2)."""
    import hashlib

    from app.ml.training.matching_v3 import labels as lb
    from app.ml.training.matching_v3 import p3b

    out = REPO_ROOT / P3B_DIR / "budget"
    plan = json.loads((out / "budget_plan.json").read_text())
    raw = Path(args.file).read_bytes()
    items = json.loads(raw.decode("utf-8"))
    errors = lb.answer_problems(items, "content", set(plan["keys"]))
    if errors:
        raise SystemExit("refused: " + "; ".join(errors[:20]))
    sha = hashlib.sha256(raw).hexdigest()
    if list(out.glob("judgeA_budget_content_*.json")):
        raise SystemExit("the budget answer is already stored")
    (out / f"judgeA_budget_content_{sha[:12]}.json").write_bytes(raw)
    seal = json.loads((REPO_ROOT / JUDGE_DIR / "sealed" / "SEAL.json").read_text())
    a = p3b.by_key(json.loads((REPO_ROOT / JUDGE_DIR / "sealed" / seal["file"]).read_text()))
    after = {it["pair_key"]: it["content_fit"] for it in items}
    before = {k: a[k]["content_fit"] for k in after}
    up = [k for k in after if plan["factors"][k] > 1]
    down = [k for k in after if plan["factors"][k] < 1]
    result = {"answer_sha256": sha, "all": p3b.shift(before, after),
              "budget_x10": p3b.shift(before, {k: after[k] for k in up}),
              "budget_x0.1": p3b.shift(before, {k: after[k] for k in down})}
    (out / "budget_result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


VAL_DIR = f"{JUDGE_DIR}/validation"
TEST_DIR = f"{JUDGE_DIR}/test"
VAL_SESSION = 27  # cards per Judge A session, as close to the check set's 25 as the batches allow
CHATGPT_VAL_BATCH = 100
# Per split: folder, plan file, key prefix and width, Judge A file tag, merged-label name, result file, ChatGPT batch
# prefix and importer command. Validation keeps its P3-B names; test (P7-A) gets its own.
SPLITS = {
    "validation": {"dir": VAL_DIR, "plan": "val_plan.json", "key": "v{:03d}", "tag": "val", "merged": "validation",
                   "result": "val_result.json", "chatgpt": "val", "import_cmd": "p3b-chatgpt-import"},
    "test": {"dir": TEST_DIR, "plan": "test_plan.json", "key": "t{:04d}", "tag": "test", "merged": "test",
             "result": "test_label_result.json", "chatgpt": "test", "import_cmd": "p7a-chatgpt-import"},
}


def _plan(split: str = "validation") -> dict:
    s = SPLITS[split]
    return json.loads((REPO_ROOT / s["dir"] / s["plan"]).read_text())


def _val_plan() -> dict:
    return _plan("validation")


def _parts(batch: list[str]) -> list[list[str]]:
    n = -(-len(batch) // VAL_SESSION)
    return [batch[i::n] for i in range(n)]


def _label_batches(split: str, extra: dict | None = None) -> dict:
    """Judge A batches for every pool pair of the split: seeded keys; batches of about 100 (5 % of the pairs repeated
    once in a different batch), each rated in sessions of at most 27 cards, both passes. No labels read."""
    from collections import Counter

    from app.ml.training.matching_v2.p2 import verify
    from app.ml.training.matching_v3 import cards as cd
    from app.ml.training.matching_v3 import labels as lb
    from app.ml.training.matching_v3 import p3b

    s = SPLITS[split]
    out = REPO_ROOT / s["dir"]
    if (out / s["plan"]).exists():
        raise SystemExit(f"the {split} batches already exist")
    verify(REPO_ROOT / P3A_RUN / "pools.json")
    verify(REPO_ROOT / P3A_RUN / "cards.json")
    pool = [p for p in json.loads((REPO_ROOT / P3A_RUN / "pools.json").read_text()) if p["split"] == split]
    cards = json.loads((REPO_ROOT / P3A_RUN / "cards.json").read_text())
    order = sorted((p["campaign_id"], p["creator_pid"]) for p in pool)
    lb.rng(LABEL_SEED, f"{s['tag']}-keys").shuffle(order)
    pairs = {s["key"].format(n): {"campaign_id": c, "creator_pid": k} for n, (c, k) in enumerate(order, 1)}
    batches, repeats = p3b.label_batches(list(pairs), f"{LABEL_SEED}-{s['tag']}")
    where: dict[str, list[int]] = {}
    for i, b in enumerate(batches):
        for k in b:
            where.setdefault(k, []).append(i)
    plan_batches = []
    out.mkdir(parents=True, exist_ok=True)
    for i, b in enumerate(batches, 1):
        parts = _parts(b)
        plan_batches.append(parts)
        for j, part in enumerate(parts, 1):
            for kind, label in (("content", "reduced"), ("full", "full")):
                (out / f"judge_{s['tag']}_{kind}_{i}_{j}.txt").write_text("\n".join(
                    cd.card_text(k, cards[f"{pairs[k]['campaign_id']}|{pairs[k]['creator_pid']}"][label])
                    for k in part), encoding="utf-8")
    repeat_in = {k: [i + 1 for i in where[k]] for k in repeats}  # the earlier batch gives the label
    plan = {"pairs": pairs, "batches": plan_batches, "repeats": repeats, "repeat_batches": repeat_in,
            "seed": f"{LABEL_SEED}-{s['tag']}", "session_max": VAL_SESSION, **(extra or {})}
    (out / s["plan"]).write_text(json.dumps(plan, indent=1) + "\n")
    return {f"{split}_pairs": len(pairs), "batches": len(batches),
            "batch_sizes": [sum(len(x) for x in b) for b in plan_batches],
            "sessions_per_pass": sum(len(b) for b in plan_batches),
            "session_sizes": dict(sorted(Counter(len(x) for b in plan_batches for x in b).items())),
            "repeats": len(repeats), "campaigns": len({v["campaign_id"] for v in pairs.values()})}


def p3b_val_batches(args) -> dict:
    return _label_batches("validation")


def _store_judge(split: str, pass_name: str, batch: int, part: int, file: str) -> dict:
    """Validate one Judge A session answer (one pass; all or nothing) and store it with its SHA-256."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.matching_v3 import labels as lb

    s = SPLITS[split]
    plan = _plan(split)
    keys = set(plan["batches"][batch - 1][part - 1])
    raw = Path(file).read_bytes()
    items = json.loads(raw.decode("utf-8"))
    errors = lb.answer_problems(items, pass_name, keys)
    if errors:
        raise SystemExit("refused: " + "; ".join(errors[:20]))
    out = REPO_ROOT / s["dir"] / "answers"
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{s['tag']}_{pass_name}_{batch}_{part}"
    if list(out.glob(f"judgeA_{tag}_*.json")):
        raise SystemExit(f"{tag} is already stored; a stored answer is never replaced")
    sha = hashlib.sha256(raw).hexdigest()
    (out / f"judgeA_{tag}_{sha[:12]}.json").write_bytes(raw)
    record = {"pass": pass_name, "batch": batch, "part": part, "sha256": sha, "items": len(items),
              "model": "claude-opus-5-5", "stored_at": datetime.now(UTC).isoformat()}
    with (out / "STORED.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps(record) + "\n")
    return record


def p3b_val_judge(args) -> dict:
    return _store_judge("validation", args.pass_name, args.batch, args.part, args.file)


def _merge_first(split: str) -> tuple[list, list, str]:
    """(merged first ratings, merged repeats, SHA-256 of the stored merged file): the first rating of each pair is
    the label, the copy in the second of a repeated key's two batches is the repeat."""
    import hashlib

    from app.ml.training.matching_v3 import labels as lb

    s = SPLITS[split]
    plan = _plan(split)
    folder = REPO_ROOT / s["dir"] / "answers"
    if list((REPO_ROOT / s["dir"]).glob(f"judgeA_{s['merged']}_merged_*.json")):
        raise SystemExit(f"the {split} labels are already merged")
    first: dict[str, dict] = {}
    second: dict[str, dict] = {}
    for name in lb.PASSES:
        seen: dict[str, int] = {}
        for b, parts in enumerate(plan["batches"], 1):
            for j, part in enumerate(parts, 1):
                files = list(folder.glob(f"judgeA_{s['tag']}_{name}_{b}_{j}_*.json"))
                if len(files) != 1:
                    raise SystemExit(f"missing answer: {name} batch {b} part {j}")
                items = json.loads(files[0].read_text())
                if lb.answer_problems(items, name, set(part)):
                    raise SystemExit(f"{files[0].name} no longer validates")
                for it in items:
                    k = it["pair_key"]
                    target = second if k in plan["repeat_batches"] and seen.get(k) else first
                    target.setdefault(name, {})[k] = it
                    seen[k] = seen.get(k, 0) + 1
    keys = set(plan["pairs"])
    for name in lb.PASSES:
        if set(first[name]) != keys or set(second.get(name, {})) != set(plan["repeats"]):
            raise SystemExit(f"{name}: first ratings or repeats incomplete")
    merged = lb.merge(list(first["content"].values()), list(first["full"].values()))
    rep = lb.merge(list(second["content"].values()), list(second["full"].values()))
    body = json.dumps(merged, indent=1, ensure_ascii=False).encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    (REPO_ROOT / s["dir"] / f"judgeA_{s['merged']}_merged_{sha[:12]}.json").write_bytes(body)
    return merged, rep, sha


def p3b_val_merge(args) -> dict:
    """Merge Judge A's validation answers; drift on the repeats; Judge A's check-set seal vs its validation label for
    the same pairs (a second retest). Aggregates only."""
    from app.ml.training.matching_v3 import p3b

    plan = _val_plan()
    merged, rep, sha = _merge_first("validation")
    labels = p3b.by_key(merged)
    seal = json.loads((REPO_ROOT / JUDGE_DIR / "sealed" / "SEAL.json").read_text())
    sealed = p3b.by_key(json.loads((REPO_ROOT / JUDGE_DIR / "sealed" / seal["file"]).read_text()))
    v_of = {(v["campaign_id"], v["creator_pid"]): k for k, v in plan["pairs"].items()}
    check = {p["pair_key"]: v_of[(p["campaign_id"], p["creator_pid"])] for p in _sets()["check"]}
    result = {"labels_sha256": sha, "pairs": len(merged), "repeats": len(rep),
              "drift_repeats": p3b.drift(labels, p3b.by_key(rep)),
              "retest_check_set": p3b.drift({check[k]: v for k, v in sealed.items()},
                                            {check[k]: labels[check[k]] for k in sealed}),
              "distribution_judge_a_validation": p3b.distributions(labels)}
    (REPO_ROOT / VAL_DIR / "val_result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


CHATGPT_VAL_README = """# Matching v3 {split} pool: ChatGPT (Judge B) files

{n_pairs} {split} pairs in {n_batches} batches (`{prefix}01` ... `{prefix}{last}`), each in two passes, exactly as for the
check set (`chk1`). For every batch, do pass 1 and pass 2 in two separate new chats with the same model, and keep
using the model you used for `chk1` (chatgpt sol 6.2 astra) if you can.

## Pass 1 (content_fit), for batch <b>

1. New chat. Upload (or paste) `prompt.txt` and `<b>_content_cards.jsonl`.
2. Send:

   > Follow the instructions in prompt.txt. This is PASS 1. Each line of <b>_content_cards.jsonl is one content
   > card. Rate every card and answer with one JSON list only, one object per card, keys exactly pair_key,
   > content_fit (integer 1-5), reason (one line, at most 300 characters). All N cards, each once.

   (N = the number of lines in the file; see the table below.)
3. Save the JSON list as `<b>_content_answer.json` (if it splits the answer, ask it to continue and join the parts).

## Pass 2 (brand_overall, creator_accept), for batch <b>

1. Second new chat, same model. Upload (or paste) `prompt.txt` and `<b>_full_cards.jsonl`.
2. Send:

   > Follow the instructions in prompt.txt. This is PASS 2. Each line of <b>_full_cards.jsonl is one full card.
   > Rate every card and answer with one JSON list only, one object per card, keys exactly pair_key,
   > brand_overall (integer 1-5), creator_accept (integer 1-5), reason (one line, at most 300 characters).
   > All N cards, each once.

3. Save the JSON list as `<b>_full_answer.json`.

## Shapes

- Pass 1: `[{{"pair_key": "{example}", "content_fit": 4, "reason": "..."}}, ...]`
- Pass 2: `[{{"pair_key": "{example}", "brand_overall": 3, "creator_accept": 4, "reason": "..."}}, ...]`

The importer checks each batch, rejects missing, unknown or repeated pairs and any value outside 1-5, and merges the
two passes into `{{"pair_key": ..., "content_fit": 1-5, "brand_overall": 1-5, "creator_accept": 1-5, "reason":
"..."}}`, stored with its SHA-256 and the model name.

## Import (one batch at a time, any order)

Tell Claude Code the batch, the two file paths and the model name; it runs:

    cd backend
    python -m scripts.matching_v3 {import_cmd} --batch <b> --content-file <path> --full-file <path> --model "<model name>"

## Batches

{table}

Files (SHA-256 in EXPORT_SHA256SUMS): `prompt.txt` = `JUDGE_PROMPT_v3.md` verbatim followed by `JUDGE_EXAMPLES_v3.md`
verbatim (the same as `chk1_prompt.txt`); per batch `<b>_content_cards.jsonl` and `<b>_full_cards.jsonl`, one line
`{{"pair_key", "pass", "card"}}` per pair.
"""


def _chatgpt_batches(split: str) -> dict[str, list[str]]:
    keys = sorted(_plan(split)["pairs"])
    n = -(-len(keys) // CHATGPT_VAL_BATCH)
    size = -(-len(keys) // n)
    return {f"{SPLITS[split]['chatgpt']}{i + 1:02d}": keys[i * size:(i + 1) * size] for i in range(n)}


def _chatgpt_val_batches() -> dict[str, list[str]]:
    return _chatgpt_batches("validation")


def _chatgpt_export(split: str) -> dict:
    """Judge B files for every pair of the split, in batches of at most 100 (prompt verbatim, card JSONL with pair
    keys only, README). Private folder."""
    from app.ml.training.matching_experiment.runs import sha256_file

    s = SPLITS[split]
    out = REPO_ROOT / s["dir"] / "chatgpt"
    if (out / "prompt.txt").exists():
        raise SystemExit(f"the {split} ChatGPT files were already exported")
    out.mkdir(parents=True, exist_ok=True)
    plan = _plan(split)
    cards = json.loads((REPO_ROOT / P3A_RUN / "cards.json").read_text())
    prompt = (REPO_ROOT / JUDGE_PROMPT).read_text(encoding="utf-8")
    examples = (REPO_ROOT / JUDGE_EXAMPLES).read_text(encoding="utf-8")
    (out / "prompt.txt").write_text(prompt + "\n\n" + examples, encoding="utf-8")
    files = [out / "prompt.txt"]
    batches = _chatgpt_batches(split)
    for b, keys in batches.items():
        for kind, label in (("content", "reduced"), ("full", "full")):
            path = out / f"{b}_{kind}_cards.jsonl"
            path.write_text("".join(json.dumps(
                {"pair_key": k, "pass": kind, "card": "CAMPAIGN\n{campaign}\n\nCREATOR\n{creator}".format(
                    **cards[f"{plan['pairs'][k]['campaign_id']}|{plan['pairs'][k]['creator_pid']}"][label])},
                ensure_ascii=False) + "\n" for k in keys), encoding="utf-8")
            files.append(path)
    table = "\n".join(f"- `{b}`: {len(k)} pairs ({k[0]}-{k[-1]})" for b, k in batches.items())
    (out / "README.md").write_text(CHATGPT_VAL_README.format(
        split=split, n_pairs=len(plan["pairs"]), n_batches=len(batches), prefix=s["chatgpt"],
        last=f"{len(batches):02d}", example=s["key"].format(1), import_cmd=s["import_cmd"], table=table),
        encoding="utf-8")
    files.append(out / "README.md")
    sums = {f.name: sha256_file(f) for f in files}
    (out / "EXPORT_SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sums.items()))
    return {"folder": s["dir"] + "/chatgpt", "pairs": len(plan["pairs"]),
            "batches": {b: len(k) for b, k in batches.items()}, "readme_sha256": sums["README.md"],
            "prompt_sha256": sums["prompt.txt"]}


def p3b_chatgpt_export(args) -> dict:
    return _chatgpt_export("validation")


def _chatgpt_split_import(split: str, args) -> dict:
    batches = _chatgpt_batches(split)
    if args.batch not in batches:
        raise SystemExit(f"unknown batch {args.batch}")
    return _chatgpt_import(args.batch, set(batches[args.batch]), REPO_ROOT / SPLITS[split]["dir"] / "chatgpt",
                           args.content_file, args.full_file, args.model)


def p3b_chatgpt_import(args) -> dict:
    """Import one validation batch of Judge B (same checks as the check set)."""
    return _chatgpt_split_import("validation", args)


# ---- P7-A: test labels (no metric is computed) ---------------------------------------------------------------------
SELECTION_RECORD_SHA256 = "293159b999df10b16ec084eeb8871bff65d83fa25773e89ad611f9e5a74fa1fc"  # R06
DECISIONS_FILE = "docs/ml/matching-v3/DECISIONS_matching_v3.md"


def _check_selection_record() -> str:
    from app.ml.training.matching_experiment.runs import sha256_file

    sha = sha256_file(REPO_ROOT / "config/matching_v3_selection_record.json")
    if sha != SELECTION_RECORD_SHA256:
        raise SystemExit("the selection record differs from R06; stop")
    return sha


def p7a_batches(args) -> dict:
    """Test pool batches for Judge A (as validation). Verifies the selection record first and records it and the
    decision log's SHA-256 (with R07) in the plan, so the plan shows both preceded every test label."""
    from app.ml.training.matching_experiment.runs import sha256_file

    if "| R07 |" not in (REPO_ROOT / DECISIONS_FILE).read_text():
        raise SystemExit("R07 must be recorded before any test label")
    extra = {"selection_record_sha256": _check_selection_record(),
             "decisions_sha256_at_plan": sha256_file(REPO_ROOT / DECISIONS_FILE)}
    return _label_batches("test", extra) | extra


def p7a_judge(args) -> dict:
    return _store_judge("test", args.pass_name, args.batch, args.part, args.file)


def p7a_merge(args) -> dict:
    """Merge Judge A's test answers and measure drift on the repeats. Counts and drift only: no metric, no
    distribution."""
    from app.ml.training.matching_v3 import p3b

    _check_selection_record()
    merged, rep, sha = _merge_first("test")
    result = {"labels_sha256": sha, "pairs": len(merged), "repeats": len(rep),
              "drift_repeats": p3b.drift(p3b.by_key(merged), p3b.by_key(rep))}
    (REPO_ROOT / TEST_DIR / "test_label_result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def p7a_chatgpt_export(args) -> dict:
    _check_selection_record()
    return _chatgpt_export("test")


def p7a_chatgpt_import(args) -> dict:
    """Import one test batch of Judge B (same checks as validation)."""
    return _chatgpt_split_import("test", args)


# ---- P7-B: the one-time test evaluation (R07) ----------------------------------------------------------------------
P45_RUN = ".local/evidence/matching_v3/runs/p45_20261202T051233Z_a2203134"  # R06


def _test_labels() -> tuple[dict, dict, dict]:
    """(labels by judge {(campaign, creator): ratings}, hashes, test campaigns {id: sample row}): Judge A's merged test
    labels (SHA-256 as R08) and the 14 Judge B imports; every key a test pool pair, both judges covering the pool."""
    plan = _plan("test")
    sample = {c["campaign_id"]: c for c in json.loads(
        (REPO_ROOT / P0_SAMPLE / "sample_split.json").read_text())["campaigns"]}
    if any(sample[v["campaign_id"]]["split"] != "test" for v in plan["pairs"].values()):
        raise SystemExit("a labelled pair is not on a test campaign")
    a_files = list((REPO_ROOT / TEST_DIR).glob("judgeA_test_merged_*.json"))
    if len(a_files) != 1:
        raise SystemExit("expected one Judge A test label file")
    a_sha = _file_sha(a_files[0])
    if a_sha != json.loads((REPO_ROOT / TEST_DIR / "test_label_result.json").read_text())["labels_sha256"]:
        raise SystemExit("Judge A's test labels differ from R08")
    judge = {"A": {it["pair_key"]: it for it in json.loads(a_files[0].read_text())}, "B": {}}
    b_sha, models = {}, set()
    for batch in sorted(_chatgpt_batches("test")):
        rec, items = _latest_import(batch, TEST_DIR)
        b_sha[batch] = rec["merged_sha256"]
        models.add(rec["model"])
        judge["B"].update({it["pair_key"]: it for it in items})
    for j, items in judge.items():
        if set(items) != set(plan["pairs"]):
            raise SystemExit(f"Judge {j}: labels do not cover the test pool exactly")
    pair = {k: (v["campaign_id"], v["creator_pid"]) for k, v in plan["pairs"].items()}
    labels = {j: {pair[k]: it for k, it in items.items()} for j, items in judge.items()}
    hashes = {"judge_a_labels_sha256": a_sha, "judge_b_batches_merged_sha256": b_sha,
              "judge_b_model": sorted(models)}
    test = {cid: row for cid, row in sample.items() if row["split"] == "test"}
    return labels, hashes, test


def _p7_compute(labels: dict, campaigns: dict) -> dict:
    """Every P7 number for the given labels and campaigns (split-agnostic, so it can be checked on validation
    against P4+P5 first): kappa, distributions, the R06 tables for B0, CF2, HY, CF1 and CF2−NP (both conditions,
    both judges, overall / by gold flag / by objective), CF2−NP vs CF2, the rules of CF2 (and the descriptive arms)."""
    import pyarrow.parquet as pq

    from app.ml.training.matching_v3 import p3b
    from app.ml.training.matching_v3 import p7 as pt
    from app.ml.training.matching_v3 import p45 as ev

    keys = sorted(labels["A"])
    kappa = {q: p3b.agreement([labels["A"][k][q] for k in keys], [labels["B"][k][q] for k in keys])
             for q in p3b.QUESTIONS}
    p2_run = REPO_ROOT / P2_RUN
    ranked = [r for r in pq.read_table(p2_run / "ranked_lists.parquet").to_pylist() if r["campaign_id"] in campaigns]
    ca_rows = [r for r in pq.read_table(p2_run / "pairs_ca.parquet").to_pylist() if r["campaign_id"] in campaigns]
    objective = {r["campaign_id"]: r["objective"] for r in ca_rows}
    rows: dict[tuple[str, str], dict[str, list]] = {}
    for r in sorted(ranked, key=lambda r: r["rank"]):
        rows.setdefault((r["arm"], r["condition"]), {}).setdefault(r["campaign_id"], []).append(r)
    orders = {ac: {cid: [r["creator_pid"] for r in rs] for cid, rs in by.items()} for ac, by in rows.items()
              if ac[0] in pt.ARMS}

    # CF2−NP (R07): same rows as CF2, CA of creators without posts -> the campaign pool's minimum CA with posts
    ca = {(r["campaign_id"], r["creator_pid"]): r for r in ca_rows}
    replaced = pt.np_ca(ca_rows)
    np_stats = {"pairs_replaced": sum(len(v) for v in replaced.values()),
                "campaigns_with_replacements": sum(bool(v) for v in replaced.values())}
    for cond in ev.CONDITIONS:
        cf2 = rows[("CF2", cond)]
        orders[("CF2-NP", cond)] = {}
        for cid, rs in cf2.items():
            derived = {r["creator_pid"]: ca[(cid, r["creator_pid"])]["ca"] for r in rs}
            if pt.np_order(rs, derived, {}) != orders[("CF2", cond)][cid]:
                raise SystemExit("re-scoring CF2 does not reproduce its ranked list")
            orders[("CF2-NP", cond)][cid] = pt.np_order(rs, derived, replaced.get(cid, {}))
        top = [sum(p in replaced.get(cid, {}) for p in o[:ev.K]) for cid, o in orders[("CF2", cond)].items()]
        np_stats[f"cf2_top10_no_post_slots_{cond}"] = sum(top)
        np_stats[f"cf2np_top10_no_post_slots_{cond}"] = sum(
            sum(p in replaced.get(cid, {}) for p in o[:ev.K]) for cid, o in orders[("CF2-NP", cond)].items())
    if set(orders) != {(a, cnd) for a in pt.ARMS for cnd in ev.CONDITIONS}:
        raise SystemExit("ranked lists do not hold every P7 arm in both conditions")
    per = {j: {ac: ev.per_campaign(o, labels[j]) for ac, o in orders.items()} for j in ev.JUDGES}
    sources = {"gold": sorted(cid for cid, r in campaigns.items() if r["gold"]),
               "non_gold": sorted(cid for cid, r in campaigns.items() if not r["gold"])}
    objectives = {o: sorted(cid for cid in campaigns if objective[cid] == o) for o in sorted(set(objective.values()))}

    def table(j: str, arm: str, cond: str, campaigns_=None, base: str = "B0") -> dict:
        p, b = per[j][(arm, cond)], per[j][(base, cond)]
        return {q: {m: {"value": ev.summary(p, q, m, campaigns_),
                        **({f"vs_{base.lower()}": ev.diff(b, p, q, m, campaigns_)} if arm != base else {})}
                    for m in ev.METRICS} for q in p3b.QUESTIONS}

    def every(arm: str, base: str = "B0") -> dict:
        return {j: {cnd: {"all": table(j, arm, cnd, None, base),
                          **{f"source:{s}": table(j, arm, cnd, cs, base) for s, cs in sources.items()},
                          **{f"objective:{o}": table(j, arm, cnd, cs, base) for o, cs in objectives.items()}}
                    for cnd in ev.CONDITIONS} for j in ev.JUDGES}

    results = {arm: every(arm) for arm in pt.ARMS}
    results["CF2-NP_vs_CF2"] = every("CF2-NP", "CF2")
    rules = {a: ev.arm_rules(per, a, sources) for a in pt.ARMS if a != "B0"}
    verdict = {j: pt.verdict(rules[pt.CONFIRMATORY]["judges"][j]) for j in ev.JUDGES}
    return {"pairs": len(keys), "campaigns": len(campaigns),
            "sources": {s: len(cs) for s, cs in sources.items()},
            "objectives": {o: len(cs) for o, cs in objectives.items()},
            "kappa_a_vs_b": kappa,
            "distributions": {j: p3b.distributions(dict(labels[j])) for j in ev.JUDGES},
            "results": results, "rules": rules, "cf2_np": np_stats,
            "verdict": {"replicated_judge_a": verdict["A"], "rules_1_2_judge_b": verdict["B"],
                        "definition": "rules 1 and 2 on test for Judge A (spec section 10), CF2 vs B0, normal"},
            "constants": {"k": ev.K, "p_k": ev.P_K, "top": ev.TOP, "positive": ev.POSITIVE,
                          "resamples": ev.RESAMPLES, "seed": ev.SEED, "source_drop": ev.SOURCE_DROP}}


P2_DB_RUN = ".local/evidence/matching_v3/runs/p2_db_20261201T184945Z_a2203134"  # R02


def p8_dimensions(args) -> dict:
    """P8 (descriptive, VALIDATION only): which terms matter in CF2. Drop-one variants of every CA component and of
    category_fit and RQ (NDCG@10 change vs CF2 for both judges, top-10 overlap with CF2), and each term's share of
    the within-campaign variance of Sb, with B0's for comparison. Normal (warm) condition. Files only."""
    import math

    import pyarrow.parquet as pq

    from app.core.matching.config import load_matching_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v3 import arms, p3b
    from app.ml.training.matching_v3 import p8 as pe
    from app.ml.training.matching_v3 import p45 as ev

    labels, hashes, val = _validation_labels()
    if any(r["split"] != "validation" for r in val.values()):
        raise SystemExit("validation campaigns only")
    p2_run, db_run = REPO_ROOT / P2_RUN, REPO_ROOT / P2_DB_RUN
    ranked = [r for r in pq.read_table(p2_run / "ranked_lists.parquet").to_pylist()
              if r["campaign_id"] in val and r["condition"] == "warm" and r["arm"] in ("B0", "CF2")]
    ca = {(r["campaign_id"], r["creator_pid"]): r for r in pq.read_table(p2_run / "pairs_ca.parquet").to_pylist()
          if r["campaign_id"] in val}
    feats = {(r["campaign_id"], r["creator_pid"]): r for r in pq.read_table(db_run / "features_warm.parquet").to_pylist()
             if r["campaign_id"] in val}
    weights = arms.production_weights(load_matching_config("scoring-v2"))
    rows: dict[str, dict[str, list]] = {"B0": {}, "CF2": {}}
    for r in sorted(ranked, key=lambda r: r["rank"]):
        rows[r["arm"]].setdefault(r["campaign_id"], []).append(r)

    joined: dict[str, list[dict]] = {}
    for cid, rs in rows["CF2"].items():
        out = []
        for r in rs:
            key = (cid, r["creator_pid"])
            f = feats[key]
            row = {**{f"c_{k}": ca[key][f"c_{k}"] for k in pe.COMPONENTS}, "creator_pid": r["creator_pid"],
                   "category_fit": f["category_fit__value"], "rq": arms.mean_of(f, arms.RQ),
                   "sc": r["sc"], "gate_pass": r["gate_pass"]}
            if abs(pe.variant_sb(row, None) - r["sb"]) > 1e-9:
                raise SystemExit("re-scoring CF2's Sb does not reproduce P2")
            out.append(row)
        if pe.order(out, None) != [r["creator_pid"] for r in rs]:
            raise SystemExit("re-ranking CF2 does not reproduce its P2 list")
        joined[cid] = out
    for cid, rs in rows["B0"].items():
        for r in rs:
            f = feats[(cid, r["creator_pid"])]
            if abs(math.fsum(pe.b0_terms(f, weights["brand"][f["objective"]]).values()) - r["sb"]) > 1e-9:
                raise SystemExit("B0's brand terms do not add up to P2's Sb")

    orders = {"CF2": {cid: [r["creator_pid"] for r in rs] for cid, rs in joined.items()}}
    for v in pe.VARIANTS:
        orders[v] = {cid: pe.order(rs, v) for cid, rs in joined.items()}
    per = {j: {v: ev.per_campaign(o, labels[j]) for v, o in orders.items()} for j in ev.JUDGES}
    drop = {}
    for v in pe.VARIANTS:
        ov = [ev.overlap(orders["CF2"][c], orders[v][c]) for c in joined]
        drop[v] = {"ndcg10_vs_cf2": {j: {q: ev.diff(per[j]["CF2"], per[j][v], q, "ndcg10") for q in p3b.QUESTIONS}
                                     for j in ev.JUDGES},
                   "top10_shared_with_cf2": round(math.fsum(o["shared"] for o in ov) / len(ov), 2),
                   "top10_jaccard_with_cf2": round(math.fsum(o["jaccard"] for o in ov) / len(ov), 3),
                   "top10_labelled_share": round(sum((c, p) in labels["A"] for c in joined
                                                     for p in orders[v][c][:ev.K]) / (ev.K * len(joined)), 3)}
    shares_cf2 = pe.mean_shares([pe.variance_shares([pe.cf2_terms(r) for r in rs]) for rs in joined.values()])
    b0_by_obj: dict[str, list] = {}
    for cid, rs in rows["B0"].items():
        terms = []
        for r in rs:
            f = feats[(cid, r["creator_pid"])]
            terms.append(pe.b0_terms(f, weights["brand"][f["objective"]]))
        b0_by_obj.setdefault(ca[(cid, rs[0]["creator_pid"])]["objective"], []).append(pe.variance_shares(terms))
    objectives_b0 = sorted({feats[(cid, rs[0]["creator_pid"])]["objective"] for cid, rs in rows["B0"].items()})
    result = {"split": "validation", "condition": "warm", "campaigns": len(joined), "labels": hashes,
              "cf2_weights": {"brand": arms.CF2_BRAND, "ca_components": dict(pe.WEIGHTS)},
              "b0_brand_weights": {o: weights["brand"][o] for o in objectives_b0},
              "drop_one": drop,
              "variance_share_cf2": shares_cf2,
              "variance_share_b0": {o: pe.mean_shares(s) for o, s in sorted(b0_by_obj.items())},
              "variance_share_b0_all": pe.mean_shares([s for v in b0_by_obj.values() for s in v])}
    with start_run(REPO_ROOT / _config().evidence_dir / "runs", "p8_dimensions", _config(),
                   inputs=[p2_run / "ranked_lists.parquet", p2_run / "pairs_ca.parquet",
                           db_run / "features_warm.parquet"]) as run:
        folder = run.folder
        (folder / "p8_dimensions.json").write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
        files = [folder / "p8_dimensions.json"]
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"campaigns": len(joined)}
        run.outputs = files
    return {"run": folder.name}


P7B_RUN = ".local/evidence/matching_v3/runs/p7b_20261202T132450Z_a2203134"  # R09
P8_DIM_RUN = ".local/evidence/matching_v3/runs/p8_dimensions_20261202T133407Z_a2203134"  # R10
SNAPSHOT_FILE = "docs/ml/matching-v3/monastery_matching_snapshot_v3.json"
DEVIATIONS_V3 = [
    {"id": "R01", "what": "3 gold campaigns replaced by the spec's own rules (2 without a declared category, 1 with a "
                          "pool < 15): 47 gold, not 50; test gold 27, not 30"},
    {"id": "R03", "what": "pre-registration amendment before any label: best_post = mean of the top-3 post cosines "
                          "(the spec's 'max' contradicted its own v2 S8 recipe); CF1-NC added as descriptive"},
    {"id": "R04", "what": "two judge passes (content_fit on reduced cards in its own session), owner's choice"},
    {"id": "R06", "what": "rule 3 'source' = the campaign's gold flag (v2's label sets do not exist for v3), owner's "
                          "choice before validation results"},
    {"id": "R07", "what": "descriptive test comparisons declared before test labels: HY, CF2-NP (new), CF1"},
    {"id": "R05", "what": "human mini set not given; no human comparison"},
]


def p8_snapshot(args) -> dict:
    """Write monastery_matching_snapshot_v3.json (aggregates only; v2's shape plus content_fit) from the decision log
    and the private result files of P2, P4+P5, P7 and P8."""
    import re
    import subprocess
    from datetime import UTC, datetime

    from app.ml.training.matching_experiment.runs import sha256_file

    def brief(d: dict) -> dict:
        return {"mean": None if d.get("mean") is None else round(d["mean"], 4),
                "ci95": [None if x is None else round(x, 4) for x in d.get("ci95", [None, None])], "n": d.get("n")}

    val = json.loads((REPO_ROOT / P45_RUN / "p45_result.json").read_text())
    test = json.loads((REPO_ROOT / P7B_RUN / "p7b_result.json").read_text())
    dim = json.loads((REPO_ROOT / P8_DIM_RUN / "p8_dimensions.json").read_text())
    questions = ("content_fit", "brand_overall", "creator_accept")
    metrics = ("ndcg10", "p5", "top3", "best_rank")

    def table(t: dict, gain_key: str) -> dict:
        return {q: {m: {"value": brief(t[q][m]["value"]), **({"gain": brief(t[q][m][gain_key])}
                                                              if gain_key in t[q][m] else {})}
                    for m in metrics} for q in questions}

    val_main = {j: {a: {c: table(val["main"][j][a][c], "vs_b0") for c in ("warm", "cold")} for a in val["main"][j]}
                for j in ("A", "B")}
    val_groups = {j: {a: {c: {**{f"source:{s}": table(val["by_source"][j][a][c][s], "vs_b0")
                                 for s in val["by_source"][j][a][c]},
                              **{f"objective:{o}": table(val["by_objective"][j][a][c][o], "vs_b0")
                                 for o in val["by_objective"][j][a][c]}}
                          for c in ("warm", "cold")} for a in ("CF1", "CF2", "HY")} for j in ("A", "B")}
    test_res = {arm: {j: {c: {part: table(t, "vs_cf2" if arm == "CF2-NP_vs_CF2" else "vs_b0")
                              for part, t in test["results"][arm][j][c].items()} for c in ("warm", "cold")}
                      for j in ("A", "B")} for arm in test["results"]}

    def rules_brief(rules: dict) -> dict:
        return {a: {"passed": r["passed"], "rule4": r["rule4"], "rule5": r["rule5"],
                    "judges": {j: {k: v[k] for k in ("rule1", "rule2", "rule3", "rule5")}
                               | {"significant_source_drops": sorted(k for k, x in v["per_source"].items()
                                                                     if x["significant_drop"])}
                               for j, v in r["judges"].items()}} for a, r in rules.items()}

    def kappa(k: dict) -> dict:
        return {q: {"quadratic_kappa": round(v["quadratic_kappa"], 4), "ci95": [round(x, 4) for x in v["kappa_ci95"]],
                    "exact": round(v["exact"], 4), "within_1": round(v["within_1"], 4)} for q, v in k.items()}

    log = (REPO_ROOT / DECISIONS_FILE).read_text()
    decisions = [{"id": m.group(1), "date": m.group(2), "decision": m.group(3).strip()}
                 for m in re.finditer(r"^\| (R\d\d) \| (\d{4}-\d\d-\d\d) \| (.*) \|$", log, re.M)]

    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()

    side = test["cf2_validation_vs_test_ndcg10_gain"]
    doc = {
        "name": "monastery_matching_snapshot_v3", "schema": "monastery_matching_snapshot/3", "phase": 8,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "notes": ["Aggregates only: no ids, names, handles, captions or brief text.",
                  "All labels are AI judges (A = claude-opus-5-5, B = ChatGPT 'chatgpt sol 6.2 astra'); no humans.",
                  "NDCG@10 gain = arm - B0 (paired bootstrap over campaigns, 2,000 resamples, seed 20261202).",
                  "Condition 'warm' = normal, 'cold' = creator's declared categories blanked.",
                  "v3 adds a third question, content_fit (rated on reduced cards), to v2's brand / creator views."],
        "meta": {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "--short", "HEAD"),
                 "record_commit": "6ea9d75", "test_results_commit": "9a03da1",
                 "spec_sha256": _config().spec_sha256,
                 "preregistration_sha256": sha256_file(REPO_ROOT / PREREG_FILE),
                 "runs": {"p2": Path(P2_RUN).name, "p45": Path(P45_RUN).name, "p7b": Path(P7B_RUN).name,
                          "p8_dimensions": Path(P8_DIM_RUN).name},
                 "test_run_date": "2026-12-02", "record_sha256": SELECTION_RECORD_SHA256,
                 "p7b_result_sha256": sha256_file(REPO_ROOT / P7B_RUN / "p7b_result.json")},
        "selection": {"selected": {"arm": "CF2", "configuration": {"brand": {"CA": 0.75, "category_fit": 0.15,
                                                                             "RQ": 0.10},
                                                                   "creator": {"DA": 0.45, "AFF": 0.35,
                                                                               "OTHER": 0.20}},
                                   "decided_by": "P4+P5 rules 1-5, largest Judge A content_fit gain (R06)",
                                   "judge_a_content_fit_gain": val["selection"]["judge_a_content_fit_gain"]},
                      "replicated_on_test": test["verdict"]["replicated_judge_a"],
                      "judge_b_rules_1_2_on_test": test["verdict"]["rules_1_2_judge_b"],
                      "rule3_on_test": {a: {j: r["judges"][j]["rule3"] for j in ("A", "B")}
                                        for a, r in test["rules"].items()},
                      "deployment_candidate": {"arm": "HY + no-posts fix", "objectives_first": ["AWARENESS"],
                                               "evidence": "HY passes rules 1-5 on validation and test with both "
                                                           "judges (descriptive on test); no-posts fix from CF2-NP "
                                                           "(descriptive); the combination was never scored"}},
        "baselines": {"b0_parity_r01": {"exact": True, "mutual_ndcg5_v2_validation": 0.7299},
                      "b0_validation_ndcg10": {j: {c: {q: brief(val["main"][j]["B0"][c][q]["ndcg10"]["value"])
                                                       for q in questions} for c in ("warm", "cold")}
                                               for j in ("A", "B")},
                      "b0_test_ndcg10": {j: {c: {q: brief(test["results"]["B0"][j][c]["all"][q]["ndcg10"]["value"])
                                                 for q in questions} for c in ("warm", "cold")} for j in ("A", "B")}},
        "questions": {
            "RQ1_CF1_vs_B0": {"validation": {j: val_main[j]["CF1"] for j in ("A", "B")}},
            "RQ2_CF1_minus_CF1FI": {j: {c: {q: brief(val["rq2_cf1_minus_cf1fi"][j][c][q]["ndcg10"]) for q in questions}
                                        for c in ("warm", "cold")} for j in ("A", "B")},
            "RQ3_CF2_minus_CF1": {j: {c: {q: brief(val["rq3_cf2_minus_cf1"][j][c][q]["ndcg10"])
                                          for q in val["rq3_cf2_minus_cf1"][j][c]} for c in ("warm", "cold")}
                                  for j in ("A", "B")},
            "RQ4_cold_vs_normal": {j: {q: {k: brief(v) for k, v in val["rq4"][j][q].items()} for q in questions}
                                   for j in ("A", "B")},
            "RQ8_kappa": {"check_set": {"content_fit": {"quadratic_kappa": 0.861, "ci95": [0.804, 0.904]},
                                        "brand_overall": {"quadratic_kappa": 0.716, "ci95": [0.618, 0.790]},
                                        "creator_accept": {"quadratic_kappa": 0.876, "ci95": [0.825, 0.915]}},
                          "validation": kappa(val["kappa_a_vs_b_validation"]), "test": kappa(test["kappa_a_vs_b"])},
            "commercial_CF1_minus_CF1NC": {j: {c: {q: brief(val["commercial_cf1_minus_cf1nc"][j][c][q]["ndcg10"])
                                                   for q in questions} for c in ("warm", "cold")}
                                           for j in ("A", "B")},
            "gold_check": {k: v for k, v in val["gold_check"].items() if k != "ndcg10_gold_minus_derived"}
            | {"ndcg10_gold_minus_derived": {j: {q: brief(val["gold_check"]["ndcg10_gold_minus_derived"][j][q])
                                                 for q in questions} for j in ("A", "B")}},
            "dimensions_validation": {"drop_one": {v: {"ndcg10_vs_cf2": {j: {q: brief(d["ndcg10_vs_cf2"][j][q])
                                                                             for q in questions} for j in ("A", "B")},
                                                       "top10_shared_with_cf2": d["top10_shared_with_cf2"],
                                                       "top10_labelled_share": d["top10_labelled_share"]}
                                                   for v, d in dim["drop_one"].items()},
                                      "variance_share_cf2": dim["variance_share_cf2"],
                                      "variance_share_b0": dim["variance_share_b0"],
                                      "b0_brand_weights": dim["b0_brand_weights"]}},
        "gates": {"gate_1": {"rule": ">= 1 declared category and >= 1 derived subcategory", "sampled_pass": 100,
                             "all_529_fail": 29},
                  "gate_2": {"rule": "sub and best_post coverage >= 0.80", "sub": 0.979, "best_post": 0.979,
                             "passed": True},
                  "gate_3": {"rule": "content_fit kappa A vs B >= 0.6 on the check set", "kappa": 0.861,
                             "passed": True},
                  "budget_blindness": {"mean_abs_change": 0.10, "threshold": 0.2, "passed": True}},
        "judge_labels": {"pairs": {"check_set": 100, "validation": val["pairs"], "test": test["pairs"]},
                         "campaigns": {"validation": val["campaigns"], "test": test["campaigns"]},
                         "sources": {"validation": val["sources"], "test": test["sources"]},
                         "objectives": {"validation": val["objectives"], "test": test["objectives"]},
                         "drift": {"validation": {"repeats": 46, "kappa": {"content_fit": 0.964,
                                                                           "brand_overall": 0.906,
                                                                           "creator_accept": 0.889}},
                                   "test": {"repeats": 69, "kappa": {"content_fit": 0.909, "brand_overall": 0.887,
                                                                     "creator_accept": 0.912}}},
                         "distribution": {"validation": val["distributions"], "test": test["distributions"]}},
        "coverage_p2": {"pool_pairs": 46428, "sub": 0.979, "best_post": 0.979, "commercial": 0.979, "format": 0.807,
                        "intent": 0.807, "tags": 0.461, "none_present": 0.021,
                        "ca": {"median": 0.194, "p10": 0.059, "p90": 0.400, "share_ge_0_5": 0.050}},
        "validation": {"main": val_main, "groups": val_groups, "rules": rules_brief(val["rules"])},
        "phase7_test": {"model_b": test["labels"]["judge_b_model"], "pairs": test["pairs"],
                        "results": test_res, "rules": rules_brief(test["rules"]), "cf2_np": test["cf2_np"],
                        "verdict": test["verdict"],
                        "cf2_validation_vs_test_ndcg10_gain": {j: {c: {q: {k: brief(v) for k, v in x.items()}
                                                                       for q, x in side[j][c].items()}
                                                                   for c in side[j]} for j in side}},
        "decisions": decisions,
        "deviations": DEVIATIONS_V3,
    }
    path = REPO_ROOT / SNAPSHOT_FILE
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    return {"file": SNAPSHOT_FILE, "sha256": sha256_file(path), "decisions": len(decisions)}


def p7b_evaluate(args) -> dict:
    """P7 once (R07): verify the selection record and the labels, compute every pre-declared test result, and write
    one run. Refuses if a p7b run already exists. Files only."""
    from app.ml.training.matching_experiment.runs import sha256_file, start_run

    _check_selection_record()
    runs = REPO_ROOT / _config().evidence_dir / "runs"
    if list(runs.glob("p7b_*")):
        raise SystemExit("P7 has already run; it runs once")
    labels, hashes, test = _test_labels()
    res = _p7_compute(labels, test)
    val = json.loads((REPO_ROOT / P45_RUN / "p45_result.json").read_text())
    side = {j: {cnd: {q: {"validation": val["main"][j]["CF2"][cnd][q]["ndcg10"]["vs_b0"],
                          "test": res["results"]["CF2"][j][cnd]["all"][q]["ndcg10"]["vs_b0"]}
                      for q in val["main"][j]["CF2"][cnd]} for cnd in ("warm", "cold")} for j in ("A", "B")}
    p2_run = REPO_ROOT / P2_RUN
    with start_run(runs, "p7b", _config(),
                   inputs=[p2_run / "ranked_lists.parquet", p2_run / "pairs_ca.parquet",
                           REPO_ROOT / TEST_DIR / "test_plan.json"]) as run:
        folder = run.folder
        result = {"labels": hashes, "selection_record_sha256": SELECTION_RECORD_SHA256,
                  "decisions_sha256_at_run": sha256_file(REPO_ROOT / DECISIONS_FILE),
                  "p45_result_sha256": sha256_file(REPO_ROOT / P45_RUN / "p45_result.json"),
                  **res, "cf2_validation_vs_test_ndcg10_gain": side}
        (folder / "p7b_result.json").write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
        files = [folder / "p7b_result.json"]
        (folder / "manifest.json").write_text(json.dumps({"kind": "matching_v3_p7b", "inputs": {
            "ranked_lists.parquet": sha256_file(p2_run / "ranked_lists.parquet"),
            "pairs_ca.parquet": sha256_file(p2_run / "pairs_ca.parquet"),
            "test_plan.json": sha256_file(REPO_ROOT / TEST_DIR / "test_plan.json"), **hashes},
            "files": [f.name for f in files]}, indent=2) + "\n")
        files.append(folder / "manifest.json")
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"replicated_judge_a": res["verdict"]["replicated_judge_a"]}
        run.outputs = files
    return {"run": folder.name, "verdict": res["verdict"]}


SELECTION_RECORD = "config/matching_v3_selection_record.json"


def _validation_labels() -> tuple[dict, dict, dict]:
    """(labels by judge {(campaign, creator): ratings}, hashes, validation campaigns {id: sample row}). Validation
    pairs only: every key must be a validation pool pair; no test label exists or is read."""
    plan = _val_plan()
    sample = {c["campaign_id"]: c for c in json.loads(
        (REPO_ROOT / P0_SAMPLE / "sample_split.json").read_text())["campaigns"]}
    if any(sample[v["campaign_id"]]["split"] != "validation" for v in plan["pairs"].values()):
        raise SystemExit("a labelled pair is not on a validation campaign")
    a_files = list((REPO_ROOT / VAL_DIR).glob("judgeA_validation_merged_*.json"))
    if len(a_files) != 1:
        raise SystemExit("expected one Judge A validation label file")
    a_sha = _file_sha(a_files[0])
    if a_sha != json.loads((REPO_ROOT / VAL_DIR / "val_result.json").read_text())["labels_sha256"]:
        raise SystemExit("Judge A's validation labels differ from R05")
    judge = {"A": {it["pair_key"]: it for it in json.loads(a_files[0].read_text())}, "B": {}}
    b_sha = {}
    for batch in sorted(_chatgpt_val_batches()):
        rec, items = _latest_import(batch, VAL_DIR)
        b_sha[batch] = rec["merged_sha256"]
        judge["B"].update({it["pair_key"]: it for it in items})
    for j, items in judge.items():
        if set(items) != set(plan["pairs"]):
            raise SystemExit(f"Judge {j}: labels do not cover the validation pool exactly")
    pair = {k: (v["campaign_id"], v["creator_pid"]) for k, v in plan["pairs"].items()}
    labels = {j: {pair[k]: it for k, it in items.items()} for j, items in judge.items()}
    hashes = {"judge_a_labels_sha256": a_sha, "judge_b_batches_merged_sha256": b_sha,
              "judge_b_model": "chatgpt sol 6.2 astra"}
    val = {cid: row for cid, row in sample.items() if row["split"] == "validation"}
    return labels, hashes, val


def p45_evaluate(args) -> dict:
    """P4 + P5 on validation: every arm in both conditions with both judges, the selection rule, RQ2-RQ4, the
    commercial ablation, the gold check and worked-example candidates. Files only."""
    import pyarrow.parquet as pq

    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v3 import arms, p3b
    from app.ml.training.matching_v3 import p45 as ev

    c = _config()
    labels, hashes, val = _validation_labels()
    keys = sorted(labels["A"])
    kappa = {q: p3b.agreement([labels["A"][k][q] for k in keys], [labels["B"][k][q] for k in keys])
             for q in p3b.QUESTIONS}

    p2_run = REPO_ROOT / P2_RUN
    ranked = [r for r in pq.read_table(p2_run / "ranked_lists.parquet").to_pylist() if r["campaign_id"] in val]
    ca_rows = [r for r in pq.read_table(p2_run / "pairs_ca.parquet").to_pylist() if r["campaign_id"] in val]
    objective = {r["campaign_id"]: r["objective"] for r in ca_rows}
    rows: dict[tuple[str, str], dict[str, list]] = {}
    for r in sorted(ranked, key=lambda r: r["rank"]):
        rows.setdefault((r["arm"], r["condition"]), {}).setdefault(r["campaign_id"], []).append(r)
    orders = {ac: {cid: [r["creator_pid"] for r in rs] for cid, rs in by.items()} for ac, by in rows.items()}
    if set(orders) != {(a, cnd) for a in ev.ARMS for cnd in ev.CONDITIONS}:
        raise SystemExit("ranked lists do not hold every arm in both conditions")
    per = {j: {ac: ev.per_campaign(o, labels[j]) for ac, o in orders.items()} for j in ev.JUDGES}

    sources = {"gold": sorted(cid for cid, r in val.items() if r["gold"]),
               "non_gold": sorted(cid for cid, r in val.items() if not r["gold"])}
    objectives = {o: sorted(cid for cid in val if objective[cid] == o) for o in sorted(set(objective.values()))}

    def table(j: str, arm: str, cond: str, campaigns=None) -> dict:
        p, b = per[j][(arm, cond)], per[j][("B0", cond)]
        return {q: {m: {"value": ev.summary(p, q, m, campaigns),
                        **({"vs_b0": ev.diff(b, p, q, m, campaigns)} if arm != "B0" else {})}
                    for m in ev.METRICS} for q in p3b.QUESTIONS}

    main = {j: {a: {cnd: table(j, a, cnd) for cnd in ev.CONDITIONS} for a in ev.ARMS} for j in ev.JUDGES}
    by_source = {j: {a: {cnd: {s: table(j, a, cnd, cs) for s, cs in sources.items()} for cnd in ev.CONDITIONS}
                     for a in ev.ARMS} for j in ev.JUDGES}
    by_objective = {j: {a: {cnd: {o: table(j, a, cnd, cs) for o, cs in objectives.items()} for cnd in ev.CONDITIONS}
                        for a in ev.ARMS} for j in ev.JUDGES}
    rules = {a: ev.arm_rules(per, a, sources) for a in ev.ARMS if a != "B0"}
    selection = ev.select(rules)

    def versus(a: str, b: str, qs=p3b.QUESTIONS) -> dict:  # a - b
        return {j: {cnd: {q: {m: ev.diff(per[j][(b, cnd)], per[j][(a, cnd)], q, m) for m in ev.METRICS}
                          for q in qs} for cnd in ev.CONDITIONS} for j in ev.JUDGES}

    rq4 = {j: {q: {"normal_gain": main[j]["CF1"]["warm"][q]["ndcg10"]["vs_b0"],
                   "cold_gain": main[j]["CF1"]["cold"][q]["ndcg10"]["vs_b0"],
                   "cold_minus_normal": ev.gain_of_gains(per[j], "CF1", "B0", q)} for q in p3b.QUESTIONS}
           for j in ev.JUDGES}

    # gold check: CF1 with gold CA vs derived CA on the gold validation campaigns (normal condition)
    ca = {(r["campaign_id"], r["creator_pid"]): r for r in ca_rows}
    cf1 = rows[("CF1", "warm")]
    gold_orders, overlaps = {}, {}
    for cid in sources["gold"]:
        derived = {r["creator_pid"]: ca[(cid, r["creator_pid"])]["ca"] for r in cf1[cid]}
        gold = {r["creator_pid"]: ca[(cid, r["creator_pid"])]["ca_gold"] for r in cf1[cid]
                if ca[(cid, r["creator_pid"])]["ca_gold"] is not None}
        if ev.gold_order(cf1[cid], derived, derived, arms.CF1_BRAND["CA"]) != orders[("CF1", "warm")][cid]:
            raise SystemExit("re-scoring CF1 does not reproduce its ranked list")
        gold_orders[cid] = ev.gold_order(cf1[cid], derived, gold, arms.CF1_BRAND["CA"])
        pool = [p for p in orders[("CF1", "warm")][cid] if (cid, p) in labels["A"]]
        gpool = [p for p in gold_orders[cid] if (cid, p) in labels["A"]]
        overlaps[cid] = {"full_list": ev.overlap(orders[("CF1", "warm")][cid], gold_orders[cid]),
                         "labelled_pool": ev.overlap(pool, gpool)}
    gper = {j: ev.per_campaign(gold_orders, labels[j]) for j in ev.JUDGES}
    dper = {j: {cid: v for cid, v in per[j][("CF1", "warm")].items() if cid in gold_orders} for j in ev.JUDGES}
    gold_check = {
        "campaigns": len(gold_orders),
        "gold_ca_missing_pairs": sum(ca[(cid, r["creator_pid"])]["ca_gold"] is None
                                     for cid in gold_orders for r in cf1[cid]),
        "ndcg10_gold_minus_derived": {j: {q: ev.diff(dper[j], gper[j], q, "ndcg10") for q in p3b.QUESTIONS}
                                      for j in ev.JUDGES},
        "top10_overlap": {f"{w}_{m}": round(sum(o[w][m] for o in overlaps.values()) / len(overlaps), 3)
                          for w in ("full_list", "labelled_pool") for m in ("shared", "jaccard")},
        "top10_identical_full_list": sum(o["full_list"]["shared"] == 10 for o in overlaps.values())}

    # worked-example candidates (private): CF1 vs B0 rank moves within the labelled pool, normal condition
    moves = ev.rank_moves(orders[("B0", "warm")], orders[("CF1", "warm")])
    pools = {cid: [p for p in orders[("CF1", "warm")][cid] if (cid, p) in labels["A"]] for cid in val}
    cand = []
    for (cid, pid), (rb, rc) in moves.items():
        if (cid, pid) not in labels["A"]:
            continue
        la, lb_ = labels["A"][(cid, pid)], labels["B"][(cid, pid)]
        cand.append({"campaign_id": cid, "creator_pid": pid, "b0_rank": rb, "cf1_rank": rc,
                     "cf2_rank": orders[("CF2", "warm")][cid].index(pid) + 1,
                     "objective": objective[cid], "ca": ca[(cid, pid)]["ca"], "da": ca[(cid, pid)]["da"],
                     "A": {q: la[q] for q in p3b.QUESTIONS}, "B": {q: lb_[q] for q in p3b.QUESTIONS},
                     "pool_size": len(pools[cid])})

    with start_run(REPO_ROOT / c.evidence_dir / "runs", "p45", c,
                   inputs=[p2_run / "ranked_lists.parquet", p2_run / "pairs_ca.parquet",
                           REPO_ROOT / VAL_DIR / "val_plan.json"]) as run:
        folder = run.folder
        result = {"labels": hashes, "pairs": len(keys), "campaigns": len(val),
                  "sources": {s: len(cs) for s, cs in sources.items()},
                  "objectives": {o: len(cs) for o, cs in objectives.items()},
                  "kappa_a_vs_b_validation": kappa,
                  "distributions": {j: p3b.distributions({k: v for k, v in labels[j].items()}) for j in ev.JUDGES},
                  "main": main, "by_source": by_source, "by_objective": by_objective,
                  "rules": rules, "selection": selection,
                  "rq2_cf1_minus_cf1fi": versus("CF1", "CF1-FI"),
                  "rq3_cf2_minus_cf1": versus("CF2", "CF1", ("brand_overall", "creator_accept")),
                  "rq4": rq4, "commercial_cf1_minus_cf1nc": versus("CF1", "CF1-NC"),
                  "gold_check": gold_check,
                  "constants": {"k": ev.K, "p_k": ev.P_K, "top": ev.TOP, "positive": ev.POSITIVE,
                                "resamples": ev.RESAMPLES, "seed": ev.SEED, "tie": ev.TIE,
                                "source_drop": ev.SOURCE_DROP}}
        (folder / "p45_result.json").write_text(json.dumps(result, indent=1, sort_keys=True, default=str) + "\n")
        (folder / "example_candidates.json").write_text(json.dumps(cand, indent=1) + "\n")
        files = [folder / "p45_result.json", folder / "example_candidates.json"]
        (folder / "manifest.json").write_text(json.dumps({"kind": "matching_v3_p45", "inputs": {
            "ranked_lists.parquet": sha256_file(p2_run / "ranked_lists.parquet"),
            "pairs_ca.parquet": sha256_file(p2_run / "pairs_ca.parquet"),
            "val_plan.json": sha256_file(REPO_ROOT / VAL_DIR / "val_plan.json"), **hashes},
            "files": [f.name for f in files]}, indent=2) + "\n")
        files.append(folder / "manifest.json")
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {"selection": selection["selected"]}
        run.outputs = files
    return {"run": folder.name, "selection": selection,
            "kappa": {q: {k: kappa[q][k] for k in ("quadratic_kappa", "kappa_ci95", "exact", "within_1")}
                      for q in kappa}}


def p45_select(args) -> dict:
    """Write the selection record (aggregates and hashes only) from a p45 run, before any test label is read."""
    from app.ml.training.matching_experiment.runs import sha256_file

    run = Path(args.run)
    if not run.is_absolute():
        run = REPO_ROOT / run
    for line in (run / "SHA256SUMS").read_text().splitlines():
        sha, name = line.split("  ", 1)
        if sha256_file(run / name) != sha:
            raise SystemExit(f"{name} does not match the run's SHA256SUMS")
    res = json.loads((run / "p45_result.json").read_text())

    def brief(d):
        return {"mean": d["mean"], "ci95": d["ci95"], "n": d["n"]}

    rule_table = {}
    for arm, r in res["rules"].items():
        rule_table[arm] = {
            "descriptive_only": arm in ("CF1-FI", "CF1-NC"),
            **{f"judge_{j}": {
                "rule1": v["rule1"], "rule2": v["rule2"], "rule3": v["rule3"], "rule5": v["rule5"],
                "content_fit_gain": brief(v["gains"]["content_fit"]),
                "brand_overall_gain": brief(v["gains"]["brand_overall"]),
                "creator_accept_gain": brief(v["gains"]["creator_accept"]),
                "cold_content_fit_gain": brief(v["cold_content_fit_gain"]),
                "significant_source_drops": sorted(k for k, x in v["per_source"].items() if x["significant_drop"])}
                for j, v in r["judges"].items()},
            "rule4": r["rule4"], "rule5": r["rule5"], "passed": r["passed"]}
    prereg = REPO_ROOT / PREREG_FILE
    doc = {"kind": "matching_v3_selection_record", "version": 1, "split": "validation",
           "selected": res["selection"]["selected"], "selection": res["selection"], "rules": rule_table,
           "source_definition": "campaign gold flag (gold / non-gold), owner's choice (R06)",
           "labels": res["labels"], "pairs": res["pairs"], "campaigns": res["campaigns"],
           "preregistration": {"file": PREREG_FILE, "sha256": sha256_file(prereg)},
           "spec_sha256": _config().spec_sha256, "p45_run": run.name,
           "p45_result_sha256": sha256_file(run / "p45_result.json"),
           "test_labels_read": False,
           "test_plan": "P7 once: selected arm (or CF1 if B0) vs B0, both conditions, both judges"}
    path = REPO_ROOT / SELECTION_RECORD
    if path.exists():
        raise SystemExit(f"{SELECTION_RECORD} already exists")
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return {"file": SELECTION_RECORD, "sha256": sha256_file(path), "selected": doc["selected"]}


RUBRIC_V3 = [
    'content_fit (content cards only): "Looking only at the creator\'s posts and the brand\'s requirements, how well '
    'does the creator\'s content match what the brand wants?" 1 No match, 2 Weak, 3 Partial, 4 Good, 5 Excellent.',
    'brand_overall (full cards): "Would this brand want to work with this creator for this campaign?" 1 Definitely '
    'not, 2 Unlikely, 3 Maybe, 4 Likely, 5 Definitely.',
    'creator_accept (full cards): "Would this creator likely accept this campaign?" 1 Would refuse, 2 Unlikely, '
    '3 Maybe, 4 Likely, 5 Would jump at it.',
    "Read the whole card and weigh everything it shows, as a person in that role would. No single fact decides a "
    "rating on its own.",
    "Answer each question on its own. Rate only what the card shows; do not guess facts that are not on it.",
    "Use the whole scale. Tick unsure when the card does not give enough to rate with confidence (still rate).",
]
HOW_TO_V3 = [
    "Use Chrome or Firefox, and always open this page from the same file location: the saved marks belong to this "
    "file's place on disk.",
    "Each item is one campaign and one creator. First read the two content cards (top) and give content_fit.",
    "The full cards (with budget, rates, followers and location) then appear below; give brand_overall and "
    "creator_accept from them.",
    "Ratings 1-5 (keys 1-5); the rubric is in the panel below. Unsure and the note are optional.",
    "Press Export at the end of every session and keep the downloaded file.",
]


def p3a_sheet(args) -> dict:
    """The human mini-set page (Rule H) for the 100 check pairs: content cards, then the full cards revealed after
    content_fit; blind, seeded order."""
    from app.ml.training.human_sheets.files import build_folder

    items = [{"ref": k, "blocks": [
        {"label": "Campaign (content card)", "text": c["reduced"]["campaign"]},
        {"label": "Creator (content card)", "text": c["reduced"]["creator"]},
        {"label": "Campaign (full card)", "text": c["full"]["campaign"], "after": "content_fit"},
        {"label": "Creator (full card)", "text": c["full"]["creator"], "after": "content_fit"}]}
        for k, c in _check_cards()]
    scale = [1, 2, 3, 4, 5]
    spec = {"sheet_id": SHEET_ID, "title": "Matching v3 · check set (human mini set)", "seed": f"{SHEET_ID}-order",
            "how_to": HOW_TO_V3, "panels": [{"title": "Rubric", "lines": RUBRIC_V3}], "block_columns": 2,
            "fields": [
                {"name": "content_fit", "label": "content_fit: how well does the content match? (content cards)",
                 "kind": "rating", "options": scale,
                 "option_labels": {"1": "No match", "2": "Weak", "3": "Partial", "4": "Good", "5": "Excellent"}},
                {"name": "brand_overall", "label": "brand_overall: would this brand want this creator? (full cards)",
                 "kind": "rating", "options": scale,
                 "option_labels": {"1": "Definitely not", "2": "Unlikely", "3": "Maybe", "4": "Likely",
                                   "5": "Definitely"}},
                {"name": "creator_accept", "label": "creator_accept: would this creator accept? (full cards)",
                 "kind": "rating", "options": scale,
                 "option_labels": {"1": "Would refuse", "2": "Unlikely", "3": "Maybe", "4": "Likely",
                                   "5": "Would jump at it"}},
                {"name": "unsure", "label": "Unsure", "kind": "multi", "required": False, "max": 1,
                 "options": [{"value": "unsure", "label": "The card does not give enough to be sure"}]},
                {"name": "note", "label": "Note", "kind": "text", "required": False, "max_len": 300,
                 "help": "Optional."}],
            "items": items}
    out = build_folder(REPO_ROOT / JUDGE_DIR / "sheets", spec)
    manifest = json.loads((out / "manifest.json").read_text())
    return {"page": str((out / manifest["page_file"]).relative_to(REPO_ROOT)), **manifest}


def p3a_sheet_import(args) -> dict:
    """Import a human mini-set page export (Rule H): sheet hash verified, every mark validated, stored with its
    SHA-256; counts reported."""
    from app.ml.training.human_sheets.files import import_export
    from app.ml.training.human_sheets.sheet import SheetError

    try:
        return import_export(REPO_ROOT / JUDGE_DIR / "sheets" / f"sheet_{SHEET_ID}", Path(args.export))
    except SheetError as exc:
        raise SystemExit(str(exc)) from exc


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
    sub.add_parser("p3a-cards")
    jd = sub.add_parser("p3a-judge")
    jd.add_argument("--set", choices=("dev", "check"), required=True)
    jd.add_argument("--pass", dest="pass_name", choices=("content", "full"), required=True)
    jd.add_argument("--batch", type=int, default=None)
    jd.add_argument("--file", required=True)
    sub.add_parser("p3a-seal")
    sub.add_parser("p3a-chatgpt-export")
    ci = sub.add_parser("p3a-chatgpt-import")
    ci.add_argument("--content-file", required=True)
    ci.add_argument("--full-file", required=True)
    ci.add_argument("--model", required=True)
    sub.add_parser("p3a-sheet")
    si = sub.add_parser("p3a-sheet-import")
    si.add_argument("--export", required=True)
    sub.add_parser("p3b-gate3")
    sub.add_parser("p3b-budget-cards")
    bi = sub.add_parser("p3b-budget-import")
    bi.add_argument("--file", required=True)
    sub.add_parser("p3b-val-batches")
    vj = sub.add_parser("p3b-val-judge")
    vj.add_argument("--pass", dest="pass_name", choices=("content", "full"), required=True)
    vj.add_argument("--batch", type=int, required=True)
    vj.add_argument("--part", type=int, required=True)
    vj.add_argument("--file", required=True)
    sub.add_parser("p3b-val-merge")
    sub.add_parser("p3b-chatgpt-export")
    vi = sub.add_parser("p3b-chatgpt-import")
    vi.add_argument("--batch", required=True)
    vi.add_argument("--content-file", required=True)
    vi.add_argument("--full-file", required=True)
    vi.add_argument("--model", required=True)
    sub.add_parser("p45-evaluate")
    ps = sub.add_parser("p45-select")
    ps.add_argument("--run", required=True)
    sub.add_parser("p7a-batches")
    tj = sub.add_parser("p7a-judge")
    tj.add_argument("--pass", dest="pass_name", choices=("content", "full"), required=True)
    tj.add_argument("--batch", type=int, required=True)
    tj.add_argument("--part", type=int, required=True)
    tj.add_argument("--file", required=True)
    sub.add_parser("p7a-merge")
    sub.add_parser("p7a-chatgpt-export")
    ti = sub.add_parser("p7a-chatgpt-import")
    for name in ("--batch", "--content-file", "--full-file", "--model"):
        ti.add_argument(name, required=True)
    sub.add_parser("p7b-evaluate")
    sub.add_parser("p8-dimensions")
    sub.add_parser("p8-snapshot")
    p2p = sub.add_parser("p2")
    for name in ("--sample-run", "--requirements-run", "--db-run", "--eligibility-run"):
        p2p.add_argument(name, required=True)
    pr = sub.add_parser("p0-preregistration")
    pr.add_argument("--eligibility-run", type=Path, required=True)
    pr.add_argument("--sample-run", type=Path, required=True)
    pr.add_argument("--requirements-run", type=Path, required=True)
    a = p.parse_args(argv)
    fn = {"p0-eligibility": p0_eligibility, "p0-sample": p0_sample, "p0-requirements": p0_requirements,
          "p0-parity": p0_parity, "p2-db": p2_db, "p2": p2, "p3a-cards": p3a_cards, "p3a-judge": p3a_judge,
          "p3a-seal": p3a_seal, "p3a-chatgpt-export": p3a_chatgpt_export, "p3a-chatgpt-import": p3a_chatgpt_import,
          "p3a-sheet": p3a_sheet, "p3a-sheet-import": p3a_sheet_import,
          "p3b-gate3": p3b_gate3, "p3b-budget-cards": p3b_budget_cards,
          "p3b-budget-import": p3b_budget_import, "p3b-val-batches": p3b_val_batches,
          "p3b-val-judge": p3b_val_judge, "p3b-val-merge": p3b_val_merge, "p3b-chatgpt-export": p3b_chatgpt_export,
          "p3b-chatgpt-import": p3b_chatgpt_import, "p45-evaluate": p45_evaluate, "p45-select": p45_select,
          "p7a-batches": p7a_batches, "p7a-judge": p7a_judge, "p7a-merge": p7a_merge,
          "p7a-chatgpt-export": p7a_chatgpt_export, "p7a-chatgpt-import": p7a_chatgpt_import,
          "p7b-evaluate": p7b_evaluate, "p8-dimensions": p8_dimensions,
          "p8-snapshot": p8_snapshot,
          "p0-preregistration": p0_preregistration}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
