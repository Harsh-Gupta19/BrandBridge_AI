"""Save an independently reviewed g3 revision; preserve original public final artifacts."""

import json

import caption_finalization as cf
from resume_ig10k import LOCAL, authorship

ACCEPTED = {
    "92a74878-29df-49ed-9c6b-a65105a7cf0a",
    "ece6c532-d8e7-483c-989d-e822fac32ab1",
    "ab77b70e-9f9e-46d4-8f3d-a224ba7632cc",
    "f70c03a2-71d3-4c03-b6bf-e14031af826a",
    "9c26898a-8f20-4bd6-933f-1cafb3c56d45",
    "a09cb389-d295-471e-987d-28f1cfd3ee1e",
    "dc88ce5d-80fd-4070-89f9-07356ae4297b",
    "d1bd4ca6-d051-4deb-b997-16ba8384ad2d",
    "c3122d58-a6b5-4a5f-85e3-82704aae4eb0",
    "a89fdda1-cbc4-4ebd-91d5-bb7e50c7a4d3",
    "d47dfce5-91c2-4103-bef0-cc53be0d2480",
    "e772b195-cabc-4bff-b3cc-0091ccb93109",
    "b95645c7-5dac-449d-81b8-68c29f34ba4a",
    "9183942e-3bcc-4e27-8f11-31c58e6407e4",
    "f12f0c22-cdd8-488f-a599-c17355ed973f",
    "a8202107-2449-4df2-a99d-ade388a18dd4",
    "c8a49fac-39ee-4e03-ad73-b207c229982d",
    "d4e7a8f9-a4d4-42db-8522-499754a44061",
}


def main():
    b = cf.RUN_DIR / "batches/b001"
    assert not (b / "commit.json").exists()
    source = LOCAL / "reviewer_c/b001_alignment/review.jsonl"
    reviews = cf.read_jsonl(source)
    by_review = {r["post_id"]: r for r in reviews}
    old = cf.read_jsonl(b / "final.jsonl")
    inputs = {x["post_id"]: x for x in cf.batch_inputs("b001")}
    assert len(reviews) == 81 and set(by_review) == set(inputs)
    assert {r["post_id"] for r in reviews if r["decision"] == "correct"} == ACCEPTED
    vocab = cf.vocabulary_from_terms(
        json.loads((cf.HOLDER / "inputs/taxonomy.json").read_text())["terms"]
    )
    final = []
    for entry in old:
        pid = entry["annotation"]["post_id"]
        r = by_review[pid]
        a = (
            cf.bind_sha(r["corrected"], inputs)
            if r["decision"] == "correct"
            else entry["annotation"]
        )
        assert not cf.validate_row(a, inputs[pid], vocab)
        if pid == "e772b195-cabc-4bff-b3cc-0091ccb93109":
            assert a["topics"] == [
                "bottled water",
                "bottled water environmental impact",
            ]
        review = {
            "selected": True,
            "reasons": ["full_batch_addenda_alignment"],
            "decision": r["decision"],
            "note": r["note"],
            "reviewer": "Codex assistant ig_resume_review_c",
            "reviewed_annotation_sha256": cf.sha256_text(
                cf.canonical(entry["annotation"])
            ),
            "previous_review": entry["review"],
            "root_adjudication": "Root read all 18 correction captions and accepted these corrections; environmental-impact topic refined to avoid unsupported material inference.",
        }
        if r["decision"] == "correct":
            review["draft_before_correction"] = entry["annotation"]
        final.append({"annotation": a, "review": review})
    rev = b / "final_revisions/addenda_alignment_g3_v1"
    cf.write_new(rev / "independent_review.jsonl", source.read_text())
    cf.write_new(
        rev / "root_adjudication.json",
        json.dumps(
            {
                "accepted_ids": sorted(ACCEPTED),
                "all_correction_captions_read": True,
                "review_sha256": cf.sha256_file(source),
                "root_actor": "Codex root",
                "topic_refinement": "Bottled-water environmental impact is supported; plastic material is not assumed.",
            },
            indent=2,
        )
        + "\n",
    )
    cf.write_new(rev / "final.jsonl", cf.jsonl(final))
    previous = json.loads((b / "final_summary.json").read_text())
    summary = {
        **previous,
        "rows": 81,
        "reviewed": 81,
        "corrected": 18,
        "expanded_review": True,
        "review_coverage": "all 81 full captions independently audited against guide and all 3 addenda",
        "previous_summary_sha256": cf.sha256_file(b / "final_summary.json"),
        "review_outputs_sha256": cf.sha256_file(source),
        "guide_files": cf.guide_hashes(),
        "final_sha256": cf.sha256_file(rev / "final.jsonl"),
        "finalized_at": cf.now(),
        "correction_resolution": "18 full-caption corrections independently authored and explicitly accepted by root; original final preserved",
    }
    cf.write_new(rev / "final_summary.json", json.dumps(summary, indent=1) + "\n")
    cf.write_new(
        b / "active_final_revision.json",
        json.dumps(
            {
                "original_final_sha256": cf.sha256_file(b / "final.jsonl"),
                "final": {
                    "path": str((rev / "final.jsonl").relative_to(b)),
                    "sha256": cf.sha256_file(rev / "final.jsonl"),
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
    authorship("b001")
    roster = json.loads((b / "authorship.json").read_text())
    # Separate revision audit names C/root explicitly; legacy roster remains immutable.
    print(
        json.dumps(
            {
                "rows": 81,
                "independently_rechecked": 81,
                "root_adjudicated_corrections": 18,
                "primary_roster_rows": len(roster["records"]),
                "original_final_preserved": True,
            }
        )
    )


if __name__ == "__main__":
    main()
