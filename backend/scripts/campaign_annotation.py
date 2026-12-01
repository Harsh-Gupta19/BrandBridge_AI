"""Campaign brief annotation CLI (thin; the logic is in app.ml.training.campaign_annotation).

    cd backend
    python -m scripts.campaign_annotation pilot-export                      (draws the 20-campaign pilot)
    python -m scripts.campaign_annotation export --pilot-run <pilot run folder>   (guide v2: all batches)
    python -m scripts.campaign_annotation validate --run <export run folder> --batch <n>
    python -m scripts.campaign_annotation report --run <export run folder>
    python -m scripts.campaign_annotation gold-draw --annotation-run <run> --splits-file <splits_v1.json> \\
        --exclude-file <private ids file>                                     (Matching v2 gold briefs)
    python -m scripts.campaign_annotation build-gold-sheet --gold-run <gold_sample run> --annotation-run <run>
    python -m scripts.campaign_annotation import-gold --path <exported .json>
    python -m scripts.campaign_annotation rq1 --export-sha <SHA-256 of an imported export>   (RQ1 and Gate 1)

Read-only: the local database only (refused otherwise), in a READ ONLY transaction. Writes only to
the private run folders under .local/evidence/matching_v2/campaign_annotation/runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import app.models  # noqa: F401  (registers every mapper)
from app.ml.training.matching_experiment.db_guard import require_local_settings
from scripts.content_intelligence import connection_session

REPO_ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def _read_only_local() -> Iterator:
    """A session on the local database only, in a read-only transaction."""
    from sqlalchemy import text

    require_local_settings()
    with connection_session() as db:
        db.execute(text("set transaction read only"))
        if db.execute(text("show transaction_read_only")).scalar() != "on":
            raise SystemExit("could not open a read-only transaction")
        yield db


def _scope(db) -> tuple[list[dict], dict]:
    """Campaigns with a confirmed brief that the routing rule does not treat as real, and the counts."""
    from sqlalchemy import select

    from app.ai.routing import Subjects
    from app.core.taxonomy.normalise import normalise_categories
    from app.models.campaign import Campaign
    from app.models.campaign_requirement import CampaignRequirement
    from app.repositories.ai_routing_repo import AIRoutingRepository

    rows = db.execute(select(Campaign, CampaignRequirement)
                      .outerjoin(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)).all()
    marks = AIRoutingRepository(db).marks(Subjects.of(campaigns=[c.id for c, _ in rows])).campaigns
    counts: Counter[str] = Counter()
    kept = []
    for campaign, req in rows:
        mark = marks.get(campaign.id)
        brief = (campaign.raw_brief or "").strip() or (campaign.brief or "").strip()
        confirmed = campaign.confirmed_at is not None or (req is not None and req.confirmed_at is not None)
        counts["campaigns"] += 1
        counts["with_brief"] += bool(brief)
        counts["confirmed_with_brief"] += bool(brief and confirmed)
        if not (brief and confirmed):
            continue
        if mark is None or not mark.synthetic:
            counts["skipped_real"] += 1
            continue
        counts["in_scope"] += 1
        counts["in_scope_gold"] += mark.gold
        counts["brief_fallback"] += not (campaign.raw_brief or "").strip()
        declared = list(req.preferred_categories or []) if req else []
        kept.append({"campaign_id": str(campaign.id), "brief": brief, "gold": mark.gold,
                     "declared_categories": declared,
                     "declared_category_ids": list(dict.fromkeys(r.category_id for r in normalise_categories(declared))),
                     "objective": campaign.objective or "none",
                     "platforms": list(req.platforms or []) if req else [],
                     "content_types": list(req.content_types or []) if req else [],
                     "deliverables": list(req.deliverables or []) if req else [],
                     "collaboration_model": req.collaboration_model if req else None,
                     "languages": list(req.languages or []) if req else []})
    return kept, dict(counts)


def pilot_export(args) -> dict:
    """Draw the pilot sample and write its inputs (private run folder)."""
    from app.ml.training.campaign_annotation import pilot as pl
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.matching_experiment.runs import start_run

    config = AnnotationConfig()
    with _read_only_local() as db:
        campaigns, counts = _scope(db)
    for c in campaigns:
        c["style"] = pl.brief_style(c["brief"], config.pilot)
        c["category"] = c["declared_category_ids"][0] if c["declared_category_ids"] else "none"
    sample = pl.pilot_sample(campaigns, config.pilot)
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "pilot", config) as run:
        with (run.folder / "pilot_input.jsonl").open("w", encoding="utf-8") as out:
            for c in sample:
                out.write(json.dumps(c, ensure_ascii=False) + "\n")
        report = {"scope": counts, "scope_strata": pl.strata(campaigns), "pilot_strata": pl.strata(sample)}
        (run.folder / "scope.json").write_text(json.dumps(report, indent=2) + "\n")
        run.metrics = report
        run.outputs = [run.folder / "pilot_input.jsonl", run.folder / "scope.json"]
    return {"run": run.folder.name, **report}


def export(args) -> dict:
    """All in-scope campaigns as batch inputs (batch 0 = the pilot's campaigns, in its order)."""
    from app.ml.training.campaign_annotation import pilot as pl
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.matching_experiment.runs import start_run

    config = AnnotationConfig()
    pilot_ids = [json.loads(line)["campaign_id"] for line in
                 (Path(args.pilot_run) / "pilot_input.jsonl").read_text(encoding="utf-8").splitlines()]
    with _read_only_local() as db:
        campaigns, counts = _scope(db)
    by_id = {c["campaign_id"]: c for c in campaigns}
    missing = [c for c in pilot_ids if c not in by_id]
    if missing:
        raise SystemExit(f"{len(missing)} pilot campaigns are no longer in scope")
    for c in campaigns:
        c["style"] = pl.brief_style(c["brief"], config.pilot)
    groups = pl.batches(list(by_id), pilot_ids, config.batch_size, config.batch_seed)
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "annotation_v2", config,
                   inputs=[Path(args.pilot_run) / "pilot_input.jsonl"]) as run:
        for n, ids in enumerate(groups):
            with (run.folder / f"batch_{n:02d}_input.jsonl").open("w", encoding="utf-8") as out:
                for cid in ids:
                    out.write(json.dumps(by_id[cid], ensure_ascii=False) + "\n")
        report = {"scope": counts, "batches": [len(g) for g in groups], "pilot_run": Path(args.pilot_run).name}
        (run.folder / "scope.json").write_text(json.dumps(report, indent=2) + "\n")
        run.metrics = report
        run.outputs = [run.folder / f"batch_{n:02d}_input.jsonl" for n in range(len(groups))]
    return {"run": run.folder.name, **report}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _check(folder: Path, batch: int) -> tuple[list[dict], list[dict], dict]:
    """(inputs, records, problems) of one batch."""
    from app.ml.training.campaign_annotation import validate as va
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.content_understanding.taxonomy import load_taxonomy

    inputs = _read_jsonl(folder / f"batch_{batch:02d}_input.jsonl")
    records = _read_jsonl(folder / f"batch_{batch:02d}_annotations.jsonl")
    problems = va.file_problems(records, {c["campaign_id"]: c for c in inputs}, va.terms_by_id(load_taxonomy()),
                                AnnotationConfig())
    missing = sorted({c["campaign_id"] for c in inputs} - {r.get("campaign_id") for r in records})
    for cid in missing:
        problems[cid] = ["not annotated"]
    return inputs, records, problems


def validate(args) -> dict:
    """Validate one batch; write batch_NN_validation.json."""
    folder = Path(args.run)
    inputs, records, problems = _check(folder, args.batch)
    report = {"batch": args.batch, "inputs": len(inputs), "records": len(records), "with_problems": len(problems),
              "problem_counts": dict(Counter(p.split(":")[0] for ps in problems.values() for p in ps))}
    (folder / f"batch_{args.batch:02d}_validation.json").write_text(
        json.dumps({**report, "problems": problems}, indent=2) + "\n")
    return report


def report(args) -> dict:
    """Validate every batch again and write the summary and the manifest (refused if any batch has problems)."""
    from app.ml.training.campaign_annotation import pilot as pl
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.content_understanding.taxonomy import TAXONOMY_SHA256
    from app.ml.training.matching_experiment.runs import sha256_file

    config = AnnotationConfig()
    folder = Path(args.run)
    numbers = sorted(int(p.name[6:8]) for p in folder.glob("batch_*_input.jsonl"))
    records, bad = [], {}
    for n in numbers:
        _, batch_records, problems = _check(folder, n)
        records += batch_records
        if problems:
            bad[n] = len(problems)
    if bad:
        raise SystemExit(f"batches with problems: {bad}")
    summary = pl.summary(records)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    manifest = {"taxonomy_file": "brandbridge_taxonomy_v1_1_draft_defs_d1.json", "taxonomy_sha256": TAXONOMY_SHA256,
                "guide_file": config.guide_file, "guide_sha256": sha256_file(REPO_ROOT / config.guide_file),
                "schema_file": config.schema_file, "schema_sha256": sha256_file(REPO_ROOT / config.schema_file),
                "annotations": {f"batch_{n:02d}_annotations.jsonl": sha256_file(folder / f"batch_{n:02d}_annotations.jsonl")
                                for n in numbers},
                "annotator": config.annotator, "annotator_note": args.annotator_note,
                "date": datetime.now(UTC).date().isoformat(), "campaigns": len(records), "batches": len(numbers),
                "supersedes": "guide v1 and its pilot"}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return {"summary": summary, "manifest": manifest}


def gold_draw(args) -> dict:
    """Draw the Matching v2 gold brief sample (files only; no database) into a private run folder."""
    import csv

    from app.ml.training.campaign_annotation import gold as gd
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.matching_experiment.config import load_config
    from app.ml.training.matching_experiment.runs import sha256_file, start_run

    config = AnnotationConfig()
    g = config.gold
    if sha256_file(args.splits_file) != g.splits_sha256:
        raise SystemExit("splits file differs from v1 splits_v1.json")
    splits = json.loads(Path(args.splits_file).read_text())
    split_of = {c: s for s in ("train", "validation", "test") for c in splits[s]["campaign_ids"]}
    harness = load_config(None).harness
    labels_file = REPO_ROOT / harness.labels_file
    if sha256_file(labels_file) != harness.labels_sha256:
        raise SystemExit("label file differs from the frozen dataset v1")
    with labels_file.open(newline="", encoding="utf-8") as handle:  # keys only; no rating is read
        test_labelled = {r["campaign_id"] for r in csv.DictReader(handle) if r["label_source"] in g.test_label_sources}
    exclude = set(json.loads(Path(args.exclude_file).read_text())["campaign_ids"])
    folder = Path(args.annotation_run)
    campaigns = []
    for path in sorted(folder.glob("batch_*_input.jsonl")):
        for item in _read_jsonl(path):
            split = split_of.get(item["campaign_id"])
            if split is None or (split == "test" and item["campaign_id"] not in test_labelled):
                continue
            campaigns.append({"campaign_id": item["campaign_id"], "split": split,
                              "style": gd.gold_style(item["brief"], config.pilot)})
    sample = gd.draw(campaigns, g, exclude)
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "gold_sample", config,
                   inputs=[Path(args.splits_file), Path(args.exclude_file), labels_file]) as run:
        (run.folder / "gold_sample.json").write_text(json.dumps({"seed": g.seed, "campaigns": sample}, indent=2) + "\n")
        report = {"drawn": len(sample), "excluded": len(exclude),
                  "candidates": dict(Counter((c["split"], c["style"]) for c in campaigns if c["campaign_id"] not in exclude)),
                  "sample": dict(Counter((c["split"], c["style"]) for c in sample))}
        report = {k: ({f"{a}/{b}": n for (a, b), n in sorted(v.items())} if isinstance(v, dict) else v)
                  for k, v in report.items()}
        (run.folder / "gold_strata.json").write_text(json.dumps(report, indent=2) + "\n")
        run.metrics = report
        run.outputs = [run.folder / "gold_sample.json", run.folder / "gold_strata.json"]
    return {"run": run.folder.name, **report}


def build_gold_sheet(args) -> dict:
    """Build the gold brief page (Rule H) from the gold sample; files only."""
    from app.ml.training.campaign_annotation import gold_sheet as gs
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.content_understanding.taxonomy import load_taxonomy
    from app.ml.training.human_sheets.files import build_folder, write_json

    config = AnnotationConfig()
    g = config.gold
    sample = json.loads((Path(args.gold_run) / "gold_sample.json").read_text())
    if sample.get("seed") != g.seed:
        raise SystemExit("the gold sample was drawn with another seed")
    wanted = {c["campaign_id"]: c for c in sample["campaigns"]}
    inputs = {}
    for path in sorted(Path(args.annotation_run).glob("batch_*_input.jsonl")):
        for item in _read_jsonl(path):
            if item["campaign_id"] in wanted:
                inputs[item["campaign_id"]] = item
    if set(inputs) != set(wanted):
        raise SystemExit(f"{len(set(wanted) - set(inputs))} gold campaigns are missing from the annotation run")
    campaigns = [inputs[c] for c in wanted]
    folder = build_folder(REPO_ROOT / g.sheets_dir, gs.spec(campaigns, load_taxonomy(), g.sheet_id, g.sheet_seed))
    write_json(folder / "campaigns.json", {c["campaign_id"]: {"languages": c.get("languages", []),
                                                             "split": wanted[c["campaign_id"]]["split"],
                                                             "style": wanted[c["campaign_id"]]["style"]}
                                           for c in campaigns})
    manifest = json.loads((folder / "manifest.json").read_text())
    strata = Counter((wanted[c]["split"], wanted[c]["style"]) for c in wanted)
    return {"page": str((folder / manifest["page_file"]).relative_to(REPO_ROOT)), "items": manifest["items"],
            "sheet_id": manifest["sheet_id"], "sheet_hash": manifest["sheet_hash"], "page_sha256": manifest["page_sha256"],
            "strata": {f"{a}/{b}": n for (a, b), n in sorted(strata.items())}}


def import_gold(args) -> dict:
    """Import a gold sheet export: Rule H checks, then the Claude-validator checks on every mark (refused on any
    problem); guide-rule differences are reported as warnings."""
    from app.ml.training.campaign_annotation import gold_sheet as gs
    from app.ml.training.campaign_annotation import validate as va
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.content_understanding.taxonomy import load_taxonomy
    from app.ml.training.human_sheets.files import import_export, load_sheet
    from app.ml.training.human_sheets.sheet import SheetError

    config = AnnotationConfig()
    export = json.loads(Path(args.path).read_text(encoding="utf-8"))
    folder = REPO_ROOT / config.gold.sheets_dir / f"sheet_{export.get('sheet_id')}"
    if not folder.exists():
        raise SystemExit("refused: no gold sheet with this export's sheet id")
    load_sheet(folder)
    key_map = json.loads((folder / "key_map.json").read_text())
    campaigns = json.loads((folder / "campaigns.json").read_text())
    terms = va.terms_by_id(load_taxonomy())
    problems, warns = {}, {}
    for key, entry in (export.get("items") or {}).items():
        marks = entry.get("marks", {}) if isinstance(entry, dict) else {}
        if key in key_map:
            found = gs.mark_problems(marks, terms)
            if found:
                problems[key] = found
            w = gs.warnings(marks, campaigns[key_map[key]], config)
            if w:
                warns[key] = w
    if problems:
        raise SystemExit("refused: " + json.dumps(problems)[:2000])
    try:
        report = import_export(folder, Path(args.path))
    except SheetError as exc:
        raise SystemExit(f"refused: {exc}") from exc
    filled = Counter(d for e in export["items"].values() for d in gs.LABELS if d in e.get("marks", {}))
    return {**report, "dimensions_marked": dict(filled), "warnings": warns}


def rq1(args) -> dict:
    """RQ1 and Gate 1 from an already imported gold export (files only; no database): Claude's campaign fields (the
    N01 annotation run) vs the gold marks, into a private run folder."""
    from app.ml.training.campaign_annotation import rq1 as rq
    from app.ml.training.campaign_annotation.config import AnnotationConfig
    from app.ml.training.human_sheets.files import load_sheet
    from app.ml.training.matching_experiment.runs import sha256_file, start_run

    config = AnnotationConfig()
    g = config.gold
    folder = REPO_ROOT / g.sheets_dir / f"sheet_{g.sheet_id}"
    _, sheet_hash = load_sheet(folder)
    prefix = args.export_sha[:12]
    report_file = folder / "imports" / f"{prefix}_report.json"
    if not report_file.exists():
        raise SystemExit("refused: no import with this SHA-256")
    imported = json.loads(report_file.read_text())
    export_file = folder / "imports" / imported["export_file"]
    if imported["export_sha256"] != args.export_sha or sha256_file(export_file) != args.export_sha:
        raise SystemExit("refused: the stored export differs from this SHA-256")
    if imported["sheet_hash"] != sheet_hash:
        raise SystemExit("refused: the import belongs to another sheet version")
    gold = {ref: entry["marks"] for ref, entry in
            json.loads((folder / "imports" / f"{prefix}_marks_by_ref.json").read_text()).items()}
    strata = json.loads((folder / "campaigns.json").read_text())
    annotation_run = REPO_ROOT / config.evidence_dir / "runs" / g.annotation_run
    claude = {r["campaign_id"]: r for path in sorted(annotation_run.glob("batch_*_annotations.jsonl"))
              for r in _read_jsonl(path) if r["campaign_id"] in gold}
    report = rq.rq1(claude, gold, strata)
    gate = rq.gate_1(report)
    with start_run(REPO_ROOT / config.evidence_dir / "runs", "rq1", config,
                   inputs=[export_file, *sorted(annotation_run.glob("batch_*_annotations.jsonl"))]) as run:
        (run.folder / "rq1.json").write_text(json.dumps(
            {"export_sha256": args.export_sha, "sheet_hash": sheet_hash, "annotation_run": g.annotation_run,
             "resamples": rq.RESAMPLES, "seed": rq.SEED, **report, "gate_1": gate}, indent=2) + "\n")
        run.metrics = {"f1": gate["f1"], "gate_1": gate}
        run.outputs = [run.folder / "rq1.json"]
    return {"run": run.folder.name, "gate_1": gate}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("pilot-export")
    e = sub.add_parser("export")
    e.add_argument("--pilot-run", type=Path, required=True)
    v = sub.add_parser("validate")
    v.add_argument("--run", type=Path, required=True)
    v.add_argument("--batch", type=int, required=True)
    r = sub.add_parser("report")
    r.add_argument("--run", type=Path, required=True)
    r.add_argument("--annotator-note", default="")
    gdr = sub.add_parser("gold-draw")
    gdr.add_argument("--annotation-run", type=Path, required=True)
    gdr.add_argument("--splits-file", type=Path, required=True)
    gdr.add_argument("--exclude-file", type=Path, required=True)
    bgs = sub.add_parser("build-gold-sheet")
    bgs.add_argument("--gold-run", type=Path, required=True)
    bgs.add_argument("--annotation-run", type=Path, required=True)
    ig = sub.add_parser("import-gold")
    ig.add_argument("--path", type=Path, required=True)
    rq = sub.add_parser("rq1")
    rq.add_argument("--export-sha", required=True)
    a = p.parse_args(argv)
    fn = {"pilot-export": pilot_export, "export": export, "validate": validate, "report": report,
          "gold-draw": gold_draw, "build-gold-sheet": build_gold_sheet, "import-gold": import_gold,
          "rq1": rq1}[a.command]
    print(json.dumps(fn(a), indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
