# Database contract for annotation policy 2.0

No DDL migration is needed for this update. The existing annotation migration 0012
uses PostgreSQL JSONB for the fields below (SQLite JSON in the isolated test harness).
The new application contract adds nested data to those existing fields.

| Existing table/field | Policy 2.0 data |
|---|---|
| annotation_tasks.label_schema | Version 2.0, final topics/disclosures, dimensions, and frozen subject_suggestions |
| annotation_tasks.filters | Original selection filters; copied_from_task for a revised-policy copy |
| annotation_task_items | Existing frozen caption, source identity, hash, metadata and order |
| annotation_suggestions.payload | Partial/full labels, normalized status, exact evidence and brand_mentions |
| annotation_decisions.payload | Completed/draft labels, subjects, brand records/evidence, schema_version, reviewer and confirmation/origin metadata |
| annotation_decision_history.payload | Full historical decision snapshots, including brand records |
| annotation_suggestion_exposures | Existing reviewer exposure to suggestions; unchanged |

Brand entries have this form inside payload.brand_mentions:

```json
{
  "brand": "Moxie",
  "evaluation": "Brand praised",
  "evidence": [{"start": 0, "end": 10, "excerpt": "Love Moxie"}]
}
```

Subjects are individual strings in payload.labels.Subject. Custom subjects do not
create global vocabulary records. Each task's suggestion list is saved in its policy
snapshot. A brand record does not create a marketplace brand account or alter raw posts.

All schema/vocabulary/combination/evidence checks happen in the shared service before
transactional writes. Existing database status, foreign-key, uniqueness and revision
constraints continue to apply. Existing human decisions and older policy snapshots
are not rewritten. Policy 1.0 tasks remain usable. A revised-policy copy creates new
task/items with original frozen captions and no transferred judgments.

Example read-only PostgreSQL query for confirmed brand evaluations:

```sql
SELECT i.source_id, d.reviewer,
       d.payload->>'schema_version' AS policy_version,
       b.value->>'brand' AS brand,
       b.value->>'evaluation' AS evaluation,
       b.value->'evidence' AS evidence
FROM annotation_decisions AS d
JOIN annotation_task_items AS i ON i.id = d.item_id
CROSS JOIN LATERAL jsonb_array_elements(
    COALESCE(d.payload->'brand_mentions', '[]'::jsonb)
) AS b(value)
WHERE d.status = 'Saved';
```

No new indexes are required for the desktop task workflow, which already uses indexed
task/item/reviewer IDs. If large-scale cross-task brand search becomes a product
feature, add appropriate indexing or normalized tables through a reviewed migration.
That is not required to save or review this policy today.
