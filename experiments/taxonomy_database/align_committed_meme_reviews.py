"""Audited four-row correction to apply the explicit g3 relatable-meme rule.

Original final/review artifacts and complete pre-correction database rows are retained.
The existing unique post/run constraint requires an audited same-run amendment.
"""

import json

import caption_finalization as cf
from resume_ig10k import LOCAL


def main():
    from psycopg.types.json import Jsonb

    batch = "b012"
    b = cf.RUN_DIR / "batches" / batch
    rev = b / "final_revisions/meme_g3_alignment_v1"
    source = LOCAL / "reviewer_c/b012_postcommit_alignment.jsonl"
    reviews = cf.read_jsonl(source)
    assert len(reviews) == 4 and all(r["decision"] == "agree" for r in reviews)
    requests = cf.read_jsonl(b / "review/request.jsonl")
    originals = {requests[i]["post_id"]: requests[i] for i in (9, 18, 49, 97)}
    assert set(originals) == {r["post_id"] for r in reviews}
    by_review = {r["post_id"]: r for r in reviews}
    final = cf.read_jsonl(b / "final.jsonl")
    revised = []
    for entry in final:
        pid = entry["annotation"]["post_id"]
        if pid not in originals:
            revised.append(entry)
            continue
        original = originals[pid]
        assert original["sha"] == by_review[pid]["sha"]
        assert original["draft"]["cat_check"] == "consistent"
        assert entry["annotation"]["cat_check"] == "insufficient_text"
        revised.append(
            {
                "annotation": original["draft"],
                "review": {
                    "selected": True,
                    "decision": "agree",
                    "reasons": ["postcommit_guide_alignment"],
                    "note": by_review[pid]["note"],
                    "reviewer": "Codex assistant ig_resume_review_c",
                    "previous_review": entry["review"],
                    "root_adjudication": "Root's generic-text override withdrawn: explicit addendum03 section5 takes precedence. Original draft restored after independent full-caption review.",
                },
            }
        )
    cf.write_new(rev / "independent_review.jsonl", source.read_text())
    cf.write_new(rev / "final.jsonl", cf.jsonl(revised))
    old_summary = json.loads((b / "final_summary.json").read_text())
    summary = {
        **old_summary,
        "corrected": old_summary["corrected"] - 4,
        "final_sha256": cf.sha256_file(rev / "final.jsonl"),
        "finalized_at": cf.now(),
        "postcommit_alignment": "Four root overrides withdrawn after independent g3 review; original final and database before-images retained.",
    }
    cf.write_new(rev / "final_summary.json", json.dumps(summary, indent=2) + "\n")
    manifest = json.loads(
        (cf.RUN_DIR / "selection/selection_manifest.json").read_text()
    )
    manifest["guide_files"] = cf.guide_hashes()
    selection = cf.load_selection()
    cf.require_free_space("four-row audited alignment")
    with cf.connect(admin=True) as conn, conn.transaction():
        vocab = cf.load_vocabulary(conn)
        for entry in revised:
            pid = entry["annotation"]["post_id"]
            if pid not in originals:
                continue
            assert not cf.validate_row(entry["annotation"], originals[pid], vocab)
            cur = conn.execute(
                "SELECT * FROM annotation.content_post_annotations WHERE post_id=%s AND run_id=%s FOR UPDATE",
                (pid, cf.RUN_ID),
            )
            row = dict(zip([d.name for d in cur.description], cur.fetchone()))
            backup = rev / "database_before" / f"{pid}.json"
            if backup.exists():
                before = json.loads(backup.read_text())
            else:
                before = row
                cf.write_new(backup, json.dumps(row, default=str, indent=2) + "\n")
            assert row["is_current"]
            prior_id = selection[pid]["prior_annotation_id"]
            cur = conn.execute(
                "SELECT * FROM annotation.content_post_annotations WHERE id=%s",
                (prior_id,),
            )
            prior = dict(zip([d.name for d in cur.description], cur.fetchone()))
            values = cf.db_values(
                entry, selection[pid], originals[pid]["caption"], prior, batch, manifest
            )
            values["field_metadata"]["completion"]["postcommit_alignment"] = {
                "reason": "Explicit g3 relatable-meme rule; independently adjudicated",
                "before_image_sha256": cf.sha256_file(backup),
                "review_sha256": cf.sha256_file(source),
                "revised_final_sha256": summary["final_sha256"],
            }
            assert (
                before["field_metadata"]["category"]["caption_check"]
                == "insufficient_text"
            )
            cols = list(values)
            conn.execute(
                "UPDATE annotation.content_post_annotations SET "
                + ", ".join(k + "=%s" for k in cols)
                + " WHERE id=%s",
                [Jsonb(values[k]) if k in cf.JSON_COLUMNS else values[k] for k in cols]
                + [row["id"]],
            )
    cf.write_new(
        b / "active_final_revision.json",
        json.dumps(
            {
                "original_final_sha256": cf.sha256_file(b / "final.jsonl"),
                "final": {
                    "path": str((rev / "final.jsonl").relative_to(b)),
                    "sha256": summary["final_sha256"],
                },
                "summary": {
                    "path": str((rev / "final_summary.json").relative_to(b)),
                    "sha256": cf.sha256_file(rev / "final_summary.json"),
                },
            },
            indent=2,
        )
        + "\n",
    )
    print(
        json.dumps(
            {
                "aligned": 4,
                "original_artifacts_preserved": True,
                "database_before_images_preserved": True,
            }
        )
    )


if __name__ == "__main__":
    main()
