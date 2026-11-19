"""Bounded checkpoint copying for the authorized existing Instagram run."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import caption_finalization as cf

LOCAL = Path(__file__).resolve().parents[2] / ".local/ig10k_resume"


def sync(batch):
    inputs = {r["post_id"]: r for r in cf.batch_inputs(batch)}
    vocab = cf.vocabulary_from_terms(
        json.loads((cf.HOLDER / "inputs/taxonomy.json").read_text())["terms"]
    )
    count = 0
    for source in sorted(LOCAL.glob(f"primary_*/{batch}/part_*/*.jsonl")):
        actor = source.relative_to(LOCAL).parts[0]
        part = source.parent.name
        permitted = {
            r["post_id"]
            for r in cf.read_jsonl(
                cf.RUN_DIR / "batches" / batch / "input" / f"{part}.jsonl"
            )
        }
        rows = [cf.bind_sha(r, inputs) for r in cf.read_jsonl(source)]
        for row in rows:
            assert row["post_id"] in permitted
            errors = cf.validate_row(row, inputs[row["post_id"]], vocab)
            if errors:
                raise ValueError((source, row["post_id"], errors))
        target = (
            cf.RUN_DIR
            / "batches"
            / batch
            / "draft"
            / part
            / f"resume_{actor}_{source.name}"
        )
        cf.write_new(target, source.read_text())
        count += len(rows)
    print(json.dumps({"batch": batch, "new_checkpoint_rows_synced": count}), flush=True)


def reviews(batch, reviewer):
    inputs = {r["post_id"]: r for r in cf.batch_inputs(batch)}
    requested = {
        r["post_id"]
        for r in cf.read_jsonl(cf.RUN_DIR / "batches" / batch / "review/request.jsonl")
    }
    exp = cf.RUN_DIR / "batches" / batch / "review/request_expanded.jsonl"
    if exp.exists():
        requested.update(r["post_id"] for r in cf.read_jsonl(exp))
    sources = sorted((LOCAL / reviewer / batch).glob("*.jsonl"))
    seen = set()
    for source in sources:
        rows = cf.read_jsonl(source)
        for row in rows:
            assert row["post_id"] in requested and row["post_id"] not in seen
            assert (
                row.get("sha", inputs[row["post_id"]]["sha"])
                == inputs[row["post_id"]]["sha"]
            )
            seen.add(row["post_id"])
        cf.write_new(
            cf.RUN_DIR
            / "batches"
            / batch
            / "review/output"
            / f"resume_{reviewer}_{source.name}",
            source.read_text(),
        )
    print(
        json.dumps(
            {"batch": batch, "reviews_synced": len(seen), "requested": len(requested)}
        ),
        flush=True,
    )


def provenance(raw, source, actor, inputs):
    return {
        "primary": actor,
        "draft_file": str(source.relative_to(cf.RUN_DIR)),
        "draft_file_sha256": cf.sha256_file(source),
        "draft_row_sha256": cf.sha256_text(cf.canonical(cf.bind_sha(raw, inputs))),
    }


def authorship(batch):
    old = json.loads((LOCAL / "legacy_draft_manifest.json").read_text())["records"]
    inputs = {r["post_id"]: r for r in cf.batch_inputs(batch)}
    records = {}
    repairs_path = cf.RUN_DIR / "batches" / batch / "root_prefreeze_repairs.json"
    repairs = json.loads(repairs_path.read_text()) if repairs_path.exists() else {}
    for source in sorted((cf.RUN_DIR / "batches" / batch / "draft").rglob("*.jsonl")):
        for raw in cf.read_jsonl(source):
            pid = raw["post_id"]
            assert pid not in records
            if pid in old:
                actor = old[pid]["actor"]
                current_hash = cf.sha256_text(cf.canonical(raw))
                if current_hash != old[pid]["row_sha256"]:
                    assert repairs[pid]["before_row_sha256"] == old[pid]["row_sha256"]
                    assert repairs[pid]["after_row_sha256"] == current_hash
            else:
                assert source.name.startswith("resume_primary_")
                claude = re.match(r"resume_(primary_claude_[a-z0-9]+)_", source.name)
                if claude:
                    actor = f"Claude subagent {claude.group(1)} (primary role)"
                    records[pid] = provenance(raw, source, actor, inputs)
                    continue
                actor_key = next(
                    k
                    for k in ["primary_a", "primary_b", "primary_c", "primary_root"]
                    if source.name.startswith("resume_" + k + "_")
                )
                actor = "Codex assistant " + (
                    {
                        "primary_c": "ig_resume_review_c (primary role)",
                        "primary_root": "root",
                    }.get(actor_key, "ig_resume_" + actor_key)
                )
            records[pid] = provenance(raw, source, actor, inputs)
    for pid, repair in repairs.items():
        records[pid]["prefreeze_root_correction"] = repair
    assert set(records) == set(inputs)
    for source in sorted(
        (cf.RUN_DIR / "batches" / batch / "review/output").rglob("*.jsonl")
    ):
        claude = re.match(r"resume_(reviewer_claude_[a-z0-9]+)_", source.name)
        if claude:
            reviewer = f"Claude subagent {claude.group(1)} (independent reviewer)"
        elif source.name.startswith("resume_"):
            reviewer = "Codex assistant " + next(
                (
                    actor
                    for prefix, actor in {
                        "resume_reviewer_c_": "ig_resume_review_c",
                        "resume_reviewer_a_": "ig_resume_primary_a",
                        "resume_reviewer_b_": "ig_resume_primary_b",
                        "resume_reviewer_root_": "root",
                    }.items()
                    if source.name.startswith(prefix)
                ),
                "unidentified reviewer; see source file",
            )
        else:
            reviewer = "Legacy independent AI review (saved handover)"
        for row in cf.read_jsonl(source):
            records[row["post_id"]]["reviewer"] = reviewer
            records[row["post_id"]]["review_file_sha256"] = cf.sha256_file(source)
    cf.write_new(
        cf.RUN_DIR / "batches" / batch / "authorship.json",
        json.dumps({"batch": batch, "records": records}, indent=2) + "\n",
    )
    print(json.dumps({"batch": batch, "authorship_rows": len(records)}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["sync", "reviews", "authorship"])
    ap.add_argument("--batches", nargs="+", required=True)
    ap.add_argument("--reviewer")
    args = ap.parse_args()
    for batch in args.batches:
        assert batch in {f"b{n:03d}" for n in range(1, 22)}
        if args.action == "sync":
            sync(batch)
        elif args.action == "reviews":
            reviews(batch, args.reviewer)
        else:
            authorship(batch)


if __name__ == "__main__":
    main()
