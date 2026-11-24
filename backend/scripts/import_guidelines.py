"""Import Data Studio guidelines (text) into documents/document_chunks and write the RAG
evaluation questions (RAG F2; evaluation mode F6).

Input: a Data Studio export (Ledger "Copy all as JSON"):
    {"guidelines": [{id, author_name, brand_name, vertical, title, text,
                     questions: [{question, answer, not_covered}], source, sample?}, ...],
     "rag_questions": [{id, question_kind, document_ref, question, expected_answer,
                        author_name?, sample?}, ...]}
("brand_guidelines" is accepted for "guidelines").

Default (F2): records with "sample": true are skipped. Each guideline's brand_name is
matched to brand_profiles (case-insensitive, trimmed); unmatched guidelines are listed and
skipped (brands are never created). The text is saved to
<uploads_dir>/guidelines/<document_id>.txt and stored as a GUIDELINE document (visibility
INTERNAL, mime text/plain, uploaded_by the brand's user), then ingested. Re-running is
idempotent: the same text for the same brand reuses its document. Writes
<BB_DATA>/rag_eval/guideline_questions.json.

``--eval`` (F6, docs/rag/README.md §17), on top of the above:
- the sample guideline is imported too, tagged split=dev and author=sample (never in test
  results); sample rag_questions are still skipped;
- an unmatched brand gets an EVALUATION-ONLY user + brand_profile (email
  ``<slug>@eval.local``, inactive, description starting "[EVAL ONLY]", no products), listed
  in <BB_DATA>/rag_eval/eval_brands.json;
- writes <BB_DATA>/rag_eval/guideline_eval.jsonl, one row per question (``eval_items``):
  test = every question of the non-sample guidelines + every other OUT_OF_SCOPE
  rag_question in sha256(id) order; dev = the sample guideline's questions, the
  rag_questions that reference it and the other OUT_OF_SCOPE ones. OUT_OF_SCOPE items are
  asked in the scope of an eval brand picked with a fixed seed.

A local database only (``--db rag-work``); never Supabase. Run from backend/:
    python -m scripts.import_guidelines --db rag-work --input <export.json> [--eval] [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from scripts._db import DATABASES, use_database

NOT_COVERED = "NOT_COVERED"
EVAL_MARKER = "[EVAL ONLY]"
EVAL_DESCRIPTION = (f"{EVAL_MARKER} Created by scripts.import_guidelines for the RAG "
                    "evaluation (F6). Not a real brand; local work database only.")
SAMPLE_AUTHOR = "sample"
OOS_SEED = 20261123
KINDS = {"ANSWERABLE": "ANSWERED", "ANSWERED": "ANSWERED", NOT_COVERED: NOT_COVERED,
         "OUT_OF_SCOPE": "OUT_OF_SCOPE"}


@dataclass
class ImportReport:
    guidelines: int = 0
    samples_skipped: int = 0
    invalid: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    created: int = 0
    reused: int = 0
    ingested: Counter[str] = field(default_factory=Counter)
    questions: int = 0
    rag_questions: int = 0
    output: Path | None = None
    # --eval only
    eval_brands: list[dict[str, Any]] = field(default_factory=list)
    imported: dict[str, dict[str, Any]] = field(default_factory=dict)  # guideline id -> info
    items: list[dict[str, Any]] = field(default_factory=list)
    unassigned: list[str] = field(default_factory=list)


def _records(export: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    for key in keys:
        if isinstance(export.get(key), list):
            return export[key]
    return []


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "guideline"


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _author(record: dict[str, Any]) -> str | None:
    for key in ("author_name", "author", "created_by"):
        if record.get(key):
            return str(record[key]).strip()
    return None


def _create_eval_brand(db: Any, name: str) -> tuple[UUID, UUID]:
    """An evaluation-only brand: inactive user (no password), marked profile, no products."""
    from app.models.brand_profile import BrandProfile
    from app.models.user import User

    user = User(id=uuid4(), email=f"{_slug(name)}@eval.local", hashed_password="!",
                is_active=False)
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name=" ".join(name.split()),
                         description=EVAL_DESCRIPTION)
    db.add(user)
    db.flush()
    db.add(brand)
    db.flush()
    return brand.id, user.id


def import_export(
    db: Any,
    export: dict[str, Any],
    *,
    uploads_dir: Path,
    out_path: Path,
    encoder: Any,
    dry_run: bool = False,
    evaluation: bool = False,
    eval_dir: Path | None = None,
) -> ImportReport:
    """Import guidelines from ``export`` into ``db`` and write the questions file(s)."""
    from sqlalchemy import func, select

    from app.models.brand_profile import BrandProfile
    from app.models.document import Document
    from app.services.knowledge import FAILED, PENDING, KnowledgeService

    report = ImportReport()
    guidelines = []
    for record in _records(export, "guidelines", "brand_guidelines"):
        if record.get("sample") is True and not evaluation:
            report.samples_skipped += 1
            continue
        missing = [k for k in ("id", "brand_name", "title", "text") if not record.get(k)]
        if missing:
            report.invalid.append(f"{record.get('id', '?')}: missing {', '.join(missing)}")
            continue
        guidelines.append(record)
    rag_questions = [r for r in _records(export, "rag_questions") if r.get("sample") is not True]
    report.guidelines = len(guidelines)

    names = {_key(g["brand_name"]) for g in guidelines}
    brands: dict[str, tuple[UUID, UUID, bool]] = {}
    if names:
        rows = db.execute(select(BrandProfile.brand_name, BrandProfile.id, BrandProfile.user_id,
                                 BrandProfile.description)
                          .where(func.lower(func.trim(BrandProfile.brand_name)).in_(names)))
        brands = {_key(name): (brand_id, user_id,
                               (description or "").startswith(EVAL_MARKER))
                  for name, brand_id, user_id, description in rows}

    service = KnowledgeService(db, encoder)
    documents: dict[str, UUID] = {}
    new_rows: list[Document] = []
    files: list[tuple[Path, str]] = []
    for g in guidelines:
        match = brands.get(_key(g["brand_name"]))
        if match is None and evaluation and not dry_run:
            brand_id, user_id = _create_eval_brand(db, g["brand_name"])
            match = brands[_key(g["brand_name"])] = (brand_id, user_id, True)
            report.eval_brands.append({"brand_name": " ".join(g["brand_name"].split()),
                                       "brand_profile_id": str(brand_id),
                                       "user_id": str(user_id), "created": True})
        if match is None:
            report.unmatched.append(f"{g['id']}: {g['brand_name']}")
            continue
        brand_id, user_id, is_eval_brand = match
        if evaluation and is_eval_brand and not any(
                b["brand_profile_id"] == str(brand_id) for b in report.eval_brands):
            report.eval_brands.append({"brand_name": " ".join(g["brand_name"].split()),
                                       "brand_profile_id": str(brand_id),
                                       "user_id": str(user_id), "created": False})
        sample = g.get("sample") is True
        report.imported[g["id"]] = {
            "brand_profile_id": str(brand_id), "title": g["title"],
            "split": "dev" if sample else "test",
            "author": SAMPLE_AUTHOR if sample else _author(g)}
        text = g["text"]
        checksum = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = db.execute(select(Document).where(
            Document.brand_profile_id == brand_id, Document.checksum == checksum)).scalar()
        if existing is not None:
            documents[g["id"]] = existing.id
            report.reused += 1
            continue
        document_id = uuid4()
        path = Path(uploads_dir) / "guidelines" / f"{document_id}.txt"
        documents[g["id"]] = document_id
        files.append((path, text))
        new_rows.append(Document(
            id=document_id, owner_type="BRAND", owner_id=brand_id, brand_profile_id=brand_id,
            document_type="GUIDELINE", visibility="INTERNAL", title=g["title"][:255],
            filename=f"{_slug(g['title'])}.txt", storage_uri=path.resolve().as_uri(),
            mime_type="text/plain", checksum=checksum, uploaded_by=user_id,
            ingest_status=PENDING,
        ))
    report.created = len(new_rows)
    for gid, document_id in documents.items():
        report.imported[gid]["document_id"] = str(document_id)

    if not dry_run:
        for path, text in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        if new_rows:
            service.register(new_rows)  # commits (with any eval brands flushed above)
        elif report.eval_brands:
            db.commit()
        statuses = dict(db.execute(select(Document.id, Document.ingest_status)
                                   .where(Document.id.in_(list(documents.values())))).all())
        for document_id in documents.values():
            if statuses.get(document_id) in (PENDING, FAILED):
                report.ingested[service.ingest(document_id).status] += 1

    questions = []
    for g in guidelines:
        if g.get("sample") is True:
            continue  # the F2 file never had samples
        for q in g.get("questions") or []:
            not_covered = bool(q.get("not_covered")) or q.get("answer") in (None, "")
            questions.append({
                "question": q.get("question"),
                "expected_answer": NOT_COVERED if not_covered else q.get("answer"),
                "document_id": str(documents[g["id"]]) if g["id"] in documents else None,
                "brand": g["brand_name"],
                "author": g.get("author_name"),
                "guideline_id": g["id"],
            })
    report.questions = len(questions)
    report.rag_questions = len(rag_questions)
    if evaluation:
        report.items, report.unassigned = eval_items(guidelines, rag_questions, report.imported)
    if not dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(
            {"guideline_questions": questions, "rag_questions": rag_questions},
            ensure_ascii=False, indent=2), encoding="utf-8")
        report.output = out_path
        if evaluation:
            target = Path(eval_dir or out_path.parent)
            (target / "guideline_eval.jsonl").write_text(
                "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in report.items),
                encoding="utf-8")
            (target / "eval_brands.json").write_text(json.dumps(
                {"marker": EVAL_MARKER, "database": "rag-work only",
                 "brands": report.eval_brands}, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


# ---- F6 evaluation items -------------------------------------------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def eval_items(guidelines: list[dict[str, Any]], rag_questions: list[dict[str, Any]],
               imported: dict[str, dict[str, Any]], *, seed: int = OOS_SEED
               ) -> tuple[list[dict[str, Any]], list[str]]:
    """The F6 question rows (and the ids of rag_questions that fit no split).

    test: every question of an imported non-sample guideline (not_covered → NOT_COVERED,
    else ANSWERED) + OUT_OF_SCOPE rag_questions at even positions in sha256(id) order.
    dev: the sample guideline's questions, ANSWERABLE / NOT_COVERED rag_questions that
    reference a sample guideline, OUT_OF_SCOPE rag_questions at odd positions.
    A rag_question that references a test guideline (or nothing known) is not used: it
    would add to the frozen test set, so it is reported instead."""
    items: list[dict[str, Any]] = []
    unassigned: list[str] = []
    for g in guidelines:
        info = imported.get(g["id"])
        if info is None or "document_id" not in info:
            continue  # unmatched brand (no document)
        for n, q in enumerate(g.get("questions") or [], start=1):
            not_covered = bool(q.get("not_covered")) or q.get("answer") in (None, "")
            items.append({
                "id": f"{g['id']}#q{n}", "split": info["split"],
                "kind": NOT_COVERED if not_covered else "ANSWERED",
                "question": q.get("question"),
                "expected_answer": NOT_COVERED if not_covered else q.get("answer"),
                "document_id": info["document_id"], "brand_profile_id": info["brand_profile_id"],
                "guideline_id": g["id"], "guideline_title": info["title"],
                "guideline_author": info["author"],
                "question_author": info["author"] if info["split"] == "dev" else (
                    _author(q) or info["author"]),
            })

    oos = sorted((r for r in rag_questions if KINDS.get(r.get("question_kind")) ==
                  "OUT_OF_SCOPE"), key=lambda r: _sha(str(r["id"])))
    test_brands = sorted({i["brand_profile_id"] for i in imported.values()
                          if i["split"] == "test" and "document_id" in i})
    rng = random.Random(seed)
    for position, r in enumerate(oos):
        items.append({
            "id": str(r["id"]), "split": "test" if position % 2 == 0 else "dev",
            "kind": "OUT_OF_SCOPE", "question": r.get("question"),
            "expected_answer": r.get("expected_answer"), "document_id": None,
            "brand_profile_id": rng.choice(test_brands) if test_brands else None,
            "guideline_id": None, "guideline_title": None, "guideline_author": None,
            "question_author": _author(r)})

    refs = guideline_refs(guidelines)
    for r in rag_questions:
        kind = KINDS.get(r.get("question_kind"))
        if kind == "OUT_OF_SCOPE":
            continue
        gid = refs.get(_ref_key(r.get("document_ref")))
        info = imported.get(gid) if gid else None
        if kind is None or info is None or info["split"] != "dev" or "document_id" not in info:
            unassigned.append(str(r.get("id")))
            continue
        items.append({
            "id": str(r["id"]), "split": "dev", "kind": kind, "question": r.get("question"),
            "expected_answer": NOT_COVERED if kind == NOT_COVERED else r.get("expected_answer"),
            "document_id": info["document_id"], "brand_profile_id": info["brand_profile_id"],
            "guideline_id": gid, "guideline_title": info["title"],
            "guideline_author": info["author"], "question_author": _author(r)})
    return items, unassigned


SAMPLE_SUFFIX = re.compile(r"\s*\(sample\)\s*$", re.IGNORECASE)


def _ref_key(ref: Any) -> str:
    return _key(SAMPLE_SUFFIX.sub("", str(ref or "")))


def guideline_refs(guidelines: list[dict[str, Any]]) -> dict[str, str]:
    """``document_ref`` → guideline id. Data Studio writes either the guideline id or
    "<brand_name> · <title>", with " (sample)" after a sample's title."""
    refs: dict[str, str] = {}
    for g in guidelines:
        refs[_ref_key(g["id"])] = g["id"]
        refs[_ref_key(f"{' '.join(g['brand_name'].split())} · {g['title']}")] = g["id"]
    return refs


def counts(items: list[dict[str, Any]]) -> dict[str, Counter[str]]:
    return {
        "split/kind": Counter(f"{i['split']}/{i['kind']}" for i in items),
        "split/guideline_author": Counter(f"{i['split']}/{i['guideline_author']}"
                                          for i in items if i["guideline_author"]),
        "split/question_author": Counter(f"{i['split']}/{i['question_author']}"
                                         for i in items),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Import Data Studio guidelines into RAG.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    parser.add_argument("--input", required=True, type=Path, help="Data Studio export JSON")
    parser.add_argument("--out", type=Path, help="questions file (default BB_DATA/rag_eval/…)")
    parser.add_argument("--eval", action="store_true",
                        help="F6: import the sample (dev), create eval-only brands, write "
                             "guideline_eval.jsonl and eval_brands.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    target = use_database(args.db)

    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import default_encoder

    export = json.loads(args.input.read_text(encoding="utf-8"))
    out = args.out or Path(settings.bb_data) / "rag_eval" / "guideline_questions.json"
    db = SessionLocal()
    try:
        report = import_export(db, export, uploads_dir=Path(settings.uploads_dir), out_path=out,
                               encoder=default_encoder(), dry_run=args.dry_run,
                               evaluation=args.eval)
    finally:
        db.close()
    print(f"database={target} guidelines={report.guidelines} "
          f"samples skipped={report.samples_skipped} invalid={len(report.invalid)} "
          f"unmatched={len(report.unmatched)} created={report.created} reused={report.reused} "
          f"ingested={dict(report.ingested)}")
    for line in report.invalid:
        print(f"  invalid: {line}")
    for line in report.unmatched:
        print(f"  unmatched brand: {line}")
    print(f"questions={report.questions} rag_questions={report.rag_questions} "
          f"output={report.output or '(dry run: not written)'}")
    if args.eval:
        for brand in report.eval_brands:
            print(f"  eval brand: {brand['brand_name']} "
                  f"({'created' if brand['created'] else 'existing'})")
        for name, counter in counts(report.items).items():
            print(f"{name}:")
            for key, value in sorted(counter.items()):
                print(f"  {key:<40} {value}")
        if report.unassigned:
            print(f"rag_questions not used (reference a test guideline or nothing): "
                  f"{report.unassigned}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
