"""Serialize explicitly authored root reviews; never decides semantic labels."""

import json

import caption_finalization as cf
from resume_ig10k import LOCAL


def save(batch, request_name, start, decisions):
    requested = cf.read_jsonl(cf.RUN_DIR / "batches" / batch / "review" / request_name)
    inputs = {r["post_id"]: r for r in cf.batch_inputs(batch)}
    vocab = cf.vocabulary_from_terms(
        json.loads((cf.HOLDER / "inputs/taxonomy.json").read_text())["terms"]
    )
    rows = []
    for offset, (note, updates) in enumerate(decisions):
        r = requested[start + offset]
        out = {
            "post_id": r["post_id"],
            "sha": r["sha"],
            "decision": "correct" if updates else "agree",
            "note": note,
        }
        if updates:
            corrected = {**r["draft"], **updates}
            assert not cf.validate_row(corrected, inputs[r["post_id"]], vocab)
            out["corrected"] = corrected
        rows.append(out)
    path = (
        LOCAL
        / "reviewer_root"
        / batch
        / f"{request_name.removesuffix('.jsonl')}_{start:04d}_{start + len(rows):04d}.jsonl"
    )
    cf.write_new(path, cf.jsonl(rows))
    print(
        json.dumps(
            {
                "batch": batch,
                "start": start,
                "reviews": len(rows),
                "corrected": sum(r["decision"] == "correct" for r in rows),
                "path": str(path),
            }
        )
    )
