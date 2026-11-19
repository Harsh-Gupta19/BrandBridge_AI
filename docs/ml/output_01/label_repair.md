> Superseded by [complete-within-detailed-finalized v1.1](annotation_v11.md). The empty-field policy below is historical; do not use its audit as the active training-mask contract.

# Revised annotation plan — fixed filled labels, explicit missingness

This revision supersedes the earlier Poetry/Story/tag-remapping plan and blanket none-apply interpretations. Taxonomy remains v1.0; proposed annotation-status/mask version remains v1.1, repair contract revision r2. All historical datasets, models and reports remain intact.

## Fixed interpretation

| Scope | Filled value | Empty value |
|---|---|---|
| 67,276 detailed-finalized posts | Accepted, assumed human-reviewed | reviewed_unknown |
| 28,601 other posts | Accepted, assumed human-reviewed | unfilled |

The review assumption is user policy, not newly established evidence of independent human review. Preserve original HUMAN/AI/mapping provenance alongside the assumption. Neither empty state means reviewed none-apply. No source gets an exception, including the additional 10,000 AI-finalized posts. A finalized post need not contain every head's labels.

## Revised work

1. Audit per-head filled/reviewed_unknown/unfilled counts and conflicts with historical known/eligibility masks, using the existing splits. Current command creates a new proposal report, not a replacement dataset.
2. Preserve every filled category, subcategory, tag, editorial format and intent. Poetry, Story narration and catch-all concerns are optional diagnostics, not authorised bulk relabelling rules under this fixed policy.
3. Prepare a versioned status/eligibility snapshot: empty heads have known=false, all observation elements false and training/evaluation exclusion. Retain the difference between reviewed_unknown and unfilled in status metadata. Historical raw [] remains recorded, but canonical unknown lists should be null. Do not manufacture known-empty negatives.
4. Do not infer whether omitted labels within a NONEMPTY tag/style set are negative from this empty-field policy. Preserve those existing sets and masks pending an explicit completeness policy; report this separately before new multilabel training.
5. Use accepted filled labels for each head's eligible data; never restrict every head to rows complete across all five. For missing annotations, assess unfilled rows first; reviewed_unknown rows may need richer context. New AI proposals must retain AI provenance and cannot silently become independently human-reviewed evidence.
6. Freeze this status/mask contract and rebuild in a new output version, verify preservation of filled values, count reconciliation, split identity and old/new eligibility. Mechanically apply the same frozen contract to a separate internal-Test label copy. Preserve historical results; never claim metrics under different eligibility policies are directly comparable.
7. Existing 140-caption page remains optional blind diagnostics. It is not required to accept existing filled labels. Any future semantic repair is a separate agreed scope; an 18/20 pilot threshold alone does not authorise overwrites.

## Running the proposal audit

```bash
/opt/anaconda3/envs/brandbridge/bin/python scripts/audit_output01_label_repairs.py --output-root .local/output_01/label_repair
```

Each run creates a unique sealed report with annotation_state_counts.csv, legacy_empty_mask_conflicts.csv and audit_summary.json. Internal-Test captions are not read or exported; aggregate metadata inspection is permitted. No source/database/model/split is changed.

## 256-token experiment

The independent length experiment is prepared in length_256_experiment.json, not executed. Frozen heads at 256 tokens provide a representation-sensitivity diagnostic; a fair comparison also retrains equivalent heads on 256-token Train embeddings. Label/mask effects and length effects need separate comparisons. Historical-mask results remain historical; the new status contract must be identified explicitly in new runs. Internal Test and external unseen stay closed during this validation experiment.

Pending: versioned dataset/mask implementation, clarified nonempty multilabel completeness, missing-label annotation, optional diagnostic review, and 256-token execution. The audit currently provides exact impact counts and proposals only.
