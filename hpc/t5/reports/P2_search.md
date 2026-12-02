# P2: the search-index rebuild

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Code: base origin/main **9ec2b6d** (frozen), on
top of HEAD `bb36c22` (P2a re-applied 2026-11-30); Alembic 0021 (**no schema change, no migration**); data manifest
`49291dad…`; encoder E5 **fd1525a9** (`encoder_revision` unchanged). Every timing here is a
**smoke** on a busy laptop: the background used 30–50% CPU (VS Code, Docker, the Claude
session) before any run. The idle runs are the measurement: `after_p2` (P2b, done) and
`after_p2a` (P2a + P2b, section 9).

| Sub-step | Flag | Gate (same_vectors, same_top10, four matching checks) | Outcome |
|---|---|---|---|
| **P2a** batched, length-sorted encoding | **`T5_SEARCH_BATCH=1`** (`T5_SEARCH_BATCH_SIZE`, default 16) | same_vectors PASS (min cosine 0.99999988), same_top10 PASS (200/200), same_exclusions and same_opportunities PASS (exact); **same_stored PASS in tolerance mode** (0 rank changes, max abs diff 1e-5) and **same_scores PASS in tolerance mode** (added beyond the brief, section 5) | **kept** (2026-11-30, tolerance gate for rebuilt search indexes only); 2026-11-29 it had been reverted under the exact gate |
| **P2b** bulk write, one commit per 200 documents | **`T5_SEARCH_BULKWRITE=1`** | all PASS (exact): 1,924 / 1,924 vectors bit-identical; idle run `after_p2` PASS | **kept**; idle: write 51.7 → 6.8 s, commits 1,924 → 11 (`compare_after_p2.md`) |
| **P2c** torch threads 2 vs 4 | dropped | 4 threads 11% faster than 2 for 60% more CPU | **dropped**: the app default `cpu_count - 1` = 3 threads stays |
| **P2d** incremental rebuild | none: already in the code | `index()` already skips unchanged documents | measured: one changed creator = **3.6 s** of rebuild work |
| Full rebuild, both flags (smoke) | | 1,068 s, 1.83 texts/s, 268 encode calls, 11 commits, process CPU 2,554 s | **≈ 1.15×** against the idle baseline's 1,229 s (smoke, about 30% background); idle run `after_p2a` to confirm |

The passing flags are **`T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1`**. The batch size defaults to 16,
the write mode to `insert` and the group to 200 documents. same_stored and same_scores use the
tolerance mode (`T5_CHECK_TOL=1e-5`) only on an index rebuilt with `T5_SEARCH_BATCH=1`.

## 1. Baseline facts (BASELINE.md §7)

The baseline rebuild (`d_search`) took **1,229 s for 1,924 documents**:
- 1.64 texts/s, with one encoder call and one commit per document (1,924 of each);
- encoding is 95.5% of the time (1,173 s); save 39.1 s, commit 12.6 s;
- creator documents (1,382, about 2,790 characters each) take 85% of the encode time;
- torch ran 3 threads (`EMBED_THREADS` auto = `os.cpu_count() - 1`), with the machine at 75% CPU.

The after-run uses the same setup: a fresh clone of the original template
`bb_t5_throwaway`, whose current vectors are from encoder revision `614241f6`. So every document
is re-encoded with fd1525a9.

## 2. Pipeline before and after

```mermaid
flowchart LR
  subgraph B["Before: baseline, and P2b off"]
    D1["1,924 documents"] --> L1["for each document"]
    L1 --> E1["encode: split into 400-token pieces,<br/>one model.encode call per document"]
    E1 --> S1["save: lock the parent, retire the old row,<br/>insert the new row"]
    S1 --> C1["commit<br/>(1,924 commits)"]
    C1 --> L1
  end
  subgraph A["After: P2b, T5_SEARCH_BULKWRITE=1 (kept)"]
    D2["1,924 documents"] --> G2["groups: up to 200 consecutive documents of one kind"]
    G2 --> E2["encode each document exactly as before<br/>(same calls, so bit-identical vectors)"]
    E2 --> S2["save_many: lock the parents in id order, one SELECT,<br/>one UPDATE to retire, one multi-row INSERT"]
    S2 --> C2["one commit per group<br/>(11 commits)"]
    C2 --> G2
  end
  subgraph X["P2a (kept, with P2b): T5_SEARCH_BATCH=1, 3 threads"]
    D3["group of documents"] --> F3["flatten all pieces"] --> O3["sort by token length,<br/>longest first"]
    O3 --> K3["encode 16 pieces per call<br/>(3 threads, the app default)"] --> M3["mean per document,<br/>pieces in original order"]
  end
```

## 3. Checks (new, `hpc/t5/checks/`)

| Check | What it compares | Old vs old | One changed vector |
|---|---|---|---|
| `same_vectors.py` | every current passage vector (creator, brand, campaign) on the target vs `bb_t5_throwaway_e5` (the baseline's output). PASS: the same document set, cosine ≥ 0.9999 for every pair, revision fd1525a9 and the same `representation_version` | **PASS**: 1,924 / 1,924 compared, all bit-identical | **FAIL**: 1 vector below 0.9999 (cosine 0.048) |
| `same_top10.py` | 200 fixed synthetic queries (`ref/search_queries_200.json`: 40 generic topics × 5 phrasings, no data from the database). The app's `SearchService` (RRF of semantic and keyword ranks, strict path) on both databases; the top-10 ids must be identical; differences only between equal RRF scores are counted as tie-order, separately | **PASS**: 200 same, 0 tie-order, 0 different (84 s) | **FAIL**: 19 of 200 queries differ |

`same_top10` memoises the keyword score's normalised word sets. The scores are the same,
and the check verifies this on 5 queries × 1,924 documents before it runs. Without the memo, a
run took more than 10 minutes.

**The matching gate needs new references.** Search vectors feed content_fit. The original
references (`ref/*.parquet`) were taken on `bb_t5_throwaway`, with vectors of revision
`614241f6`. Against the E5 index those references differ by 2,730 scores (`same_scores`) and
1,677 stored rows (`same_stored`). So the four matching checks were dumped again on
`bb_t5_throwaway_e5` (flags off) into `hpc/t5/checks/ref/e5/`, and a rebuilt index is compared
against those.

**`same_stored` and representation row ids.** A rebuild gives every vector a new row id
(uuid4). The stored evidence records that id (`source_id`), and an evidence id is
`uuid5(pair, kind, label, table, source_id)` that the components point to. So the components and
evidence hashes differed after **any** rebuild, even the bit-identical P2b one (1,677 / 1,677).
`T5_CHECK_STABLE_IDS=1` (check-side only) handles this:
- it masks `source_id` where the source is a representation row;
- it re-derives each evidence id from the masked item and maps the old ids inside the
  components;
- it sorts the items, because the stored order breaks ties by id.

Every value is still compared exactly. With it:

| same_stored (stable ids) | Result |
|---|---|
| old vs old (clone of `_e5`) | **PASS** |
| one value changed (`--tamper`) | **FAIL** (1 score) |
| replay rebuild, per-document write (the baseline path) | **PASS** |
| replay rebuild, bulk write (P2b) | **PASS** |

## 4. P2a: batch-size sweep (300-document subset, encode only, 3 threads)

The subset is the 300 documents with the smallest sha256(kind:id), a fixed mix of kinds. It is
encoded per document (the baseline path), then batched at each size. Every vector is compared
with `_e5`.

| variant | texts/s | × per document | pieces/s | encode calls | batch fill (%) | padding waste (%) | encode (s) | process CPU (s) | min cosine vs e5 | bit-identical |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| per document (baseline path) | 1.148 | 1.00 | – | 300 | – | – | 261.4 | 406.3 | 0.9999999 | **300 / 300** |
| **batch 16** | **1.847** | **1.61** | 3.983 | 43 | 94.0 | 4.4 | 162.4 | 451.0 | 0.9999999 | 4 / 300 |
| batch 32 | 1.806 | 1.57 | 3.896 | 23 | 87.9 | 7.7 | 166.1 | 469.2 | 0.9999999 | 7 / 300 |
| batch 64 | 1.734 | 1.51 | 3.740 | 12 | 84.2 | 11.5 | 173.0 | 493.4 | 0.9999999 | 18 / 300 |
| batch 128 | 1.636 | 1.43 | 3.527 | 7 | 72.2 | 15.7 | 183.4 | 523.4 | 0.9999999 | 30 / 300 |
| batch 256 | 1.586 | 1.38 | 3.420 | 5 | 50.6 | 22.2 | 189.2 | 548.5 | 0.9999999 | 2 / 300 |

![batch-size sweep](../figures/p2_batch_sweep.png)

**Batch 16 was the best:** 1.61× the per-document path in the same session. Batch fill is
pieces divided by the slots offered (batches × size). Padding waste is 1 − real tokens / padded
tokens.

**Why batching and length sorting help:**
- **Per-call overhead.** The baseline makes one `model.encode` call per document, and a creator
  is only about 2 pieces. Every call pays tokenisation, tensor set-up and the Python
  sentence-transformers loop for 1–3 sequences. Batching 16 pieces spreads that cost over 8×
  more work.
- **Fuller matrix multiplies.** BERT's layers are matrix multiplies of (batch × tokens × 384).
  With 2 sequences, MKL's blocked kernels run on thin matrices and the 3 threads have little to
  split. With 16 sequences each multiply is 8× taller, so the threads and SIMD units stay busy.
- **Length sorting keeps padding small.** A batch pads every sequence to its longest member.
  Sorting all pieces by token length (longest first) puts the full 400-token windows together
  and the short tails together. At batch 16 only **4.4%** of the computed tokens are padding.
  Without sorting, a 400-token window and a 30-token tail would share a batch and waste most of
  it.

**Why larger batches lose here:**
- Padding grows with the batch: 4.4% → 22.2%. A larger batch spans a wider range of lengths,
  and attention cost grows with the square of the padded length.
- The last batch of each group is part-empty: fill drops to 51% at 256.
- 16 × 400-token activations already fill the 3 MB L3 cache of this CPU.

## 5. Bit-identity, and the tolerance gate for rebuilt search indexes (P2a kept)

**Finding: batched vectors cannot be bit-identical.** A piece's vector depends on the shape of
the encoder call it is in, and on the torch thread count. BERT's layers are matrix multiplies.
MKL picks its blocking, and so the order in which it sums the float products, by matrix shape
and thread count. A different summation order gives results that differ in the last bits. On
the real model, with 6 synthetic 2-piece documents:

| Encoding of the same pieces | threads 3 | threads 4 | threads 2 |
|---|---|---|---|
| one call per document (the baseline) | reference | **not** identical | **not** identical |
| all 12 pieces in one call (batch 16) | 0 / 6 identical | 0 / 6 | 1 / 6 |
| two documents per call (same padded length) | 0 / 6 identical | 0 / 6 | 3 / 6 |

Only the exact per-document call at the baseline's thread count reproduces the baseline bits.

**The baseline itself is thread-dependent:**
- `EMBED_THREADS` defaults to `os.cpu_count() - 1`, so 3 threads on this laptop.
- On a 1-vCPU host such as Azure B1 it is 1 thread, which gives other bits.

Exact bit-identity of search vectors across environments therefore never held, with or without
P2.

**Decision (yours, 2026-11-30): a tolerance gate for rebuilt search indexes only.**
- **Accepted (2026-11-30, also in `hpc/t5/WORKING_RULES.md`):** the opt-in tolerance mode for
  `same_scores` as well as `same_stored`, ONLY for clones whose search index was rebuilt with
  `T5_SEARCH_BATCH=1`, with no rank change allowed.
- P2a is re-applied: `T5_SEARCH_BATCH`, `T5_SEARCH_BATCH_SIZE` = 16, the sweep winner.
- P2c's thread flag is dropped: the app default `cpu_count - 1` = 3 threads stays. 4 threads was
  11% faster for 60% more CPU on Hyper-Threading.
- Strict exact mode stays the gate for generate-all, apply and the flows on the e5 template, and
  for the final run.
- Why the tolerance applies to search only: the only inputs that change are the stored search
  vectors. They are equal within cosine 0.9999999. Every score computed from them can move only
  in its last rounding digit, while rules, facts, counts and every other field are unchanged and
  still compared exactly.

**The tolerance fields, from the code.** These are the stored values computed from the search
vectors: `creator_representations.overall_embedding` and `campaign_representations.embedding`,
read by `PairScoringService._vector` (`backend/app/services/pair_scoring.py:308`, used at
317–318). Lines are in `backend/app/services/pair_engine.py` unless noted.

| Stored field | Computed by | Code |
|---|---|---|
| `match_scores.semantic_score` | `profile.value`, the rescaled creator–campaign cosine | `PairEngine.score`, line 473 (light path 453) |
| `match_scores.brand_side_score` (Sb) | `fsum` of brand contributions, including `content_fit` | `PairEngine.score`, line 462 |
| `match_scores.reciprocal_score` (Sr) | `reciprocal(s_brand, s_creator)` | `PairEngine.score`, line 464 |
| `components.content.profile_sim.raw`, `.value` | cosine of the two vectors, then rescale | `PairEngine._profile_sim`, line 536; stored at line 420 |
| `components.content.best_cluster_similarity` | cosine(cluster vector, **campaign** vector) | `PairEngine._content_fit`, line 591; stored at line 613 |
| `components.brand[content_fit].raw`, `.value`, `.contribution` | `_content_fit` from `profile` (models off) or the cluster fit + `profile.raw` (models on), weighted | `PairEngine._content_fit` 576–625, `PairEngine._features` 497–504 |
| evidence `n` of kind `SEMANTIC` (raw profile cosine) | `evidence.add("SEMANTIC", …)` | `PairEngine._profile_sim`, line 540 |
| evidence `n` of kind `CLUSTER` (best cluster cosine) | `evidence.add("CLUSTER", …)` | `PairEngine._content_fit`, line 609 |
| `match_campaign_summaries.top_scores` | the best reciprocal scores, as stored | `match_storage.summary_counts`, line 139 |

These stay exact:
- `creator_side_score` (Sc) and `structured_score`;
- `final_rank` and the row set: a rank change is a FAIL;
- status, versions, counts and exclusions;
- every other JSON field, compared as a hash with the listed values masked.

`values_fit` is not on the list: `values_similarity` is never set ("no values vector is
stored", `pair_engine.py:774`).

**Confirmed against the data.** A field diff was taken between the batched index (both flags)
and the baseline E5 index: the stored rows of the 3-campaign subset, with representation row ids
masked. Only listed fields differ (`data/p2a_smoke_field_diff.txt`):

| Differing field | rows (of 1,680) |
|---|---:|
| `components.brand[content_fit].raw` / `.value` / `.contribution` | 1,677 each |
| `components.content.profile_sim.raw` / `.value` | 1,677 each |
| `semantic_score` | 4 |
| `brand_side_score` | 2 |
| any field outside the list | **0** |

The row set is identical (0 only on either side).

**The tolerance modes** (`T5_CHECK_TOL=1e-5`, opt-in; the default is exact as before):
- **`same_stored`** compares the listed fields within 1e-5 and everything else exactly. It
  needs a reference dumped in the same mode: `ref/e5/same_stored_tol.parquet`, with stable ids.
  It reports the rows compared and differing, the max abs diff per field and the rank changes.
- **`same_scores` (added beyond the brief).** In exact mode it failed on the same 2 pairs: 4
  rows, both directions, Sb 0.65077 → 0.65078 and 0.76799 → 0.76800, with Sr, Sc and every rank
  unchanged. Sb is on the code-derived list and no rank changed, so neither revert condition
  applied. I gave `same_scores` the same opt-in mode: Sb and Sr within the tolerance, Sc,
  status and rank exact. This went beyond the first brief; **you accepted it on 2026-11-30**.

| Tolerance-mode test | same_stored | same_scores |
|---|---|---|
| old vs old (clone of `_e5`) | **PASS** | **PASS** |
| one score moved by 1e-3 (`--tamper`) | **FAIL** (Sb, 1 row) | **FAIL** |

**P2a gate.** A full rebuild with `T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1` on a fresh clone,
3 threads:

| Check | Result |
|---|---|
| same_vectors (cos ≥ 0.9999) | **PASS**: min cosine 0.99999988, max abs diff 6.7e-8, 50 / 1,924 bit-identical |
| same_top10 (200 queries) | **PASS**: 200 same, 0 tie-order, 0 different |
| same_scores (tolerance mode) | **PASS**: max abs diff 1e-5 (Sb), Sr 0; exact mode would fail on 4 rows |
| same_exclusions (exact) | **PASS** |
| same_opportunities (exact) | **PASS** |
| same_stored (tolerance mode + stable ids) | **PASS**: 1,680 rows compared, 1,677 differing within the listed fields, 0 beyond 1e-5, max abs diff 1e-5, **0 rank changes**, top_scores identical |

**P2a is kept.** No rank changed, and nothing outside the code-derived list differs. The
largest stored difference is exactly 1e-5: one step of the 5th decimal, a value on the
rounding boundary that went the other way. The raw cosines differ by at most 2.6e-8.

**Earlier attempt (2026-11-29):** P2a + P2c with 4 threads moved 9 stored semantic scores, and
it was reverted under the exact gate. With 3 threads, only 4 `semantic_score` and 2
`brand_side_score` rows move. The patch `hpc/t5/p2/p2a_p2c_batched_encode.patch` is kept as a
record.

## 6. P2c: threads 2 vs 4 (batch 16, the same subset)

| threads | texts/s | encode (s) | process CPU (s) | CPU-s per encode-s | peak RSS (MB) |
|---:|---:|---:|---:|---:|---:|
| 2 (physical cores) | 1.903 | 157.6 | 311.6 | 1.98 | 1,097 |
| **4 (logical threads)** | **2.104** | 142.6 | 499.2 | 3.50 | 1,098 |

Measured with the batched path:
- **4 threads was 11% faster**, so it was the default under the flag.
- The cost: 60% more CPU seconds, because the two Hyper-Threads of a core share its execution
  units. They overlap memory stalls in the matrix multiplies, but do not double the arithmetic.

On a dedicated rebuild 4 is the faster choice; on a shared machine 2 costs less. **Dropped**
(2026-11-30): the app default `cpu_count - 1` = 3 threads stays. The 11% gain costs 60% more CPU on
Hyper-Threading, and 4 threads would also move the vectors further from the 3-thread baseline.

## 7. P2b: bulk write (kept)

Write path alone: an encoder that replays `_e5`'s vectors, so rebuild() runs the real save and
commit code with no encoding. Each mode ran on a fresh clone of the original template:

| mode | wall (s) | save (s) | commit (s) | commits | written | same_vectors |
|---|---:|---:|---:|---:|---:|---:|
| per document (baseline path) | 49.24 | 32.64 | 13.22 | 1,924 | 1,924 | PASS, bit-identical |
| **insert** (multi-row INSERT per group) | **8.80** | 5.69 | 0.07 | 11 | 1,924 | PASS, bit-identical |
| copy (COPY into a temporary staging table, one INSERT … SELECT) | 9.14 | 6.11 | 0.08 | 11 | 1,924 | PASS, bit-identical |

- **Writes: 45.9 → 5.8 s (7.9×), commits: 1,924 → 11.**
- INSERT and COPY are within noise. With only up to 200 rows of 384 floats per statement, COPY's
  streaming has nothing to win. INSERT is the default because it needs no temporary table.
- No schema change: the staging table is `CREATE TEMP TABLE … (LIKE … INCLUDING DEFAULTS) ON
  COMMIT DROP`, used only in copy mode.

The end state is the same as `save()`, for each document:
- the parent row is locked (here in id order, so two rebuilds cannot deadlock);
- an unchanged version is skipped;
- the old current row is retired (`is_current = false`, so history is kept);
- the new row is added with the same columns.

Unit tests are in `tests/unit/test_search_bulkwrite.py`. The full unit suite (Rule A, dead
DATABASE_URL) gave **1,707 passed** with the same 5 known failures, none in search.

**Full rebuild with P2b on its own** (smoke, fresh clone, all gates):

| run | wall (s) | encode (s) | texts/s | docs/s | encode calls | commits | save + commit (s) | threads | process CPU (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (idle) | 1,229.0 | 1,173.1 | 1.640 | 1.566 | 1,924 | 1,924 | 51.7 | 3 | (3,589 sampled) | not recorded |
| **P2b bulk write (smoke)** | 1,264.1 | 1,255.1 | 1.533 | 1.522 | 1,924 | **11** | **6.1** | 3 | 3,549.4 | 1,068 |
| P2a+b+c batched, reverted (smoke) | 951.5 | 941.8 | 2.043 | 2.022 | 268 | 11 | 6.9 | 4 | 3,243.6 | 1,191 |

Notes on the table:
- The baseline's process CPU comes from the CPU sampler. The others are `time.process_time()`,
  which counts all threads.
- The P2b smoke's encode is slower than the baseline's because of the background load, not
  because of P2b: P2b does not touch encoding.

P2b gates on that full rebuild:
- same_vectors **PASS**, 1,924 / 1,924 bit-identical;
- same_top10 **PASS**, 200 / 200;
- same_scores, same_exclusions, same_opportunities **PASS**;
- same_stored: the run used the hashes without stable ids. With stable ids it **PASS**es on
  the bulk-write replay index (section 3), which has the same bit-identical vectors. The idle
  `p2` step runs same_stored with stable ids on its own rebuilt index.

![rebuild parts](../figures/p2_rebuild_parts.png)

| Full rebuild per document type | documents | encode (s) | save (s) | commit (s) | commits | texts/s | s per document |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline, brand | 326 | 52.6 | 5.9 | 1.7 | 326 | 6.200 | 0.1846 |
| baseline, campaign | 216 | 126.0 | 4.1 | 1.4 | 216 | 1.714 | 0.6088 |
| baseline, creator | 1,382 | 994.5 | 29.1 | 9.5 | 1,382 | 1.390 | 0.7476 |
| P2b, brand | 326 | 57.3 | 1.0 | 0.0 | 2 | 5.692 | 0.1788 |
| P2b, campaign | 216 | 136.6 | 0.6 | 0.0 | 2 | 1.581 | 0.6354 |
| P2b, creator | 1,382 | 1,061.2 | 4.4 | 0.1 | 7 | 1.302 | 0.7711 |

## 8. P2d: incremental rebuild (already in the code)

`SearchIndexService.index()` already skips every document whose `representation_version`
matches the stored current row. That version is sha256 of the text hash, the encoder name, the
revision and the recipe, and the text hash is the existing `source_hash` column. So a rebuild
re-encodes only what changed, with no new flag, column or migration. Measured on a clone of
`_e5`, whose index is current:

| case | written | unchanged | rebuild work (s) | encode (s) | commits | imports (s) | model load (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| no change, per-document write | 0 | 1,924 | 2.78 | 0.00 | 0 | 17.6 | 2.23 |
| one creator's bio changed, per-document write | 1 | 1,923 | **3.61** | 0.90 | 1 | 17.9 | 2.19 |
| no change, bulk write | 0 | 1,924 | 2.63 | 0.00 | 0 | 17.3 | 2.34 |
| one creator's bio changed, bulk write | 1 | 1,923 | **3.59** | 0.93 | 1 | 17.4 | 2.24 |

The flow B/C case, one new or edited creator:
- **3.6 s of rebuild work**: 2.7 s to read and hash all 1,924 documents and the current
  versions, and 0.9 s to encode the one creator.
- On top of that, the process start: about 17 s of imports and 2.2 s of model load.
- So in flows B/C the imports dominate, not the rebuild (BASELINE.md §8: C4 22 s = imports 14.7
  + work 5.2).

The unit tests `test_rebuild_versions_changed_sources_and_preserves_history_in_database` (in
test_global_search) and `test_grouped_rebuild_matches_the_per_document_rebuild` cover the skip.

## 9. Amdahl estimate and the idle run

**P2a + P2b smoke, full rebuild** (fresh clone, both flags, 3 threads, about 30% background,
no other job running):

| run | wall (s) | encode (s) | texts/s | docs/s | encode calls | batch fill (%) | padding waste (%) | commits | save + commit (s) | process CPU (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline d_search (idle) | 1,229.0 | 1,173.1 | 1.640 | 1.566 | 1,924 | – | – | 1,924 | 51.7 | (3,589 sampled) | – |
| **P2a + P2b smoke** | **1,068.4** | 1,053.4 | **1.827** | 1.801 | 268 | 98.9 | 2.1 | 11 | 8.3 | **2,554** | 1,184 |
| P2a + P2b, first try (contaminated: another heavy job ran alongside) | 1,372.0 | 1,355.3 | 1.420 | 1.402 | 268 | 98.9 | 2.1 | 11 | 13.5 | 2,411 | 1,201 |

The 300-document sweep's 1.61× (section 4) overstated the gain. Its per-document reference ran
under heavy background load (1.15 texts/s against 1.64 idle). On the full rebuild the batched
encoder reaches 1.83 texts/s, so about **1.11× on encoding**. It also uses about **28% less CPU**
than the per-document path (2,554 against about 3,550 process CPU-seconds), because fuller matrix
multiplies waste fewer cycles.

**Amdahl estimate:**
- **P2b alone:** writes are 51.7 s of 1,229 s (4.2%) and drop to 6.1 s. That gives
  S = 1 / (0.958 + 0.042 / 8.5) = **1.04×**. The idle run measured the write stage at
  51.7 → 6.8 s.
- **P2a + P2b:** encoding is 95.5% of the time, at 1.11× (smoke), plus the write at 8.5×. That
  gives S = 1 / (0.045 / 8.5 + 0.955 / 1.11) = **1.16×**, and the smoke measured 1.15×. The idle
  `after_p2a` run is the measurement.

**Idle-profile step `p2`** (`run_baseline.sh --steps p2`). Each step records texts/s, docs/s,
encode calls, batch fill and padding (when batching), commits, wall per document type, process
CPU, peak RSS, and the machine's CPU (core-seconds) via the sampler:
- `p2_rebuild_r1`, `p2_rebuild_r2`: full rebuild with the `--env` flags on a fresh clone of
  `bb_t5_throwaway`, as `d_search`. r1's clone is dropped and r2's is kept for the checks.
- `p2_same_vectors`, `p2_same_top10`: r2's index vs `_e5`.
- `p2_check_<4 checks>`: matching on r2's index vs `ref/e5`. same_stored uses a
  `bb_t5_checks_p2` clone with `T5_CHECK_STABLE_IDS=1`. With `T5_SEARCH_BATCH=1` in `--env`,
  same_stored (vs `ref/e5/same_stored_tol.parquet`) and same_scores run in tolerance mode
  (`T5_CHECK_TOL=1e-5`). Both databases are dropped at the end.
- Dry-tested: `--dry-run --steps p2` runs the 8 steps in order.

The after_p2 run (P2b only) is done: `compare_after_p2.md`. The next idle run, with both flags:

```
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_p2a --cpu-max 20 --steps p2 --env "T5_SEARCH_BATCH=1 T5_SEARCH_BULKWRITE=1"
```

Expected: about **43 minutes** (40–55 with idle-gate waits):
- pre-flight: about 1 minute;
- 2 full rebuilds of about 17.8 minutes each (smoke: 1,068 s), plus clone, imports and model
  load of about 1 minute each;
- same_vectors 10 s, same_top10 about 1 minute, the 4 matching checks about 3 minutes.

## 10. Alembic

No schema change and no migration:
- the text hash is the existing `source_hash` column;
- COPY mode uses a temporary staging table only (`ON COMMIT DROP`).

If a migration is ever needed for P2, it must be `0023_<short_name>` with `down_revision = 0021`
(the frozen base), applied only to the throwaway and its clones. **At the final test-merge,
0023's `down_revision` must be re-pointed to 0022** (Harshit's migration on main), so that
Alembic keeps a single head.

## 11. Results rows

`results.csv` gets 54 `p2_smoke_*` rows, flagged `smoke(not idle-gated, background 30-50% CPU)`
with the flags of each run, git = HEAD + uncommitted P2:
- sweep: texts/s, batch fill, padding waste and encode seconds per variant;
- threads: texts/s and process CPU, with peak RSS;
- write path: wall, save, commit and commits per mode;
- full rebuilds: wall, encode, texts/s, docs/s, commits and process CPU, with peak RSS;
- incremental: rebuild work.

Tables: `data/p2_smoke_tables.md`; summary: `data/p2_smoke_summary.json`.

## 12. Files

| File | What |
|---|---|
| `backend/app/repositories/search_repo.py` | `save_many` (set-based save, modes insert / copy), `_copy_insert` |
| `backend/app/services/search.py` | `_index_grouped` under `T5_SEARCH_BATCH` and / or `T5_SEARCH_BULKWRITE` (batched or per-document encoding; bulk or per-document writes) |
| `backend/app/core/config.py` | `t5_search_batch` (off), `t5_search_batch_size` (16), `t5_search_bulkwrite` (off), `t5_search_group` (200), `t5_search_write_mode` (insert) |
| `backend/app/ai/embeddings/search_encoder.py` | `documents_batched` (pieces flattened, length-sorted, batched; mean per document in the original order), `_pieces`, `_mean` |
| `backend/tests/unit/test_search_batch.py` | 5 tests (batched = per-document vectors with a fake model, longest first, batched rebuild with and without bulk write) |
| `backend/tests/unit/test_search_bulkwrite.py` | 3 tests |
| `hpc/t5/checks/same_vectors.py`, `same_top10.py`, `ref/search_queries_200.json` | the P2 checks |
| `hpc/t5/checks/same_stored.py` | `T5_CHECK_STABLE_IDS` (representation row ids masked), `T5_CHECK_TOL` (tolerance mode, field list with code references) |
| `hpc/t5/checks/same_scores.py` | `T5_CHECK_TOL` (Sb, Sr within the tolerance; Sc, status, rank exact) |
| `hpc/t5/checks/common.py` | compare hook (`post`), ignored columns, tamper size per check |
| `hpc/t5/checks/ref/e5/same_stored_tol.parquet` | the same_stored reference in tolerance mode (with stable ids) |
| `hpc/t5/checks/ref/e5/*` | the four matching references on `bb_t5_throwaway_e5` |
| `hpc/t5/baseline/run_search.py` | P2 counters, process CPU, peak RSS, `--subset --encode-only`, `--replay-from` |
| `hpc/t5/baseline/run_baseline.sh` | step `p2` |
| `hpc/t5/p2/sweep.sh`, `write_smoke.sh`, `gate.sh`, `incremental.sh`, `make_p2_report.py` | smokes, tables, figures, rows |
| `hpc/t5/p2/p2a_p2c_batched_encode.patch` | the reverted batched encoder and thread setting |
| `hpc/t5/bench/encode_threads.py`, `export_lengths.py`, `make_two_laptops.py` | the portable thread benchmark, its length histogram, the two-laptop figure (§13) |
| `hpc/t5/bench/results/297fc6be7b/` | the teammate's M1 quick and full results (§13.5) |

## 13. Thread scaling on other hardware

Our laptop has only 2 physical cores, so it can't show how the encoder scales on a CPU with more
cores. `hpc/t5/bench/encode_threads.py` is a portable benchmark a teammate can run on their own
laptop (Windows, or macOS on Apple Silicon), following `hpc/t5/bench/RUN_ON_OTHER_LAPTOP.md`. It
needs no database and no project data.

### 13.1 Physical cores, logical threads and Hyper-Threading

- **A physical core** has its own execution units: arithmetic and vector (SIMD) units, plus its
  own L1 and L2 caches.
- **Hyper-Threading (Intel; SMT on AMD)** makes each physical core appear as 2 logical threads.
  The two threads share that core's execution units and caches.
  - The pairing helps when one thread waits, for example on memory or a branch miss, and the
    other can use the idle units.
  - It does little for dense arithmetic like the encoder's matrix multiplies. One thread already
    keeps the vector units busy, so a second thread on the same core mostly competes with it.
- **Expected shape:** on our i5-6300U (2 cores / 4 threads), the encoder speeds up from 1 to 2
  threads and then flattens. P2c (§6) measured 4 threads at 11 % faster than 2, for 60 % more
  CPU. M2 found the same flattening for whole processes (`M2_parallel.md` §3.4).
- **Apple Silicon** has no SMT, so logical = physical. Its performance and efficiency cores
  differ in speed, so the gain per thread falls once the efficiency cores join.
- **Thread settings the benchmark runs:** 1 up to the physical core count, the logical thread
  count, and `cpu_count − 1` (the app's default `EMBED_THREADS`).

### 13.2 Why the bits change with the thread count

Each layer of the encoder is a matrix multiply, a long sum of products.
- **Floating-point addition is not associative:** (a + b) + c can differ from a + (b + c) in the
  last bit.
- **The math library picks how to split the work.** MKL on Intel or AMD, and Accelerate or
  OpenBLAS on a Mac, choose blocks and partial sums from the matrix shape and the number of
  threads. A different thread count therefore means a different order of additions, and slightly
  different floats.
- **Size of the effect:** last-bit differences. In §5, vectors from another thread count or
  batch shape stay within cosine 0.9999999 of the reference.
- **The benchmark records it:** for every setting it gives the max abs diff and min cosine against
  the `per_doc`, 1-thread vectors on the same machine.
- **Consequence for the app:** the same thread count and batch shape are needed for bit-identical
  vectors. This is why the tolerance gate exists for rebuilt indexes (§5,
  `WORKING_RULES.md`).

### 13.3 Benchmark design

```mermaid
flowchart LR
  H["search_lengths.json<br/>(token-length histogram only:<br/>1,924 docs, 98 bins of 16 tokens)"] --> T["synthetic texts<br/>(common words, fixed seed;<br/>1,924, or 300 with --quick)"]
  T --> P["400-token pieces<br/>(the app's split rule)"]
  P --> M{"for each mode x threads<br/>(fresh subprocess,<br/>OMP/MKL = n, torch n threads)"}
  M --> A["per_doc: 1 document per call"]
  M --> B["batch16: 16 length-sorted pieces per call"]
  A --> R["1 warm-up + 3 timed passes:<br/>wall, texts/s, CPU %, core-s,<br/>peak RSS, padding, diff vs t1"]
  B --> R
  R --> O["bench_out/: results.csv (C1 columns),<br/>summary.json, 2 PNGs"]
```

**Where the histogram comes from.** The baseline spans record only per-rebuild totals.
`hpc/t5/bench/export_lengths.py` therefore computed the histogram once, read-only, from the
frozen copy's search documents, using the pinned tokenizer.
- **It matches the measured rebuild exactly:** 1,924 documents, 4,242 pieces and 1,343,770 real
  tokens (`after_p2a_p2_rebuild_r1.json`).
- **What it contains:** only the bin counts, with no text, ids or kinds.

**Versions.** The script stops unless torch is 2.6.0 and sentence-transformers is 3.4.1. It
records transformers and numpy too. Model: `intfloat/multilingual-e5-small` at
`fd1525a9fd15316a2d503bf26ab031a61d056e98`.

**Core-seconds** = wall × mean system CPU % × logical threads: the whole machine's busy time.

### 13.4 Results

| Laptop | cores (physical / logical) | run | best `batch16` texts/s (threads) | speed-up at physical cores | speed-up at logical | min cosine vs t1 | source |
|---|---|---|---|---|---|---|---|
| ours: Intel i5-6300U, Windows 10 | 2 / 4 | `--quick`, **smoke** (background CPU 26.3 %) | 1.80 (2) | per_doc 1.42×, batch16 1.27× | per_doc 1.40×, batch16 1.02× | 0.99999982 | `hpc/t5/bench/bench_out/2882f54af7_*`; results.csv `encode_threads` |
| teammate: Apple M1, macOS | 4P + 4E / 8 (no SMT) | full, **LOADED** (background CPU 22.7 %) | 9.74 (4) | at 4 P-cores: per_doc 1.52× (best 1.81× at 3), batch16 **2.07×** | at 8: per_doc 1.48×, batch16 1.83× | 0.99999976 | `hpc/t5/bench/results/297fc6be7b/`; results.csv `encode_threads` (48 rows) |

**This laptop, `--quick` reference run (2026-12-01).** It is marked **smoke**: VS Code was open
and background CPU was 26.3 % at the start, so the timings are not idle.
- **Workload:** 300 synthetic texts, 659 pieces, 208,718 tokens.
- **Runs:** 3 repeats per setting, each setting in its own process, 84 min in all.
- **Versions:** torch 2.6.0, sentence-transformers 3.4.1, transformers 4.48.3. The encoding ran
  in the worker runtime (`--child-python`), unmodified.

| mode | threads | p50 wall (s) | texts/s | speed-up vs t1 | mean system CPU (%) | core-s (median of 3) | peak RSS (MB) | padding waste (%) | max abs diff vs per_doc t1 | min cosine |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| per_doc | 1 | 249.9 | 1.20 | 1.00× | 31.5 | 320 | 790 | 17.9 | 0 | 0.99999982 |
| per_doc | 2 | 176.5 | 1.70 | **1.42×** | 56.2 | 392 | 792 | 17.9 | 6.3e-8 | 0.99999982 |
| per_doc | 3 | 184.9 | 1.62 | 1.35× | 79.8 | 596 | 793 | 17.9 | 6.3e-8 | 0.99999988 |
| per_doc | 4 | 178.5 | 1.68 | 1.40× | 100.0 | 714 | 820 | 17.9 | 6.0e-8 | 0.99999988 |
| batch16 | 1 | 212.3 | 1.41 | 1.00× | 33.3 | 287 | 824 | 1.4 | 5.6e-8 | 0.99999982 |
| batch16 | 2 | 166.7 | **1.80** | **1.27×** | 66.5 | 440 | 834 | 1.4 | 6.3e-8 | 0.99999988 |
| batch16 | 3 | 218.2 | 1.37 | 0.97× | 95.5 | 839 | 833 | 1.4 | 6.3e-8 | 0.99999988 |
| batch16 | 4 | 208.2 | 1.44 | 1.02× | 100.0 | 833 | 827 | 1.4 | 6.7e-8 | 0.99999988 |

Core-seconds = wall × mean system CPU % × 4 logical threads, background included.

![throughput](../figures/encode_threads_ref_texts_per_s.png)
![speed-up](../figures/encode_threads_ref_speedup.png)

**What it shows, on this laptop:**
- **2 threads, one per physical core, is the best setting.** The gain over 1 thread is
  1.42× for per_doc and 1.27× for batch16, short of 2× because the shared memory bandwidth and the
  background load also take a share.
- **3 or 4 threads (Hyper-Threading) give nothing more.** batch16 at 3–4 threads is no faster than
  1 thread, while using about 2.9× the core-seconds of 1 thread. This agrees with P2c (§6) and
  the M2 result for processes.
- **Batching gains more at 1 thread than at 2.** batch16 is 1.18× per_doc at 1 thread
  (1.41 vs 1.20 texts/s) and 1.06× at 2. Padding waste falls from 17.9 % to 1.4 %, close to
  §4's 1.16×.
- **Bits change with the thread count, by little.** Max abs diff is ≤ 6.7e-8 and min cosine is
  ≥ 0.99999982 in every setting. Even the reference compared with itself shows a cosine of
  0.99999982: float32 rounding in the dot product, with an abs diff of exactly 0.
- **Repeats vary by up to +17 % around the median** (for example batch16 t2: 155.7–194.8 s around 166.7 s), because of the
  background load. An idle rerun would tighten it.

### 13.5 Teammate's laptop: Apple M1, full run (2026-12-01)

**Hardware and software.**
- **CPU:** Apple M1, 4 performance (P) + 4 efficiency (E) cores, no SMT (8 logical = 8 physical).
- **Memory and OS:** 16 GiB, macOS (Darwin 27.3.0, arm64), plugged in, Low Power Mode off.
- **Software:** torch 2.6.0, sentence-transformers 3.4.1, transformers 4.48.3, numpy 2.2.6,
  Python 3.12.3; E5 at `fd1525a9`. The benchmark script and the length histogram are byte-identical
  to ours (`bench:e99b37be75be`, `lengths:73aeeb7caf71f8e6`).
- **Workload:** 1,924 synthetic texts (4,240 pieces, 1,344,047 tokens), 1 warm-up + 3 repeats per
  setting, 245 min in all.
- **Files:** `hpc/t5/bench/results/297fc6be7b/full/` (and `quick/`, kept there only). The 48 full-run
  rows are in `hpc/t5/results.csv`. The files hold a hashed host code, no user or host name.

**This is a LOADED run.** Background CPU was 22.7 % at the start, mostly macOS `mediaanalysisd`
(13.4 %), well above the 5 % warning. The timings are therefore slower and noisier than idle.
The spread of the 3 repeats ((max − min) / p50) is 0.5–9 % for most settings, but 18–24 % at 8
threads, where the encoder competes with the background work for every core.

S(p) is against 1 thread of the same mode. Efficiency = S(p) / p. Karp-Flatt
e = (1/S − 1/p) / (1 − 1/p), the measured serial fraction. Process CPU is the median of 3 repeats.
Min cosine is against the per_doc 1-thread vectors.

| mode | threads | p50 wall (s) | repeat spread (%) | texts/s | S(p) (×) | vs per_doc t1 (×) | efficiency | Karp-Flatt e | mean system CPU (%) | process CPU (s) | peak RSS (MB) | min cosine |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| per_doc | 1 | 524.7 | 2.7 | 3.67 | 1.00 | 1.00 | 1.00 | – | 37.3 | 525 | 1,158 | 0.99999976 |
| per_doc | 2 | 347.1 | 0.5 | 5.54 | 1.51 | 1.51 | 0.76 | 0.32 | 50.5 | 694 | 1,177 | 0.99999976 |
| per_doc | **3** | **290.7** | 1.3 | **6.62** | **1.81** | 1.81 | 0.60 | 0.33 | 67.1 | 869 | 1,156 | 0.99999976 |
| per_doc | 4 | 344.3 | 7.3 | 5.59 | 1.52 | 1.52 | 0.38 | 0.54 | 84.5 | 1,282 | 1,136 | 0.99999976 |
| per_doc | 5 | 343.7 | 8.9 | 5.60 | 1.53 | 1.53 | 0.31 | 0.57 | 81.6 | 1,639 | 1,075 | 0.99999982 |
| per_doc | 6 | 344.2 | 4.0 | 5.59 | 1.52 | 1.52 | 0.25 | 0.59 | 88.6 | 1,834 | 1,190 | 0.99999976 |
| per_doc | 7 | 358.6 | 4.5 | 5.37 | 1.46 | 1.46 | 0.21 | 0.63 | 90.6 | 2,028 | 1,186 | 0.99999982 |
| per_doc | 8 | 355.7 | 24.1 | 5.41 | 1.48 | 1.48 | 0.18 | 0.63 | 91.9 | 2,163 | 1,203 | 0.99999976 |
| batch16 | 1 | 409.7 | 0.6 | 4.70 | 1.00 | 1.28 | 1.00 | – | 40.3 | 410 | 1,370 | 0.99999982 |
| batch16 | 2 | 265.1 | 1.1 | 7.26 | 1.55 | 1.98 | 0.77 | 0.29 | 51.0 | 530 | 1,375 | 0.99999982 |
| batch16 | 3 | 211.8 | 7.9 | 9.08 | 1.93 | 2.48 | 0.64 | 0.28 | 53.9 | 634 | 1,374 | 0.99999982 |
| batch16 | **4** | **197.5** | 4.7 | **9.74** | **2.07** | **2.66** | 0.52 | 0.31 | 68.0 | 787 | 1,384 | 0.99999982 |
| batch16 | 5 | 221.6 | 0.9 | 8.68 | 1.85 | 2.37 | 0.37 | 0.43 | 79.8 | 1,070 | 1,396 | 0.99999982 |
| batch16 | 6 | 213.8 | 3.3 | 9.00 | 1.92 | 2.45 | 0.32 | 0.43 | 87.2 | 1,176 | 1,418 | 0.99999982 |
| batch16 | 7 | 214.2 | 1.2 | 8.98 | 1.91 | 2.45 | 0.27 | 0.44 | 91.2 | 1,265 | 1,380 | 0.99999982 |
| batch16 | 8 | 223.6 | 18.3 | 8.60 | 1.83 | 2.35 | 0.23 | 0.48 | 93.0 | 1,343 | 1,364 | 0.99999982 |

Padding waste: per_doc 17.9 %, batch16 0.2 %. Max abs diff vs per_doc t1: 0 to 1.1e-7.

![two laptops](../figures/encode_threads_two_laptops.png)

The teammate's own plots are in `hpc/t5/bench/results/297fc6be7b/full/297fc6be7b_*.png`.

**Findings.**
- **per_doc is fastest at 3 threads (1.81×), batch16 at 4 (2.07×).** batch16 at 4 threads is
  2.66× per_doc with 1 thread.
- **The efficiency cores add CPU but not speed.** From 5 to 8 threads the mean system CPU rises to
  93 %, while S(p) stays flat or falls (batch16 1.83–1.92×, per_doc 1.46–1.53×). An E-core is
  slower, so the P-cores wait for it at every layer's barrier, and the extra threads also
  compete with the background load.
- **Batching helps at 1 thread by 1.28×** (4.70 vs 3.67 texts/s), because padding waste falls
  from 17.9 % to 0.2 %. On our laptop the same change gained 1.16× in the encode stage (§4).
- **Karp-Flatt shows where scaling stops.** For batch16, e stays about 0.28–0.31 up to 4 threads,
  a steady serial share. For per_doc it jumps to 0.54 at 4 threads, and both modes climb to
  0.43–0.63 beyond 4: the growth is overhead (E-core waits, synchronisation), not a fixed serial
  part. per_doc calls are small (one document), so its overhead shows earlier.
- **The app's default `cpu_count − 1` = 7 threads** gives 1.91× for batch16, slower than 4 threads,
  and costs 61 % more process CPU (1,265 vs 787 s).
- **The vectors change with the thread count by about 1e-7** (min cosine 0.9999998). This is
  consistent with §13.2 and with the tolerance rule for rebuilt indexes (§5).

**Comparison with our laptop.** On both machines the speed-up stops at the number of real cores:
2 physical cores on the i5 (P2c, §6: 4 torch threads were 11 % faster for 60 % more CPU; the
quick run here shows no gain at all past 2), and 4 performance cores on the M1. Extra logical
threads (Hyper-Threading) or slower cores (E-cores) add CPU time, not throughput.

**Recommendation.** Set torch threads to the number of physical performance cores, not
`cpu_count − 1`: 2 on the i5, 4 on the M1. This would be a deployment setting for a multi-core
host, not a change in this branch. Production (1 vCPU, 1 thread) is unaffected.
