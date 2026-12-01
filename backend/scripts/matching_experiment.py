"""Matching experiment CLI (thin; the logic is in app.ml.training.matching_experiment).

    cd backend
    python -m scripts.matching_experiment inventory --splits-file <splits_v1.json> [--out <dir>]
    python -m scripts.matching_experiment judge-build --stage dev1 --n 200 [--exclude dev0 ...]
    python -m scripts.matching_experiment judge-record --stage dev1 --batch 3 --file <ratings.json>
    python -m scripts.matching_experiment judge-compare --stage dev1
    python -m scripts.matching_experiment rebuild-export [--config <rebuild.yaml>]
    python -m scripts.matching_experiment rebuild-new --posts-dir <posts_export run> [--limit N] [--check]
    python -m scripts.matching_experiment rebuild-parity --posts-dir <posts_export run> --reference-dir <run>
    python -m scripts.matching_experiment rebuild-oracle --posts-dir <posts_export run>
    python -m scripts.matching_experiment rebuild-old-aux --posts-dir <posts_export run> --output01-dir <run> [--limit N]
    python -m scripts.matching_experiment rebuild-db-inputs --output01-dir <run> --predictions <file> ...
    python -m scripts.matching_experiment rebuild-search-vectors [--limit N]
    python -m scripts.matching_experiment rebuild-search-vectors-full
    python -m scripts.matching_experiment harness-baselines --cache <features_cache run>
    python -m scripts.matching_experiment harness-phase4 --caches <run> [<run> ...] --creator-content <run> --search-vectors <run>
    python -m scripts.matching_experiment harness-build-cache --creator-content <run> --search-vectors <run> [--limit-campaigns N]
    python -m scripts.matching_experiment harness-phase7-facts --search-vectors <run>
    python -m scripts.matching_experiment harness-phase8-record
    python -m scripts.matching_experiment harness-phase8-test --record-sha256 <approved SHA-256>   (once, M59)
    python -m scripts.matching_experiment matching-snapshot
    python -m scripts.matching_experiment rebuild-creator-documents --search-vectors <run>
    python -m scripts.matching_experiment harness-phase7 --cache … --r4-production … --r4-mapped … --facts … --documents …
    python -m scripts.matching_experiment rebuild-creator-content --posts-dir … --db-inputs … --old-output01 … --old-aux …
                                                                  --new … --oracle … --output01-dir …

Read-only: the session is opened with default_transaction_read_only = on. Uses DATABASE_URL (the
local database; never printed). Outputs with aggregates only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import app.models  # noqa: F401  (registers every mapper)
from app.ml.training.matching_experiment.db_guard import require_local_settings
from scripts._matching_eval import DEFAULT_SPLITS_FILE, held_out_creators
from scripts.content_intelligence import connection_session

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / ".local" / "evidence" / "matching_experiment" / "dataset_v1"


@contextmanager
def _local_session() -> Iterator:
    """The only way this CLI opens a database session: refuses unless DATABASE_URL is local (M21)."""
    require_local_settings()
    with connection_session() as db:
        yield db


def _read_only(db) -> None:
    from sqlalchemy import text

    db.execute(text("set transaction read only"))
    if db.execute(text("show transaction_read_only")).scalar() != "on":
        raise SystemExit("the session is not read-only; refusing")


def inventory(args) -> dict:
    from app.ml.training.matching_experiment import inventory as inv

    held = held_out_creators(args.splits_file)
    with _local_session() as db:
        _read_only(db)
        res = inv.inventory(db, held)
        db.rollback()
    args.out.mkdir(parents=True, exist_ok=True)
    res["by_label_source"].to_csv(args.out / "stage1_by_label_source.csv", index=False)
    res["campaigns"].to_csv(args.out / "stage1_campaigns_per_split.csv", index=False)
    summary = {"held_out_creators": len(held), "overlaps": res["overlaps"],
               "creators_per_split": res["creators_per_split"]}
    (args.out / "stage1_summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    return {**summary, "by_label_source": res["by_label_source"].to_dict("records"),
            "campaigns": res["campaigns"].to_dict("records")}


JUDGE_SOURCE = "pairs-v4-ai-train"


def _judge_dir(args) -> Path:
    return args.out / "judge" / args.stage


def _write(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")


def _load(path: Path):
    return json.loads(path.read_text())


def judge_build(args) -> dict:
    """Sample, plan and render one judge stage (read-only database)."""
    from sqlalchemy import text

    from app.ml.training.matching_experiment import judge as jg
    from app.repositories.pair_card_repo import PairCardRepository

    d = _judge_dir(args)
    if (d / "plan.json").exists():
        raise SystemExit(f"{d.name} already built; refusing to overwrite")
    exclude = set()
    for other in args.exclude:
        exclude |= {tuple(p) for p in _load(args.out / "judge" / other / "plan.json")["pairs"].values()}
    seed = f"matching-judge-{args.stage}"
    with _local_session() as db:
        _read_only(db)
        rows = [dict(r._mapping) for r in db.execute(text("""
            select l.campaign_id::text as campaign_id, l.creator_id::text as creator_id,
                   c.objective, l.brand_rating, l.creator_rating,
                   coalesce(l.rationale, '') like '[unsure]%' as unsure
            from pair_labels l join campaigns c on c.id = l.campaign_id
            where l.label_source = :src"""), {"src": JUDGE_SOURCE})]
        if len({(r["campaign_id"], r["creator_id"]) for r in rows}) != len(rows):
            raise SystemExit("the source has more than one row per pair")
        picked = jg.stratified_sample(rows, args.n, seed, exclude)
        doc = jg.plan([(r["campaign_id"], r["creator_id"]) for r in picked], args.prefix, seed)
        repo = PairCardRepository(db)
        campaigns = repo.campaigns({p[0] for p in doc["pairs"].values()})
        creators = repo.creators({p[1] for p in doc["pairs"].values()})
        db.rollback()
    cards = jg.render_cards(doc, campaigns, creators)
    forbidden = [x for p in doc["pairs"].values() for x in p] + list(pc_hidden())
    leaks = jg.check_blind(cards.values(), forbidden)
    if leaks:
        raise SystemExit(f"blind check failed: {len(leaks)} forbidden strings on the cards")
    by_pair = {(r["campaign_id"], r["creator_id"]): r for r in picked}
    reference = {cid: {k: by_pair[tuple(p)][k] for k in ("brand_rating", "creator_rating", "unsure")}
                 for cid, p in doc["pairs"].items()}
    strata = {cid: f"{by_pair[tuple(p)]['objective']}|{jg.v4_class(by_pair[tuple(p)]['brand_rating'], by_pair[tuple(p)]['creator_rating'])}"
              for cid, p in doc["pairs"].items()}
    prompt_text = jg.prompt(jg.NOTES[args.prompt_version])
    _write(d / "plan.json", {**doc, "seed": seed, "source": JUDGE_SOURCE, "excluded_stages": args.exclude,
                             "prompt_version": args.prompt_version,
                             "strata": strata})
    _write(d / "reference_v4.json", reference)
    _write(d / "cards.json", cards)
    (d / "prompt.txt").write_text(prompt_text)
    for i, b in enumerate(doc["batches"], 1):
        (d / "messages" / f"batch_{i:02d}.txt").parent.mkdir(parents=True, exist_ok=True)
        (d / "messages" / f"batch_{i:02d}.txt").write_text(jg.batch_message(prompt_text, cards, b))
    from collections import Counter
    return {"stage": args.stage, "pairs": len(doc["pairs"]), "repeats": len(doc["repeats"]),
            "cards": len(cards), "batches": [len(b) for b in doc["batches"]],
            "prompt_sha256": jg.sha256_text(prompt_text),
            "rubric_sha256": jg.sha256_text(jg.RUBRIC_TEXT),
            "strata": dict(sorted(Counter(strata.values()).items())),
            "source_pairs": len(rows), "excluded_pairs": len(exclude)}


def pc_hidden() -> tuple[str, ...]:
    from app.ml.labels import pair_cards as pc

    return tuple(h for h in pc.HIDDEN)


def judge_record(args) -> dict:
    from app.ml.training.matching_experiment import judge as jg

    d = _judge_dir(args)
    doc = _load(d / "plan.json")
    batch = doc["batches"][args.batch - 1]
    path = d / "ratings.json"
    rated = _load(path) if path.exists() else {}
    new = jg.record(_load(args.file), batch, rated)
    rated.update(new)
    _write(path, dict(sorted(rated.items())))
    total = len(doc["pairs"]) + len(doc["repeats"])
    return {"stage": args.stage, "batch": args.batch, "recorded": len(new), "rated": len(rated),
            "of": total}


def judge_compare(args) -> dict:
    from app.ml.training.matching_experiment import judge as jg

    d = _judge_dir(args)
    doc = _load(d / "plan.json")
    judge = _load(d / "ratings.json")
    ref = _load(d / "reference_v4.json")
    res = jg.compare(judge, ref, doc["repeats"])
    res["stage"] = args.stage
    res["prompt_sha256"] = jg.sha256_text((d / "prompt.txt").read_text())
    _write(d / "compare.json", res)
    picks = jg.disagreements(judge, ref, doc["repeats"], 20, doc["seed"])
    cards = _load(d / "cards.json")
    _write(d / "disagreements_private.json",
           [{"card_id": c, "judge": judge[c], "v4": ref[c], "card": cards[c]} for c in picks])
    return res


FROZEN_PROMPT_SHA = "2d57dfd7ec1e016d59ac7c567ee6c9470bb8a97e03e293856eeeedfdcd3d448b"  # M13
TEST_SOURCE = "pairs-v1-human"


def judge_build_test(args) -> dict:
    """The one-time test check (M14): the test pairs with >= 2 human raters, selected by keys and
    rater counts only (no rating column is read), rendered with the frozen prompt, no repeats."""
    from sqlalchemy import text

    from app.ml.training.matching_experiment import judge as jg
    from app.repositories.pair_card_repo import PairCardRepository

    d = args.out / "judge" / "test"
    if (d / "plan.json").exists():
        raise SystemExit("the test check is already built; it runs once")
    prompt_text = jg.prompt(jg.NOTES["v2"])
    if jg.sha256_text(prompt_text) != FROZEN_PROMPT_SHA:
        raise SystemExit("the prompt differs from the frozen v2; refusing")
    seed = "matching-judge-test"
    with _local_session() as db:
        _read_only(db)
        keys = [tuple(r) for r in db.execute(text("""
            select campaign_id::text, creator_id::text from pair_labels
            where label_source = :src and ml_split = 'test'
            group by campaign_id, creator_id having count(distinct rater_id) >= 2"""), {"src": TEST_SOURCE})]
        doc = jg.plan(keys, "T-", seed, share=0.0)
        repo = PairCardRepository(db)
        campaigns = repo.campaigns({p[0] for p in doc["pairs"].values()})
        creators = repo.creators({p[1] for p in doc["pairs"].values()})
        db.rollback()
    cards = jg.render_cards(doc, campaigns, creators)
    leaks = jg.check_blind(cards.values(), [x for p in doc["pairs"].values() for x in p] + list(pc_hidden()))
    if leaks:
        raise SystemExit(f"blind check failed: {len(leaks)} forbidden strings on the cards")
    _write(d / "plan.json", {**doc, "seed": seed, "source": TEST_SOURCE, "prompt_version": "v2"})
    _write(d / "cards.json", cards)
    (d / "prompt.txt").write_text(prompt_text)
    for i, b in enumerate(doc["batches"], 1):
        (d / "messages" / f"batch_{i:02d}.txt").parent.mkdir(parents=True, exist_ok=True)
        (d / "messages" / f"batch_{i:02d}.txt").write_text(jg.batch_message(prompt_text, cards, b))
    return {"pairs": len(doc["pairs"]), "repeats": len(doc["repeats"]), "batches": len(doc["batches"]),
            "batch_sizes": sorted({len(b) for b in doc["batches"]}), "prompt_sha256": jg.sha256_text(prompt_text),
            "campaigns": len(campaigns), "creators": len(creators)}


def judge_seal(args) -> dict:
    """Write the SHA-256 of the complete test ratings file (before any human test rating is read)."""
    import hashlib

    d = args.out / "judge" / "test"
    doc = _load(d / "plan.json")
    ratings = _load(d / "ratings.json")
    if set(ratings) != set(doc["pairs"]):
        raise SystemExit(f"ratings incomplete: {len(ratings)} of {len(doc['pairs'])}")
    if (d / "ratings.sha256").exists():
        raise SystemExit("already sealed")
    sha = hashlib.sha256((d / "ratings.json").read_bytes()).hexdigest()
    (d / "ratings.sha256").write_text(f"{sha}  ratings.json\n")
    return {"rated": len(ratings), "ratings_sha256": sha}


M03_MANIFEST = (Path(__file__).resolve().parents[2] / ".local" / "backups"
                / "creator_preferences_models_import_manifest_2026-11-29.json")


def judge_test_compare(args) -> dict:
    """M14: refuses unless the sealed SHA-256 matches; only then reads the human test ratings."""
    import hashlib

    from sqlalchemy import text

    from app.ml.training.matching_experiment import judge as jg

    d = args.out / "judge" / "test"
    sealed = (d / "ratings.sha256").read_text().split()[0]
    if hashlib.sha256((d / "ratings.json").read_bytes()).hexdigest() != sealed:
        raise SystemExit("ratings.json does not match its sealed SHA-256; refusing")
    doc = _load(d / "plan.json")
    ratings = _load(d / "ratings.json")
    judge = {tuple(doc["pairs"][c]): r for c, r in ratings.items()}
    changed = {r["creator_id"] for r in _load(M03_MANIFEST)["rows"]}
    with _local_session() as db:
        _read_only(db)
        rows = [dict(r._mapping) for r in db.execute(text("""
            select campaign_id::text as campaign_id, creator_id::text as creator_id, rater_id,
                   brand_rating, creator_rating, created_at
            from pair_labels where label_source = :src and ml_split = 'test'"""), {"src": TEST_SOURCE})]
        db.rollback()
    human = jg.first_rating_per_rater(rows)
    human = {p: v for p, v in human.items() if p in judge}
    if len(human) != len(judge) or any(len(v) < 2 for v in human.values()):
        raise SystemExit("the human labels no longer match the 589 sealed pairs")
    raters = sorted({r for v in human.values() for r in v})
    alias = {r: f"H{i}" for i, r in enumerate(raters, 1)}

    def anon(res):
        for side in jg.SIDES:
            res[side]["by_rater"] = {alias[r]: v for r, v in res[side]["by_rater"].items()}
        return res

    pairs = sorted(judge)
    out = {"ratings_sha256": sealed, "prompt_sha256": jg.sha256_text((d / "prompt.txt").read_text()),
           "all": anon(jg.test_check(judge, human, raters, pairs))}
    for name, sub in (("m03_changed", [p for p in pairs if p[1] in changed]),
                      ("m03_unchanged", [p for p in pairs if p[1] not in changed])):
        out[name] = anon(jg.test_check(judge, human, raters, sub))
    _write(d / "test_check.json", out)
    return out


BUDGET_CAP = 2100  # M10


def _ratings_used(out: Path) -> int:
    root = out / "judge"
    return sum(len(_load(f)) for f in root.glob("*/ratings.json"))


def judge_build_label(args) -> dict:
    """Stage 5 (M16): sample the new pairs of one split by eligibility-v4 status and render them."""
    from collections import Counter
    from uuid import UUID

    from sqlalchemy import text

    from app.ml.training.matching_experiment import judge as jg
    from app.ml.training.matching_experiment import labelling as lb
    from app.repositories.pair_card_repo import PairCardRepository
    from app.services import eligibility_v4 as rules

    split = args.split
    stage = f"v5-{split}"
    d = args.out / "judge" / stage
    if (d / "plan.json").exists():
        raise SystemExit(f"{stage} already built; refusing to overwrite")
    prompt_text = jg.prompt(jg.NOTES["v2"])
    if jg.sha256_text(prompt_text) != FROZEN_PROMPT_SHA:
        raise SystemExit("the prompt differs from the frozen v2; refusing")
    held = {str(x) for x in held_out_creators(args.splits_file)}
    seed = f"matching-judge-v5-{split}"
    with _local_session() as db:
        _read_only(db)
        camps = [r[0] for r in db.execute(text("""
            select c.id::text from campaigns c
            join brand_profiles b on b.id = c.brand_profile_id
            join campaign_requirements r on r.campaign_id = c.id
            where b.ml_split = :split"""), {"split": split})]
        creators = sorted(r[0] for r in db.execute(text(
            "select id::text from creator_profiles where ml_split = :split"), {"split": split})
            if r[0] not in held)
        taken = {(r[0], r[1]) for r in db.execute(text(
            "select distinct campaign_id::text, creator_id::text from pair_labels"))}
        svc = rules.EligibilityV4Service(db)
        facts = svc.campaign_facts([UUID(c) for c in camps], require_confirmed=False)
        cfacts = svc.creator_facts(list(facts.values()), creator_ids=[UUID(c) for c in creators])
        statuses = {}
        for cid, campaign in facts.items():
            run = rules.evaluate_all(cfacts, campaign, svc.config, svc.config_sha256)
            statuses[str(cid)] = {str(k): r.status.value for k, r in run.pairs.items()}
        wanted = lb.campaign_slots(sorted(statuses), split, seed)
        picked = lb.sample(statuses, wanted, taken, seed, lb.MAX_PER_CREATOR[split])
        doc = jg.plan([(r["campaign_id"], r["creator_id"]) for r in picked], args.prefix, seed)
        n_new = len(doc["pairs"]) + len(doc["repeats"])
        used = _ratings_used(args.out)
        if used + n_new > BUDGET_CAP:
            raise SystemExit(f"budget: {used} used + {n_new} would exceed {BUDGET_CAP}; refusing")
        repo = PairCardRepository(db)
        campaigns = repo.campaigns({p[0] for p in doc["pairs"].values()})
        creator_cards = repo.creators({p[1] for p in doc["pairs"].values()})
        db.rollback()
    if set(creators) & held or any(p[1] in held for p in doc["pairs"].values()):
        raise SystemExit("a held-out creator was drawn; refusing")
    cards = jg.render_cards(doc, campaigns, creator_cards)
    leaks = jg.check_blind(cards.values(), [x for p in doc["pairs"].values() for x in p] + list(pc_hidden()))
    if leaks:
        raise SystemExit(f"blind check failed: {len(leaks)} forbidden strings on the cards")
    status_of = {(r["campaign_id"], r["creator_id"]): r["status"] for r in picked}
    _write(d / "plan.json", {**doc, "seed": seed, "split": split, "prompt_version": "v2",
                             "status": {c: status_of[tuple(p)] for c, p in doc["pairs"].items()}})
    _write(d / "cards.json", cards)
    (d / "prompt.txt").write_text(prompt_text)
    for i, b in enumerate(doc["batches"], 1):
        (d / "messages" / f"batch_{i:02d}.txt").parent.mkdir(parents=True, exist_ok=True)
        (d / "messages" / f"batch_{i:02d}.txt").write_text(jg.batch_message(prompt_text, cards, b))
    per_camp = Counter(r["campaign_id"] for r in picked)
    return {"stage": stage, "campaigns_with_facts": len(facts), "campaigns_listed": len(camps),
            "candidate_creators": len(creators), "pairs": len(doc["pairs"]), "repeats": len(doc["repeats"]),
            "batches": len(doc["batches"]), "status": dict(Counter(r["status"] for r in picked)),
            "wanted": dict(Counter(r["wanted"] for r in picked)),
            "pairs_per_campaign": dict(Counter(per_camp.values())),
            "campaigns_with_pairs": len(per_camp), "max_per_creator": max(Counter(
                r["creator_id"] for r in picked).values()),
            "candidate_status_counts": dict(Counter(s for v in statuses.values() for s in v.values())),
            "ratings_used_before": used, "after_this_stage": used + n_new}


CHECKSUM_SQL = """select count(*), md5(string_agg(id::text || ':' || coalesce(brand_rating, -1) || ':' ||
    coalesce(creator_rating, -1) || ':' || md5(coalesce(rationale, '')) || ':' || label_source || ':' ||
    coalesce(ml_split, '-'), ',' order by id)) from pair_labels"""


def judge_insert(args) -> dict:
    """Insert the v5 labels (M16) into the LOCAL pair_labels, one transaction, INSERTs only.

    Refuses unless the target is the local database, a pair_labels backup with its SHA-256 is
    given and matches, both v5 stages are fully rated, and no id or pair exists already."""
    import hashlib
    from collections import Counter

    from sqlalchemy import text

    from app.ml.training.matching_experiment import labelling as lb
    from scripts._matching_eval import database_target

    host, port, name = database_target()
    if host not in ("localhost", "127.0.0.1"):
        raise SystemExit("the target is not the local database; refusing")
    if hashlib.sha256(args.backup.read_bytes()).hexdigest() != args.backup_sha256:
        raise SystemExit("the backup's SHA-256 does not match; refusing")
    rows = []
    for split in ("validation", "train"):
        d = args.out / "judge" / f"v5-{split}"
        doc, ratings = _load(d / "plan.json"), _load(d / "ratings.json")
        if set(ratings) != set(doc["pairs"]) | set(doc["repeats"]):
            raise SystemExit(f"v5-{split} is not fully rated ({len(ratings)})")
        rows += lb.label_rows(ratings, doc["pairs"], doc["repeats"], split)
    pairs = {(r["campaign_id"], r["creator_id"]) for r in rows}
    if len(pairs) != len(rows):
        raise SystemExit("the same pair twice in the new labels")
    manifest_path = args.out / "judge" / "v5_insert_manifest.json"
    if manifest_path.exists():
        raise SystemExit("already inserted (manifest exists)")
    cols = ["id", "campaign_id", "creator_id", "rater_id", "brand_rating", "creator_rating", "rationale",
            "label_source", "rubric_version", "ml_split"]
    with _local_session() as db:
        before = db.execute(text(CHECKSUM_SQL)).one()
        per_before = dict(db.execute(text("select label_source, count(*) from pair_labels group by 1")).all())
        if any(src in per_before for src in lb.SOURCES.values()):
            raise SystemExit("a v5 label source already exists; refusing")
        existing = {(r[0], r[1]) for r in db.execute(text(
            "select campaign_id::text, creator_id::text from pair_labels"))}
        if existing & pairs:
            raise SystemExit(f"{len(existing & pairs)} pairs already labelled; refusing")
        db.execute(text(f"insert into pair_labels ({', '.join(cols)}) values "
                        f"({', '.join(':' + c for c in cols)})"), rows)
        after_old = db.execute(text(CHECKSUM_SQL.replace(
            "from pair_labels", "from pair_labels where label_source not like 'pairs-v5-%'"))).one()
        if tuple(after_old) != tuple(before):
            db.rollback()
            raise SystemExit("existing rows changed; rolled back")
        n_after = db.execute(text("select count(*) from pair_labels")).scalar()
        if n_after != before[0] + len(rows):
            db.rollback()
            raise SystemExit("unexpected row count; rolled back")
        db.commit()
        per_after = dict(db.execute(text("select label_source, count(*) from pair_labels group by 1")).all())
    manifest = {"kind": "pair_labels v5 judge labels (M16)", "date": __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(timespec="seconds"),
                "target": {"host": host, "database": name},
                "backup": {"file": args.backup.name, "sha256": args.backup_sha256,
                           "bytes": args.backup.stat().st_size},
                "inserted": len(rows), "by_source": dict(Counter(r["label_source"] for r in rows)),
                "ids": sorted(r["id"] for r in rows),
                "rows_before": before[0], "rows_after": n_after,
                "existing_rows_checksum": before[1], "per_source_before": per_before,
                "per_source_after": per_after,
                "undo": "delete from pair_labels where label_source in ('pairs-v5-ai-val', 'pairs-v5-ai-train') "
                        "and id in (<ids>)"}
    _write(manifest_path, manifest)
    sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    return {**{k: v for k, v in manifest.items() if k != "ids"}, "manifest_sha256": sha}


DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "ml" / "matching-experiment"


def dataset_freeze(args) -> dict:
    """Stage 6: export the pair labels as dataset v1 (private) and its aggregate manifest (docs)."""
    import csv
    import hashlib

    from app.ml.training.matching_experiment import freeze as fz
    from app.repositories.evaluation_repo import EvaluationRepository

    out_dir = args.out / "dataset_v1_frozen"
    if out_dir.exists():
        raise SystemExit("dataset v1 is already frozen; refusing to overwrite")
    root = args.out / "judge"
    plans = {s: _load(root / s / "plan.json") for s in ("v5-validation", "v5-train")}
    ratings = {s: _load(root / s / "ratings.json") for s in plans}
    v5_status = {tuple(doc["pairs"][c]): st for doc in plans.values() for c, st in doc["status"].items()}
    with _local_session() as db:
        _read_only(db)
        rows = EvaluationRepository(db).pair_labels()
        db.rollback()
    export = fz.export_rows(rows, v5_status)
    out_dir.mkdir(parents=True)
    path = out_dir / "pair_labels_v1.csv"
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(export[0]))
        w.writeheader()
        w.writerows(export)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    excluded = [r["label_id"] for r in export if r["use"] == fz.EXCLUDED_USE]
    per_source = fz.per_source(rows)
    harness = [fz.harness_view(rows, sp) for sp in ("train", "validation", "test")]
    usable_v5 = [r for r in rows if not (r["label_source"] in fz.V5_SOURCES
                 and v5_status.get((str(r["campaign_id"]), str(r["creator_id"]))) == "EXCLUDED")]
    per_source_usable = [x for x in fz.per_source(usable_v5) if x["label_source"] in fz.V5_SOURCES]
    status = fz.status_table(plans, ratings)
    aggregate = {"dataset": "matching-pairs-v1", "frozen_at": __import__("datetime").datetime.now(
                     __import__("datetime").UTC).isoformat(timespec="seconds"),
                 "rows": len(export), "export_file": path.name, "export_sha256": sha,
                 "judge_prompt_sha256": FROZEN_PROMPT_SHA,
                 "use_flag": {"rule": fz.EXCLUDED_USE, "applies_to": "v5 rows whose eligibility-v4 status was "
                              "EXCLUDED when sampled", "rows": len(excluded)},
                 "per_source": per_source, "v5_per_source_without_excluded": per_source_usable,
                 "v5_by_eligibility_status": status, "harness_default_view": harness}
    _write(out_dir / "manifest_private.json", {**aggregate, "excluded_label_ids": sorted(excluded)})
    _write(DOCS_DIR / "dataset_manifest_v1.json", aggregate)
    (out_dir / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n"
        for f in sorted(out_dir.iterdir()) if f.name != "SHA256SUMS"))
    return aggregate


def rebuild_export(args) -> dict:
    """Phase 2: export all posts (captions; private) for the Colab OLD Output01 run (M29)."""
    from app.ml.training.content_understanding.pseudonym import load_or_create_salt, salt_path
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.posts_export import run_export

    if not salt_path().exists():
        raise SystemExit("the content-understanding salt file is missing; refusing to create a new one")
    config = load_config(args.config)
    root = REPO_ROOT / config.evidence_dir / "runs"
    folder, manifest = run_export(_local_session, root, config, load_or_create_salt())
    return {"run": folder.name, "counts": manifest["counts"], "files": manifest["files"]}


def rebuild_new(args) -> dict:
    """Phase 2: NEW (bundles v1.1) over the posts export; resumable; --limit for a measurement run."""
    import logging

    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.new_bundles import run_folder

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config(args.config)
    base = REPO_ROOT / config.evidence_dir
    folder = run_folder(args.posts_dir, base / "runs", base / "new_work", config, limit=args.limit,
                        check=args.check)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def rebuild_parity(args) -> dict:
    """Phase 2, M22: OLD Output01 on this machine over the seeded sample vs a reference (Colab) run."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.old_output01 import parity_run

    config = load_config(args.config)
    folder = parity_run(args.posts_dir, args.reference_dir, REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def rebuild_oracle(args) -> dict:
    """Phase 2: ORACLE rows from the train / validation gold file (the test file is never opened)."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.oracle import run_folder

    config = load_config(args.config)
    folder = run_folder(args.posts_dir, REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def rebuild_old_aux(args) -> dict:
    """Phase 2: OLD Output02/03 on this machine, with the worker's dependency rules."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.old_aux import run_folder

    config = load_config(args.config)
    folder = run_folder(args.posts_dir, args.output01_dir, REPO_ROOT / config.evidence_dir / "runs", config,
                        limit=args.limit)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def _salt() -> bytes:
    from app.ml.training.content_understanding.pseudonym import load_or_create_salt, salt_path

    if not salt_path().exists():
        raise SystemExit("the content-understanding salt file is missing; refusing to create a new one")
    return load_or_create_salt()


def _pinned_encoder(config):
    from app.ml.inference.content_encoder import PinnedContentEncoder

    return PinnedContentEncoder(REPO_ROOT / config.new_bundles.encoder_dir)


EXPECTED_LABEL_COUNTS = {  # M18: v5 EXCLUDED pairs dropped; usable counts as the manifest
    "train:pairs-v4-ai-train:usable": 1454, "train:pairs-v5-ai-train:usable": 322,
    "train:pairs-v5-ai-train:excluded": 128, "validation:pairs-v4-ai-val:usable": 312,
    "validation:pairs-v5-ai-val:usable": 389, "validation:pairs-v5-ai-val:excluded": 157,
}


def rebuild_db_inputs(args) -> dict:
    """Phase 2: post facts (engagement inputs) and fallback vectors from the local database (read-only)."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.post_facts import run_folder
    from scripts import _matching_experiment_db as edge

    def facts():
        with _local_session() as db:
            return edge.post_fact_inputs(db)

    def items(post_ids):
        with _local_session() as db:
            return edge.content_items(db, post_ids)

    config = load_config(args.config)
    folder = run_folder(facts, items, args.output01_dir, args.predictions, REPO_ROOT / config.evidence_dir / "runs",
                        config, _salt(), lambda: _pinned_encoder(config))
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def rebuild_search_vectors(args) -> dict:
    """Phase 2: creator and campaign search vectors for the local pool (read-only); --limit to measure."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.search_vectors import run_folder
    from scripts import _matching_experiment_db as edge

    def documents():
        with _local_session() as db:
            return edge.search_documents(db)

    config = load_config(args.config)
    folder = run_folder(documents, REPO_ROOT / config.evidence_dir / "runs", config, _salt(),
                        lambda: _pinned_encoder(config), limit=args.limit)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def rebuild_search_vectors_full(args) -> dict:
    """Phase 2 (M34): production-index and full-coverage search vectors, parity, per-pair coverage flags."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.search_vectors import run_full_folder
    from scripts import _matching_experiment_db as edge

    def production():
        with _local_session() as db:
            return edge.search_documents(db)

    def full(entity_ids):
        with _local_session() as db:
            return edge.search_documents_full(db, entity_ids)

    def pairs():
        with _local_session() as db:
            return edge.labelled_pairs(db)

    config = load_config(args.config)
    folder = run_full_folder(production, full, pairs, REPO_ROOT / config.evidence_dir / "runs", config, _salt(),
                             lambda: _pinned_encoder(config))
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def _harness_context(config, splits_file: Path, search_vectors: Path) -> dict:
    """Labels (M18 counts checked), campaign plans of every split, pseudonyms and the M34 vector index."""
    from uuid import UUID

    from app.core.content_policy import ENCODER_REVISION
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment.content_rebuild.generations import creator_views
    from app.ml.training.matching_experiment.content_rebuild.oracle import load_gold
    from app.ml.training.matching_experiment.gate import VectorIndex
    from app.ml.training.matching_experiment.search_vectors import read_vectors
    from scripts import _matching_experiment_db as edge

    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    held = {str(c) for c in held_out_creators(splits_file)}
    with _local_session() as db:
        universe = edge.harness_universe(db)
    labelled: dict[tuple[str, str], set[str]] = {}
    for r in labels.rated:
        labelled.setdefault((r.campaign_id, r.creator_id), set()).add(r.label_source)
    for key in labels.test_keys:
        labelled.setdefault((key.campaign_id, key.creator_id), set()).add(key.label_source)
    split_of = dict(universe["campaigns"])
    splits: dict[str, set[str]] = {}
    for campaign, _ in labelled:
        splits.setdefault(split_of[campaign], set()).add(campaign)
    pools = {s: sorted(c for c, sp in universe["creators"] if sp == s and c not in held) for s in h.pool_splits}
    pid = {c: pseudonymise(c, salt) for c, _ in universe["creators"]}
    views = creator_views(load_gold(config.oracle))
    production = set(read_vectors(search_vectors / "production"))
    full = read_vectors(search_vectors / "full")
    order = fc.tie_orders(c for c, _ in universe["creators"])

    def key_for(split: str, campaign: str, creator: str) -> fc.PairKey:
        in_prod = ("campaign", campaign) in production and ("creator", pid[creator]) in production
        return fc.PairKey(pid[creator], order[creator], ";".join(sorted(labelled.get((campaign, creator), ()))),
                          views.get(pid[creator], fc.NONE_VIEW), in_prod)

    def plans(wanted_splits, pool_splits=h.pool_splits):
        return fc.campaign_plans({s: sorted(c) for s, c in splits.items() if s in wanted_splits}, labelled, pools,
                                 pool_splits, key_for)

    return {"labels": labels, "splits": splits, "pid": pid, "plans": plans, "matching": load_matching_config(h.scoring_name),
            "vectors": VectorIndex(full, ENCODER_REVISION), "creator_key": {UUID(c): p for c, p in pid.items()},
            "universe": universe, "full": full}


def harness_build_cache(args) -> dict:
    """Phase 3: feature caches for content off, OLD, NEW (and ORACLE on validation), one database pass."""
    from uuid import UUID

    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment.config import from_mapping, load_config, to_dict
    from scripts import _matching_experiment_db as edge

    config = load_config(args.config)
    if args.category_variants:
        config = from_mapping({**to_dict(config), "harness": {**to_dict(config.harness), "category_variants": True}})
    h = config.harness
    splits_file = args.splits_file or REPO_ROOT / h.splits_file
    ctx = _harness_context(config, splits_file, args.search_vectors)
    plans = ctx["plans"](set(args.splits or ctx["splits"]))
    pid_to_id = {p: UUID(c) for c, p in ctx["pid"].items()}
    names = args.generations or ["off", "old", "new", "oracle"]
    generations = {g: None if g == "off" else fc.content_by_creator(args.creator_content / g, config.creator_content,
                                                                     pid_to_id)
                   for g in names}
    with _local_session() as db:
        folder = fc.build_run(plans, edge.campaign_loader(db, ctx["matching"]), generations, ctx["vectors"],
                              ctx["creator_key"], ctx["matching"], REPO_ROOT / config.evidence_dir / "runs", config,
                              limit=args.limit_campaigns, inputs=[REPO_ROOT / h.labels_file, splits_file])
        db.rollback()
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_phase7_facts(args) -> dict:
    """Phase 7: campaign slice attributes and missing-feature reasons of the labelled train / validation pairs."""
    from app.ml.training.matching_experiment import phase7_facts as pf
    from app.ml.training.matching_experiment.config import load_config
    from scripts import _matching_experiment_db as edge

    config = load_config(args.config)
    splits_file = args.splits_file or REPO_ROOT / config.harness.splits_file
    ctx = _harness_context(config, splits_file, args.search_vectors)
    plans = ctx["plans"]({"train", "validation"}, pool_splits=())
    with _local_session() as db:
        folder = pf.run_folder(plans, edge.campaign_loader(db, ctx["matching"]), ctx["vectors"], ctx["creator_key"],
                               ctx["matching"], REPO_ROOT / config.evidence_dir / "runs", config,
                               inputs=[REPO_ROOT / config.harness.labels_file, splits_file])
        db.rollback()
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def rebuild_creator_documents(args) -> dict:
    """Phase 7 (M35): creator search vectors with 0 / 10 / 30 captions; 10 must reproduce the M34 creator vectors."""
    from uuid import UUID

    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.creator_documents import (
        creator_keys,
        read_hashed,
        run_folder,
    )
    from scripts import _matching_experiment_db as edge

    config = load_config(args.config)
    salt = _salt()
    wanted = {k for _, k in creator_keys(read_hashed(args.search_vectors / "full"))}
    with _local_session() as db:
        universe = edge.harness_universe(db)
    ids = {UUID(c) for c, _ in universe["creators"] if pseudonymise(c, salt) in wanted}

    def fetch(captions: int):
        with _local_session() as db:
            return edge.creator_documents(db, ids, captions)

    folder = run_folder(fetch, args.search_vectors / "full", REPO_ROOT / config.evidence_dir / "runs", config, salt,
                        lambda: _pinned_encoder(config))
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text()),
            "timings": json.loads((folder / "timings.json").read_text())}


def harness_phase7(args) -> dict:
    """Phase 7 / MQ8: the descriptive studies on validation, rater bias and stage timings (files only)."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.phase7_run import Phase7Inputs, run_folder

    config = load_config(args.config)
    h = config.harness
    labels_file = REPO_ROOT / h.labels_file
    labels = lb.load_frozen_labels(labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    test_rows = lb.load_test_rows_m20(labels_file, h.labels_sha256,
                                      sources=(*lb.HUMAN_TEST_SOURCES, "pairs-v2-rubric"))
    inputs = Phase7Inputs(cache=args.cache, r4={"production": args.r4_production, "mapped": args.r4_mapped},
                          facts=args.facts, documents=args.documents, search_vectors=args.search_vectors,
                          creator_content=args.creator_content, judge_test=DEFAULT_OUT / "judge" / "test",
                          timing_runs=args.timing_runs)
    folder = run_folder(inputs, labels, test_rows, lambda c: pseudonymise(c, salt), load_matching_config(h.scoring_name),
                        REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def _phase8_common(config) -> tuple:
    """(frozen labels with M18 counts checked, pid, matching config, runs root) for Phase 8."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb

    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    return labels, (lambda c: pseudonymise(c, salt)), load_matching_config(h.scoring_name), \
        REPO_ROOT / config.evidence_dir / "runs"


def harness_phase8_record(args) -> dict:
    """Phase 8 (M59): build the selection record from train / validation only (no test labels read)."""
    from app.ml.training.matching_experiment import phase8 as p8
    from app.ml.training.matching_experiment.baselines import rated_ratings
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.features_cache import read_cache
    from app.ml.training.matching_experiment.runs import start_run

    config = load_config(args.config)
    p = config.phase8
    labels, pid, matching, runs_root = _phase8_common(config)
    scoring_path = Path("backend/app/core/matching/config") / f"{config.harness.scoring_name}.yaml"
    scoring = {"name": config.harness.scoring_name, "path": str(scoring_path),
               "sha256": p8.file_sha(REPO_ROOT / scoring_path)}
    cache = runs_root / p.cache_run / p8.CACHE_FILE
    reports = [runs_root / r / p8.REPORT_FILE for r in (p.phase5_run, p.phase6_run, p.baselines_run)]
    record_path = REPO_ROOT / p.record_file
    if record_path.exists():
        raise SystemExit("the selection record already exists; refusing to overwrite it")
    with start_run(runs_root, p.record_kind, config, inputs=[cache, REPO_ROOT / scoring_path, *reports]) as run:
        rows = [r for r in read_cache(cache) if r["split"] in ("train", "validation")]
        record = p8.build_record(rows, rated_ratings([r for r in labels.rated if r.split == "train"], pid),
                                 rated_ratings([r for r in labels.rated if r.split == "validation"], pid),
                                 matching, config, runs_root, scoring, run.folder)
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
        (run.folder / "selection_record.json").write_text(text)
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(text)
        run.metrics = {"record_sha256": p8.file_sha(record_path), "entries": [e["name"] for e in p8.entries(record)]}
        run.outputs = [run.folder / "selection_record.json", *(run.folder / e["file"]["name"] for e in p8.entries(record))]
    return {"run": run.folder.name, "record": p.record_file, "record_sha256": p8.file_sha(record_path)}


def harness_phase8_test(args) -> dict:
    """Phase 8 (M59): the one-time human test, locked to the approved record's SHA-256."""
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase8 as p8
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.features_cache import read_cache

    config = load_config(args.config)
    h, p = config.harness, config.phase8
    _, pid, matching, runs_root = _phase8_common(config)
    record_path = REPO_ROOT / p.record_file
    record = p8.load_record(record_path, args.record_sha256)
    if record["inputs"]["labels"]["sha256"] != h.labels_sha256:
        raise SystemExit("the record's label file differs from the frozen dataset v1")
    cache = runs_root / record["inputs"]["features_cache"]["run"] / p8.CACHE_FILE
    folder = p8.run_test(record_path, args.record_sha256, runs_root, REPO_ROOT, config,
                         load_rows=lambda: read_cache(cache),
                         load_test_labels=lambda: lb.load_test_rows_m20(REPO_ROOT / h.labels_file, h.labels_sha256),
                         pid=pid, gate=matching.gate.creator_side_gate)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def matching_snapshot(args) -> dict:
    """Phase 9: write the Monastery matching snapshot (aggregates only; refused if the privacy check fails)."""
    import subprocess

    from app.ml.training.matching_experiment import snapshot as sn
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.phase8 import file_sha

    config = load_config(args.config)
    p8, p9 = config.phase8, config.phase9

    def git(*cmd: str) -> str:
        return subprocess.run(["git", *cmd], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()

    record_path = REPO_ROOT / p8.record_file
    doc = sn.build(sn.read_reports(REPO_ROOT / config.evidence_dir / "runs", config),
                   json.loads((REPO_ROOT / p9.manifest_file).read_text()), json.loads(record_path.read_text()),
                   file_sha(record_path), (REPO_ROOT / p9.decisions_file).read_text(), config,
                   {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "--short", "HEAD")})
    problems = sn.privacy_problems(doc)
    if problems:
        raise SystemExit("privacy check failed:\n" + "\n".join(problems[:30]))
    out = REPO_ROOT / p9.snapshot_file
    out.write_text(json.dumps(doc, indent=1, sort_keys=False, ensure_ascii=False) + "\n")
    return {"snapshot": p9.snapshot_file, "bytes": out.stat().st_size, "sha256": file_sha(out)}


def harness_phase4(args) -> dict:
    """Phase 4: cosine distributions, MQ1 and MQ2 on validation (later cache folders override earlier ones)."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase4 as p4
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    folder = p4.run_folder(args.caches, args.creator_content, args.search_vectors, labels,
                           lambda c: pseudonymise(c, salt), load_matching_config(h.scoring_name),
                           REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_mq3(args) -> dict:
    """Phase 4 MQ3: category_fit from the profile vs the content summary vs the larger of the two."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase4 as p4
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    folder = p4.run_folder_mq3(args.cache, args.generation, labels, lambda c: pseudonymise(c, salt),
                               load_matching_config(h.scoring_name), REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_on_off(args) -> dict:
    """M43: content on (one generation) vs content off, both with refit brand weights, under the rule."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase4 as p4
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    folder = p4.run_folder_on_off(args.caches, args.generation, labels, lambda c: pseudonymise(c, salt),
                                  load_matching_config(h.scoring_name), REPO_ROOT / config.evidence_dir / "runs",
                                  config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_phase5(args) -> dict:
    """Phase 5: label counts, MQ4 (brand side), MQ5 (creator side), circularity check, gate re-check."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase5 as p5
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    folder = p5.run_folder(args.cache, labels, lambda c: pseudonymise(c, salt), load_matching_config(h.scoring_name),
                           REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_phase6(args) -> dict:
    """Phase 6: MQ6 combination and MQ7 LambdaMART vs logistic regression (v4 vs v4 + v5)."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import phase6 as p6
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels = lb.load_frozen_labels(REPO_ROOT / h.labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    folder = p6.run_folder(args.cache, labels, lambda c: pseudonymise(c, salt), load_matching_config(h.scoring_name),
                           REPO_ROOT / config.evidence_dir / "runs", config)
    return {"run": folder.name, "metrics": json.loads((folder / "metrics.json").read_text())}


def harness_baselines(args) -> dict:
    """Phase 3 step 2: random / E5 / E5b-brand on validation, the M20 test reproduction, the noise ceiling."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import baselines as bl
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment.config import load_config

    config = load_config(args.config)
    h = config.harness
    labels_file = REPO_ROOT / h.labels_file
    labels = lb.load_frozen_labels(labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    configs = {"E5": load_matching_config("scoring-v1"), "E5b-brand": load_matching_config(h.scoring_name)}
    folder = bl.run_folder(args.cache, labels, lb.load_test_rows_m20(labels_file, h.labels_sha256),
                           lambda c: pseudonymise(c, salt), configs, REPO_ROOT / config.evidence_dir / "runs",
                           config, inputs=[labels_file])
    return {"run": folder.name}


def rebuild_creator_content(args) -> dict:
    """Phase 2: summaries, clusters and profile accuracy for OLD, NEW, ORACLE (files only, no database)."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.content_rebuild.generations import (
        Generation,
        run_folder,
    )

    config = load_config(args.config)
    old = (args.old_output01, args.old_aux)
    gens = [Generation("old", old, False), Generation("new", (args.new,), False),
            Generation("oracle", (args.oracle,), True), Generation("new_on_gold", (args.new,), True),
            Generation("old_on_gold", old, True)]
    folder = run_folder(args.posts_dir, gens, args.oracle, args.output01_dir, args.db_inputs,
                        REPO_ROOT / config.evidence_dir / "runs", config)
    metrics = json.loads((folder / "metrics.json").read_text())
    return {"run": folder.name, "metrics": metrics, "timings": json.loads((folder / "timings.json").read_text())}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    i = sub.add_parser("inventory")
    i.add_argument("--splits-file", type=Path, default=DEFAULT_SPLITS_FILE)
    i.add_argument("--out", type=Path, default=DEFAULT_OUT)
    b = sub.add_parser("judge-build")
    b.add_argument("--stage", required=True)
    b.add_argument("--n", type=int, required=True)
    b.add_argument("--prefix", required=True, help="card id prefix, e.g. D1-")
    b.add_argument("--exclude", nargs="*", default=[], help="earlier stages whose pairs are never drawn")
    b.add_argument("--prompt-version", choices=["v1", "v2"], default="v1")
    r = sub.add_parser("judge-record")
    r.add_argument("--stage", required=True)
    r.add_argument("--batch", type=int, required=True)
    r.add_argument("--file", type=Path, required=True)
    c = sub.add_parser("judge-compare")
    c.add_argument("--stage", required=True)
    bt = sub.add_parser("judge-build-test")
    sl = sub.add_parser("judge-seal")
    tc = sub.add_parser("judge-test-compare")
    ins = sub.add_parser("judge-insert")
    ins.add_argument("--backup", type=Path, required=True)
    ins.add_argument("--backup-sha256", required=True)
    fr = sub.add_parser("dataset-freeze")
    bl = sub.add_parser("judge-build-label")
    bl.add_argument("--split", choices=["validation", "train"], required=True)
    bl.add_argument("--prefix", required=True)
    bl.add_argument("--splits-file", type=Path, default=DEFAULT_SPLITS_FILE)
    ex = sub.add_parser("rebuild-export")
    ex.add_argument("--config", type=Path, default=None, help="YAML over the RebuildConfig defaults")
    nw = sub.add_parser("rebuild-new")
    nw.add_argument("--posts-dir", type=Path, required=True, help="a posts_export run folder")
    nw.add_argument("--limit", type=int, default=None, help="only the first N posts of the queue")
    nw.add_argument("--check", action="store_true", help="run the v1.1 reproduction check first")
    nw.add_argument("--config", type=Path, default=None)
    pa_ = sub.add_parser("rebuild-parity")
    pa_.add_argument("--posts-dir", type=Path, required=True, help="a posts_export run folder")
    pa_.add_argument("--reference-dir", type=Path, required=True, help="the OLD Output01 reference run folder")
    pa_.add_argument("--config", type=Path, default=None)
    orc = sub.add_parser("rebuild-oracle")
    orc.add_argument("--posts-dir", type=Path, required=True)
    orc.add_argument("--config", type=Path, default=None)
    aux = sub.add_parser("rebuild-old-aux")
    aux.add_argument("--posts-dir", type=Path, required=True)
    aux.add_argument("--output01-dir", type=Path, required=True, help="the OLD Output01 run folder (working copy)")
    aux.add_argument("--limit", type=int, default=None)
    aux.add_argument("--config", type=Path, default=None)
    dbi = sub.add_parser("rebuild-db-inputs")
    dbi.add_argument("--output01-dir", type=Path, required=True)
    dbi.add_argument("--predictions", type=Path, nargs="+", required=True, help="prediction files of every generation")
    dbi.add_argument("--config", type=Path, default=None)
    sv = sub.add_parser("rebuild-search-vectors")
    sv.add_argument("--limit", type=int, default=None)
    sv.add_argument("--config", type=Path, default=None)
    hp4 = sub.add_parser("harness-phase4")
    hp4.add_argument("--caches", type=Path, nargs="+", required=True, help="features_cache run folders")
    hp4.add_argument("--creator-content", type=Path, required=True)
    hp4.add_argument("--search-vectors", type=Path, required=True)
    hp4.add_argument("--config", type=Path, default=None)
    hm3 = sub.add_parser("harness-mq3")
    hm3.add_argument("--cache", type=Path, required=True, help="a features_cache run with category_<generation>")
    hm3.add_argument("--generation", required=True)
    hm3.add_argument("--config", type=Path, default=None)
    hoo = sub.add_parser("harness-on-off")
    hoo.add_argument("--caches", type=Path, nargs="+", required=True, help="features_cache run folders")
    hoo.add_argument("--generation", required=True)
    hoo.add_argument("--config", type=Path, default=None)
    hp5 = sub.add_parser("harness-phase5")
    hp5.add_argument("--cache", type=Path, required=True, help="the features_cache run with features_off")
    hp5.add_argument("--config", type=Path, default=None)
    hp6 = sub.add_parser("harness-phase6")
    hp6.add_argument("--cache", type=Path, required=True, help="the features_cache run with features_off")
    hp6.add_argument("--config", type=Path, default=None)
    hbl = sub.add_parser("harness-baselines")
    hbl.add_argument("--cache", type=Path, required=True, help="the features_cache run folder")
    hbl.add_argument("--config", type=Path, default=None)
    hb = sub.add_parser("harness-build-cache")
    hb.add_argument("--creator-content", type=Path, required=True, help="the creator_content run folder")
    hb.add_argument("--search-vectors", type=Path, required=True, help="the search_vectors_full run folder")
    hb.add_argument("--limit-campaigns", type=int, default=None)
    hb.add_argument("--splits-file", type=Path, default=None, help="the freeze splits_v1.json (held-out creators)")
    hb.add_argument("--generations", nargs="+", default=None, help="default: off old new oracle")
    hb.add_argument("--splits", nargs="+", default=None, help="campaign splits to build (default: all)")
    hb.add_argument("--category-variants", action="store_true", help="MQ3: write the summary-based category_fit")
    hb.add_argument("--config", type=Path, default=None)
    hp7f = sub.add_parser("harness-phase7-facts")
    hp7f.add_argument("--search-vectors", type=Path, required=True, help="the search_vectors_full run folder")
    hp7f.add_argument("--splits-file", type=Path, default=None)
    hp7f.add_argument("--config", type=Path, default=None)
    rcd = sub.add_parser("rebuild-creator-documents")
    rcd.add_argument("--search-vectors", type=Path, required=True, help="the search_vectors_full run folder (M34)")
    rcd.add_argument("--config", type=Path, default=None)
    hp7 = sub.add_parser("harness-phase7")
    hp7.add_argument("--cache", type=Path, required=True, help="features_cache run with off / old / new (R4 off)")
    hp7.add_argument("--r4-production", type=Path, required=True, help="features_cache run, R4 production (validation)")
    hp7.add_argument("--r4-mapped", type=Path, required=True, help="features_cache run, R4 mapped (validation)")
    hp7.add_argument("--facts", type=Path, required=True)
    hp7.add_argument("--documents", type=Path, required=True)
    hp7.add_argument("--search-vectors", type=Path, required=True)
    hp7.add_argument("--creator-content", type=Path, required=True)
    hp7.add_argument("--timing-runs", type=Path, nargs="+", required=True)
    hp7.add_argument("--config", type=Path, default=None)
    hp8r = sub.add_parser("harness-phase8-record")
    hp8r.add_argument("--config", type=Path, default=None)
    hp8t = sub.add_parser("harness-phase8-test")
    hp8t.add_argument("--record-sha256", required=True, help="the SHA-256 of the approved selection record")
    hp8t.add_argument("--config", type=Path, default=None)
    msn = sub.add_parser("matching-snapshot")
    msn.add_argument("--config", type=Path, default=None)
    svf = sub.add_parser("rebuild-search-vectors-full")
    svf.add_argument("--config", type=Path, default=None)
    cc_ = sub.add_parser("rebuild-creator-content")
    for name in ("posts-dir", "output01-dir", "db-inputs", "old-output01", "old-aux", "new", "oracle"):
        cc_.add_argument(f"--{name}", type=Path, required=True)
    cc_.add_argument("--config", type=Path, default=None)
    for x in (b, r, c, bt, sl, tc, bl, ins, fr):
        x.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = p.parse_args(argv)
    fn = {"inventory": inventory, "judge-build": judge_build, "judge-record": judge_record,
          "judge-compare": judge_compare, "judge-build-test": judge_build_test,
          "judge-seal": judge_seal, "judge-test-compare": judge_test_compare,
          "judge-build-label": judge_build_label, "judge-insert": judge_insert,
          "dataset-freeze": dataset_freeze, "rebuild-export": rebuild_export,
          "rebuild-new": rebuild_new, "rebuild-parity": rebuild_parity,
          "rebuild-oracle": rebuild_oracle, "rebuild-old-aux": rebuild_old_aux,
          "rebuild-db-inputs": rebuild_db_inputs, "rebuild-search-vectors": rebuild_search_vectors,
          "rebuild-search-vectors-full": rebuild_search_vectors_full,
          "harness-build-cache": harness_build_cache, "harness-baselines": harness_baselines,
          "harness-phase4": harness_phase4, "harness-mq3": harness_mq3,
          "harness-on-off": harness_on_off, "harness-phase5": harness_phase5,
          "harness-phase6": harness_phase6, "harness-phase7-facts": harness_phase7_facts,
          "rebuild-creator-documents": rebuild_creator_documents, "harness-phase7": harness_phase7,
          "harness-phase8-record": harness_phase8_record, "harness-phase8-test": harness_phase8_test,
          "matching-snapshot": matching_snapshot,
          "rebuild-creator-content": rebuild_creator_content}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
