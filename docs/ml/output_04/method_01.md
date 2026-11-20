# Output04 — open topics, method 01

Method: `output_04_method_01_UMAP_HDBSCAN_CTFIDF_KEYBERT`.

This stage implements the reusable file-based pipeline and runs **Education &
finance only**. Other categories require the user's explicit go after the pilot.
No DB writes, supervised fitting, post re-encoding, LLM/API calls, production
integration, frozen-source reads or Test/external-unseen access are permitted.

## Sources and reused interfaces

- `tools/output01_viewer/repository.py`: explicit Phase3 URL guard, allowlist and
  whole-creator role exclusions, repeatable-read READ ONLY transaction, rollback.
  No `DATABASE_URL` fallback. The only DB is 127.0.0.1:55440,
  `bb_output01_phase3_dev`, migration `0015_output01_input_revisions`.
- `app/core/output01_inputs.py`: exact current source revision hash for original
  caption/stored hashtags/preprocessing. Historical prediction/vector revisions
  are excluded. The selected A+C model identity is checked against its lock.
- `app/ml/inference/output01_ac_assets.py`: local bundle/encoder manifest and
  checksum validation. Current model assets contain taxonomy/preprocessing only;
  no training workbook/database, frozen v1/v2 or Test package is opened.
- Output01 shared `prepare`, URL/handle patterns and emoji removal. Model-text
  hashes are recomputed with the exact shared module for fit deduplication.
- `embedding_runtime.FrozenE5`: pinned local multilingual-e5-small revision
  `fd1525a9fd15316a2d503bf26ab031a61d056e98`, query prefix once, attention-mask
  mean pooling, float32 L2 normalization, dimension 384, max length 128, CPU/eval.
  It encodes **short phrases only**, never stored post texts.
- Output01 atomic JSON, artifact hashes, seals and append-only events. The
  leaderboard is scoped to Output04 and the pilot run; no supervised score is
  used as an unsupervised selection metric.
- Output03 prediction file: allowlist predicate and column projection before
  reading; exact caption matching before joining its language prediction.
  No Output03 reference labels are read. Other posts retain source language
  codes where available, otherwise unknown; these are diagnostics, not filters.

## Isolated runtime

UMAP was absent from both existing environments. A new venv lives **inside the
pilot run**, with a .pth reference to the existing pinned Phase1 site-packages
for read-only dependency reuse. Only the new venv receives new packages. Neither
main BrandBridge nor Phase1 dependencies are upgraded or modified.

Installed additions:

```bash
<run-root>/runtime/bin/python -m pip install --no-deps umap-learn==0.5.7 numba==0.61.2 llvmlite==0.44.0 pynndescent==0.5.13
<run-root>/runtime/bin/python -m pip check
```

The inherited pinned stack includes numpy2.2.6, sklearn1.6.1, scipy1.15.3,
torch2.6.0, transformers4.48.3 and pyarrow26.0.1. Runtime/JIT/Hub cache paths stay
inside the new run. Model assets are offline local files; missing or mismatched
assets fail before encoding. No optional model download is available.

## Execute the pilot

```bash
source .local/output_01/viewer_runtime.env
PYTHONPATH=backend:. OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  <run-root>/runtime/bin/python -u scripts/run_output04.py \
  --config experiments/output_04/configs/method_01_pilot.yaml \
  --run-root <absolute-run-root>
```

The run root must be inside `.local/output_04/runs/`. No completed run may be
overwritten. `--resume` explicitly verifies the source-snapshot file checksums and
configuration hash before reuse; phrase cache chunks have separate encoder
contracts/checksums. A stopped partial report/output must be inspected before
retrying; the CLI will not silently overwrite existing finalized CSVs.

## Fitting and quality

Default fit provenance is all. `public_only` is configurable. Current post
predictions and source-revision-matched vectors are loaded; source categories
are for exact-name/ID agreement diagnostics only. Only pilot category vectors
are transferred from PostgreSQL during this pilot; other categories contribute
caption tokens to global document-frequency counts without being clustered.

Deduplication is within predicted category by exact full model-text hash. The
canonical representative is the lowest post ID. Fit size, creator diversity,
creator dominance and synthetic share use these representatives; duplicate
copies do not inflate fitting weight. All duplicate mappings are preserved and
share the canonical assignment. Conflicting same-hash vectors (>1e-3 maximum
coordinate difference) fail rather than being merged silently.

UMAP: cosine, 10 dimensions, min_dist0, n_neighbors15/30, seed42, n_jobs1.
HDBSCAN: sklearn builtin when available (package fallback recorded explicitly),
min_cluster_size20/30/50, min_samples10, EOM. UMAP is reused across cluster-size
settings for the same category/seed/neighborhood. Small unsupported populations
produce explicit inadmissible grid rows, not a hidden parameter change.

Kept fit topics require >=30 unique posts, >=5 creators, top-creator share<=0.40,
and synthetic share<=0.80. Dissolution reasons, including flag_synthetic, are
saved. Select maximum **fit-membership coverage expanded through the duplicate
mapping**, requiring median creators>=8 and <=60 topics. Ties: higher unweighted
mean within-topic original-space cosine, then lower neighbors/cluster size.
Explicit grid overrides must still meet the constraints.

Final centroid assignment coverage is reported separately from grid fit coverage.
It may differ because nearest-centroid thresholds reject or admit additional
posts. Topics are not renamed or silently merged after reviewing their labels.

## Labels and per-post phrases

Tokens use regex Unicode `\w+`, preserving Indic combining marks. Hashtags are
whole casefolded tokens; underscores/camelCase are not split. URL placeholders,
handles, emoji and configured English/Hindi/Hinglish/reach words are removed.
The effective full stopword list is saved after adding the verified reach list.
After stopword removal, n-grams can bridge removed words; this is a lexical
proposal method, not a syntactic phrase parser.

c-TF-IDF uses unigrams/bigrams with category min_df3 on unique fit documents;
aggregate each kept topic, L1 normalize counts, then multiply by
log(1 + average topic length / aggregate term count). Top10 are saved.

Cluster KeyBERT-style candidates are 1–3-grams occurring in >=3 unique fit topic
posts, capped at300 by frequency and lexical tie-break. Topic centroids are the
normalized original-space mean of stored member vectors. Candidate phrase vectors
are encoded once per text and reused across all topics/post keyphrases in a run.
MMR diversity0.5 returns distinct phrases; scores retain original cosine values.
The two top3 auto labels and exact-string top10 Jaccard remain separate.

Global phrase DF counts **original completed posts** (not deduplicated fit rows),
min_df3, across the entire allowed local corpus. The pilot encodes only the union
of phrases it actually uses. `phrase_vocab.parquet` includes the whole global
vocabulary, with nullable vectors and encoded=false for unused pilot entries.
These are **not zero embeddings** and not a claim the full corpus was processed
for per-post phrases. Full execution after go can encode the remaining phrases.

Per-post candidates must occur in that post's own text and the global vocabulary.
MMR uses its stored vector, floor0.75 and top_n5. Lists may contain 0–5 results;
the threshold is never relaxed to manufacture three phrases. Gated/failed rows
have empty lists with reasons. Identical texts reuse per-post ranking results.
This field is named keyphrases, never subject tags.

## Assignment, stability and creator profiles

Centroid threshold = max(0.80, member cosine p10), floor configurable. All
completed pilot posts, including fit noise and out-of-fit provenance, compare
only with same-category centroids. A below-threshold nearest topic is rejected;
second-best ID/similarity remain recorded. No UMAP/HDBSCAN/encoder/DB is required
for portable assignment once an appropriate 384-d unit vector and category exist.

Seeds42/7/2026: 42 is the selected reference; rerun the selected setting for7 and
2026. Hungarian matching maximizes member-set Jaccard. Requested stability is the
best matched Jaccard across the two non-reference seeds; the minimum and each
seed's score are also saved. The reference seed is not averaged in as a trivial
perfect score. Stability<0.5 is flagged, not dropped.

Five representative unique fit members are chosen by original-space cosine with
distinct creators. Their **actual final assignment** is displayed, so a fit
representative rejected by the centroid threshold is not concealed.

Creator shares count completed posts in the configured pilot categories only.
They are explicitly scoped pilot profiles, not whole-platform creator summaries.
Gated/failed rows are excluded from that denominator and remain separately audited.

## Tag alignment and novelty limitations

Predicted available tags/subcategories are counted over final assigned members.
Closest-tag share uses assigned posts as denominator. Novel means no available
predicted tag reaches30%, per the requested operational rule. It does **not**
prove a topic is absent from the full taxonomy: suppressed tags are unobservable
in predictions and controlled source-tag fields are absent from this dev DB.
No training/frozen database is consulted to fill that gap.

Novel/stable mixed-provenance topics are listed separately. The conservative
`v11_tag_candidate` additionally requires entirely public-observable fit and
assigned membership (zero synthetic/unknown), so “non-synthetic” is not silently
interpreted as “up to80% synthetic.” These are review candidates, never automatic
new taxonomy entries. A later reviewer must compare them with suppressed tags
as well as the current full vocabulary.

## Outputs, review and checks

`topic_catalog.csv/.json`, `post_topics.parquet`, `post_keyphrases.parquet`,
`phrase_vocab.parquet`, `creator_topics.parquet`, `grid_selection.csv`, dissolved
reasons, metrics, environment, hashes, source snapshot, phrase cache, a sealed
`bundle/`, and `review/review.html` are private under the run root. The catalogue
size is **unique fit size**; assigned_posts is a separate final count.

The self-contained HTML has both label sets, overlap, provenance/quality flags,
representative captions and per-post keyphrases, plus label-source/custom-label,
keep/merge/drop controls and local CSV export. Nothing is sent to a server.

For portable assignment, extract bundle/code_bundle.zip and add its root to
PYTHONPATH, then import `TopicAssigner` from
`experiments.output_04.brandbridge_output04.assignment`. Call
`TopicAssigner(bundle_dir).predict(vectors, category_ids)`. Only NumPy plus the
bundled manifest-helper dependencies are needed; no UMAP, model or DB load occurs.

```bash
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python -m pytest -q backend/tests/unit/test_output04_topics.py
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_04 scripts/run_output04.py backend/tests/unit/test_output04_topics.py
```

The focused fixtures include a full tiny pipeline/output roundtrip. An isolated
real UMAP/HDBSCAN fixture also checks exact fixed-seed determinism. Fixture values
are not reported as real topic quality. The complete application suite is not
claimed to have run.

## Measured pilot — 20 November 2026

Private run: `pilot_education_20261119T203300Z_389b3ccc` under
`.local/output_04/runs/`. Status: completed; stopped for user review.

The read-only snapshot contains 120,940 allowed posts: 120,783 completed,
144 gated and 13 failed. Source-table counts were unchanged across the snapshot.
Education & finance contributes 3,300 completed posts, 3,265 unique fit texts,
2,743 public-observable posts and 557 synthetic posts. Only its 3,300 existing
vectors were loaded. Global vocabulary document frequencies use the allowed
completed corpus; other categories were not fitted or assigned topics.

The six-setting grid selected neighbors30/min_cluster_size50. Seven topics
survived and sixteen were dissolved. Expanded fit-membership coverage is
996/3,300 (30.18%); final centroid assignment covers 2,504/3,300 (75.88%).
Median fit creators per kept topic is46. Six topics satisfy the requested
best-match stability rule, one is unstable. Two of those six have much lower
minimum stability across repeats, visible in the review page. Seven are novel
relative to available predictions, not necessarily relative to all taxonomy
labels. Only one is entirely public-observable in both fit and assigned members
and passes the conservative taxonomy-candidate criterion. One mixed topic
reaches88.07% synthetic after assignment despite passing the fit-population
filter; that change is explicitly flagged.

Global phrase vocabulary:626,609. Pilot phrase vectors encoded:63,263, taking
189.85 seconds. Other vocabulary vectors remain null/unencoded. Per-post
keyphrases cover3,296/3,300 (99.88%). Of3,251 posts without predicted subject
tags,2,469 receive a topic and3,247 receive keyphrases. Coverage is not precision:
some labels are generic or boilerplate-heavy. No threshold was adjusted after
looking at these results. The saved threshold audit includes the cosine curve.

Successful execution took517.50 seconds, with peak process RSS1,909,964,800 bytes
(1.78 GiB). Portable reload parity passed on200 posts. Final Parquet checks cover
3,457 rows (3,300 completed pilot rows plus157 explicitly gated/failed rows),
duplicate consistency, own-text phrase membership, stopwords, list limits and
similarity floors. Review JavaScript syntax passed; no browser-rendering claim.
Twelve focused tests and Ruff passed. No whole-application-suite claim.

Source-tag fields were unavailable in the same dev DB. No other database was
consulted. No DB writes, source changes, post re-encoding, Test/external access,
Output01 changes, LLM calls or other-category fitting occurred.
