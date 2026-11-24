"""Blind pair cards and the AI labelling loop for train / validation (protocol ai-label-v1).

    cd backend
    python -m scripts.pair_cards build      --plan ../.local/ai_labels/v4_train_plan.json --set v4-train --splits-file <...>/splits_v1.json
    python -m scripts.pair_cards status     --set v4-train
    python -m scripts.pair_cards next-batch --set v4-train --size 25     # the next cards, compact and blind
    python -m scripts.pair_cards record     --set v4-train --file ../.local/ai_labels/batch.json
    python -m scripts.pair_cards agreement  --set v4-train               # self-agreement on the repeats
    python -m scripts.pair_cards freeze     --set v4-train --rater-id claude-code:<model id>

Files (in --dir, default ../.local/ai_labels; never committed):
  pair_set_v4_train.json   the cards (pair set v2/v3 format, pair_set v4-train, ids t0001...)
  queue_v4_train.json      serving order + repeats (a seeded 10 %, later, under a new id). Not for the rater.
  batch_v4_train.json      the current batch
  ratings_v4_train.jsonl   one line per recorded rating, with the time
  ai_labels_v4_train.json  + .manifest.json, written by freeze
  SHA256SUMS               SHA-256 of every file above except the batch and the ratings
build reads the database (DATABASE_URL, never printed) and writes no rows. The other commands use
the files only. next-batch never shows eligibility_hint, failing_rules, ids, names or handles.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from app.ml.labels import pair_cards as pc
from scripts.content_intelligence import connection_session


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    out: Callable[[str], None] = print
    now: Callable[[], str] = field(default=_now)


# ---- paths and state -----------------------------------------------------------------------
@dataclass
class Paths:
    dir: Path
    ps: pc.PairSet

    def _p(self, name: str) -> Path:
        return self.dir / name

    @property
    def cards(self) -> Path:
        return self._p(f"pair_set_{self.ps.stem}.json")

    @property
    def queue(self) -> Path:
        return self._p(f"queue_{self.ps.stem}.json")

    @property
    def batch(self) -> Path:
        return self._p(f"batch_{self.ps.stem}.json")

    @property
    def ratings(self) -> Path:
        return self._p(f"ratings_{self.ps.stem}.jsonl")

    @property
    def labels(self) -> Path:
        return self._p(f"ai_labels_{self.ps.stem}.json")

    @property
    def manifest(self) -> Path:
        return self._p(f"ai_labels_{self.ps.stem}.manifest.json")

    @property
    def sums(self) -> Path:
        return self._p("SHA256SUMS")


def _paths(args) -> Paths:
    return Paths(Path(args.dir), pc.pair_set(args.set))


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _ratings(p: Paths) -> dict[str, dict[str, Any]]:
    if not p.ratings.exists():
        return {}
    out = {}
    for line in p.ratings.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out.setdefault(r["card_id"], r)  # the first rating counts
    return out


@dataclass
class State:
    cards: dict[str, dict[str, Any]]
    repeats: dict[str, str]
    queue: list[str]
    card_sha: str


def _state(p: Paths) -> State:
    if not p.cards.exists() or not p.queue.exists():
        raise pc.PairCardError(f"no cards for {p.ps.name}: run build first")
    q = _read(p.queue)
    sha = pc.sha256_file(p.cards)
    if sha != q["card_file_sha256"]:
        raise pc.PairCardError("the card file changed since build (SHA-256 differs); nothing done")
    doc = _read(p.cards)
    return State({c["id"]: c for c in doc["pairs"]}, dict(q["repeats"]), list(q["queue"]), sha)


def _card_for(st: State, cid: str) -> dict[str, Any]:
    return st.cards[st.repeats.get(cid, cid)]


# ---- commands ------------------------------------------------------------------------------
def build(args, deps: Deps) -> dict[str, Any]:
    from app.ml.brand_split import FREEZE_SPLITS_SHA256, FreezeSplitError, load
    from app.services.pair_cards import PairCardService

    p = _paths(args)
    if _ratings(p):
        return {"refused": f"{p.ratings.name} already has ratings; build would change the cards",
                "written": 0}
    try:
        held = load(args.splits_file, args.expected_sha256 or FREEZE_SPLITS_SHA256).test_only_creators
    except (FreezeSplitError, FileNotFoundError) as error:
        return {"refused": str(error), "written": 0}
    plan = _read(Path(args.plan))
    if plan.get("report", {}).get("split") != p.ps.split:
        return {"refused": f"the plan is for split {plan.get('report', {}).get('split')!r}, "
                           f"not {p.ps.split!r}", "written": 0}
    as_of = date.fromisoformat(args.as_of) if args.as_of else datetime.now(UTC).date()
    with deps.session() as session:
        built = PairCardService(session).build(plan["labels"], p.ps, held, as_of)
    checks = {k: len(v) for k, v in built.checks.items()}
    report: dict[str, Any] = {
        "pair_set": p.ps.name,
        "split": p.ps.split,
        "plan_pairs": len(plan["labels"]),
        "cards": len(built.cards),
        "campaigns": len({c["campaign_id"] for c in built.cards}),
        "distinct_creators": len({c["creator_id"] for c in built.cards}),
        "checks": checks,
        "checks_passed": pc.checks_passed(built.checks),
        "written": 0,
    }
    if not report["checks_passed"]:
        report["refused"] = "a check failed; nothing written"
        report["failed"] = {k: v[:10] for k, v in built.checks.items() if v}
        return report
    ids = [c["id"] for c in built.cards]
    repeats = pc.pick_repeats(ids, p.ps)
    queue = pc.build_queue(ids, repeats, p.ps)
    doc = {
        "generated": as_of.isoformat(),
        "seed": pc.SEED,
        "version": 4,
        "pair_set": p.ps.name,
        "card_version": pc.CARD_VERSION,
        "held_out_campaign_ids": [],
        "groups": built.groups,
        "rule": f"{pc.PER_CAMPAIGN} pairs per {p.ps.split} campaign (fit=2, near_rate=1, far=1), "
                f"<= {pc.MAX_USE} per creator, no held-out creator, no labelled pair; "
                "deal types after deal-model-remap-v1",
        "plan_sha256": pc.sha256_file(args.plan),
        "splits_sha256": pc.sha256_file(args.splits_file),
        "pairs": built.cards,
    }
    p.dir.mkdir(parents=True, exist_ok=True)
    p.cards.write_bytes(pc.dump(doc))
    card_sha = pc.sha256_file(p.cards)
    p.queue.write_bytes(pc.dump({
        "pair_set": p.ps.name,
        "card_file": p.cards.name,
        "card_file_sha256": card_sha,
        "repeat_share": pc.REPEAT_SHARE,
        "repeats": repeats,
        "queue": queue,
    }))
    p.batch.unlink(missing_ok=True)
    pc.update_sha256sums(p.sums, {
        p.cards.name: card_sha,
        p.queue.name: pc.sha256_file(p.queue),
        Path(args.plan).name: doc["plan_sha256"],
    })
    report.update(written=len(built.cards), repeats=len(repeats), queue=len(queue),
                  card_file=str(p.cards), card_file_sha256=card_sha)
    return report


def status(args, deps: Deps) -> dict[str, Any]:
    p = _paths(args)
    st = _state(p)
    rated = _ratings(p)
    batch = _read(p.batch)["batch"] if p.batch.exists() else []
    return {
        "pair_set": p.ps.name,
        "cards": len(st.cards),
        "repeats": len(st.repeats),
        "queue": len(st.queue),
        "rated": sum(1 for c in st.queue if c in rated),
        "remaining": sum(1 for c in st.queue if c not in rated),
        "current_batch": len(batch),
        "current_batch_unrated": sum(1 for c in batch if c not in rated),
        "frozen": p.labels.exists(),
    }


def next_batch(args, deps: Deps) -> dict[str, Any]:
    p = _paths(args)
    st = _state(p)
    rated = _ratings(p)
    batch = _read(p.batch)["batch"] if p.batch.exists() else []
    open_ids = [c for c in batch if c not in rated]
    if not open_ids:
        open_ids = [c for c in st.queue if c not in rated][: args.size]
        p.batch.write_bytes(pc.dump({"pair_set": p.ps.name, "batch": open_ids,
                                     "issued_at": deps.now()}))
    text = "\n\n".join(pc.compact(cid, _card_for(st, cid)) for cid in open_ids)
    if text:
        deps.out(text)
    return {"pair_set": p.ps.name, "batch": open_ids,
            "remaining_after": sum(1 for c in st.queue if c not in rated) - len(open_ids)}


def record(args, deps: Deps) -> dict[str, Any]:
    p = _paths(args)
    _state(p)
    if p.labels.exists():
        return {"refused": "already frozen", "recorded": 0}
    rated = _ratings(p)
    batch = _read(p.batch)["batch"] if p.batch.exists() else []
    try:
        items = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return {"refused": f"cannot read the batch file: {error}", "recorded": 0}
    errors = pc.validate_batch(items, batch, set(rated))
    if errors:
        return {"refused": "nothing recorded", "errors": errors, "recorded": 0}
    at = deps.now()
    with p.ratings.open("a", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps({
                "card_id": it["card_id"],
                "brand_rating": it["brand_rating"],
                "creator_rating": it["creator_rating"],
                "unsure": bool(it.get("unsure", False)),
                "rationale": it["rationale"].strip(),
                "rated_at": at,
            }, ensure_ascii=False) + "\n")
    rated = _ratings(p)
    return {"recorded": len(items), "batch_unrated": sum(1 for c in batch if c not in rated),
            "rated": len(rated)}


def agreement(args, deps: Deps) -> dict[str, Any]:
    p = _paths(args)
    st = _state(p)
    return {"pair_set": p.ps.name, **pc.agreement(_ratings(p), st.repeats)}


def freeze(args, deps: Deps) -> dict[str, Any]:
    p = _paths(args)
    st = _state(p)
    try:
        pc.check_rater_id(args.rater_id)
    except pc.PairCardError as error:
        return {"refused": str(error), "written": 0}
    if p.labels.exists():
        return {"refused": f"{p.labels.name} exists: the set is frozen", "written": 0}
    rated = _ratings(p)
    open_ids = [c for c in st.queue if c not in rated]
    if open_ids:
        return {"refused": f"{len(open_ids)} cards are not rated yet", "written": 0}
    labels = pc.frozen_labels(st.cards, rated, st.repeats)
    report = pc.agreement(rated, st.repeats)
    times = sorted(r["rated_at"] for r in rated.values())
    frozen_at = deps.now()
    doc = {
        "protocol": pc.PROTOCOL,
        "label_set": p.ps.label_set,
        "pair_set": p.ps.name,
        "split": p.ps.split,
        "rater_id": args.rater_id,
        "rubric_version": pc.RUBRIC_VERSION,
        "card_file": p.cards.name,
        "card_file_sha256": st.card_sha,
        "frozen_at": frozen_at,
        "labels": labels,
    }
    p.labels.write_bytes(pc.dump(doc))
    sha = pc.sha256_file(p.labels)
    manifest = {
        "file": p.labels.name,
        "sha256": sha,
        "protocol": pc.PROTOCOL,
        "label_set": p.ps.label_set,
        "pair_set": p.ps.name,
        "split": p.ps.split,
        "rater_id": args.rater_id,
        "model_id": args.rater_id.removeprefix(pc.RATER_PREFIX),
        "rubric_version": pc.RUBRIC_VERSION,
        "card_file": p.cards.name,
        "card_file_sha256": st.card_sha,
        "counts": {"labels": len(labels), "repeats": len(st.repeats), **report["labels"]},
        "agreement": {k: v for k, v in report.items() if k != "labels"},
        "rated_from": times[0],
        "rated_to": times[-1],
        "frozen_at": frozen_at,
    }
    p.manifest.write_bytes(pc.dump(manifest))
    pc.update_sha256sums(p.sums, {p.labels.name: sha, p.manifest.name: pc.sha256_file(p.manifest)})
    return {"written": len(labels), "file": str(p.labels), "sha256": sha,
            "manifest": str(p.manifest), "agreement": manifest["agreement"]}


# ---- cli -----------------------------------------------------------------------------------
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pair_cards", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    def add(name: str) -> argparse.ArgumentParser:
        s = sub.add_parser(name)
        s.add_argument("--set", required=True, choices=sorted(pc.SETS))
        s.add_argument("--dir", default="../.local/ai_labels")
        return s

    b = add("build")
    b.add_argument("--plan", required=True, help="label_pairs_rubric plan --output file")
    b.add_argument("--splits-file", required=True, help="the freeze's splits_v1.json (held-out)")
    b.add_argument("--expected-sha256", help="override the freeze hash (tests only)")
    b.add_argument("--as-of", help="date for the eligibility hints (default today)")
    add("status")
    n = add("next-batch")
    n.add_argument("--size", type=int, default=25)
    r = add("record")
    r.add_argument("--file", required=True)
    add("agreement")
    f = add("freeze")
    f.add_argument("--rater-id", required=True, help="claude-code:<model id>")
    return p


COMMANDS = {
    "build": build,
    "status": status,
    "next-batch": next_batch,
    "record": record,
    "agreement": agreement,
    "freeze": freeze,
}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    try:
        result = COMMANDS[args.command](args, deps)
    except pc.PairCardError as error:
        result = {"refused": str(error)}
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(0 if "refused" not in main() else 1)
