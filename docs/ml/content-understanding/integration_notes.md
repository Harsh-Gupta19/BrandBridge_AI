# Content understanding: integration notes

Notes for bringing the selected systems (selection record v1, bundles v1) into the application.
Nothing here is done yet: registration, worker wiring and activation wait for the team review (D161).

## Known issues inherited from main

These tests fail on pure `main` as well, so they are not caused by merging main into
`feature/content-understanding` (merge commit `8117d06`, main at `9ec2b6d`). Run on this Mac with
Python 3.12.16 and the repository's `.env`.

| Test | Error (short) | Fails on pure main |
|---|---|---|
| `tests/unit/test_worker_job.py::test_a_failed_download_fails_the_run_and_never_starts_the_worker` | the job log shows `('queue_count', 'error')` and stops, where the test expects `queue_count ok` → `download error` → `job error` | yes: `e59f042` and `9ec2b6d` |
| `tests/unit/test_knowledge_answer.py::test_interactive_model_uses_the_rag_timeout_and_no_retries` | `interactive_chat_model()` returns `None` where the test expects the patched model | yes: `9ec2b6d` (RAG run 3) |
| `tests/unit/test_rag_warm_up.py::test_chat_client_is_built_once_with_the_interactive_deadline` | no chat client is built (`len(fake_chat) == 0`, expected 1) | yes: `9ec2b6d` (RAG run 3) |
| `tests/unit/test_rag_warm_up.py::test_warm_up_builds_the_chat_client_only_when_the_llm_is_on` | same as above | yes: `9ec2b6d` (RAG run 3) |

The worker test reaches the queue-count stage first, which needs a reachable database; the three
RAG tests read the local LLM settings. All four look environment-dependent rather than wrong, but
that is for their owners to confirm.

## Integration checklist

Agreed items, in no particular order:

How switching between old and new model versions works (and the gaps): [switching_model_versions.md](switching_model_versions.md) (proposal).

- [ ] **Composite `output01` bundle.** Register `bundles_v1/output01` (A category + C1 6965d8b6:
  subcategory, subject tags, editorial format, intent) as ONE model version for OUTPUT01; the
  `commercial_intent` and `language` bundles as their own versions (D188).
- [ ] **LoRA merged into the base weights if production lacks `peft`.** The C1 bundle stores a
  LoRA adapter; if the worker image does not install `peft`, merge the adapter into the pinned e5
  weights at export and re-check the reproduction (labels and abstain must stay 100%).
- [ ] **Commercial band / `sponsored_candidate` mapping.** Map the four commercial-intent labels
  and their calibrated confidence onto the application's commercial band and `sponsored_candidate`
  fields; decided_by RULE (disclosure rule) is kept as evidence.
- [ ] **Schema version bump.** The prediction payload gains `decided_by`, `component`, abstain
  and calibrated confidence: bump the output schema version and keep readers backward compatible.
- [ ] **Python 3.12 parity.** The bundles were exported on Colab (Python 3.13, scikit-learn 1.6.1)
  and reproduce on Python 3.12.16 (scikit-learn 1.9.1) via plain arrays (D187); re-run the
  reproduction check on the worker image's Python and libraries.
- [ ] **Full re-score.** Re-score every post with the new bundles (not only new posts), so profiles
  and matching read one model generation.
- [ ] **Migration 0024 handling for local DBs.** Our view migration is now
  `0024_caption_prose_groups` (after main's `0022_content_account_index` and `0023_rag_messages`;
  earlier names `0019_caption_prose_groups` and `0022_caption_prose_groups`). A local DB stamped with
  an old name: `alembic downgrade` to the revision before it with the old code first (the view is
  the migration's only object), then `alembic upgrade head` on this code. Supabase never had our
  view; it gets 0024 with the integration PR.
- [ ] **Re-check matching thresholds.** Matching v3.1 reads content labels and profiles; after the
  re-score, re-check its thresholds and gates (eligibility, content fit) on the new distributions.
- [ ] **Activation coordinated with matching.** Switch the new model versions on together with
  matching's re-check, so matching never mixes old and new labels.
- [ ] **Activate / retire command for the content tasks.** Only `match_ranker` has one
  (`scripts/match_ranker.py`). Add the same for `output01_caption`, `output02_commercial_intent`
  and `output03_language`: the three switched in one transaction, each write confirmed by a person
  typing the phrase ([switching_model_versions.md](switching_model_versions.md) §1, §5).
- [ ] **Migration widening `ck_model_task` for the embedding step.** The separate base-e5 post
  embedding step (pinned `fd1525a9`, query role, 128 tokens) needs its own `model_versions` row, so
  `task` needs a new value (e.g. `content_embedding`): a migration with a working downgrade,
  tested up → down → up (§2).
- [ ] **Two worker passes per generation.** The staged runtime is one per output type (set by
  environment), so scoring old and new generations means two worker runs with different staged
  bundles; plan both before the switch so a rollback needs no re-scoring (§3, §4).

## Proposal: result JSON, old runtimes vs bundles v1 (2026-11-28)

Read-only diff of what the old runtimes store (`app/services/content_worker.py` `map_output01` /
commercial / language mappers) and what `bundles/predict.py` produces (`Pipeline.run` →
`decide_one`; `predict()` for one caption with its trace). "Readers" = code that reads the field
today; a field nobody reads can change freely.

### Output01 (row `output_type = OUTPUT01`)

| Field | Old | New (bundle) | Type | Readers today |
|---|---|---|---|---|
| `label` (category id) | yes | yes: A, `final.category.label` | str | summary (`category_shares`, `content_areas`) → matching `category_share`, clusters (one per area); screens (B17 topics); review export |
| `label_score` | yes, uncalibrated | yes, **calibrated** `confidence` | float | summary/clusters (`confidence`, cluster `mean_confidence`, exemplar order); review queue (low-score sort); review export |
| `sublabel` (subcategory id) | yes | yes: C1 | str | summary `subcategory_shares`; clusters (top subcategory); screens; storage validator; review export |
| `status` GATED + label `unclear` | yes | yes (`gate_unclear` → `unclear`, decided_by RULE) | str | summary, screens |
| `decided_by` | MODEL only | MODEL / RULE (gate) | str | none for OUTPUT01 |
| `result.category_top3` | yes | from raw scores (`top3_raw`) | [{id, score}] | none |
| `result.subcategory_score` | yes | yes (C1 calibrated confidence) | float | none |
| `result.subject_tags` | yes | yes, D141 thresholds | [{id, score}] | summary `top_subject_tags`; clusters `top_tag_ids`; storage validator; review export |
| `result.editorial_formats` | yes (max 2) | yes (max 2, `MAX_LABELS`) | [{id, score}] | storage validator; review export (summary ignores it) |
| `result.intent` | yes | yes: C1 | {id, score} | summary `intent_shares` → matching `intent_fit`; storage validator; review export |
| `result.head_execution_status` | yes | — | {head: status} | none |
| `result.truncated`, `original_token_count` | yes (128 tokens) | `tokens` (256) | bool, int | none |
| `result.review_flags` | yes (score < 0.5) | — (replaced by abstain) | [str] | none |
| abstain per dimension | — | **new** (category, subcategory, intent) | bool | none |
| `component` per dimension | — | **new** (A / C1) | str | none |
| calibration (temperature, τ) | — | **new** (in the bundle; per post only in the trace) | float | none |

### Commercial intent (row `output_type = COMMERCIAL_INTENT`)

| Field | Old | New (bundle) | Type | Readers today |
|---|---|---|---|---|
| `label` | yes | yes: A + `C1_disclosure` | str (4 ids) | summary `commercial_shares` |
| `label_score` | yes | yes, calibrated | float | none |
| `decided_by`, `rule_name` | RULE / MODEL / GATE_DEFAULT | MODEL / RULE (rule name from the rule set) | str | screens: B17 "rule" badge (RULE, MODEL_RULE) |
| `dependency_prediction_id` | **required** (Output01 row whose vector was used) | the composite OUTPUT01 row of the same post (A uses TF-IDF, not the Output01 vector; the check stays) | uuid | DB check `ck_item_pred_dependency` (unchanged) |
| `result.sponsored_candidate` | yes | **missing**: map from label | SPONSORED / ORGANIC / UNKNOWN | summary `sponsored_share` → screens |
| `result.confidence_band` | yes | missing: derive from calibrated confidence | high / medium / low | none |
| `result.needs_review` | yes | abstain is the nearest field | bool | none |
| `result.probabilities` | yes (4) | after-rules probabilities (**kept**) | {4 ids: p} | none |
| abstain | — | new | bool | none |

### Language (row `output_type = LANGUAGE`)

| Field | Old | New (bundle) | Type | Readers today |
|---|---|---|---|---|
| `label` (language group) | yes | yes (same 5 ids) | str | summary `language_shares` |
| `sublabel` (script) | yes: Latin / Devanagari / Mixed / Other Indic / None | **missing** (the rule computes shares but emits no script label) | str | `ItemSignals.script` (not used by the summary) |
| `decided_by`, `rule_name` | RULE / MODEL | MODEL / RULE (`L_other_indic`) | str | none for LANGUAGE |
| `result.iso_codes` | yes | **missing** (to be ported; **kept** in the schema) | [str] | none |
| `result.label_source` | yes | = decided_by | str | none |
| `result.script_shares` | yes | partly: devanagari / latin / other_indic (three groups, `experiments/data.py`); **kept** in the schema | {script: share} | none |
| `result.review_reason` | yes | — | str | none |

### Can the new bundle give ISO codes and script shares like Output03?

| Output03 field | How Output03 makes it | New bundle today | Gap |
|---|---|---|---|
| ISO codes for english / hinglish / hindi | fixed map: en; hi + en; hi (`experiments/output_03/.../rules.py`) | group label only | deterministic map, easy to port |
| ISO codes for other Indic | the dominant Indic script → bn, pa, gu, or, ta, te, kn, ml (ur for Arabic, provisional); `und` on a tie | one combined `other_indic` share; no dominant script | per-script counts and the tie rule needed (deterministic) |
| Script label (Latin, Devanagari, Mixed, Other Indic, None) | script shares with Output03's thresholds | shares only | port Output03's threshold rule |
| `script_shares` | per script | 3 groups | per-script counts needed |

All four can be produced by **deterministic code** after the model, without retraining the bundle.

### Subcategory not a child of the predicted category (validation, 16,310 posts)

A predicts the category, C1 the subcategory, independently. C1's top subcategory is from another
category in:

| Slice | Posts | Not a child | % | Of those, C1's parent in A's top 3 |
|---|---|---|---|---|
| All validation posts | 16,310 | 1,012 | 6.2% | 762 |
| Not gated | 16,308 | 1,011 | 6.2% | 761 |
| Not gated, neither abstains | 13,732 | 210 | 1.5% | 175 |
| Not gated, only subcategory abstains | 1,056 | 163 | 15.4% | 118 |
| Not gated, category abstains | 1,520 | 638 | 42.0% | 468 |

Effects today: `subcategory_shares` would count subcategories outside the creator's categories;
a cluster's top subcategory could belong to another area; the B17 screen shows both side by side.
`content_insights` already drops a model subcategory whose prefix differs from a person's fixed
category: the same check is needed for the model's own category.

### Proposed integration items (to agree before any code)

1. **Output schema `output01_bundle_v1`** keeps every field a reader uses (table above) under the
   same name and type, and adds `abstain`, `component`, calibrated scores and the bundle id.
   `probabilities` (commercial), `script_shares` and `iso_codes` (language) are kept even though
   nothing reads them today. Other unread old fields (`head_execution_status`, `review_flags`,
   `category_top3`…) are dropped or filled from the trace.
2. **Abstain.** Decide how an abstained category / subcategory / intent is stored (label kept with
   `abstain: true` and left out of the summary, or label NULL) and what the summary counts.
3. **Category–subcategory consistency.** Choose one rule, decided on validation only: drop the
   subcategory (NULL) when its parent differs from the category, or take C1's best subcategory
   inside A's category. Store which applied.
4. **Commercial.** Derive `sponsored_candidate` from the label (`brand_sponsored` → SPONSORED;
   `organic` → ORGANIC; mapping of `affiliate_marketplace` / `self_promotion` to agree) and
   `confidence_band` from the calibrated confidence. `ck_item_pred_dependency` stays unchanged:
   each commercial row points at the composite OUTPUT01 row of the same post (no migration).
5. **Language.** Port Output03's deterministic script label, per-script shares, dominant-script and
   ISO mapping (with `und` and the provisional flags) after the bundle's group decision.
6. **Scores change meaning.** `label_score` becomes calibrated; the review queue's low-score sort
   and the cluster `mean_confidence` change scale. Matching thresholds are re-checked anyway
   (checklist above).

## Proposal: OUTPUT01 = C1 alone (D199, D200; PROPOSED, bundles stay v1 until the team review)

Under S2 the category is the parent of C1's subcategory and its confidence is C1's calibrated
probability of that parent (= C1's own category head: C1 computes p(category) × p(sub | category)).
On validation it matches A (ECE 0.0103 vs 0.0153; error on answered posts at 90 % coverage 2.82 %
vs 2.88 %, not significant), so A is no longer needed for OUTPUT01. A stays in the
`commercial_intent` and `language` bundles.

| Area | Change |
|---|---|
| Bundle manifest | Drop `a_category` (61 MB of the 69 MB bundle) and the `a_export` block; `component_of.category`: A → C1; `calibration.category` = {component C1, derived from subcategory, rule S2, temperature = the subcategory T (0.8394), τ 0.8301}; `record_sha256` → the approved record v1.1; new `bundle_id` (bundles v1.1); `preprocess_v2` kept whole (its hashtag prior table becomes unused in output01) |
| Loader (`bundles/predict.py`, later the production runtime) | No A part for output01; category raw scores = the marginal of C1's subcategory; category decided from the decided subcategory: parent of the calibrated argmax, confidence = the calibrated marginal, abstain below τ; the gate rule (`unclear`) unchanged; the trace shows category as component C1, derived from the subcategory |
| Integration notes (this file) | OUTPUT01 composite = C1 + preprocess; category `decided_by` MODEL, component C1; `label_score` = the calibrated marginal; `result.subcategory_score` unchanged; the item "Composite `output01` bundle" above then reads C1 only |
| Reproduction check (`bundles/check.py`) | A new category reference: today's is A's stored scores, the new one is derived from C1's stored subcategory scores with the S2 rule; the other six dimensions keep their references; the 100 % labels / abstain bar stays |
