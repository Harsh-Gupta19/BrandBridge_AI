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
    out_dir = REPO_ROOT / JUDGE_DIR / ("sealed" if args.set == "check" else "dev")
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
    j.add_argument("--set", choices=("dev", "check"), required=True)
    j.add_argument("--file", type=Path, required=True)
    sub.add_parser("second-judge-export")
    si = sub.add_parser("second-judge-import")
    si.add_argument("--file", type=Path, required=True)
    si.add_argument("--model", required=True)
    si.add_argument("--complete", action="store_true", help="require every sheet key")
    g = sub.add_parser("p3b-gate2")
    g.add_argument("--model", required=True)
    a = p.parse_args(argv)
    fn = {"p3b-gate2": p3b_gate2, "second-judge-export": second_judge_export, "second-judge-import": second_judge_import,"post-dates": post_dates, "p2": p2, "p3a-cards": p3a_cards, "p3a-sheet": p3a_sheet,
          "p3a-judge": p3a_judge}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
