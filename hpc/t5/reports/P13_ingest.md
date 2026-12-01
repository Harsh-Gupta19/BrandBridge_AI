# P13: ingestion (step g, 200 synthetic product-sheet PDFs)

Hardware: **Intel i5-6300U, 2 physical cores / 4 logical threads (Hyper-Threading), 15.9 GiB
RAM, Windows 10, plugged in, High performance.** Code: base origin/main **9ec2b6d** (frozen), on
top of HEAD `2cd7473`; Alembic 0021 (**no schema change, no migration**); encoder E5
**fd1525a9** (unchanged; torch threads = the app default `cpu_count - 1` = 3). Data: the
synthetic product sheets in `bb_data/product_docs` only; the throwaway database's clones only;
no Gemini, no Supabase, no Azure.

**Every timing here is a smoke.** The background load changed during the session:
- the first two baseline-path runs took 318 / 322 s;
- the baseline-path run right before the combined run took 229 s;
- the idle baseline took 217 s.

So each comparison below is against the **back-to-back baseline-path run** (`p13_smoke_base3`).
The idle `after_ingest` run (section 8) is the measurement.

| Sub-step | Flag | Gate | Outcome |
|---|---|---|---|
| Checks | `same_chunks.py` (+ `same_vectors.compare` for chunk vectors) | old vs old **PASS** (5,997 rows, 4,911 / 4,911 vectors bit-identical); one tampered chunk **FAIL** | committed |
| **B1** linear chunker | **`T5_INGEST_LINEAR_CHUNK=1`** | same_chunks **exact**, vectors bit-identical; estimate off by 0 tokens on 258,819 windows | **kept**: chunk 12.7 → 5.5 s |
| **B2** batched, length-sorted embedding | **`T5_INGEST_BATCH=1`** (`T5_INGEST_BATCH_SIZE`, default 16) | same_chunks rows **exact**; vectors min cosine 0.9999999, max abs diff 7.5e-8 | **kept**: embed 181.0 → 113.2 s (1.60×); batch 16 beat 32 and 64 |
| **B4** grouped writes | **`T5_INGEST_BULKWRITE=1`** (`T5_INGEST_WRITE_MODE`, default `copy`) | same_chunks **exact**, vectors bit-identical (commit and copy modes) | **kept**: commits 201 → 5; copy (write 2.5 s) beat commit (4.7 s) |
| **All three** | `T5_INGEST_LINEAR_CHUNK=1 T5_INGEST_BATCH=1 T5_INGEST_BULKWRITE=1` | same_chunks **PASS** (rows exact; vectors cosine ≥ 0.9999999) | **229.3 → 136.8 s: 1.68×** (smoke, back to back) |

None of the four matching checks reads `document_chunks`: matching and search never read the
chunks; only the RAG and brand-document repositories do. So `same_chunks` is the gate for what
ingestion stores.

## 0. What step g runs (and what it does not)

`run_baseline.sh` step g runs `hpc/t5/baseline/run_ingest.py` on a fresh clone of
`bb_t5_throwaway`:
- It deletes the first 200 manifest PRODUCT_SHEET documents (their chunks cascade).
- It runs `scripts/load_product_docs.py` (`main`), which re-creates them as PENDING
  (`KnowledgeService.register`, one commit).
- It then calls **`KnowledgeService.ingest(document_id)` once per document**:
  - `_extract`: `extract_pdf` (pypdf), the heading rules;
  - `chunk`: `app/ai/rag/chunk.py`, sections, then sentences, up to 300 tokens, overlap 50,
    every size measured by the E5 tokenizer through `E5SearchEncoder.count_tokens`;
  - `_embed`: `E5SearchEncoder.passages` on the document's new chunks in slices of
    `EMBED_BATCH` = 64, `model.encode(batch_size=32)`;
  - write: `DocumentRepository.replace_chunks` (delete, then insert the ORM rows, reusing a
    vector by `text_sha256`), `set_status(READY)` and **one commit per document**.

**It does not go through `embed_pending`.** That path only fills chunks stored without a vector,
when the encoder was unavailable.

**Production finding, reported and not changed (`embed_pending`):**
- `KnowledgeService.embed_pending` embeds up to 500 stored chunks through the same
  `_embed` / `passages` path, in slices of 64.
- It does not sort by length, so a slice pads every chunk to its longest member, the same
  waste as step g's per-document calls (section 1).
- `passages()` also re-tokenises every text to check the 380-token limit, after the chunker has
  already counted it.

Both would benefit from the B2 approach. Neither is changed here.

```mermaid
flowchart LR
  subgraph B["Before: one document at a time"]
    D1["document"] --> X1["extract (pypdf)"] --> C1["chunk: for every sentence,<br/>re-tokenise the whole growing chunk"]
    C1 --> E1["embed: 1 call, ~4.6 chunks,<br/>padded to the document's longest"]
    E1 --> W1["replace_chunks + set READY<br/>+ commit (201 commits)"]
    W1 --> D1
  end
  subgraph A["After: T5_INGEST_LINEAR_CHUNK + BATCH + BULKWRITE"]
    G2["group of 50 documents"] --> X2["extract each"] --> C2["chunk: each sentence<br/>tokenised once (exact near the limit)"]
    C2 --> S2["all new chunks of the group:<br/>sort by token length"]
    S2 --> E2["embed 16 per call<br/>(4.2 % padding)"]
    E2 --> R2["vectors back in each<br/>document's order"]
    R2 --> W2["COPY into a temp staging table,<br/>one INSERT, statuses, 1 commit per group (5)"]
    W2 --> G2
  end
```

## 1. Baseline facts and the honest estimate before building

**The idle baseline** (`baseline_g_ingest`, spans in `profiles/spans/baseline-g-ingest-*`):
200 PDFs in **216.8 s, 0.92 PDFs/s**, 926 chunks, step CPU 70.9 %.

| Stage (idle baseline) | Wall (s) | Share of `ingest.document` |
|---|---:|---:|
| extract | 14.08 | 6.6 % |
| chunk | 12.40 | 5.8 % |
| **embed** | **172.60** | **80.8 %** |
| write (`replace_chunks`) | 5.30 | 2.5 % |
| status + commits (rest of `ingest.document`) | 9.30 | 4.4 % |
| **`ingest.document`, 200 documents** | **213.68** | 100 % |

- **Encoder calls:** 200, carrying 926 texts, so **4.63 texts per call**. Batch fill against
  `EMBED_BATCH` 64 is **7.2 %**; against the encoder's internal batch of 32 it is 14.5 %.
- **Commits:** 201 per run (one per document, plus the registration).

**Estimate from the measured chunk lengths** (template, 4,911 product-sheet chunks: mean 186
tokens; p10 60, median 184, p90 298, max 300):
- Today each call pads every chunk to its document's longest: **36.4 % of the encoded tokens are
  padding**.
- Length-sorted batches of 16 across documents leave **0.2 %** (measured: 4.2 %).
- So the tokens processed drop by about 1.57×. Larger batches added little in P2 (1.11× on full
  400-token pieces).
- **Expected: about 1.4–1.6× on embedding.** The linear chunker can save at most about 5 % of
  the run, and grouped commits about 4 %.
- **Amdahl: about 1.4–1.6× for the whole ingest, not 3×.** Embedding is 81 % of the run, the
  arithmetic on real tokens does not shrink, and extraction is unchanged.

## 2. Checks (`hpc/t5/checks/same_chunks.py`)

`same_chunks` reads (READ ONLY) every PRODUCT_SHEET document and chunk: the 200 re-ingested
and the 886 untouched. Rows are keyed by the file checksum and the chunk index.

| Part | Compared | Rule |
|---|---|---|
| document rows | ingest_status, page_count, language, error (sha256), mime type, chunk count | exact |
| chunk rows | chunk text (sha256), page_number / page_from / page_to, section title (sha256), token_count, text_sha256, metadata, encoder_revision, embedding_role, has a vector; order and count follow from the keys | exact |
| chunk vectors | through `same_vectors.compare`: cosine ≥ 0.9999, revision fd1525a9, the same text_sha256 | with `T5_CHECK_VEC_EXACT=1` (encode path unchanged) every vector must be bit-identical |

The reference (`checks/ref/ingest/same_chunks.parquet`, local by the existing
`checks/ref/.gitignore`) is the baseline path (flags off) on a fresh clone. Texts and titles
are stored only as sha256.

| Test | Result |
|---|---|
| old vs old: a second baseline-path ingest, on the refactored code, flags off | **PASS**: 5,997 rows; 4,911 / 4,911 vectors bit-identical |
| one chunk's text changed (`--tamper`) | **FAIL** (`text_sha`, 1 row) |

## 3. B1: linear chunker (`T5_INGEST_LINEAR_CHUNK=1`)

**The quadratic part:** in the loop that fills a chunk, every sentence that joins it calls
`fits([*current, unit])`. That re-tokenises the whole rendered chunk so far, so a chunk of *n*
sentences tokenises about *n²/2* sentences' worth of text.

**B1:** each sentence's own token count is tokenised once and cached. A chunk's count is
*estimated* as count(passage prefix + title prefix + first sentence) plus the further
sentences' own counts. The exact count is computed only when the estimate is within
`LINEAR_MARGIN` = 8 tokens of the limit. So every decision equals the exact path while
|estimate − exact| ≤ 8.

**The bound, measured on the 200 PDFs** (`p13_chunk_bench`): **258,819** runs of 1–20
consecutive sentences, **max |estimate − exact| = 0 tokens**. The E5 tokenizer is exactly
additive at the sentence boundaries, so the margin is never needed.

| Pages | exact (s) | linear (s) | speed-up | exact tokenizer calls | linear tokenizer calls | chunks | identical |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1× | 9.16 | 3.42 | 2.68 | 23,343 | 23,379 | 926 | True |
| 2× | 18.43 | 5.47 | 3.37 | 46,343 | 28,516 | 1,677 | True |
| 4× | 37.09 | 10.05 | 3.69 | 92,343 | 38,340 | 3,179 | True |

![chunk time vs length](../figures/p13_chunk_scaling.png)

- **Both paths grow linearly with document length.** A chunk is capped at 300 tokens, so the
  quadratic cost sits *inside* each chunk (about 10–15 sentences) and the gain is a constant
  factor.
- **At 1× the call counts match, but the time drops 2.7×.** The exact path's calls carry the
  whole growing chunk, while the linear path's carry one sentence each.
- **At 2× and 4× the gain rises.** Repeated sentences hit the cache.
- **Full ingest:** chunk stage 12.7 → 5.5 s. same_chunks is **exact**, with 4,911 / 4,911
  vectors bit-identical.

## 4. B2: batched, length-sorted embedding (`T5_INGEST_BATCH=1`)

`KnowledgeService.ingest_many` handles a group of 50 documents:
1. It extracts and chunks each one as `ingest` does; a failure marks only that document FAILED.
2. It flattens the group's new chunks and sorts them by `token_count`, longest first.
3. It encodes `T5_INGEST_BATCH_SIZE` per `passages` call, then puts the vectors back in each
   document's order.
4. It writes each document as `ingest` does.

The loader uses it when a batch flag is on. The thread count stays the app default
(`cpu_count - 1` = 3).

| Batch size | embed (s) | texts/s (embed) | encode calls | batch fill (%) | padding waste (%) | same_chunks |
|---:|---:|---:|---:|---:|---:|---|
| per document (back-to-back baseline path) | 181.0 | 5.12 | 200 | 7.2 (of 64) | ≈ 36 (estimate) | reference |
| **16** | **113.2** | **8.18** | 60 | 96.5 | 4.2 | PASS: rows exact; 4,077 / 4,911 bit-identical, min cos 0.9999999, max \|d\| 7.5e-8 |
| 32 | 119.6 | 7.75 | 32 | 90.4 | 7.0 | PASS, same bounds |
| 64 | 132.8 | 6.97 | 16 | 90.4 | 14.9 | PASS, same bounds |

![batch sweep](../figures/p13_batch_sweep.png)

**Batch 16 wins: embed is 1.60× faster.** Why this does better than P2's 1.11×:
- **The waste here was padding.** Per-document calls padded 4–5 chunks of very different
  lengths (60–298 tokens) to the longest, about 36 % of the encoded tokens. In P2 almost every
  piece was a full 400-token window, so there was little padding to remove.
- **Larger batches lose.** Their batches span a wider range of lengths (padding 4 → 15 %), and
  attention cost grows with the square of the padded length.
- **Process CPU dropped from 600 to 343 s.** Much less of the arithmetic is spent on padding.

The vectors are not bit-identical: a different batch shape changes the float summation order
(P2_search.md section 5). They are within cosine 0.9999999, and every stored chunk row is
exact. As the brief allows, this is gated with same_vectors' cosine; no tolerance mode for any
other check is involved.

## 5. B4: grouped writes (`T5_INGEST_BULKWRITE=1`)

| Mode | write (s) | status + commits (s) | commits | same_chunks |
|---|---:|---:|---:|---|
| per document (back-to-back baseline path) | 5.6 | 11.2 | 201 | reference |
| commit: the same `replace_chunks`, one commit per group | 4.7 | 5.7 | 5 | PASS, exact, vectors bit-identical |
| **copy**: one DELETE, COPY into a temp staging table, one INSERT … SELECT, one commit per group | **2.5** | 5.2 | 5 | PASS, exact, vectors bit-identical |

**Copy wins** and is the default under the flag. `replace_chunks_copy` keeps `replace_chunks`'
vector reuse by `text_sha256` and the same columns. The staging table is
`CREATE TEMP TABLE … (LIKE document_chunks INCLUDING DEFAULTS) ON COMMIT DROP`: no schema
change. If a group write fails, the group is rolled back and its documents go through `ingest`
one by one.

## 6. All flags together, and the Amdahl estimate

| Run (back to back) | wall (s) | PDFs/s | chunks/s | extract (s) | chunk (s) | embed (s) | write (s) | status + commits (s) | encode calls | texts/call | commits | process CPU (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline path | 229.3 | 0.872 | 4.04 | 15.5 | 12.7 | 181.0 | 5.6 | 11.2 | 200 | 4.63 | 201 | 600 | 1,128 |
| **all three flags** | **136.8** | **1.462** | **6.77** | 10.3 | 3.7 | 113.2 | 2.5 | 4.6 | 60 | 15.43 | 5 | **338** | 1,194 |
| speed-up | **1.68×** | | | 1.50× | 3.43× | 1.60× | 2.24× | 2.43× | | | | −44 % CPU | +6 % |

![stages per run](../figures/p13_stages.png)

The full stage table for every run, including the earlier, more loaded baseline-path runs, is
in `data/p13_smoke_tables.md`.

**Amdahl** (shares of the back-to-back baseline path): embed 78.9 % at 1.60×, chunk 5.5 % at
3.43×, write + status 7.3 % at 2.37×, extract 6.8 % unchanged, the rest 1.4 %. That gives
S = 1 / (0.068 + 0.789/1.60 + 0.055/3.43 + 0.073/2.37 + 0.014) = **1.61×**. The smoke measured
**1.68×**: extract also took 10 s instead of 15 s in the grouped runs. The extract code is
unchanged; extracting a group's documents back to back, without the encoder's threads in
between, is the plausible cause. It is an observation, not a claimed gain.

**Against the ≥ 3× estimate: not met, about 1.7×, as estimated before building (1.4–1.6×).**
- **Embedding is 79–81 % of the run,** and B2 removes only the padding (about 36 % of the
  tokens) and some per-call overhead. The arithmetic on real tokens is unchanged on the same
  CPU, the same model and 3 threads.
- **Reaching 3× overall** would need embedding about 4× faster, for example a smaller or
  quantised encoder or a GPU. That changes vectors and costs beyond a speed-up, and it is out
  of scope.
- **The non-embedding stages** (extract, chunk, write, about 20 %) cannot carry 3× on their own.

## 7. Unit tests

`backend/tests/unit/test_ingest_batch.py`, 8 tests:
- the linear chunker gives the same chunks while tokenising less than half the text, and stays
  linear at 4× length;
- `ingest_many` stores the same document and chunk rows as `ingest` (batch, bulk, both), with
  one commit per group;
- a bad document fails alone in a group;
- group embedding puts every vector back in document order.

Full unit suite (Rule A, dead DATABASE_URL): **1,720 passed**, the same 5 known failures, none
in ingestion.

## 8. Idle-profile step g and the after-run

Step g now takes the `--env` flags and runs:
- **`g_ingest`** (the baseline's step name) and **`g_ingest_r2`**: 200 PDFs on a fresh clone
  each. r2's clone is kept for the check.
- **`g_same_chunks`**: r2's documents, chunks and vectors against the reference. Bit-identical
  vectors are required unless `T5_INGEST_BATCH=1`.

`run_ingest.py` records:
- the stage split (extract, chunk, embed, write, status + commits) from its span file;
- PDFs/s, chunks/s, encode calls, texts per call, batch fill and padding;
- commits, process CPU and peak RSS.

The step sampler gives the machine's CPU. **Core-seconds = step wall × mean system CPU % × 4
logical threads**; that is the machine's total, background included. Dry-tested:
`--dry-run --steps g` runs the 3 steps.

```
cd /c/BrandBridgeAI2/BrandBridge_AI && T5ENV=/c/bb_t5_runtimes/t5env.sh bash hpc/t5/baseline/run_baseline.sh --tag after_ingest --cpu-max 20 --steps g --env "T5_INGEST_LINEAR_CHUNK=1 T5_INGEST_BATCH=1 T5_INGEST_BULKWRITE=1"
```

The batch size defaults to 16 and the write mode to copy. Expected: about **9 minutes**
(8–12 with idle-gate waits):
- pre-flight: about 1 minute;
- 2 ingests of about 2.3 minutes each (smoke 137 s; idle should be lower), plus clone, imports
  and model load of about 1 minute each;
- same_chunks: about 30 s.

## 9. Results rows and files

`results.csv` gets 124 rows, flagged `smoke(not idle-gated)`:
- for every run: wall, PDFs/s, chunks/s, commits and process CPU (with peak RSS), each stage,
  encode calls, and batch fill and padding when batching;
- for the chunk benchmark: exact and linear seconds at 1×, 2× and 4×.

Tables: `data/p13_smoke_tables.md`; summary: `data/p13_smoke_summary.json`.

| File | What |
|---|---|
| `backend/app/ai/rag/chunk.py` | `chunk(..., linear=True)`, `LINEAR_MARGIN` |
| `backend/app/services/knowledge.py` | `_prepare` / `_rows` / `_finish` / `_write` (the same `_ingest`), `ingest_many`, `_embed_group` |
| `backend/app/repositories/document_repo.py` | `replace_chunks_copy` |
| `backend/app/ai/embeddings/search_encoder.py` | `passages(..., batch_size=32)` |
| `backend/app/core/config.py` | `t5_ingest_linear_chunk`, `t5_ingest_batch` (+ `_batch_size` 16, `_group` 50), `t5_ingest_bulkwrite` (+ `_write_mode` copy) |
| `backend/scripts/load_product_docs.py` | groups through `ingest_many` when a batch flag is on |
| `backend/tests/unit/test_ingest_batch.py` | 8 tests |
| `hpc/t5/checks/same_chunks.py` | the P13 check |
| `hpc/t5/baseline/run_ingest.py` | stage split, CPU, RSS, commits, batch counters, flags |
| `hpc/t5/baseline/run_baseline.sh` | step g: `g_ingest`, `g_ingest_r2`, `g_same_chunks` |
| `hpc/t5/instrument.py` | spans for `ingest_many`, `_embed_group`, `replace_chunks_copy` |
| `hpc/t5/p13/ingest_smoke.sh`, `gates.sh`, `chunk_bench.py`, `make_p13_report.py` | smokes, benchmark, tables, figures, rows |
