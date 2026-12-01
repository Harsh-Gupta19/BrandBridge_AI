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
from pathlib import Path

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
    a = p.parse_args(argv)
    fn = {"p3b-label-report": p3b_label_report, "p3b-control-report": p3b_control_report, "p3b-label-cards": p3b_label_cards, "p3b-label-import": p3b_label_import, "p3b-control-cards": p3b_control_cards, "p3b-gate2": p3b_gate2, "second-judge-export": second_judge_export, "second-judge-import": second_judge_import,"post-dates": post_dates, "p2": p2, "p3a-cards": p3a_cards, "p3a-sheet": p3a_sheet,
          "p3a-judge": p3a_judge}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
