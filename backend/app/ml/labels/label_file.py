"""Label files -> pair_labels rows (scripts/pair_labels_file.py). Pure: no database.

Label sets and their split:
    pairs-v4-ai-train   AI (ai-label-v1, frozen by scripts/pair_cards.py)   train
    pairs-v4-ai-val     AI                                                  validation
    pairs-v1-human, pairs-v2-human-adj, pairs-v2-rubric   the human test export   test

Refused (the whole file, nothing written): a label whose campaign split is not the set's split, a
held-out creator in a train / validation label, an unknown pair (campaign, creator or card), a file
whose SHA-256 differs from its manifest (or, for the human export, from the known hash), a score
outside 0-3, an AI file under a human set and a human file under an AI set.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.ml.labels.pair_cards import PROTOCOL, RATER_PREFIX, RUBRIC_VERSION

NAMESPACE = uuid.UUID("6f1c2a52-7b1d-4b8e-9f3a-b7c0b5e1a001")  # the pair-label loader namespace
HUMAN_EXPORT_SHA256 = "112fc9e4c47fe6573880d04c9f66f0c514a148a9b182209e0322cbe766d8694d"


@dataclass(frozen=True)
class LabelSet:
    name: str
    kind: str  # ai | human
    split: str  # train | validation | test


LABEL_SETS = {
    s.name: s
    for s in (
        LabelSet("pairs-v4-ai-train", "ai", "train"),
        LabelSet("pairs-v4-ai-val", "ai", "validation"),
        LabelSet("pairs-v1-human", "human", "test"),
        LabelSet("pairs-v2-human-adj", "human", "test"),
        LabelSet("pairs-v2-rubric", "human", "test"),
    )
}
MAXLEN = {"rater_id": 40, "label_source": 24, "rubric_version": 16}


class LabelFileError(ValueError):
    pass


def label_set(name: str) -> LabelSet:
    if name not in LABEL_SETS:
        raise LabelFileError(f"unknown label set {name!r}; one of {sorted(LABEL_SETS)}")
    return LABEL_SETS[name]


def label_id(label_set_name: str, record_id: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"pair-label:{label_set_name}:{record_id}")


@dataclass
class Record:
    record_id: str
    campaign_id: str
    creator_id: str
    rater_id: str
    brand_rating: Any
    creator_rating: Any
    rationale: str
    rubric_version: str
    unsure: bool = False
    mutually_relevant: bool | None = None


@dataclass
class LabelFile:
    kind: str
    sha256: str
    records: list[Record]
    manifest: dict[str, Any] = field(default_factory=dict)
    cards: dict[str, tuple[str, str]] | None = None  # AI: card id -> (campaign, creator)
    other_sets: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_path(path: Path) -> Path:
    return path.with_name(path.name.removesuffix(".json") + ".manifest.json")


def read(path: str | Path, ls: LabelSet, *, manifest_path: str | Path | None = None,
         expected_sha256: str | None = None) -> LabelFile:
    """Reads the file and its integrity facts; every problem found goes into .problems."""
    path = Path(path)
    sha = _sha(path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    is_ai = isinstance(doc, dict) and doc.get("protocol") == PROTOCOL and "labels" in doc
    is_human = isinstance(doc, dict) and isinstance(doc.get("pair_labels"), list)
    if is_ai:
        return _read_ai(path, doc, sha, ls, manifest_path)
    if is_human:
        return _read_human(doc, sha, ls, expected_sha256)
    return LabelFile("unknown", sha, [], problems=["neither an AI label file nor the human export"])


def _read_ai(path: Path, doc: dict, sha: str, ls: LabelSet,
             manifest_path: str | Path | None) -> LabelFile:
    out = LabelFile("ai", sha, [])
    if ls.kind != "ai":
        out.problems.append(f"an AI label file cannot be loaded under the human set {ls.name}")
    mpath = Path(manifest_path) if manifest_path else _manifest_path(path)
    if not mpath.exists():
        out.problems.append(f"manifest {mpath.name} not found")
    else:
        out.manifest = json.loads(mpath.read_text(encoding="utf-8"))
        if out.manifest.get("sha256") != sha:
            out.problems.append("the file's SHA-256 differs from its manifest")
    for key in ("label_set", "split"):
        want = ls.name if key == "label_set" else ls.split
        if doc.get(key) != want or (out.manifest and out.manifest.get(key) != want):
            out.problems.append(f"the file is for {key} {doc.get(key)!r}, not {want!r}")
    card_path = path.with_name(str(doc.get("card_file") or ""))
    if not doc.get("card_file") or not card_path.exists():
        out.problems.append("the card file named in the label file is missing")
    elif _sha(card_path) != doc.get("card_file_sha256"):
        out.problems.append("the card file's SHA-256 differs from the label file")
    else:
        cards = json.loads(card_path.read_text(encoding="utf-8"))["pairs"]
        out.cards = {c["id"]: (c["campaign_id"], c["creator_id"]) for c in cards}
    rater = str(doc.get("rater_id") or "")
    for r in doc["labels"]:
        out.records.append(
            Record(
                record_id=str(r.get("card_id")),
                campaign_id=str(r.get("campaign_id")),
                creator_id=str(r.get("creator_id")),
                rater_id=rater,
                brand_rating=r.get("brand_rating"),
                creator_rating=r.get("creator_rating"),
                rationale=str(r.get("rationale") or ""),
                rubric_version=str(doc.get("rubric_version") or ""),
                unsure=bool(r.get("unsure")),
            )
        )
    return out


def _read_human(doc: dict, sha: str, ls: LabelSet, expected_sha256: str | None) -> LabelFile:
    out = LabelFile("human", sha, [])
    if ls.kind != "human":
        out.problems.append(f"a human label file cannot be loaded under the AI set {ls.name}")
    if sha != (expected_sha256 or HUMAN_EXPORT_SHA256):
        out.problems.append("the file's SHA-256 differs from the known human export")
    sources = Counter(str(r.get("label_source")) for r in doc["pair_labels"])
    out.other_sets = {k: n for k, n in sorted(sources.items()) if k != ls.name}
    for r in doc["pair_labels"]:
        if r.get("label_source") != ls.name:
            continue
        out.records.append(
            Record(
                record_id=str(r.get("id")),
                campaign_id=str(r.get("campaign_id")),
                creator_id=str(r.get("creator_id")),
                rater_id=str(r.get("rater_id") or ""),
                brand_rating=r.get("brand_rating"),
                creator_rating=r.get("creator_rating"),
                rationale=str(r.get("rationale") or ""),
                rubric_version=str(r.get("rubric_version") or ""),
                mutually_relevant=r.get("mutually_relevant"),
            )
        )
    return out


def _score_ok(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 3


@dataclass
class LoadPlan:
    label_set: str
    rows: list[dict[str, Any]]
    refused: dict[str, list[str]]
    problems: list[str]

    @property
    def blocked(self) -> bool:
        return bool(self.refused or self.problems)

    def report(self) -> dict[str, Any]:
        reasons = Counter(why for whys in self.refused.values() for why in whys)
        return {
            "label_set": self.label_set,
            "records": len(self.rows) + len(self.refused),
            "loadable": len(self.rows),
            "refused": len(self.refused),
            "refused_by_reason": dict(sorted(reasons.items())),
            "refused_examples": dict(list(sorted(self.refused.items()))[:10]),
            "file_problems": self.problems,
            "by_ml_split": dict(Counter(r["ml_split"] for r in self.rows)),
            "blocked": self.blocked,
        }


def plan(lf: LabelFile, ls: LabelSet, *, campaign_split: Mapping[str, str | None],
         creators: set[str], held_out: Iterable[str]) -> LoadPlan:
    """The rows to insert and every refusal (any refusal blocks the whole file)."""
    held = {str(x) for x in held_out}
    rows, refused, seen = [], {}, set()
    for i, r in enumerate(lf.records):
        why = []
        key = r.record_id
        if r.record_id in seen:
            why.append("duplicate record id")
            key = f"{r.record_id}#{i}"  # keep the first record's reasons in the report
        seen.add(r.record_id)
        if r.campaign_id not in campaign_split:
            why.append("campaign not in the database")
        elif campaign_split[r.campaign_id] != ls.split:
            why.append(f"campaign split {campaign_split[r.campaign_id]!r} is not {ls.split!r}")
        if r.creator_id not in creators:
            why.append("creator not in the database")
        if ls.split != "test" and r.creator_id in held:
            why.append("held-out creator in a train / validation label")
        if lf.kind == "ai" and lf.cards is not None and lf.cards.get(r.record_id) != (
            r.campaign_id, r.creator_id
        ):
            why.append("unknown pair (not this card in the card file)")
        for side in ("brand_rating", "creator_rating"):
            if not _score_ok(getattr(r, side)):
                why.append(f"{side} not an integer 0-3")
        if lf.kind == "ai" and not r.rater_id.startswith(RATER_PREFIX):
            why.append("AI label without a claude-code rater id")
        if lf.kind == "human" and r.rater_id.startswith(RATER_PREFIX):
            why.append("AI rater in a human label set")
        if (
            lf.kind == "human"
            and r.mutually_relevant is not None
            and _score_ok(r.brand_rating)
            and _score_ok(r.creator_rating)
            and (r.brand_rating >= 2 and r.creator_rating >= 2) != bool(r.mutually_relevant)
        ):
            why.append("mutually_relevant differs from the generated column")
        rubric = RUBRIC_VERSION if lf.kind == "ai" else r.rubric_version
        for col, val in (("rater_id", r.rater_id), ("rubric_version", rubric),
                         ("label_source", ls.name)):
            if not val:
                why.append(f"{col} empty")
            elif len(val) > MAXLEN[col]:
                why.append(f"{col} longer than {MAXLEN[col]}")
        if why:
            refused[key] = why
            continue
        rationale = r.rationale
        if r.unsure:
            rationale = f"[unsure] {rationale}"
        rows.append(
            {
                "id": label_id(ls.name, r.record_id),
                "campaign_id": uuid.UUID(r.campaign_id),
                "creator_id": uuid.UUID(r.creator_id),
                "rater_id": r.rater_id,
                "brand_rating": r.brand_rating,
                "creator_rating": r.creator_rating,
                "rationale": rationale,
                "label_source": ls.name,
                "rubric_version": rubric,
                "ml_split": campaign_split[r.campaign_id],
            }
        )
    problems = list(lf.problems)
    if not lf.records:
        problems.append(f"no records for {ls.name} in the file")
    return LoadPlan(ls.name, rows, refused, problems)
