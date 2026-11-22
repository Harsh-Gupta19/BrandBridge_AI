# Taxonomy audit (ported from Mohit's branch)

Ported unchanged from `feature/mohit-work-2026-11-12`: `TAXONOMY_AUDIT.md`, `CHANGELOG_v1_1.md`,
`crosswalk.csv`, `crosswalk_brand_product.csv`, `id_renames.csv`, `v2_backlog.md`.

Referenced by those documents but **not** in this repository:

| File | Why |
|---|---|
| `label_inventory.csv` | Stored values and counts read from a data snapshot (includes free text) |
| `label_evidence.csv` | Per-label model evidence from local validation runs |
| `brandbridge_taxonomy_v1_1.draft.json` | Same 211 terms as the taxonomy the app uses: `backend/app/core/taxonomy/brandbridge_taxonomy.json` |

The Output01 → app category mapping built from `crosswalk.csv` (source M01, the app catalog) is
`backend/app/ml/content/output01_crosswalk.json`.
