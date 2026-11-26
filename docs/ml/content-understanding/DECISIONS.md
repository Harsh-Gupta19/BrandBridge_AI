# Content understanding — decision log

Every decision of the experiment, in order. Entries are appended, never rewritten; a reversed
decision gets a new entry that names the one it replaces. Protocol changes after the lock also go
into the deviation log of [PROTOCOL.md](PROTOCOL.md) (section 9).

Numbering: D-numbers are assigned in order by Claude; the project owner sends decision text only.
The owner's entries first drafted as D80–D89 are D83–D92 here (owner D80 → D83 … owner D89 → D92).

| Id | Date | Phase | Decision | Reason |
|---|---|---|---|---|
| D01–D65 | 2026-11-26 | 0–2 | _Entries D01–D65 (Phases 0–2) to be pasted by the project owner._ | |
| D66 | 2026-11-26 | 3 | Trial budget: at most 20 trials per approach-variant × dimension (B-probe, B-kNN, B-MLP, B+ heads each count separately); the same rule for every approach; every trial is logged in `runs_index.parquet`, failed ones included. | Each dimension is a separate model; equal budgets keep the comparison fair. |
| D67 | 2026-11-26 | 3 | Every approach reads `model_input_256` from preprocess_v2; the language heads read `language_input` (cleaned body only). | Same input for all approaches; input length is a Phase 6 ablation. |
| D68 | 2026-11-26 | 3 | Early stopping uses a 10% creator-held-out slice of train (stable hash of the pseudonymised creator id), never validation; the same slice is used for model C. | Validation stays for tuning and selection only. |
| D69 | 2026-11-26 | 3 | Tags and formats are trained positives-only on posts that have at least one tag (format); other labels on the same post are weak negatives whose weight is tuned in {0.1, 0.3, 1.0} inside the trial budget. | Positives-only rule of the plan; the weight is a hyper-parameter, not a fixed guess. |
| D70 | 2026-11-26 | 3 | Production reference (Output01/02/03, "production today (possible overlap)") runs on Colab from bundles copied unchanged to the private Drive folder, through a path wrapper; it never blocks the other baselines. Ids are already v1.1-draft ids, so no label mapping is needed. | Output02/03 need their own pinned Python environments; keeps local disk free. |
| D71 | 2026-11-26 | 3 | Frozen e5 vectors: the staged pinned encoder folder is copied to the private Drive and its hashes verified there; encoding calls the sentence-transformers model directly with `max_seq_length=256`, inputs that already start with `query: ` are never prefixed again, and no 400-token chunking is used. | Exact production encoder files; avoids the search encoder's prefix and chunking behaviour. |
| D72 | 2026-11-26 | 3 | Git holds per-run `config.yaml` + `metrics.json` under `experiments/2026-11-26_content-understanding/results/` and the leaderboard under `docs/ml/content-understanding/`; predictions, vectors and models stay on Drive / local (git-ignored). | Results are reviewable in git; data and models stay private. |
| D73 | 2026-11-26 | 3 | Format macro-F1 is reported as a secondary metric (primary stays micro-F1 on posts with a format). | Requested; shows rare-format behaviour. |
| D74 | 2026-11-26 | 3 | For tags and formats, a label absent from a labelled post counts as a negative when scoring, so precision (and F1) is a lower bound; recall@k is reported beside it. | Positives-only labels are not confirmed complete; stated in every report. |
| D75 | 2026-11-26 | 3 | Headline macro-F1 uses measurable labels only, from `support_policy_v1.json` (computed by the dataset card's verified rebuild, so the test file is never opened); low-support labels are reported separately per label. | Protocol support policy. |
| D76 | 2026-11-26 | 3 | Large artifacts (vectors, models, predictions beyond the local working set) live on Drive / Colab; local work stops and reports if free disk drops below 3 GB. | 6.8 GB free on the local disk. |
| D77 | 2026-11-26 | 3 | The 9 empty, gated posts whose preprocess_v2 input is exactly `query:` are embedded as they are; the embedding guard accepts `query:` as well as `query: …` (preprocess_v2 stays frozen). | Whitespace collapse in the frozen preprocess; the prefix is present, nothing is double-prefixed. |
| D78 | 2026-11-26 | 3 | The Phase 3 background job loaded its code at commit `3cbb573`; runs started after later commits record those later SHAs, but execute the code loaded at the start. The leaderboard recomputes every metric from the stored predictions with the current metrics code, so the reported numbers do not depend on it. | Long background job; later commits only added the no-prediction rule (single-label all-zero scores = miss), the leaderboard and the production reference. |
| D79 | 2026-11-26 | 3 | Production reference maps production's final decisions onto our labels: Output01 top-3 category scores, its subcategory, listed tags / formats (threshold: listed), intent; Output02's final commercial decision (rules first) wins the argmax over its class probabilities; Output03's language group. Gated / failed outputs and labels outside our head classes (e.g. intent `unclear`) are "no prediction" and count as misses. | Score what production actually decides, on the same posts and metrics. |
| D80 | 2026-11-26 | 4 | Model C LoRA (C1) targets attention q, k, v, o: modules `query`, `key`, `value` and `attention.output.dense` of the BERT encoder (not the feed-forward `output.dense`); alpha = 2 × rank, dropout 0.1; recorded in each run's config. | Approved scope; names verified on the pinned architecture. |
| D81 | 2026-11-26 | 4 | Model C grids: C1 = rank {8, 16} × LoRA lr {1e-4, 2e-4, 4e-4} × weak-negative {0.1, 0.3}; C2 = encoder lr {1e-5, 2e-5, 4e-5} × head lr {5e-4, 1e-3} × weak-negative {0.1, 0.3}; then 4 variants on each best (focal BCE, asymmetric BCE, uncertainty weighting, weak-negative 1.0): 16 ≤ 20 per variant. C3 ≤ 6. Seeds, learning curve and multi- vs single-task are extras outside the budget, logged as C-seed / C-lc / C-stl. | Budget per variant (approved). |
| D82 | 2026-11-26 | 4 | Model C training details: subcategory trained over the gold category's children only (label smoothing over those children), inference p(cat)·p(sub\|cat); early stopping on the mean primary metric across heads on the 10% creator holdout (tags / format thresholds tuned on the holdout for stopping only); validation scored once at the best epoch with Phase 3 metrics and cross-fitted thresholds; hashtag dropout deterministic per (seed, epoch, post, tag), re-rendered with the frozen preprocess code; checkpoints every epoch (atomic), resume from the last complete epoch; the pinned base weights' hash is re-checked at export. | Approved design; resume-safe and leakage-free. |
| D83 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D80: text to be pasted._ | |
| D84 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D81: text to be pasted._ | |
| D85 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D82: text to be pasted._ | |
| D86 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D83: text to be pasted._ | |
| D87 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D84: text to be pasted._ | |
| D88 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D85: text to be pasted._ | |
| D89 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D86: text to be pasted._ | |
| D90 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D87: text to be pasted._ | |
| D91 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D88: text to be pasted._ | |
| D92 | 2026-11-26 | 4 | _Project owner's entry, originally numbered D89: text to be pasted._ | |
| D93 | 2026-11-26 | 3 | Docker Desktop is quit while Phase 3 runs locally; `bb-local-db` was stopped cleanly first (shutdown checkpoint) and stays down until the project owner says otherwise. | 8 GB RAM: Docker's VM drove swap, and swap shrank free disk towards the 3 GB stop (D76). |
| D94 | 2026-11-26 | 3 | Locally, B+ kNN and B+ MLP finish; approach A is not run on the local machine. The background job's parent shell was stopped so A could not start; B+ MLP is started separately from a clean commit after B+ kNN ends. | A needs about 2.6 GB of RAM for hours; the local machine cannot hold it without swapping the disk full. |
| D95 | 2026-11-26 | 3 | Approach A runs on a Colab CPU High-RAM runtime through `03_run_A.ipynb`, writing to its own Drive folder `runs_p3_A/` with its own `runs_index.parquet`; it is merged into the local Phase 3 index afterwards (`runs.merge_runs`); resume-safe, finished trials are skipped. | Moves the memory-heavy approach off the local machine without changing it. |
| D96 | 2026-11-26 | 3 | A's parallelism: joblib (loky, `n_jobs=-1`) across a dimension's single-label trials and across the one-vs-rest labels of tags / format; every fit runs with one BLAS thread, so results equal a serial run exactly (unit-tested); every pending trial's `config.yaml` is written before any training; only the main process writes run folders and the index. | Faster on many cores with results identical to scikit-learn serial. |
| D97 | 2026-11-26 | 3 | Caches in `~/Library/Caches` are cleared only if free disk falls below 3 GB again after Docker is quit, and only after the list has been shown to the project owner. | Disk recovered to 6.6 GB once Docker was quit. |
| D98 | 2026-11-26 | 3 | A on Colab: the train / validation matrices are sliced once per dimension and shared by its trials; the number of parallel workers is set from free RAM and each fit's estimated memory (lbfgs keeps about 24 copies of the coefficient matrix: about 7.6 GB per subcategory fit; liblinear keeps its own copy of the rows), with 6 GB in reserve. Each fit is still single-threaded, so results equal a serial run. | The first Colab run crashed the kernel (out of memory) with 8 workers and per-trial copies. |
| D99 | 2026-11-26 | 3 | A's memory estimate is corrected after a second out-of-memory stop on a 54.8 GB High-RAM runtime: a subcategory fit needs about 9.5 GB (L-BFGS-B work array ≈ 28 × 37M coefficients, plus lbfgs' float64 copy of the training rows), with 8 GB in reserve, so about 3 workers. Subcategory is run on its own with `N_JOBS = 3`; the other dimensions keep up to 8 workers. Colab's image moved from Python 3.12 to 3.13 between sessions; each run's `env.json` records the version used. | 5 workers × ~9.5 GB exceeded RAM. |

## Viva questions

Questions to prepare for the viva, with where the answer lives.

| Id | Question | Where the answer is |
|---|---|---|
| Q01 | _Text to be pasted by the project owner._ | |
