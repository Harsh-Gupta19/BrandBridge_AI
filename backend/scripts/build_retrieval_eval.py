"""Build the RAG retrieval evaluation set from the product sheets (RAG F3).

    python -m scripts.build_retrieval_eval --db rag-work

Split (fixed, by brand): int(sha256(str(brand_profile_id))[:8], 16) % 100 < 70 -> dev,
else test. Every question of a brand lands in the same split; the test split is never used
for tuning.

Per READY product sheet, template questions only where the section exists:
  price         "How much does <title> cost?"        evidence: the list price ("₹310")
  how_to_use    "How do I use <title>?"              evidence: the first step
  who_for       "Who is <title> meant for?"          evidence: the section's first sentence
  key_features  "What are the key features of …?"    evidence: the first feature
  tags          "Which handle and hashtag … tag?"    evidence: "Tag @handle …"
  faq           one FAQ question reworded by a template; evidence: its answer's first sentence
English for all; Hinglish and Hindi (Devanagari) variants for ~20% of the non-FAQ questions
each (chosen by a hash, so reproducible). Evidence is copied from the PDF text (extracted the
same way as ingestion) and kept only if it occurs in one of the gold document's chunks.

Plus ~100 NOT_COVERED questions on topics absent from the sheet (checked by string search
over the document's chunks), for score logging.

Writes <BB_DATA>/rag_eval/retrieval_dev.jsonl, retrieval_test.jsonl and
retrieval_counts.json (outside the repo; never commit them).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from uuid import UUID

from scripts._db import DATABASES, use_database

DEV_SHARE = 70
NOT_COVERED_TARGET = 100

TEMPLATES = {
    "price": ("How much does {t} cost?", "{t} ka price kitna hai?", "{t} की कीमत कितनी है?"),
    "how_to_use": ("How do I use {t}?", "{t} ko kaise use karein?", "{t} का इस्तेमाल कैसे करें?"),
    "who_for": ("Who is {t} meant for?", "{t} kiske liye hai?", "{t} किसके लिए है?"),
    "key_features": ("What are the key features of {t}?", "{t} ke main features kya hain?",
                     "{t} की मुख्य खूबियाँ क्या हैं?"),
    "tags": ("Which handle and hashtag should I tag when I post about {t}?",
             "{t} ke post mein kaunsa handle aur hashtag tag karein?",
             "{t} की पोस्ट में कौन सा हैंडल और हैशटैग टैग करें?"),
}
SECTION_OF = {"how_to_use": "how to use", "who_for": "who it is for",
              "key_features": "key features"}
FAQ_REWRITES = [
    (r"^Can I ", "Is it okay if I "), (r"^Is there ", "Does it come with "),
    (r"^Is it ", "Would you say it is "), (r"^How do I ", "What is the way to "),
    (r"^How long ", "For how long "), (r"^Do I ", "Will I "), (r"^Do you ", "Does the brand "),
    (r"^Does it ", "Will it "), (r"^What ", "Could you tell me what "),
    (r"^When ", "By when "), (r"^Where ", "In which place "), (r"^Will ", "Tell me if "),
]
NOT_COVERED_TOPICS = [
    ("What is the warranty claim address for {t}?", ["claim address"]),
    ("How do I make a franchise enquiry with {b}?", ["franchise"]),
    ("Is {t} halal certified?", ["halal"]),
    ("What is the GST number of {b}?", ["gst", "gstin"]),
    ("Can I pay for {t} in EMI instalments?", ["emi", "instalment"]),
    ("Where is the {b} factory located?", ["factory"]),
    ("Can I get a wholesale bulk discount on {t}?", ["wholesale", "bulk"]),
    ("What is the customer care phone number of {b}?", ["phone", "helpline", "customer care"]),
    ("Does {b} ship {t} to the USA?", ["usa", "international shipping"]),
    ("Who is the CEO of {b}?", ["ceo"]),
]


def normalise(text: str) -> str:
    text = text.replace("•", " ").replace(" ", " ")
    return " ".join(text.lower().split())


def split_of(brand_id: UUID | str) -> str:
    bucket = int(hashlib.sha256(str(brand_id).encode()).hexdigest()[:8], 16) % 100
    return "dev" if bucket < DEV_SHARE else "test"


def _pick(seed: str) -> int:
    return int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % 10


def _first_sentence(line: str, limit: int = 100) -> str:
    line = re.sub(r"^[•\-\*]\s*", "", line.strip())
    line = re.sub(r"^\d{1,2}[.)]?\s+", "", line)  # a step number
    sentence = re.split(r"(?<=[.!?])\s", line, maxsplit=1)[0]
    if len(sentence) > limit:
        sentence = sentence[:limit].rsplit(" ", 1)[0]
    return sentence.rstrip(" ,;:")


def _lines(doc) -> list[str]:
    return [line for page in doc.pages for line in page.text.split("\n") if line.strip()]


def _after(lines: list[str], heading: str) -> list[str]:
    """Lines after the first line equal to ``heading`` (case-insensitive)."""
    for i, line in enumerate(lines):
        if line.strip().lower() == heading:
            return lines[i + 1:]
    return []


def _faq(lines: list[str]) -> tuple[str, str] | None:
    rest = _after(lines, "frequently asked questions")
    for i, line in enumerate(rest[:-1]):
        if line.rstrip().endswith("?") and not rest[i + 1].rstrip().endswith("?"):
            return line.strip(), rest[i + 1].strip()
    return None


def _reword(question: str, title: str) -> str:
    for pattern, replacement in FAQ_REWRITES:
        if re.match(pattern, question):
            reworded = re.sub(pattern, replacement, question, count=1)
            return f"{reworded.rstrip('?')} ({title})?"
    return f"Quick question about {title}: {question[0].lower()}{question[1:]}"


def evidence_for(lines: list[str]) -> dict[str, str]:
    """kind -> evidence string copied from the sheet, for the kinds whose section exists."""
    found: dict[str, str] = {}
    for i, line in enumerate(lines[:-1]):
        if line.strip().lower() == "list price":
            match = re.search(r"₹\s?[\d,]+", lines[i + 1])
            if match:
                found["price"] = match.group(0).replace(" ", "")
            break
    for kind, heading in SECTION_OF.items():
        body = _after(lines, heading)
        if body:
            found[kind] = _first_sentence(body[0])
    for line in _after(lines, "disclosure and tags")[:6]:
        match = re.search(r"Tag @[\w.\-]+", line)
        if match:
            found["tags"] = match.group(0)
            break
    return {k: v for k, v in found.items() if len(v) >= 3}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Build the RAG retrieval eval set.")
    parser.add_argument("--db", required=True, choices=sorted(DATABASES))
    args = parser.parse_args()
    target = use_database(args.db)

    from sqlalchemy import text

    from app.ai.rag.extract import extract_pdf
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.services.knowledge import file_path

    db = SessionLocal()
    docs = db.execute(text("""
        SELECT d.id, d.brand_profile_id, d.title, d.storage_uri, b.brand_name
          FROM documents d JOIN brand_profiles b ON b.id = d.brand_profile_id
         WHERE d.ingest_status = 'READY' AND d.document_type = 'PRODUCT_SHEET'
         ORDER BY d.id""")).all()
    chunk_texts: dict[UUID, list[str]] = {}
    for document_id, chunk_text in db.execute(text(
            "SELECT document_id, chunk_text FROM document_chunks ORDER BY document_id, chunk_index")):
        chunk_texts.setdefault(document_id, []).append(normalise(chunk_text))
    db.close()

    rows: list[dict] = []
    dropped: Counter[str] = Counter()
    not_covered = 0
    every = max(1, len(docs) // NOT_COVERED_TARGET)
    for n, d in enumerate(docs):
        lines = _lines(extract_pdf(file_path(d.storage_uri), d.title))
        chunks = chunk_texts.get(d.id, [])
        split = split_of(d.brand_profile_id)
        base = {"split": split, "document_id": str(d.id),
                "brand_profile_id": str(d.brand_profile_id), "title": d.title,
                "expected": "ANSWERED"}

        def add(kind: str, language: str, question: str, evidence: str,
                d=d, base=base, chunks=chunks) -> None:
            if not any(normalise(evidence) in c for c in chunks):
                dropped[f"{kind}: evidence not in a stored chunk"] += 1
                return
            qid = hashlib.sha256(f"{d.id}|{kind}|{language}".encode()).hexdigest()[:12]
            rows.append({**base, "id": qid, "kind": kind, "language": language,
                         "question": question, "evidence": evidence})

        evidence = evidence_for(lines)
        for kind, ev in evidence.items():
            en, hinglish, hindi = TEMPLATES[kind]
            add(kind, "en", en.format(t=d.title), ev)
            pick = _pick(f"{d.id}|{kind}")
            if pick in (0, 1):
                add(kind, "hinglish", hinglish.format(t=d.title), ev)
            elif pick in (2, 3):
                add(kind, "hi", hindi.format(t=d.title), ev)
        faq = _faq(lines)
        if faq:
            add("faq", "en", _reword(faq[0], d.title), _first_sentence(faq[1]))
        else:
            dropped["faq: no FAQ section"] += 1

        if n % every == 0 and not_covered < NOT_COVERED_TARGET:
            whole = " ".join(chunks)
            for offset in range(len(NOT_COVERED_TOPICS)):
                template, absent = NOT_COVERED_TOPICS[(n // every + offset) % len(NOT_COVERED_TOPICS)]
                if not any(term in whole for term in absent):
                    qid = hashlib.sha256(f"{d.id}|not_covered".encode()).hexdigest()[:12]
                    rows.append({**base, "id": qid, "kind": "not_covered", "language": "en",
                                 "expected": "NOT_COVERED", "evidence": None,
                                 "question": template.format(t=d.title, b=d.brand_name)})
                    not_covered += 1
                    break

    out = Path(settings.bb_data) / "rag_eval"
    out.mkdir(parents=True, exist_ok=True)
    counts: dict[str, dict] = {}
    for split in ("dev", "test"):
        part = [r for r in rows if r["split"] == split]
        with (out / f"retrieval_{split}.jsonl").open("w", encoding="utf-8") as handle:
            for row in part:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts[split] = {
            "questions": len(part),
            "brands": len({r["brand_profile_id"] for r in part}),
            "documents": len({r["document_id"] for r in part}),
            "by_kind": dict(Counter(r["kind"] for r in part)),
            "by_language": dict(Counter(r["language"] for r in part)),
        }
    counts["dropped"] = dict(dropped)
    counts["split_rule"] = (f"int(sha256(str(brand_profile_id))[:8], 16) % 100 < {DEV_SHARE} "
                            "-> dev, else test")
    (out / "retrieval_counts.json").write_text(json.dumps(counts, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    print(f"database={target} documents={len(docs)} written to {out}")
    print(json.dumps(counts, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
