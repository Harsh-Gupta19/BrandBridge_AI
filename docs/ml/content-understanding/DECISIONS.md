# Content understanding — decision log

Every decision of the experiment, in order. Entries are appended, never rewritten; a reversed
decision gets a new entry that names the one it replaces. Protocol changes after the lock also go
into the deviation log of [PROTOCOL.md](PROTOCOL.md) (section 9).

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
