"""Matching v2 CLI (thin; the logic is in app.ml.training.matching_v2).

    cd backend
    python -m scripts.matching_v2 post-dates                   (read-only, local DB: post id -> published_at)
    python -m scripts.matching_v2 p2 --dates-run <post_dates run folder>
    python -m scripts.matching_v2 p3a-cards        (draws the judge sets; read-only, local DB: card facts)
    python -m scripts.matching_v2 p3a-sheet --cards-run <p3a_cards run>      (the check-set rating page, Rule H)
    python -m scripts.matching_v2 p3a-judge --cards-run <run> --set dev|check --file <judge output .json>
    python -m scripts.matching_v2 second-judge-export                   (N09: paste-in file for another AI)
    python -m scripts.matching_v2 second-judge-import --file <answer> --model "<name / version>" [--complete]
    python -m scripts.matching_v2 p3b-gate2 --model "<second judge>"   (opens the N08 seal; Gate 2, RQ2 part 1)

`post-dates` reads only `creator_content_items.id, published_at` from the local database (refused otherwise) in a
READ ONLY transaction and writes them to a private run folder. `p2` reads files only. Outputs go to private run
folders under .local/evidence/matching_v2/runs; nothing is written to the database.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]


def post_dates(args) -> dict:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.matching_experiment.db_guard import require_local_settings
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2.config import P2Config
    from scripts.content_intelligence import connection_session

    config = P2Config()
    require_local_settings()
    with connection_session() as db:
        db.execute(text("set transaction read only"))
        if db.execute(text("show transaction_read_only")).scalar() != "on":
            raise SystemExit("could not open a read-only transaction")
        rows = [{"post_id": str(r[0]), "published_at": r[1]}
                for r in db.execute(text("SELECT id, published_at FROM creator_content_items ORDER BY id"))]
        db.rollback()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "post_dates", config) as run:
        path = run.folder / "post_dates.parquet"
        pq.write_table(pa.Table.from_pylist(rows, schema=pa.schema(
            [("post_id", pa.string()), ("published_at", pa.timestamp("us", tz="UTC"))])), path)
        (run.folder / "SHA256SUMS").write_text(f"{sha256_file(path)}  {path.name}\n")
        run.metrics = {"posts": len(rows), "without_date": sum(r["published_at"] is None for r in rows)}
        run.outputs = [path]
    return {"run": run.folder.name, **run.metrics}


def p2(args) -> dict:
    from app.ml.training.matching_v2 import p2 as runner
    from app.ml.training.matching_v2.config import P2Config

    config = P2Config()
    dates = Path(args.dates_run) / "post_dates.parquet"
    runner.verify(dates)

    def encoder():
        from app.ml.inference.content_encoder import PinnedContentEncoder

        return PinnedContentEncoder(REPO_ROOT / config.encoder_dir)

    folder = runner.run(REPO_ROOT, dates, encoder, config)
    return {"run": folder.name, "timings": json.loads((folder / "timings.json").read_text())}


JUDGE_DIR = ".local/evidence/matching_v2/judge"
CHECK_SEED = "matching-v2-judge-check"
DEV_SEED = "matching-v2-judge-dev"
CHECK_BATCH = 25


def _read_only_local():
    from contextlib import contextmanager

    from sqlalchemy import text

    from app.ml.training.matching_experiment.db_guard import require_local_settings
    from scripts.content_intelligence import connection_session

    @contextmanager
    def session():
        require_local_settings()
        with connection_session() as db:
            db.execute(text("set transaction read only"))
            if db.execute(text("show transaction_read_only")).scalar() != "on":
                raise SystemExit("could not open a read-only transaction")
            yield db
            db.rollback()

    return session()


def p3a_cards(args) -> dict:
    """Draw the check set, dev pairs and worked-example pairs from the v1 usable train pairs; read the card facts
    (read-only); write the cards and the judge's blind batch files to a private run folder."""
    import csv
    from collections import Counter

    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2 import cards as cd
    from app.ml.training.matching_v2 import judge_sets as js
    from app.ml.training.matching_v2.config import P2Config
    from app.repositories.pair_card_repo import PairCardRepository

    harness = load_config(None).harness
    labels_file = REPO_ROOT / harness.labels_file
    if sha256_file(labels_file) != harness.labels_sha256:
        raise SystemExit("label file differs from the frozen dataset v1")
    with labels_file.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["label_source"] in js.SOURCES and r["ml_split"] == "train"
                and r["use"] == "usable"]
    check = js.check_set(rows, CHECK_SEED)
    dev, examples = js.dev_and_examples(rows, check, DEV_SEED)
    sets = {"check": check, "dev": dev, "examples": examples}
    pairs = []
    for name, chosen in sets.items():
        order = sorted(chosen, key=lambda r: js._rng(name, r["campaign_id"], r["creator_id"]).random())
        prefix = {"check": "c", "dev": "d", "examples": "e"}[name]
        for n, r in enumerate(order, 1):
            pairs.append({"card_id": f"{prefix}{n:03d}", "set": name, "campaign_id": r["campaign_id"],
                          "creator_id": r["creator_id"], "label_source": r["label_source"],
                          "v1_brand": int(r["brand_rating"]), "v1_creator": int(r["creator_rating"])})
    campaign_ids = sorted({p["campaign_id"] for p in pairs})
    creator_ids = sorted({p["creator_id"] for p in pairs})
    with _read_only_local() as db:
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
    missing = [p["card_id"] for p in pairs if p["campaign_id"] not in campaigns or p["creator_id"] not in creators]
    if missing:
        raise SystemExit(f"{len(missing)} pairs have no card facts")
    config = P2Config()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p3a_cards", config, inputs=[labels_file]) as run:
        cards = {p["card_id"]: cd.card(campaigns[p["campaign_id"]], creators[p["creator_id"]],
                                       posts.get(p["creator_id"], [])) for p in pairs}
        (run.folder / "pairs.json").write_text(json.dumps(pairs, indent=1) + "\n")
        (run.folder / "cards.json").write_text(json.dumps(cards, indent=1, ensure_ascii=False) + "\n")
        files = []
        for name in ("dev", "examples"):
            ids = [p["card_id"] for p in pairs if p["set"] == name]
            path = run.folder / f"judge_{name}.txt"
            path.write_text("\n".join(cd.judge_text(i, cards[i]) for i in ids), encoding="utf-8")
            files.append(path)
        check_ids = [p["card_id"] for p in pairs if p["set"] == "check"]
        for b in range(0, len(check_ids), CHECK_BATCH):
            path = run.folder / f"judge_check_{b // CHECK_BATCH + 1}.txt"
            path.write_text("\n".join(cd.judge_text(i, cards[i]) for i in check_ids[b:b + CHECK_BATCH]),
                            encoding="utf-8")
            files.append(path)
        recent = [len(cd.recent_posts(posts.get(p["creator_id"], []))) for p in pairs]
        run.metrics = {"sets": {k: len(v) for k, v in sets.items()},
                       "check_strata": js.strata_table(check), "dev_strata": js.strata_table(dev),
                       "example_strata": js.strata_table(examples),
                       "check_campaigns": len({r["campaign_id"] for r in check}),
                       "check_creators": len({r["creator_id"] for r in check}),
                       "recent_posts_per_card": dict(sorted(Counter(recent).items())),
                       "card_chars_median": sorted(len(c["campaign"]) + len(c["creator"]) for c in cards.values())[
                           len(cards) // 2]}
        all_files = [run.folder / "pairs.json", run.folder / "cards.json", *files]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in all_files))
        run.outputs = all_files
    return {"run": run.folder.name, **run.metrics}


RUBRIC_PANEL = [
    'Brand side: "Would this brand want this creator for this campaign?" 0 No, 1 Weak, 2 Good, 3 Excellent.',
    'Creator side: "Would this creator accept this campaign?" 0 Refuse, 1 Unlikely, 2 Likely, 3 Would jump at it.',
    "Read the whole card on both sides and weigh everything it shows, as a person in that role would. No single "
    "fact decides a rating on its own.",
    "Rate only what the card shows; do not guess facts that are not on it.",
    "Tick unsure when the card does not give enough to rate with confidence (still give both ratings).",
]
HOW_TO_CHECK = [
    "Use Chrome or Firefox.",
    "Always open this page from the same file location: the saved marks belong to this file's place on disk.",
    "Press Export at the end of every session and keep the downloaded file.",
    "Each item is one campaign (left) and one creator (right). Give a brand-side and a creator-side rating, 0-3; "
    "the rubric is in the panel below.",
    "Tick unsure when the card does not give enough; the note is optional.",
    "An item counts as done when both ratings are given.",
]


def p3a_sheet(args) -> dict:
    """The check-set rating page (Rule H, N03): campaign and creator cards side by side, exactly as the judge sees
    them; blind (seeded order, no v1 or judge ratings)."""
    from app.ml.training.human_sheets.files import build_folder

    folder = Path(args.cards_run)
    pairs = json.loads((folder / "pairs.json").read_text())
    cards = json.loads((folder / "cards.json").read_text())
    items = [{"ref": p["card_id"], "blocks": [{"label": "Campaign", "text": cards[p["card_id"]]["campaign"]},
                                               {"label": "Creator", "text": cards[p["card_id"]]["creator"]}]}
             for p in pairs if p["set"] == "check"]
    spec = {"sheet_id": "judge_check_v1", "title": "Matching v2 · judge check set (Gate 2)", "seed": "judge-check-sheet-v1",
            "how_to": HOW_TO_CHECK, "panels": [{"title": "Rubric", "lines": RUBRIC_PANEL}], "block_columns": 2,
            "fields": [
                {"name": "brand_rating", "label": "Brand side: would this brand want this creator?", "kind": "rating",
                 "options": [0, 1, 2, 3], "option_labels": {"0": "No", "1": "Weak", "2": "Good", "3": "Excellent"}},
                {"name": "creator_rating", "label": "Creator side: would this creator accept?", "kind": "rating",
                 "options": [0, 1, 2, 3],
                 "option_labels": {"0": "Refuse", "1": "Unlikely", "2": "Likely", "3": "Would jump at it"}},
                {"name": "unsure", "label": "Unsure", "kind": "multi", "required": False, "max": 1,
                 "options": [{"value": "unsure", "label": "The card does not give enough to be sure"}]},
                {"name": "note", "label": "Note", "kind": "text", "required": False, "max_len": 300,
                 "help": "Optional."}],
            "items": items}
    out = build_folder(REPO_ROOT / JUDGE_DIR / "sheets", spec)
    manifest = json.loads((out / "manifest.json").read_text())
    (out / "cards_run.txt").write_text(folder.name + "\n")
    return {"page": str((out / manifest["page_file"]).relative_to(REPO_ROOT)), **manifest}


def p3a_judge(args) -> dict:
    """Validate one judge output file (all or nothing) and store it with its SHA-256. For the check set the
    stored file is the seal: only counts are reported, never ratings."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.labels.pair_cards import validate_batch

    folder = Path(args.cards_run)
    pairs = json.loads((folder / "pairs.json").read_text())
    wanted = [p["card_id"] for p in pairs if p["set"] == args.set]
    raw = Path(args.file).read_bytes()
    items = json.loads(raw.decode("utf-8"))
    if args.set == "control":
        wanted = [p["card_id"] for p in pairs if p["set"] == "check"]
    out_dir = REPO_ROOT / JUDGE_DIR / {"check": "sealed", "dev": "dev", "control": "control"}[args.set]
    out_dir.mkdir(parents=True, exist_ok=True)
    done = set()
    for f in sorted(out_dir.glob(f"{folder.name}_{args.set}_*.json")):
        done |= {x["card_id"] for x in json.loads(f.read_text())}
    errors = validate_batch(items, wanted, done)
    if errors:
        raise SystemExit("refused: " + "; ".join(errors[:20]))
    sha = hashlib.sha256(raw).hexdigest()
    target = out_dir / f"{folder.name}_{args.set}_{sha[:12]}.json"
    target.write_bytes(raw)
    rated = done | {x["card_id"] for x in items}
    record = {"set": args.set, "file": target.name, "sha256": sha, "items": len(items),
              "rated_so_far": len(rated), "of": len(wanted), "stored_at": datetime.now(UTC).isoformat()}
    with (out_dir / "SEALS.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps(record) + "\n")
    return record


CHECK_SHEET = f"{JUDGE_DIR}/sheets/sheet_judge_check_v1"
SECOND_DIR = f"{JUDGE_DIR}/second_judge"
SECOND_PARTS = 4


def _check_items() -> tuple[list[tuple[str, dict]], str]:
    """(key, card) in the check page's order, cards exactly as the Claude judge saw them, and the sheet hash."""
    from app.ml.training.human_sheets.files import load_sheet

    sheet_dir = REPO_ROOT / CHECK_SHEET
    sheet, digest = load_sheet(sheet_dir)
    key_map = json.loads((sheet_dir / "key_map.json").read_text())
    cards_run = REPO_ROOT / ".local/evidence/matching_v2/runs" / (sheet_dir / "cards_run.txt").read_text().strip()
    cards = json.loads((cards_run / "cards.json").read_text())
    items = [(i["key"], cards[key_map[i["key"]]]) for i in sheet["items"]]
    for (key, card), item in zip(items, sheet["items"], strict=True):
        if [b["text"] for b in item["blocks"]] != [card["campaign"], card["creator"]]:
            raise SystemExit(f"{key}: the page text differs from the judge's card")
    return items, digest


def second_judge_export(args) -> dict:
    """The paste-in files: all 100 cards in one file and in parts of 25, public rubric only."""
    from app.ml.training.matching_experiment.runs import sha256_file
    from app.ml.training.matching_v2 import second_judge as sj

    items, digest = _check_items()
    out = REPO_ROOT / SECOND_DIR
    out.mkdir(parents=True, exist_ok=True)
    files = [out / "second_judge_check_v1_all.txt"]
    files[0].write_text(sj.export_text(items), encoding="utf-8")
    size = len(items) // SECOND_PARTS
    for n in range(SECOND_PARTS):
        path = out / f"second_judge_check_v1_part{n + 1}of{SECOND_PARTS}.txt"
        path.write_text(sj.export_text(items[n * size:(n + 1) * size], (n + 1, SECOND_PARTS)), encoding="utf-8")
        files.append(path)
    sums = {f.name: sha256_file(f) for f in files}
    (out / "EXPORT_SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
    (out / "export_manifest.json").write_text(json.dumps(
        {"sheet_id": "judge_check_v1", "sheet_hash": digest, "items": len(items), "files": sums}, indent=1) + "\n")
    return {"folder": SECOND_DIR, "sheet_hash": digest, "files": sums}


def second_judge_import(args) -> dict:
    """Validate a second-judge answer against the check sheet's keys (all or nothing) and store it with its SHA-256
    and the model name / version given. Only counts are reported."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.matching_v2 import second_judge as sj

    items, digest = _check_items()
    keys = {k for k, _ in items}
    from app.ml.training.human_sheets import sheet as sh
    from app.ml.training.human_sheets.files import load_sheet

    raw = Path(args.file).read_bytes()  # read only; the original file is never changed
    try:
        text = raw.decode("utf-8")
        try:
            doc = json.loads(text)
        except ValueError:
            doc = sj.parse_answer(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise SystemExit(f"refused: {exc}") from exc
    kind = sj.detect(doc)
    if kind == "page_export":
        sheet, _ = load_sheet(REPO_ROOT / CHECK_SHEET)
        problems = sh.export_problems(doc, sheet, digest)
        if problems:
            raise SystemExit("refused: " + "; ".join(problems[:20]))
        answer = sj.from_page_export(doc)
    elif kind == "answer_list":
        answer = doc
    else:
        raise SystemExit("refused: neither a Rule H page export nor an answer list")
    out = REPO_ROOT / SECOND_DIR / "answers"
    out.mkdir(parents=True, exist_ok=True)
    model = args.model.strip()
    if not model:
        raise SystemExit("refused: give the model name / version")
    log = out / "IMPORTS.jsonl"
    previous = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    done = {k for r in previous if r["model"] == model for k in r["keys"]}
    problems = sj.answer_problems(answer, keys, done, require_reason=kind == "answer_list")
    if args.complete:
        problems += sj.coverage_problems(answer, keys)
    if problems:
        raise SystemExit("refused: " + "; ".join(problems[:20]))
    sha = hashlib.sha256(raw).hexdigest()
    (out / f"{sha[:12]}_raw{Path(args.file).suffix or '.txt'}").write_bytes(raw)
    (out / f"{sha[:12]}_answer.json").write_text(json.dumps(
        {"model": model, "format": kind, "rater_field": doc.get("rater") if isinstance(doc, dict) else None,
         "sheet_hash": digest, "raw_sha256": sha, "items": answer}, indent=1, ensure_ascii=False) + "\n")
    record = {"model": model, "format": kind, "raw_sha256": sha, "sheet_hash": digest, "items": len(answer),
              "keys": sorted(x["key"] for x in answer), "imported_at": datetime.now(UTC).isoformat()}
    with log.open("a", encoding="utf-8") as h:
        h.write(json.dumps(record) + "\n")
    rated = done | set(record["keys"])
    return {"model": model, "format": kind, "rater_field": doc.get("rater") if isinstance(doc, dict) else None,
            "raw_sha256": sha, "items": len(answer), "rated_so_far": len(rated), "of": len(keys),
            "unsure": sum(bool(x["unsure"]) for x in answer), "with_reason": sum(bool(x["reason"].strip()) for x in answer)}


SEAL_SHA256 = "500ae5615879d524c4903921a52317ade0a13e32fef7f1a9c80f0e9bee8f1959"  # N08


def p3b_gate2(args) -> dict:
    """Verify and open the N08 seal; Gate 2 (Claude judge vs the second judge, N09) and RQ2 part 1 (v2-card ratings
    vs the v1 labels of the same pairs). Files only; writes a private run folder."""
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2 import gate2 as g2
    from app.ml.training.matching_v2.config import P2Config

    sealed = REPO_ROOT / JUDGE_DIR / "sealed"
    seal_file = sealed / "SEAL_check_v1.json"
    if sha256_file(seal_file) != SEAL_SHA256:
        raise SystemExit("refused: the seal file differs from N08")
    seal = json.loads(seal_file.read_text())
    for name, digest in seal["files"].items():
        if sha256_file(sealed / name) != digest:
            raise SystemExit(f"refused: {name} differs from the seal")
    claude_by_card = {x["card_id"]: x for name in seal["files"] for x in json.loads((sealed / name).read_text())}
    sheet_dir = REPO_ROOT / CHECK_SHEET
    key_map = json.loads((sheet_dir / "key_map.json").read_text())
    keys = sorted(key_map)
    claude = {k: {"brand": claude_by_card[key_map[k]]["brand_rating"],
                  "creator": claude_by_card[key_map[k]]["creator_rating"],
                  "unsure": bool(claude_by_card[key_map[k]].get("unsure"))} for k in keys}
    answers = REPO_ROOT / SECOND_DIR / "answers"
    imports = [json.loads(x) for x in (answers / "IMPORTS.jsonl").read_text().splitlines()]
    mine = [r for r in imports if r["model"] == args.model]
    if not mine:
        raise SystemExit("refused: no import for this model")
    second = {}
    for r in mine:
        doc = json.loads((answers / f"{r['raw_sha256'][:12]}_answer.json").read_text())
        for x in doc["items"]:
            second[x["key"]] = {"brand": x["brand"], "creator": x["creator"], "unsure": bool(x["unsure"])}
    if set(second) != set(keys):
        raise SystemExit(f"refused: the second judge rated {len(second)} of {len(keys)} keys")
    cards_run = REPO_ROOT / ".local/evidence/matching_v2/runs" / (sheet_dir / "cards_run.txt").read_text().strip()
    pairs = {p["card_id"]: p for p in json.loads((cards_run / "pairs.json").read_text())}
    v1 = {k: {"brand": pairs[key_map[k]]["v1_brand"], "creator": pairs[key_map[k]]["v1_creator"]} for k in keys}
    source = {k: pairs[key_map[k]]["label_source"] for k in keys}
    gate = g2.compare(claude, second, keys)
    sure = [k for k in keys if not second[k]["unsure"]]
    both_sure = [k for k in sure if not claude[k]["unsure"]]
    out = {"seal_sha256": SEAL_SHA256, "second_judge_model": args.model,
           "second_judge_imports": [r["raw_sha256"] for r in mine], "pairs": len(keys),
           "unsure": {"claude": sum(v["unsure"] for v in claude.values()),
                      "second": sum(v["unsure"] for v in second.values())},
           "gate_2": {"claude_vs_second": gate, "decision": g2.gate_2(gate),
                      "sensitivity_second_not_unsure": g2.compare(claude, second, sure) if len(sure) > 2 else None,
                      "sensitivity_neither_unsure": g2.compare(claude, second, both_sure)
                      if len(both_sure) > 2 else None},
           "rq2_part1": {"second_vs_v1": g2.compare(v1, second, keys), "claude_vs_v1": g2.compare(v1, claude, keys),
                         "by_source": {s: {"second_vs_v1": g2.compare(v1, second, ks),
                                           "claude_vs_v1": g2.compare(v1, claude, ks)}
                                       for s in sorted(set(source.values()))
                                       for ks in [[k for k in keys if source[k] == s]] if len(ks) > 2}},
           "note": "AI-AI agreement measures consistency between judges, not correctness (N09)."}
    config = P2Config()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p3b_gate2", config,
                   inputs=[seal_file, *[sealed / n for n in seal["files"]], answers / "IMPORTS.jsonl"]) as run:
        (run.folder / "gate2.json").write_text(json.dumps(out, indent=1) + "\n")
        run.metrics = {"gate_2": out["gate_2"]["decision"]}
        run.outputs = [run.folder / "gate2.json"]
    return {"run": run.folder.name, **out}


def p3b_control_cards(args) -> dict:
    """RQ2 control (N11): the 100 check cards without the recent-posts section, in the judge's batches of 25."""
    from app.ml.training.matching_experiment.runs import sha256_file
    from app.ml.training.matching_v2 import cards as cd

    folder = Path(args.cards_run)
    pairs = json.loads((folder / "pairs.json").read_text())
    cards = json.loads((folder / "cards.json").read_text())
    out = REPO_ROOT / JUDGE_DIR / "control"
    out.mkdir(parents=True, exist_ok=True)
    ids = [p["card_id"] for p in pairs if p["set"] == "check"]
    sums = {}
    for b in range(0, len(ids), CHECK_BATCH):
        path = out / f"control_{b // CHECK_BATCH + 1}.txt"
        path.write_text("\n".join(cd.judge_text(i, cd.without_posts(cards[i])) for i in ids[b:b + CHECK_BATCH]),
                        encoding="utf-8")
        sums[path.name] = sha256_file(path)
    (out / "CARDS_SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
    return {"folder": str(out.relative_to(REPO_ROOT)), "cards": len(ids), "files": sums}


V1_RUNS = ".local/evidence/matching_experiment/content_rebuild/runs"
FEATURES_OFF = f"{V1_RUNS}/features_cache_20261130T200726Z_ca8e1a9d/features_off.parquet"
FEATURES_OFF_SHA256 = "0a44c97ef585ecba9c35a20f8d950ba1d6fc0ca721a6ad410581ffab763a05f1"
SELECTED_WEIGHTS = f"{V1_RUNS}/phase8_record_20261201T034917Z_3b204e04/selected_weights.json"
SELECTED_WEIGHTS_SHA256 = "6b50329f2892ae656638103e90de5c1d57c417b8d9e79aa0db0e7483ae3c2e33"
POOL_SEED = "matching-v2-val-pool"
LABEL_SEED = "matching-v2-judge-labels"


def p3b_label_cards(args) -> dict:
    """P3-B step 2 (N11): the train and validation pairs to label (check and dev pairs reused), the validation pool
    draw, card facts (read-only, local DB), cards and the judge's batches with drift repeats."""
    import csv
    from collections import Counter

    import pyarrow.parquet as pq
    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.content_understanding.pseudonym import (
        load_or_create_salt,
        pseudonymise,
        salt_path,
    )
    from app.ml.training.matching_experiment import scoring as sc
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.phase8 import read_weights
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2 import cards as cd
    from app.ml.training.matching_v2 import judge_sets as js
    from app.ml.training.matching_v2.config import P2Config
    from app.repositories.pair_card_repo import PairCardRepository

    harness = load_config(None).harness
    labels_file = REPO_ROOT / harness.labels_file
    for path, digest in ((labels_file, harness.labels_sha256), (REPO_ROOT / FEATURES_OFF, FEATURES_OFF_SHA256),
                         (REPO_ROOT / SELECTED_WEIGHTS, SELECTED_WEIGHTS_SHA256)):
        if sha256_file(path) != digest:
            raise SystemExit(f"{path.name} differs from its pinned SHA-256")
    if not salt_path().exists():
        raise SystemExit("the pseudonym salt file is missing")
    salt = load_or_create_salt()
    with labels_file.open(newline="", encoding="utf-8") as handle:
        labelled = [r for r in csv.DictReader(handle) if r["use"] == "usable" and r["label_source"] in
                    ("pairs-v4-ai-train", "pairs-v5-ai-train", "pairs-v4-ai-val", "pairs-v5-ai-val")]
    reused_run = Path(args.cards_run)
    reused = {(p["campaign_id"], p["creator_id"]): p["card_id"]
              for p in json.loads((reused_run / "pairs.json").read_text()) if p["set"] in ("check", "dev")}
    weights = read_weights(REPO_ROOT / SELECTED_WEIGHTS)
    table = pq.read_table(REPO_ROOT / FEATURES_OFF).to_pylist()
    val_rows = [r for r in table if r["split"] == "validation"]
    del table
    pool_rows = [r for r in sc.rescore(val_rows, weights, method="harmonic", gate_threshold=0.5)
                 if r["status"] in ("ELIGIBLE", "REVIEW") and not (r["label_sources"] or [])]
    pool: dict[str, list[dict]] = {}
    for r in pool_rows:
        pool.setdefault(r["campaign_id"], []).append({**r, "b0": r["sr"]})
    drawn = js.pool_draw(pool, POOL_SEED)
    with _read_only_local() as db:
        pid_to_id = {pseudonymise(str(c), salt): str(c)
                     for (c,) in db.execute(text("SELECT id FROM creator_profiles"))}
        pairs = []
        for r in labelled:
            split = "train" if r["label_source"].endswith("-train") else "validation"
            pairs.append({"split": split, "source": r["label_source"], "campaign_id": r["campaign_id"],
                          "creator_id": r["creator_id"], "v1_brand": int(r["brand_rating"]),
                          "v1_creator": int(r["creator_rating"])})
        for r in drawn:
            pairs.append({"split": "validation", "source": "pool-v2-val", "campaign_id": r["campaign_id"],
                          "creator_id": pid_to_id[r["creator_pid"]], "b0": r["b0"], "v1_brand": None,
                          "v1_creator": None})
        if len({(p["campaign_id"], p["creator_id"]) for p in pairs}) != len(pairs):
            raise SystemExit("a pair appears twice")
        for p in pairs:
            p["reused_card"] = reused.get((p["campaign_id"], p["creator_id"]))
        new = [p for p in pairs if not p["reused_card"]]
        for n, p in enumerate(sorted(new, key=lambda p: js._rng(LABEL_SEED, p["campaign_id"], p["creator_id"]).random()),
                              1):
            p["card_id"] = f"L{n:04d}"
        campaign_ids = sorted({p["campaign_id"] for p in new})
        creator_ids = sorted({p["creator_id"] for p in new})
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
    missing = [p["card_id"] for p in new if p["campaign_id"] not in campaigns or p["creator_id"] not in creators]
    if missing:
        raise SystemExit(f"{len(missing)} pairs have no card facts")
    cards = {p["card_id"]: cd.card(campaigns[p["campaign_id"]], creators[p["creator_id"]],
                                   posts.get(p["creator_id"], [])) for p in new}
    batches, repeats = js.label_queue([p["card_id"] for p in new], LABEL_SEED, 0.05, CHECK_BATCH)
    config = P2Config()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p3b_labels", config,
                   inputs=[labels_file, REPO_ROOT / FEATURES_OFF, REPO_ROOT / SELECTED_WEIGHTS]) as run:
        (run.folder / "pairs.json").write_text(json.dumps(pairs, indent=1) + "\n")
        (run.folder / "cards.json").write_text(json.dumps(cards, indent=1, ensure_ascii=False) + "\n")
        (run.folder / "batches.json").write_text(json.dumps({"batches": batches, "repeats": repeats,
                                                             "reused_from": reused_run.name}, indent=1) + "\n")
        bdir = run.folder / "batches"
        bdir.mkdir()
        files = []
        for n, ids in enumerate(batches, 1):
            path = bdir / f"batch_{n:03d}.txt"
            path.write_text("\n".join(cd.judge_text(i, cards[repeats.get(i, i)]) for i in ids), encoding="utf-8")
            files.append(path)
        all_files = [run.folder / "pairs.json", run.folder / "cards.json", run.folder / "batches.json", *files]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.relative_to(run.folder)}\n"
                                                       for f in all_files))
        run.metrics = {"reused": sum(bool(p["reused_card"]) for p in pairs), "new": len(new),
                       "repeats": len(repeats), "batches": len(batches),
                       "pool_campaigns": len(pool), "pool_drawn": len(drawn),
                       "pool_campaigns_under_5": sum(len(v) < 5 for v in pool.values())}
        run.metrics["pairs"] = {f"{a}/{b}": n for (a, b), n in sorted(Counter(
            (p["split"], p["source"]) for p in pairs).items())}
        run.outputs = all_files
    return {"run": run.folder.name, **run.metrics}


def p3b_label_import(args) -> dict:
    """Validate one judge batch of the labelling run (all or nothing) and store it with its SHA-256."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.labels.pair_cards import validate_batch

    folder = Path(args.run)
    plan = json.loads((folder / "batches.json").read_text())
    wanted = plan["batches"][args.batch - 1]
    out = folder / "labels"
    out.mkdir(exist_ok=True)
    done = set()
    for f in sorted(out.glob("batch_*.json")):
        done |= {x["card_id"] for x in json.loads(f.read_text())}
    raw = Path(args.file).read_bytes()
    items = json.loads(raw.decode("utf-8"))
    errors = validate_batch(items, wanted, done)
    if not errors and {x["card_id"] for x in items} != set(wanted):
        errors = [f"{len(set(wanted) - {x['card_id'] for x in items})} cards of the batch are missing"]
    if errors:
        raise SystemExit("refused: " + "; ".join(errors[:20]))
    sha = hashlib.sha256(raw).hexdigest()
    (out / f"batch_{args.batch:03d}_{sha[:12]}.json").write_bytes(raw)
    with (out / "IMPORTS.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps({"batch": args.batch, "sha256": sha, "items": len(items),
                            "imported_at": datetime.now(UTC).isoformat()}) + "\n")
    total = sum(len(b) for b in plan["batches"])
    return {"batch": args.batch, "items": len(items), "rated": len(done) + len(items), "of": total}


P2_RUN = ".local/evidence/matching_v2/runs/p2_20261201T115940Z_a4930041"


def p3b_control_report(args) -> dict:
    """RQ2 control (N11): Claude with posts (N08 seal) vs Claude without posts (content effect), by whether the
    creator's posts disagree with their profile category; and without posts vs the v1 labels (judge / prompt effect)."""
    import pyarrow.parquet as pq

    from app.core.taxonomy.normalise import normalise_categories
    from app.ml.training.content_understanding.pseudonym import load_or_create_salt, pseudonymise
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2 import gate2 as g2
    from app.ml.training.matching_v2.config import P2Config

    sealed = REPO_ROOT / JUDGE_DIR / "sealed"
    if sha256_file(sealed / "SEAL_check_v1.json") != SEAL_SHA256:
        raise SystemExit("refused: the seal file differs from N08")
    seal = json.loads((sealed / "SEAL_check_v1.json").read_text())
    with_posts = {x["card_id"]: x for n in seal["files"] for x in json.loads((sealed / n).read_text())}
    control_dir = REPO_ROOT / JUDGE_DIR / "control"
    control_files = sorted(control_dir.glob("*_control_*.json"))
    without = {x["card_id"]: x for f in control_files for x in json.loads(f.read_text())}
    folder = Path(args.cards_run)
    pairs = {p["card_id"]: p for p in json.loads((folder / "pairs.json").read_text()) if p["set"] == "check"}
    cards = json.loads((folder / "cards.json").read_text())
    keys = sorted(pairs)
    if set(without) != set(keys) or set(with_posts) != set(keys):
        raise SystemExit("refused: the control or sealed ratings do not cover the 100 check pairs")
    salt = load_or_create_salt()
    shares: dict[str, dict[str, float]] = {}
    for r in pq.read_table(REPO_ROOT / P2_RUN / "creator_profiles.parquet").to_pylist():
        if r["window"] == "all" and r["dimension"] == "subcategory":
            shares.setdefault(r["creator_pid"], {})[r["value"]] = r["share"]
    disagree = {}
    for k in keys:
        declared = {ref.category_id for ref in normalise_categories(g2.profile_categories(cards[k]["creator"]))}
        dominant = g2.dominant_category(shares.get(pseudonymise(pairs[k]["creator_id"], salt), {}))
        disagree[k] = None if dominant is None or not declared else dominant not in declared

    def as_ratings(src):
        return {k: {"brand": src[k]["brand_rating"], "creator": src[k]["creator_rating"]} for k in keys}

    a, b = as_ratings(without), as_ratings(with_posts)
    v1 = {k: {"brand": pairs[k]["v1_brand"], "creator": pairs[k]["v1_creator"]} for k in keys}
    groups = {"disagree": [k for k in keys if disagree[k] is True], "agree": [k for k in keys if disagree[k] is False]}
    out = {"pairs": len(keys), "unsure": {"with_posts": sum(bool(with_posts[k].get("unsure")) for k in keys),
                                          "without_posts": sum(bool(without[k].get("unsure")) for k in keys)},
           "disagree_counts": {g: len(v) for g, v in groups.items()} | {"unknown": sum(v is None for v in disagree.values())},
           "content_effect_without_vs_with": g2.compare(a, b, keys),
           "content_effect_by_group": {g: g2.compare(a, b, ks) for g, ks in groups.items() if len(ks) > 2},
           "judge_prompt_effect_v1_vs_without": g2.compare(v1, a, keys),
           "control_files": {f.name: sha256_file(f) for f in control_files}}
    config = P2Config()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p3b_control", config, inputs=control_files) as run:
        (run.folder / "control.json").write_text(json.dumps(out, indent=1) + "\n")
        run.outputs = [run.folder / "control.json"]
    return {"run": run.folder.name, **out}


def p3b_label_report(args) -> dict:
    """P3-B step 2 summary: label counts per split and source, positive rates (rating >= 2) per side, unsure rate,
    drift on the repeats (exact, within-one, quadratic kappa). Reused check / dev ratings are counted in."""
    from collections import Counter

    from app.ml.training.matching_v2 import gate2 as g2

    folder = Path(args.run)
    plan = json.loads((folder / "batches.json").read_text())
    pairs = json.loads((folder / "pairs.json").read_text())
    rated = {x["card_id"]: x for f in sorted((folder / "labels").glob("batch_*.json")) for x in json.loads(f.read_text())}
    reused_run = REPO_ROOT / ".local/evidence/matching_v2/runs" / plan["reused_from"]
    reused = {}
    for sub in ("sealed", "dev"):
        for f in sorted((REPO_ROOT / JUDGE_DIR / sub).glob(f"{reused_run.name}_*.json")):
            reused |= {x["card_id"]: x for x in json.loads(f.read_text())}
    rows = []
    for p in pairs:
        r = reused.get(p["reused_card"]) if p["reused_card"] else rated.get(p["card_id"])
        if r is not None:
            rows.append({**p, "brand": r["brand_rating"], "creator": r["creator_rating"], "unsure": bool(r["unsure"])})
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(f"{r['split']}/{r['source']}", []).append(r)
        groups.setdefault(r["split"], []).append(r)
    summary = {g: {"labels": len(v), "brand_positive": round(sum(x["brand"] >= 2 for x in v) / len(v), 3),
                   "creator_positive": round(sum(x["creator"] >= 2 for x in v) / len(v), 3),
                   "mutual_positive": round(sum(min(x["brand"], x["creator"]) >= 2 for x in v) / len(v), 3),
                   "unsure": round(sum(x["unsure"] for x in v) / len(v), 3)} for g, v in sorted(groups.items())}
    reps = [(rated[o], rated[r]) for r, o in plan["repeats"].items() if r in rated and o in rated]
    drift = None
    if len(reps) > 2:
        a = {str(i): {"brand": x["brand_rating"], "creator": x["creator_rating"]} for i, (x, _) in enumerate(reps)}
        b = {str(i): {"brand": y["brand_rating"], "creator": y["creator_rating"]} for i, (_, y) in enumerate(reps)}
        drift = g2.compare(a, b, sorted(a))
    total = sum(len(b) for b in plan["batches"])
    return {"pairs": len(pairs), "labelled_pairs": len(rows), "cards_rated": len(rated), "cards_total": total,
            "batches_done": len({f.name.split("_")[1] for f in (folder / "labels").glob("batch_*.json")}),
            "summary": summary, "repeats_rated": len(reps), "drift": drift,
            "distribution": {s: dict(sorted(Counter(r[s] for r in rows).items())) for s in ("brand", "creator")}}


V1_BASELINES_RUN = f"{V1_RUNS}/baselines_20261130T201835Z_ca8e1a9d"
V1_OFF_CACHE = f"{V1_RUNS}/features_cache_20261130T200726Z_ca8e1a9d"


def p4_parity(args) -> dict:
    """P4 step 5 first: B0 (= E5b-brand, content off) on the v1 labels through v1's own harness code and cache, into
    a v2 run folder; its metrics must equal v1's baselines run (M38) exactly. Nothing in v1's folders is written."""
    from app.core.matching.config import load_matching_config
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment import baselines as bl
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_v2.config import P2Config
    from scripts.matching_experiment import EXPECTED_LABEL_COUNTS, _salt

    config = load_config(None)
    h = config.harness
    labels_file = REPO_ROOT / h.labels_file
    labels = lb.load_frozen_labels(labels_file, h.labels_sha256, h.usable_flag)
    problems = lb.check_counts(labels, EXPECTED_LABEL_COUNTS)
    if problems:
        raise SystemExit("label counts differ from M18: " + "; ".join(problems))
    salt = _salt()
    configs = {"E5": load_matching_config("scoring-v1"), "E5b-brand": load_matching_config(h.scoring_name)}
    root = REPO_ROOT / P2Config().evidence_dir / "runs"
    cache = Path(args.cache) if args.cache else REPO_ROOT / V1_OFF_CACHE
    folder = bl.run_folder(cache, labels, lb.load_test_rows_m20(labels_file, h.labels_sha256),
                           lambda c: pseudonymise(c, salt), configs, root, config, inputs=[labels_file])
    mine = json.loads((folder / "metrics.json").read_text())
    v1 = json.loads((REPO_ROOT / V1_BASELINES_RUN / "metrics.json").read_text())
    diffs = sorted(k for k in set(mine) | set(v1) if mine.get(k) != v1.get(k))
    report = {"run": folder.name, "cache": cache.name, "v1_run": Path(V1_BASELINES_RUN).name, "exact": not diffs, "differing_keys": diffs,
              "b0_validation_mutual": mine["validation"]["E5b-brand"].get("mutual", {}).get("ndcg_mutual")
              if isinstance(mine["validation"]["E5b-brand"].get("mutual"), dict) else None,
              "b0_test_mutual": mine["test"]["E5b-brand"].get("ndcg_mutual")}
    (folder / "parity.json").write_text(json.dumps(report, indent=1) + "\n")
    if diffs:
        raise SystemExit("PARITY FAILED: " + json.dumps(report))
    return report


V1_CREATOR_CONTENT = f"{V1_RUNS}/creator_content_20261129T171131Z_3fae6280"
V1_SEARCH_VECTORS = f"{V1_RUNS}/search_vectors_full_20261130T190707Z_b73a6649"
V1_MAPPED_CACHE = f"{V1_RUNS}/features_cache_20261201T001258Z_fe25c825"


def _same_rows(a: list, b: list, skip: tuple = ("config_sha256",)) -> dict:
    """Row-by-row equality of two caches keyed by (split, campaign, creator), ignoring the config hash column."""
    key = lambda r: (r["split"], r["campaign_id"], r["creator_pid"])  # noqa: E731
    ia, ib = {key(r): r for r in a}, {key(r): r for r in b}
    common = set(ia) & set(ib)
    differing = sum(any(ia[k][c] != ib[k][c] for c in ia[k] if c not in skip and c in ib[k]) for k in common)
    return {"rows_a": len(a), "rows_b": len(b), "common": len(common), "differing_rows": differing}


def p4_base_cache(args) -> dict:
    """P4 base caches through v1's own builder (no edits to v1): content off and NEW with R4 on the M36 mapping
    (N11/spec: every content arm), all splits, into a v2 run folder (read-only, local DB). Checked against v1:
    content off must equal v1's content-off cache; NEW validation must equal v1's mapped cache (MQ8)."""
    from uuid import UUID

    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment.config import from_mapping, load_config, to_dict
    from app.ml.training.matching_v2.config import P2Config
    from scripts import _matching_experiment_db as edge
    from scripts.matching_experiment import _harness_context

    base = load_config(None)
    pools = ("train", "validation", "test") if args.train_pools else tuple(base.harness.pool_splits)
    config = from_mapping({**to_dict(base), "harness": {**to_dict(base.harness), "r4_language_shares": "mapped",
                                                        "pool_splits": list(pools)}})
    h = config.harness
    from app.ml.training.campaign_annotation.config import GoldConfig
    from app.ml.training.matching_experiment.runs import sha256_file

    splits_file = Path(args.splits_file)
    if sha256_file(splits_file) != GoldConfig().splits_sha256:
        raise SystemExit("splits file differs from v1 splits_v1.json")
    ctx = _harness_context(config, splits_file, REPO_ROOT / V1_SEARCH_VECTORS)
    plans = ctx["plans"](set(ctx["splits"]))
    pid_to_id = {p: UUID(c) for c, p in ctx["pid"].items()}
    generations = {"off": None, "new": fc.content_by_creator(REPO_ROOT / V1_CREATOR_CONTENT / "new",
                                                             config.creator_content, pid_to_id)}
    with _read_only_local() as db:
        folder = fc.build_run(plans, edge.campaign_loader(db, ctx["matching"]), generations, ctx["vectors"],
                              ctx["creator_key"], ctx["matching"], REPO_ROOT / P2Config().evidence_dir / "runs", config,
                              inputs=[REPO_ROOT / h.labels_file, splits_file])
    off = fc.read_cache(folder / "features_off.parquet")
    new = fc.read_cache(folder / "features_new.parquet")
    v1_off = fc.read_cache(REPO_ROOT / V1_OFF_CACHE / "features_off.parquet")
    v1_mapped = fc.read_cache(REPO_ROOT / V1_MAPPED_CACHE / "features_new.parquet")
    check = {"off_vs_v1_off": _same_rows(off, v1_off),
             "new_validation_vs_v1_mapped": _same_rows([r for r in new if r["split"] == "validation"], v1_mapped)}
    (folder / "v1_parity.json").write_text(json.dumps(check, indent=1) + "\n")
    # every v1 row must be present and identical (train pools only add rows, N13)
    ok = all(c["differing_rows"] == 0 and c["rows_b"] == c["common"] for c in check.values())
    if not ok:
        raise SystemExit("BASE CACHE DIFFERS FROM v1: " + json.dumps(check))
    return {"run": folder.name, "rows": {"off": len(off), "new": len(new)}, "v1_parity": check}


P4_BASE_DEFAULT = ".local/evidence/matching_v2/runs/features_cache_20261201T135028Z_f612d1a0"
P3B_LABELS = ".local/evidence/matching_v2/runs/p3b_labels_20261201T125324Z_a4930041"
P3A_CARDS = ".local/evidence/matching_v2/runs/p3a_cards_20261201T121046Z_a4930041"
WEIGHTS_FILE = "backend/app/ml/training/matching_v2/config/weights_v1_hand.json"


def _v2_labels(salt: bytes) -> dict:
    """(campaign_id, creator_pid) -> v2 judge label (N11), with the worked-example pairs flagged (N12)."""
    from app.ml.training.content_understanding.pseudonym import pseudonymise

    run = REPO_ROOT / P3B_LABELS
    plan = json.loads((run / "batches.json").read_text())
    rated = {x["card_id"]: x for f in sorted((run / "labels").glob("batch_*.json")) for x in json.loads(f.read_text())}
    reused = {}
    for sub in ("sealed", "dev"):
        for f in sorted((REPO_ROOT / JUDGE_DIR / sub).glob(f"{plan['reused_from']}_*.json")):
            reused |= {x["card_id"]: x for x in json.loads(f.read_text())}
    examples = {(p["campaign_id"], p["creator_id"]) for p in json.loads((REPO_ROOT / P3A_CARDS / "pairs.json").read_text())
                if p["set"] == "examples"}
    out = {}
    for p in json.loads((run / "pairs.json").read_text()):
        r = reused[p["reused_card"]] if p["reused_card"] else rated[p["card_id"]]
        out[(p["campaign_id"], pseudonymise(p["creator_id"], salt))] = {
            "brand": r["brand_rating"], "creator": r["creator_rating"], "unsure": bool(r["unsure"]),
            "source": p["source"], "exclude_from_training": (p["campaign_id"], p["creator_id"]) in examples}
    if sum(v["exclude_from_training"] for v in out.values()) != 6:
        raise SystemExit("expected the 6 worked-example pairs among the labels")
    return out


def _p4_context(config) -> dict:
    """Every per-campaign and per-creator input of the signals, from files."""
    import pyarrow.parquet as pq

    from app.ml.content.engagement import post_er
    from app.ml.training.matching_experiment.content_rebuild.post_facts import read_post_counts
    from app.ml.training.matching_v2 import campaign_text as ct
    from app.ml.training.matching_v2 import p2 as p2run
    from app.ml.training.matching_v2 import posts as po

    p2dir = REPO_ROOT / P2_RUN
    ann = REPO_ROOT / config.annotation_run
    fields = {r["campaign_id"]: ct.campaign_fields(r, config.min_campaign_confidence)
              for f in sorted(ann.glob("batch_*_annotations.jsonl")) for r in p2run.read_jsonl(f)}
    profiles: dict = {}
    for r in pq.read_table(p2dir / "creator_profiles.parquet").to_pylist():
        p = profiles.setdefault((r["creator_pid"], r["window"], r["dimension"]), {"shares": {}, "n": r["n"]})
        p["shares"][r["value"]] = r["share"]
    creator_of = {r["post_id"]: r["creator_pid"] for r in
                  pq.read_table(REPO_ROOT / config.posts_file, columns=["post_id", "creator_pid"]).to_pylist()}
    counts = read_post_counts(REPO_ROOT / ".local/evidence/matching_experiment/content_rebuild/runs/"
                                          "db_inputs_20261130T191104Z_b73a6649/post_facts.parquet")
    post_rates: dict = defaultdict(list)
    table = pq.read_table(REPO_ROOT / config.predictions_file).to_pylist()
    for pid_, rows in po.group_rows(table).items():
        v = po.post_values(rows)
        if v["status"] == "COMPLETED" and v["values"]["subcategory"]:
            pc = counts.get(pid_)
            post_rates[creator_of[pid_]].append((v["values"]["subcategory"][0][0], post_er(pc) if pc else None))
    del table
    vectors, where = p2run.load_vectors(REPO_ROOT, config)
    post_rows: dict = defaultdict(list)
    for r in pq.read_table(p2dir / "best_post_index.parquet").to_pylist():
        post_rows[r["creator_pid"]].append(where[r["post_id"]][2])

    def centres(jsonl: Path, npy: Path) -> dict:
        mat = np.load(npy)
        out: dict = defaultdict(list)
        for r in p2run.read_jsonl(jsonl):
            out[r["creator_pid"]].append(mat[int(r["row"])])
        return {k: np.vstack(v) for k, v in out.items()}

    idx = pq.read_table(REPO_ROOT / V1_SEARCH_VECTORS / "full" / "search_index.parquet").to_pylist()
    svec = np.load(REPO_ROOT / V1_SEARCH_VECTORS / "full" / "search_vectors.npy")
    texts = p2run.read_jsonl(p2dir / "campaign_texts.jsonl")
    tvec = np.load(p2dir / "campaign_text_vectors.npy")
    return {"fields": fields, "profiles": profiles, "post_rates": dict(post_rates), "vectors": vectors,
            "post_rows": dict(post_rows),
            "centres": {"v1": centres(p2dir / "v1_category_clusters" / "clusters.jsonl",
                                      p2dir / "v1_category_clusters" / "centroids.npy"),
                        "v2a": centres(p2dir / "clusters_v2a.jsonl", p2dir / "centroids_v2a.npy"),
                        "v2b": centres(p2dir / "clusters_v2b.jsonl", p2dir / "centroids_v2b.npy")},
            "campaign_vectors": {"brief": {r["key"]: svec[r["row"]] for r in idx if r["kind"] == "campaign"},
                                 "text": {t["campaign_id"]: tvec[t["row"]] for t in texts}}}


def p4_caches(args) -> dict:
    """P4: signals and feature caches for B0, B1, V1, C, V2a, V2b with the v2 judge labels attached; weights config
    written and hashed; coverage and positive / negative distributions reported. Files only."""
    from app.ml.training.matching_experiment import features_cache as fc
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import stage
    from app.ml.training.matching_v2 import p4 as p4run
    from app.ml.training.matching_v2.config import P2Config

    config = P2Config()
    salt = _salt_v2()
    weights_path = REPO_ROOT / WEIGHTS_FILE
    selected = json.loads((REPO_ROOT / SELECTED_WEIGHTS).read_text())
    doc = p4run.weights_doc(selected)
    weights_path.parent.mkdir(parents=True, exist_ok=True)
    weights_path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    base = Path(args.base) if args.base else REPO_ROOT / P4_BASE_DEFAULT
    inputs = [base / "features_off.parquet", base / "features_new.parquet", weights_path]
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p4_caches", config, inputs=inputs) as run:
        t = run.timings
        with stage("load", t) as s:
            off = fc.read_cache(base / "features_off.parquet")
            mapped = {p4run.key(r): {f: r[f] for f in p4run.MAPPED_FIELDS}
                      for r in fc.read_cache(base / "features_new.parquet")}
            labels = _v2_labels(salt)
            ctx = _p4_context(config)
            s.items = len(off)
        report: dict = {"weights_file": WEIGHTS_FILE, "weights_sha256": sha256_file(weights_path),
                        "weights_canonical_sha256": p4run.canonical_sha(doc), "arms": {}}
        files = []
        for name in ("B0", "B1", *p4run.ARMS):
            with stage(f"arm_{name}", t, disk_path=run.folder) as s:
                if name == "B0":
                    rows = [dict(r, arm="B0") for r in off]
                elif name == "B1":
                    rows = [dict(r, arm="B1") for r in fc.read_cache(base / "features_new.parquet")]
                else:
                    rows = p4run.build_arm(name, off, mapped, doc, ctx)
                p4run.attach_labels(rows, labels)
                path = run.folder / f"features_{name}.parquet"
                p4run.write_rows(rows, path)
                files.append(path)
                sigs = p4run.ARMS.get(name, {}).get("signals", ())
                del_rows = rows
                report["arms"][name] = {"rows": len(rows), "bytes": path.stat().st_size, "counts": p4run.counts(rows),
                                        "labelled": sum(r["v2_brand"] is not None for r in rows),
                                        "coverage": p4run.coverage(rows, sigs) if sigs else None,
                                        "distributions": p4run.distributions(rows, sigs) if sigs else None}
                s.items = len(rows)
                del rows, del_rows
        labelled_keys = set(labels)
        cached = {(r["campaign_id"], r["creator_pid"]) for r in off if r["split"] != "test"}
        report["labels"] = {"v2_labels": len(labels), "in_cache": len(labelled_keys & cached),
                            "not_in_cache": len(labelled_keys - cached),
                            "excluded_from_training": sum(v["exclude_from_training"] for v in labels.values())}
        report["inputs_missing"] = {
            "cache_campaigns_without_annotation": len({r["campaign_id"] for r in off} - set(ctx["fields"])),
            "cache_creators_without_profile": len({r["creator_pid"] for r in off} -
                                                  {k[0] for k in ctx["profiles"]})}
        (run.folder / "report.json").write_text(json.dumps(report, indent=1) + "\n")
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        run.metrics = {k: v for k, v in report.items() if k != "arms"}
        run.outputs = files + [run.folder / "report.json"]
    return {"run": run.folder.name}


def _salt_v2() -> bytes:
    from app.ml.training.content_understanding.pseudonym import load_or_create_salt, salt_path

    if not salt_path().exists():
        raise SystemExit("the pseudonym salt file is missing")
    return load_or_create_salt()


P4_CACHES = ".local/evidence/matching_v2/runs/p4_caches_20261201T143718Z_a4930041"
P5_ARMS = ("B0", "B1", "V1", "C", "V2a", "V2b")


def _arm_rows(name: str) -> list[dict]:
    """An arm's validation rows and its labelled train rows (the rest of the train pools is not needed in P5)."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    t = pq.read_table(REPO_ROOT / P4_CACHES / f"features_{name}.parquet")
    keep = pc.or_(pc.equal(t["split"], "validation"),
                  pc.and_(pc.equal(t["split"], "train"), pc.invert(pc.is_null(t["v2_brand"]))))
    return t.filter(keep).to_pylist()


def p5(args) -> dict:
    """P5: V1 vs B0, then C, V2a, V2b, V3 each vs the winner so far under the v1 rule (v2 sources); B1 as reference;
    secondary views; S8 / S9 separation; ablations on the final winner; RQ2 part 2; provisional configuration."""
    import csv

    import pyarrow.parquet as pq

    from app.core.taxonomy.normalise import normalise_categories
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import stage
    from app.ml.training.matching_v2 import gate2 as g2
    from app.ml.training.matching_v2 import p5 as m
    from app.ml.training.matching_v2.config import P2Config

    config = P2Config()
    resamples = load_config(None).harness.resamples_validation
    salt = _salt_v2()
    weights = json.loads((REPO_ROOT / WEIGHTS_FILE).read_text())
    if sha256_file(REPO_ROOT / WEIGHTS_FILE) != args.weights_sha256:
        raise SystemExit("weights file differs from N13")
    selected = json.loads((REPO_ROOT / SELECTED_WEIGHTS).read_text())
    hand = {"B0": selected["brand"], "B1": selected["brand"],
            "V1": weights["brand"]["five_signals"]["weights"], "C": weights["brand"]["five_signals"]["weights"],
            "V2a": weights["brand"]["six_signals"]["weights"], "V2b": weights["brand"]["six_signals"]["weights"]}
    signals = {"B0": (), "B1": (), "V1": ("S1", "S5", "S6", "S9", "S10"), "C": ("S1", "S5", "S6", "S9", "S10"),
               "V2a": ("S1", "S5", "S6", "S8", "S9", "S10"), "V2b": ("S1", "S5", "S6", "S8", "S9", "S10")}
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p5", config,
                   inputs=[REPO_ROOT / P4_CACHES / "report.json", REPO_ROOT / WEIGHTS_FILE]) as run:
        t = run.timings
        with stage("load", t) as st:
            val, train, ratings = {}, {}, None
            for name in P5_ARMS:
                rows, r = m.with_v2_labels(_arm_rows(name))
                val[name] = [x for x in rows if x["split"] == "validation"]
                train[name] = [x for x in rows if x["split"] == "train"]
                ratings = r if ratings is None else ratings
            val_ratings = {k: v for k, v in ratings.items() if k[2] in m.SOURCES["combined"]}
            train_ratings = {k: v for k, v in ratings.items() if k[2] not in m.SOURCES["combined"]}
            st.items = len(val["B0"])
        # secondary views (pre-registered): annotated campaigns (N13), specialist / rest (N12), not unsure, consensus
        annotated = {r["campaign_id"] for f in sorted((REPO_ROOT / config.annotation_run).glob("batch_*_annotations.jsonl"))
                     for r in (json.loads(x) for x in f.read_text().splitlines() if x.strip())}
        shares: dict = {}
        for r in pq.read_table(REPO_ROOT / P2_RUN / "creator_profiles.parquet").to_pylist():
            if r["window"] == "all" and r["dimension"] == "subcategory":
                shares.setdefault(r["creator_pid"], {})[r["value"]] = r["share"]
        spec_of = {pid: m.specialist(s) for pid, s in shares.items()}
        unsure = {(r["campaign_id"], r["creator_pid"]) for r in val["B0"] if r.get("v2_unsure")}
        h = load_config(None).harness
        with (REPO_ROOT / h.labels_file).open(newline="", encoding="utf-8") as handle:
            v1_lab = {(r["campaign_id"], pseudonymise(r["creator_id"], salt)): (int(r["brand_rating"]),
                                                                              int(r["creator_rating"]))
                      for r in csv.DictReader(handle) if r["use"] == "usable"
                      and r["label_source"] in ("pairs-v4-ai-val", "pairs-v5-ai-val")}
        consensus = {k for k, v in val_ratings.items() if (k[0], k[1]) in v1_lab
                     and abs(v1_lab[(k[0], k[1])][0] - v.brand) <= 1 and abs(v1_lab[(k[0], k[1])][1] - v.creator) <= 1}
        views = {"annotated_only": lambda k: k[0] in annotated,
                 "specialist": lambda k: spec_of.get(k[1]) is True,
                 "non_specialist": lambda k: spec_of.get(k[1]) is False,
                 "not_unsure": lambda k: (k[0], k[1]) not in unsure,
                 "consensus_v1_v2": lambda k: k in consensus}
        view_sizes = {v: sum(map(f, val_ratings)) for v, f in views.items()}

        def compare(a_rows, b_rows):
            full = m.comparison(a_rows, b_rows, val_ratings, resamples)
            sec = {v: m.headline(m.comparison(a_rows, b_rows, m.filter_ratings(val_ratings, f), resamples))
                   for v, f in views.items()}
            return {"headline": m.headline(full), "full": full, "secondary": sec}

        report: dict = {"resamples": resamples, "weights_sha256": args.weights_sha256, "view_sizes": view_sizes,
                        "labels": {"validation": len(val_ratings), "train": len(train_ratings)}, "steps": []}
        winner = "B0"
        winner_rows = val["B0"]
        with stage("sequence", t):
            for name in ("V1", "C", "V2a", "V2b"):
                res = compare(winner_rows, val[name])
                adopt = bool(res["headline"]["adopt"])
                report["steps"].append({"step": f"{name} vs {winner}", "adopted": adopt, **res})
                if adopt:
                    winner, winner_rows = name, val[name]
        with stage("v3", t):
            fit = m.v3(train[winner], train_ratings, val[winner], val_ratings, hand[winner], resamples)
            v3_rows = m.rescore(val[winner], fit["brand"])
            res = compare(winner_rows, v3_rows)
            adopt = bool(res["headline"]["adopt"])
            report["v3"] = {"base_arm": winner, "fit": fit}
            report["steps"].append({"step": f"V3 ({winner} signals, learned) vs {winner}", "adopted": adopt, **res})
            final, final_rows = (f"V3[{winner}]", v3_rows) if adopt else (winner, winner_rows)
            final_brand = fit["brand"] if adopt else hand[winner]
        with stage("reference", t):
            report["b1_vs_b0"] = compare(val["B0"], val["B1"])
        with stage("separation", t):
            report["separation"] = {a: {s: m.separation(val[a], val_ratings, s) for s in ("S8", "S9") if s in signals[a]}
                                    for a in ("V1", "C", "V2a", "V2b")}
        with stage("ablations", t):
            sig = signals[winner]
            abl = {}
            if sig:
                groups = {f"without_{s}": (s,) for s in sig}
                groups["without_label_shares"] = tuple(s for s in ("S1", "S5", "S6", "S10") if s in sig)
                groups["without_similarity"] = tuple(s for s in ("S8", "S9") if s in sig)
                for g, miss in groups.items():
                    if miss:
                        abl[g] = m.headline(m.comparison(final_rows, m.rescore(final_rows, final_brand, miss),
                                                         val_ratings, resamples, rule=False))
            report["ablations"] = {"final": final, "results": abl}
        with stage("rq2_part2", t):
            v2 = {(k[0], k[1]): {"brand": int(v.brand), "creator": int(v.creator)} for k, v in val_ratings.items()
                  if (k[0], k[1]) in v1_lab}
            v1 = {k: {"brand": v1_lab[k][0], "creator": v1_lab[k][1]} for k in v2}
            cards = {}
            for run_dir in (REPO_ROOT / P3B_LABELS, REPO_ROOT / P3A_CARDS):
                pairs = json.loads((run_dir / "pairs.json").read_text())
                texts = json.loads((run_dir / "cards.json").read_text())
                for p in pairs:
                    cid = p.get("card_id")
                    if cid in texts:
                        cards[pseudonymise(p["creator_id"], salt)] = texts[cid]["creator"]
            disagree = {}
            for pid in {k[1] for k in v2}:
                declared = {ref.category_id for ref in normalise_categories(g2.profile_categories(cards.get(pid, "")))}
                dom = g2.dominant_category(shares.get(pid, {}))
                disagree[pid] = None if dom is None or not declared else dom not in declared
            keys = sorted(v2)
            groups = {"all": keys, "posts_disagree": [k for k in keys if disagree.get(k[1]) is True],
                      "posts_agree": [k for k in keys if disagree.get(k[1]) is False],
                      "specialist": [k for k in keys if spec_of.get(k[1]) is True],
                      "non_specialist": [k for k in keys if spec_of.get(k[1]) is False]}
            report["rq2_part2"] = {g: {"pairs": len(ks), **(g2.compare(v1, v2, ks) if len(ks) > 2 else {})}
                                   for g, ks in groups.items()}
        report["final"] = {"arm": final, "brand_weights": final_brand, "winner_signals": list(signals[winner])}
        (run.folder / "p5.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
        run.metrics = {"steps": [{"step": s["step"], "adopted": s["adopted"]} for s in report["steps"]],
                       "final": final}
        run.outputs = [run.folder / "p5.json"]
    return {"run": run.folder.name, **run.metrics}


GOLD_IMPORT = ".local/evidence/matching_v2/gold/sheets/sheet_gold_briefs_v1/imports/47ca6432fcbd_marks_by_ref.json"


def p5b(args) -> dict:
    """N15 (descriptive): ablations on V2a, V3 on V2a's signals, arm G (gold campaign fields) on V2a."""
    import pyarrow.parquet as pq

    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import stage
    from app.ml.training.matching_v2 import p5 as m
    from app.ml.training.matching_v2.config import P2Config

    config = P2Config()
    resamples = load_config(None).harness.resamples_validation
    if sha256_file(REPO_ROOT / WEIGHTS_FILE) != args.weights_sha256:
        raise SystemExit("weights file differs from N13")
    hand = json.loads((REPO_ROOT / WEIGHTS_FILE).read_text())["brand"]["six_signals"]["weights"]
    sig = ("S1", "S5", "S6", "S8", "S9", "S10")
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p5b", config,
                   inputs=[REPO_ROOT / P4_CACHES / "report.json", REPO_ROOT / WEIGHTS_FILE, REPO_ROOT / GOLD_IMPORT]) as run:
        t = run.timings
        with stage("load", t):
            arms = {}
            ratings = {}
            for name in ("B0", "V2a"):
                rows, r = m.with_v2_labels(_arm_rows(name))
                arms[name] = rows
                ratings |= r
            val = {n: [x for x in rows if x["split"] == "validation"] for n, rows in arms.items()}
            train = {n: [x for x in rows if x["split"] == "train"] for n, rows in arms.items()}
            val_ratings = {k: v for k, v in ratings.items() if k[2] in m.SOURCES["combined"]}
            train_ratings = {k: v for k, v in ratings.items() if k[2] not in m.SOURCES["combined"]}
        report: dict = {"resamples": resamples}
        with stage("ablations", t):
            groups = {f"without_{s}": (s,) for s in sig}
            groups["without_label_shares"] = ("S1", "S5", "S6", "S10")
            groups["without_similarity"] = ("S8", "S9")
            report["ablations_on_V2a"] = {
                g: m.headline(m.comparison(val["V2a"], m.rescore(val["V2a"], hand, miss), val_ratings, resamples,
                                           rule=False)) for g, miss in groups.items()}
        with stage("v3_on_v2a", t):
            fit = m.v3(train["V2a"], train_ratings, val["V2a"], val_ratings, hand, resamples)
            v3_rows = m.rescore(val["V2a"], fit["brand"])
            report["v3_on_v2a"] = {"fit": fit,
                                   "vs_V2a": m.headline(m.comparison(val["V2a"], v3_rows, val_ratings, resamples)),
                                   "vs_B0": m.headline(m.comparison(val["B0"], v3_rows, val_ratings, resamples))}
        with stage("arm_g", t):
            gold = {cid: m.gold_fields(e["marks"]) for cid, e in json.loads((REPO_ROOT / GOLD_IMPORT).read_text()).items()}
            profiles: dict = {}
            for r in pq.read_table(REPO_ROOT / P2_RUN / "creator_profiles.parquet").to_pylist():
                pr = profiles.setdefault((r["creator_pid"], r["window"], r["dimension"]), {"shares": {}, "n": r["n"]})
                pr["shares"][r["value"]] = r["share"]
            rows_v2a = [x for x in arms["V2a"] if x["campaign_id"] in gold]
            rows_g = m.rescore(m.with_fields(rows_v2a, gold, profiles), hand)
            sources = sorted({k[2] for k in ratings})
            gr = {k: v for k, v in ratings.items() if k[0] in gold}
            per_split = {}
            for split, srcs in (("train", [s for s in sources if s.endswith("-train")]),
                                ("validation", list(m.SOURCES["combined"])), ("train_and_validation", sources)):
                per_split[split] = m.paired_all(rows_v2a, rows_g, gr, srcs, resamples)
            changed = sum(any(a[f"{s}__value"] != b[f"{s}__value"] for s in m.FIELD_SIGNALS)
                          for a, b in zip(rows_v2a, rows_g, strict=True) if a["scored"])
            report["arm_g_on_v2a"] = {"gold_campaigns": len(gold),
                                      "gold_campaigns_with_labels": len({k[0] for k in gr}),
                                      "labelled_pairs": len(gr), "scored_rows_with_changed_signals": changed,
                                      "results": per_split}
        (run.folder / "p5b.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
        run.outputs = [run.folder / "p5b.json"]
    return {"run": run.folder.name}


RECORD_FILE = "config/matching_v2_selection_record.json"
TEST_SEED = "matching-v2-test"
TEST_SHEET = f"{JUDGE_DIR}/sheets/sheet_judge_test_v1"
P5_RUN = ".local/evidence/matching_v2/runs/p5_20261201T145023Z_a4930041"
P5B_RUN = ".local/evidence/matching_v2/runs/p5b_20261201T152045Z_a4930041"


def _files_sha(paths) -> dict:
    from app.ml.training.matching_experiment.runs import sha256_file

    return {str(Path(p).relative_to(REPO_ROOT)): sha256_file(p) for p in sorted(paths)}


def p8a_record(args) -> dict:
    """Gate 3 (adapted, N09 / N11): the selection record with every input hash, written before any test pair is
    drawn. Aggregates and hashes only (no ids, briefs or labels)."""
    import subprocess

    from app.ml.training.matching_experiment.runs import sha256_file

    p4 = REPO_ROOT / P4_CACHES
    p2 = REPO_ROOT / P2_RUN
    ann = REPO_ROOT / ".local/evidence/matching_v2/campaign_annotation/runs/annotation_v2_1_20261201T071417Z_d02155fc"
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True,
                            check=True).stdout.strip()
    weights = json.loads((REPO_ROOT / WEIGHTS_FILE).read_text())
    record = {
        "record": "matching_v2_selection_record", "version": 1, "date": "2026-12-01", "code_commit": commit,
        "validated_against": "AI judges (Claude + second family), not humans (N09)",
        "selected": {
            "arm": "B0", "decided_by": "P5 under the v1 rule with sources v4 / v5 / pool (N14)",
            "configuration": {"content": "off", "category_fit": "profile categories (v1 M42)",
                              "brand_weights": "v1 selected weights (M51 = E5b-brand = scoring-v2)",
                              "brand_weights_file": _files_sha([REPO_ROOT / SELECTED_WEIGHTS]),
                              "creator_side": "hand (v1 M46)", "combination": "harmonic (v1 M49)",
                              "creator_gate": 0.5, "eligibility": "content off, R4 as v1 (M36)"}},
        "strongest_rejected": {
            "arm": "V2a", "why_rejected": "mutual +0.023 [+0.002, +0.045] but lower on v4 (-0.0002) and pool (-0.015)",
            "signals": weights["brand"]["six_signals"]["signals"], "dropped_signals": weights["dropped_signals"],
            "campaign_vector": "raw brief (v1 full search vectors, M34)", "clusters": "V2a subcategory clusters (P2, N07)",
            "eligibility": "R4 on the M36 mapping (N13)",
            "weights_file": {WEIGHTS_FILE: sha256_file(REPO_ROOT / WEIGHTS_FILE)},
            "brand_weights_key": "six_signals"},
        "inputs": {
            "spec_v1_1": _files_sha([REPO_ROOT / "docs/ml/matching-v2/MATCHING_V2_PLAN_SPEC.md"]),
            "preregistration": _files_sha([REPO_ROOT / "docs/ml/matching-v2/PREREGISTRATION_v2.md"]),
            "decisions_log": _files_sha([REPO_ROOT / "docs/ml/matching-v2/DECISIONS_matching_v2.md"]),
            "guide_v2_1": _files_sha([REPO_ROOT / "docs/ml/matching-v2/CAMPAIGN_ANNOTATION_GUIDE_v2_1.md"]),
            "annotations_v2_1": _files_sha(ann.glob("batch_*_annotations.jsonl")),
            "gold_import": _files_sha([REPO_ROOT / GOLD_IMPORT]),
            "p2": _files_sha([p2 / "creator_profiles.parquet", p2 / "clusters_v2a.jsonl", p2 / "centroids_v2a.npy",
                              p2 / "clusters_v2b.jsonl", p2 / "centroids_v2b.npy", p2 / "best_post_index.parquet",
                              p2 / "campaign_text_vectors.npy", p2 / "v1_category_clusters" / "centroids.npy"]),
            "caches": _files_sha([p4 / "features_B0.parquet", p4 / "features_V2a.parquet", p4 / "report.json"]),
            "base_cache": _files_sha([REPO_ROOT / ".local/evidence/matching_v2/runs/features_cache_20261201T140407Z_e7407259"
                                      / n for n in ("features_off.parquet", "features_new.parquet")]),
            "judge_prompt": _files_sha([REPO_ROOT / "docs/ml/matching-v2/JUDGE_PROMPT_v2.md",
                                        REPO_ROOT / JUDGE_DIR / "JUDGE_EXAMPLES_v2.md"]),
            "judge_labels": _files_sha((REPO_ROOT / P3B_LABELS / "labels").glob("batch_*.json")),
            "check_seal": _files_sha([REPO_ROOT / JUDGE_DIR / "sealed" / "SEAL_check_v1.json"]),
            "second_judge_check": _files_sha([REPO_ROOT / SECOND_DIR / "answers" / "567c61b6da3e_answer.json"]),
            "p5": _files_sha([REPO_ROOT / P5_RUN / "p5.json", REPO_ROOT / P5B_RUN / "p5b.json"]),
            "v1_labels": {".local/evidence/matching_experiment/dataset_v1/dataset_v1_frozen/pair_labels_v1.csv":
                          "9ccbc0779538628312d07f5af082aa6ff0089c609f5db0b1eba2f51849f3c317"}},
        "test_protocol": {
            "campaigns": "N02: the 15 gold test campaigns + 10 drawn from the remaining v1-human-labelled test campaigns, "
                         "stratified by brand vertical (as evenly as the verticals allow, smallest first), seeded",
            "pairs": "10 per campaign from its v1 human-labelled pairs (keys only; no rating read), seeded; all when fewer",
            "seed": TEST_SEED, "cards": "v2 content-aware cards, the P3 builder (N08)",
            "rater": "second-family AI judge (N09) on Rule H sheet judge_test_v1 (rule-h-3), N11 instructions",
            "scoring": {"compare": "V2a vs B0, paired", "targets": ["ndcg_mutual", "ndcg_brand", "ndcg_creator",
                                                                   "mismatch"],
                        "k": 5, "views": ["all", "in_sample", "clean"], "split": ["gold", "non_gold"],
                        "resamples": 2000, "guard": "B0 and V2a on v1's existing human test labels (M20 rows), same "
                                                    "25 campaigns, descriptive"},
            "script": "scripts.matching_v2 p8-test: refuses unless this record's SHA-256 matches, refuses a second run, "
                      "reads only the imported second-judge export"}}
    path = REPO_ROOT / RECORD_FILE
    path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return {"record": RECORD_FILE, "sha256": sha256_file(path), "code_commit": commit}


RECORD_SHA256 = "8e6513d869fbecc95d55c8851bb91b71085696a306346c26cdd719ee626172e9"  # N17
TEST_SOURCE_V2 = "v2-test"
HOW_TO_TEST = [
    "Use Chrome or Firefox.",
    "Always open this page from the same file location: the saved marks belong to this file's place on disk.",
    "Press Export at the end of every session and keep the downloaded file.",
    "Each item is one campaign (left) and one creator (right). Give a brand-side and a creator-side rating, 0-3; "
    "the rubric is in the panel below.",
    "Tick unsure only when the cards truly lack the information needed.",
    "Always give a best rating on both sides, even when unsure.",
    "Rate one card at a time, using only what that card shows.",
]


def _require_record() -> dict:
    from app.ml.training.matching_experiment.runs import sha256_file

    if sha256_file(REPO_ROOT / RECORD_FILE) != RECORD_SHA256:
        raise SystemExit("refused: the selection record differs from N17")
    return json.loads((REPO_ROOT / RECORD_FILE).read_text())


def p8a_test(args) -> dict:
    """P8-A: the N02 test draw (keys only), v2 cards (the P3 builder; read-only, local DB) and the Rule H page
    judge_test_v1 (rule-h-3, cards side by side, blind seeded order, N11 instructions). Refuses without the record."""
    import csv

    from sqlalchemy import text

    import app.models  # noqa: F401  (registers every mapper)
    from app.ml.training.campaign_annotation.config import GoldConfig
    from app.ml.training.human_sheets.files import build_folder
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_v2 import cards as cd
    from app.ml.training.matching_v2 import judge_sets as js
    from app.ml.training.matching_v2.config import P2Config
    from app.repositories.pair_card_repo import PairCardRepository

    record = _require_record()
    seed = record["test_protocol"]["seed"]
    harness = load_config(None).harness
    labels_file = REPO_ROOT / harness.labels_file
    if sha256_file(labels_file) != harness.labels_sha256:
        raise SystemExit("label file differs from the frozen dataset v1")
    g = GoldConfig()
    with labels_file.open(newline="", encoding="utf-8") as handle:  # keys only; no rating is read
        labelled = sorted({(r["campaign_id"], r["creator_id"]) for r in csv.DictReader(handle)
                           if r["label_source"] in g.test_label_sources})
    gold_run = REPO_ROOT / ".local/evidence/matching_v2/campaign_annotation/runs/gold_sample_20261201T074808Z_2b772fd8"
    gold = [c["campaign_id"] for c in json.loads((gold_run / "gold_sample.json").read_text())["campaigns"]
            if c["split"] == "test"]
    with _read_only_local() as db:
        repo = PairCardRepository(db)
        facts = repo.campaigns(sorted({c for c, _ in labelled}))
        campaigns, pairs = js.test_draw(gold, labelled, {c: f.get("vertical") for c, f in facts.items()}, seed)
        creators = repo.creators(sorted({k for _, k in pairs}))
        posts: dict[str, list[dict]] = {}
        for r in db.execute(text(
                "SELECT ci.id, ci.creator_id, ci.caption, ci.published_at, ci.media_type, sa.platform "
                "FROM creator_content_items ci LEFT JOIN social_accounts sa ON sa.id = ci.social_account_id "
                "WHERE ci.creator_id = ANY(CAST(:ids AS uuid[]))"), {"ids": sorted({k for _, k in pairs})}).mappings():
            posts.setdefault(str(r["creator_id"]), []).append(
                {"post_id": str(r["id"]), "caption": r["caption"], "published_at": r["published_at"],
                 "format": r["media_type"], "platform": r["platform"]})
    missing = [p for p in pairs if p[0] not in facts or p[1] not in creators]
    if missing:
        raise SystemExit(f"{len(missing)} test pairs have no card facts")
    gold_set = set(gold)
    config = P2Config()
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "p8a_test_cards", config, inputs=[labels_file]) as run:
        rows = [{"card_id": f"t{n:03d}", "campaign_id": c, "creator_id": k, "gold_campaign": c in gold_set}
                for n, (c, k) in enumerate(pairs, 1)]
        cards = {r["card_id"]: cd.card(facts[r["campaign_id"]], creators[r["creator_id"]],
                                       posts.get(r["creator_id"], [])) for r in rows}
        (run.folder / "pairs.json").write_text(json.dumps(rows, indent=1) + "\n")
        (run.folder / "cards.json").write_text(json.dumps(cards, indent=1, ensure_ascii=False) + "\n")
        files = [run.folder / "pairs.json", run.folder / "cards.json"]
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(f)}  {f.name}\n" for f in files))
        verticals = {}
        for c in campaigns:
            verticals[facts[c].get("vertical") or "unknown"] = verticals.get(facts[c].get("vertical") or "unknown", 0) + 1
        run.metrics = {"campaigns": len(campaigns), "gold_campaigns": sum(c in gold_set for c in campaigns),
                       "pairs": len(rows), "pairs_gold": sum(r["gold_campaign"] for r in rows),
                       "pairs_per_campaign_min": min(sum(r["campaign_id"] == c for r in rows) for c in campaigns),
                       "verticals": dict(sorted(verticals.items()))}
        run.outputs = files
    items = [{"ref": r["card_id"], "blocks": [{"label": "Campaign", "text": cards[r["card_id"]]["campaign"]},
                                               {"label": "Creator", "text": cards[r["card_id"]]["creator"]}]}
             for r in rows]
    spec = {"sheet_id": "judge_test_v1", "title": "Matching v2 · test set (P8)", "seed": "judge-test-sheet-v1",
            "how_to": HOW_TO_TEST, "panels": [{"title": "Rubric", "lines": RUBRIC_PANEL}], "block_columns": 2,
            "fields": [
                {"name": "brand_rating", "label": "Brand side: would this brand want this creator?", "kind": "rating",
                 "options": [0, 1, 2, 3], "option_labels": {"0": "No", "1": "Weak", "2": "Good", "3": "Excellent"}},
                {"name": "creator_rating", "label": "Creator side: would this creator accept?", "kind": "rating",
                 "options": [0, 1, 2, 3],
                 "option_labels": {"0": "Refuse", "1": "Unlikely", "2": "Likely", "3": "Would jump at it"}},
                {"name": "unsure", "label": "Unsure", "kind": "multi", "required": False, "max": 1,
                 "options": [{"value": "unsure", "label": "The cards truly lack the information needed"}]},
                {"name": "note", "label": "Note", "kind": "text", "required": False, "max_len": 300,
                 "help": "Optional."}],
            "items": items}
    out = build_folder(REPO_ROOT / JUDGE_DIR / "sheets", spec)
    (out / "cards_run.txt").write_text(run.folder.name + "\n")
    manifest = json.loads((out / "manifest.json").read_text())
    return {"cards_run": run.folder.name, **run.metrics,
            "page": str((out / manifest["page_file"]).relative_to(REPO_ROOT)), "sheet_hash": manifest["sheet_hash"],
            "page_sha256": manifest["page_sha256"], "page_version": manifest["page_version"]}


def p8_import(args) -> dict:
    """Import the second judge's test export (Rule H page export of judge_test_v1, or an answer list): every key once,
    ratings 0-3; stored with its SHA-256 and the model name. The original file is only read."""
    import hashlib
    from datetime import UTC, datetime

    from app.ml.training.human_sheets import sheet as sh
    from app.ml.training.human_sheets.files import load_sheet
    from app.ml.training.matching_v2 import second_judge as sj

    _require_record()
    sheet, digest = load_sheet(REPO_ROOT / TEST_SHEET)
    keys = {i["key"] for i in sheet["items"]}
    raw = Path(args.file).read_bytes()
    try:
        text = raw.decode("utf-8")
        try:
            doc = json.loads(text)
        except ValueError:
            doc = sj.parse_answer(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise SystemExit(f"refused: {exc}") from exc
    kind = sj.detect(doc)
    if kind == "page_export":
        problems = sh.export_problems(doc, sheet, digest)
        if problems:
            raise SystemExit("refused: " + "; ".join(problems[:20]))
        answer = sj.from_page_export(doc)
    elif kind == "answer_list":
        answer = doc
    else:
        raise SystemExit("refused: neither a Rule H page export nor an answer list")
    problems = sj.answer_problems(answer, keys, set(), require_reason=kind == "answer_list") + \
        sj.coverage_problems(answer, keys)
    if problems:
        raise SystemExit("refused: " + "; ".join(problems[:20]))
    out = REPO_ROOT / JUDGE_DIR / "test_answers"
    if out.exists() and any(out.glob("*_answer.json")):
        raise SystemExit("refused: a test export is already imported")
    out.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(raw).hexdigest()
    (out / f"{sha[:12]}_raw{Path(args.file).suffix or '.txt'}").write_bytes(raw)
    (out / f"{sha[:12]}_answer.json").write_text(json.dumps(
        {"model": args.model.strip(), "format": kind, "sheet_hash": digest, "raw_sha256": sha, "items": answer,
         "imported_at": datetime.now(UTC).isoformat()}, indent=1, ensure_ascii=False) + "\n")
    return {"model": args.model.strip(), "format": kind, "raw_sha256": sha, "items": len(answer),
            "unsure": sum(bool(x["unsure"]) for x in answer)}


def p8_test(args) -> dict:
    """The one-time test (N17): refuses unless the record matches and no test run exists; reads only the imported
    second-judge test export. V2a vs B0 paired (2,000 resamples), views, gold / non-gold, plus the v1 human-label guard."""
    from app.ml.training.content_understanding.pseudonym import pseudonymise
    from app.ml.training.human_sheets.files import load_sheet
    from app.ml.training.matching_experiment import baselines as bl
    from app.ml.training.matching_experiment import labels as lb
    from app.ml.training.matching_experiment import metrics as mx
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_v2 import p5 as m
    from app.ml.training.matching_v2.config import P2Config

    record = _require_record()
    runs = REPO_ROOT / P2Config().evidence_dir / "runs"
    if any(runs.glob("p8_test_*")):
        raise SystemExit("refused: the test has already been run once")
    answers = sorted((REPO_ROOT / JUDGE_DIR / "test_answers").glob("*_answer.json"))
    if len(answers) != 1:
        raise SystemExit("refused: exactly one imported second-judge test export is required")
    answer = json.loads(answers[0].read_text())
    sheet_dir = REPO_ROOT / TEST_SHEET
    _, digest = load_sheet(sheet_dir)
    if answer["sheet_hash"] != digest:
        raise SystemExit("refused: the export belongs to another sheet")
    key_map = json.loads((sheet_dir / "key_map.json").read_text())
    cards_run = runs / (sheet_dir / "cards_run.txt").read_text().strip()
    pairs = {p["card_id"]: p for p in json.loads((cards_run / "pairs.json").read_text())}
    salt = _salt_v2()
    pid = lambda c: pseudonymise(c, salt)  # noqa: E731
    ratings = {}
    gold_campaigns = {p["campaign_id"] for p in pairs.values() if p["gold_campaign"]}
    for item in answer["items"]:
        p = pairs[key_map[item["key"]]]
        ratings[(p["campaign_id"], pid(p["creator_id"]), TEST_SOURCE_V2)] = mx.Rating(float(item["brand"]),
                                                                                       float(item["creator"]))
    campaigns = {p["campaign_id"] for p in pairs.values()}
    resamples = record["test_protocol"]["scoring"]["resamples"]

    def arm(name: str, source: str, keys: set) -> list[dict]:
        rows = [r for r in _test_rows(name) if r["campaign_id"] in campaigns]
        return [dict(r, label_sources=source if (r["campaign_id"], r["creator_pid"]) in keys else "") for r in rows]

    keys = {(c, k) for c, k, _ in ratings}
    b0, v2a = arm("B0", TEST_SOURCE_V2, keys), arm("V2a", TEST_SOURCE_V2, keys)

    def score(a_rows, b_rows, rat, source):
        out = {}
        for view in mx.VIEWS:
            pa = mx.per_campaign(a_rows, rat, (source,), view, m.K)
            pb = mx.per_campaign(b_rows, rat, (source,), view, m.K)
            out[view] = {"campaigns": len(pa), "B0": mx.summarise(pa, m.K, resamples),
                         "V2a": mx.summarise(pb, m.K, resamples),
                         "V2a_minus_B0": {t: mx.paired(pa, pb, t, resamples)
                                          for t in ("ndcg_mutual", "ndcg_brand", "ndcg_creator", "mismatch")}}
        return out

    report = {"record_sha256": RECORD_SHA256, "answer": answers[0].name, "model": answer["model"],
              "pairs": len(ratings), "all_campaigns": score(b0, v2a, ratings, TEST_SOURCE_V2)}
    for name, keep in (("gold", lambda c: c in gold_campaigns), ("non_gold", lambda c: c not in gold_campaigns)):
        sub = {k: v for k, v in ratings.items() if keep(k[0])}
        report[name] = score(b0, v2a, sub, TEST_SOURCE_V2)
    h = load_config(None).harness
    human = bl.test_ratings(lb.load_test_rows_m20(REPO_ROOT / h.labels_file, h.labels_sha256), pid)
    human = {k: v for k, v in human.items() if k[0] in campaigns}
    hk = {(c, k) for c, k, _ in human}
    report["v1_human_guard"] = score(arm("B0", bl.TEST_SOURCE, hk), arm("V2a", bl.TEST_SOURCE, hk), human,
                                     bl.TEST_SOURCE)
    report["v1_human_guard"]["note"] = "descriptive; v1's existing human test labels for the same 25 campaigns"
    config = P2Config()
    with start_run(runs, "p8_test", config, inputs=[REPO_ROOT / RECORD_FILE, answers[0]]) as run:
        (run.folder / "p8_test.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
        run.outputs = [run.folder / "p8_test.json"]
    return {"run": run.folder.name, "pairs": len(ratings)}


def _test_rows(name: str) -> list[dict]:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    t = pq.read_table(REPO_ROOT / P4_CACHES / f"features_{name}.parquet")
    return t.filter(pc.equal(t["split"], "test")).to_pylist()


SNAPSHOT_FILE = "docs/ml/matching-v2/monastery_matching_snapshot_v2.json"
V2_RUNS = ".local/evidence/matching_v2/runs"
P9_RUNS = {"rq1": ".local/evidence/matching_v2/campaign_annotation/runs/rq1_20261201T113120Z_c8c1103b/rq1.json",
           "gate2": f"{V2_RUNS}/p3b_gate2_20261201T123933Z_a4930041/gate2.json",
           "control": f"{V2_RUNS}/p3b_control_20261201T125302Z_a4930041/control.json",
           "labels": f"{P3B_LABELS}/label_report.json",
           "p4": f"{P4_CACHES}/report.json", "p5": f"{P5_RUN}/p5.json", "p5b": f"{P5B_RUN}/p5b.json",
           "p8": f"{V2_RUNS}/p8_test_20261201T154735Z_a4930041/p8_test.json",
           "parity": f"{V2_RUNS}/baselines_20261201T134805Z_2cdeaab5/parity.json"}


def p9_snapshot(args) -> dict:
    """P9: the Monastery matching snapshot v2 (aggregates only), privacy-checked by code before it is written."""
    import subprocess

    from app.ml.training.matching_experiment.runs import sha256_file
    from app.ml.training.matching_v2 import snapshot as sn

    reports = {k: json.loads((REPO_ROOT / v).read_text()) for k, v in P9_RUNS.items()}
    record = _require_record()
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO_ROOT, capture_output=True, text=True,  # noqa: E731
                                    check=True).stdout.strip()
    meta = {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "--short", "HEAD"),
            "record_commit": "790345d", "test_results_commit": "70b1164",
            "spec_sha256": sha256_file(REPO_ROOT / "docs/ml/matching-v2/MATCHING_V2_PLAN_SPEC.md"),
            "preregistration_sha256": sha256_file(REPO_ROOT / "docs/ml/matching-v2/PREREGISTRATION_v2.md"),
            "runs": {k: Path(v).parent.name for k, v in P9_RUNS.items()}, "test_run_date": "2026-12-01"}
    snap = sn.build(reports, (REPO_ROOT / "docs/ml/matching-v2/DECISIONS_matching_v2.md").read_text(), record,
                    RECORD_SHA256, meta)
    problems = sn.check(snap)
    if problems:
        raise SystemExit("privacy check failed: " + "; ".join(problems[:20]))
    path = REPO_ROOT / SNAPSHOT_FILE
    path.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
    return {"snapshot": SNAPSHOT_FILE, "sha256": sha256_file(path), "decisions": len(snap["decisions"]),
            "privacy_problems": 0}


def p5_budget(args) -> dict:
    """N21 (descriptive): B0 minus budget_fit (its weight spread over the other brand features in their proportions,
    per objective) vs B0 on validation, combined / per source, and on pairs where budget_fit is not missing."""
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_v2 import p5 as m
    from app.ml.training.matching_v2.config import P2Config

    resamples = load_config(None).harness.resamples_validation
    selected = json.loads((REPO_ROOT / SELECTED_WEIGHTS).read_text())["brand"]
    without = {}
    for o, w in selected.items():
        rest = {f: v for f, v in w.items() if f != "budget_fit"}
        total = sum(rest.values())
        without[o] = {f: v / total for f, v in rest.items()} if total > 0 else dict(w)
    rows, ratings = m.with_v2_labels(_arm_rows("B0"))
    val = [r for r in rows if r["split"] == "validation"]
    val_ratings = {k: v for k, v in ratings.items() if k[2] in m.SOURCES["combined"]}
    b0 = m.rescore(val, selected)
    alt = m.rescore(val, without)
    present = {(r["campaign_id"], r["creator_pid"]) for r in val if not r["budget_fit__missing"]}
    sub = m.filter_ratings(val_ratings, lambda k: (k[0], k[1]) in present)
    report = {"weights_without_budget_fit": without, "labels": len(val_ratings), "labels_budget_present": len(sub),
              "all_pairs": m.headline(m.comparison(b0, alt, val_ratings, resamples, rule=False)),
              "budget_fit_present": m.headline(m.comparison(b0, alt, sub, resamples, rule=False)),
              "rescore_equals_cache": max(abs(a["sr"] - b["sr"]) for a, b in zip(b0, val, strict=True) if a["scored"])}
    with start_run(REPO_ROOT / P2Config().evidence_dir / "runs", "p5_budget", P2Config()) as run:
        (run.folder / "p5_budget.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
        run.outputs = [run.folder / "p5_budget.json"]
    return {"run": run.folder.name}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("post-dates")
    q = sub.add_parser("p2")
    q.add_argument("--dates-run", type=Path, required=True)
    sub.add_parser("p3a-cards")
    s3 = sub.add_parser("p3a-sheet")
    s3.add_argument("--cards-run", type=Path, required=True)
    j = sub.add_parser("p3a-judge")
    j.add_argument("--cards-run", type=Path, required=True)
    j.add_argument("--set", choices=("dev", "check", "control"), required=True)
    j.add_argument("--file", type=Path, required=True)
    sub.add_parser("second-judge-export")
    si = sub.add_parser("second-judge-import")
    si.add_argument("--file", type=Path, required=True)
    si.add_argument("--model", required=True)
    si.add_argument("--complete", action="store_true", help="require every sheet key")
    g = sub.add_parser("p3b-gate2")
    g.add_argument("--model", required=True)
    cc = sub.add_parser("p3b-control-cards")
    cc.add_argument("--cards-run", type=Path, required=True)
    lc = sub.add_parser("p3b-label-cards")
    lc.add_argument("--cards-run", type=Path, required=True, help="the P3-A cards run (check and dev reused)")
    li = sub.add_parser("p3b-label-import")
    li.add_argument("--run", type=Path, required=True)
    li.add_argument("--batch", type=int, required=True)
    li.add_argument("--file", type=Path, required=True)
    cr = sub.add_parser("p3b-control-report")
    cr.add_argument("--cards-run", type=Path, required=True)
    lr = sub.add_parser("p3b-label-report")
    lr.add_argument("--run", type=Path, required=True)
    pp = sub.add_parser("p4-parity")
    pp.add_argument("--cache", type=Path, default=None, help="a cache folder with features_off.parquet (default: v1's)")
    bc = sub.add_parser("p4-base-cache")
    bc.add_argument("--splits-file", type=Path, required=True, help="v1 splits_v1.json (SHA-256 checked)")
    bc.add_argument("--train-pools", action="store_true", help="N13: also build every eligible pair of train campaigns")
    pc = sub.add_parser("p4-caches")
    pc.add_argument("--base", type=Path, default=None, help="the p4-base-cache run folder")
    q5 = sub.add_parser("p5")
    q5.add_argument("--weights-sha256", required=True)
    q5b = sub.add_parser("p5b")
    q5b.add_argument("--weights-sha256", required=True)
    sub.add_parser("p8a-record")
    sub.add_parser("p8a-test")
    pi = sub.add_parser("p8-import")
    pi.add_argument("--file", type=Path, required=True)
    pi.add_argument("--model", required=True)
    sub.add_parser("p8-test")
    sub.add_parser("p9-snapshot")
    sub.add_parser("p5-budget")
    a = p.parse_args(argv)
    fn = {"p5-budget": p5_budget, "p9-snapshot": p9_snapshot, "p8a-test": p8a_test, "p8-import": p8_import, "p8-test": p8_test, "p8a-record": p8a_record, "p5b": p5b, "p5": p5, "p4-caches": p4_caches, "p4-base-cache": p4_base_cache, "p4-parity": p4_parity, "p3b-label-report": p3b_label_report, "p3b-control-report": p3b_control_report, "p3b-label-cards": p3b_label_cards, "p3b-label-import": p3b_label_import, "p3b-control-cards": p3b_control_cards, "p3b-gate2": p3b_gate2, "second-judge-export": second_judge_export, "second-judge-import": second_judge_import,"post-dates": post_dates, "p2": p2, "p3a-cards": p3a_cards, "p3a-sheet": p3a_sheet,
          "p3a-judge": p3a_judge}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
