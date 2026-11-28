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
- [ ] **Migration 0022 handling for local DBs.** Our view migration is now
  `0022_caption_prose_groups` (after main's `0021_image_url_text`). A local DB that applied the old
  `0019_caption_prose_groups`: `alembic downgrade 0018_matching_inputs` with the old code first, then
  `alembic upgrade head`. Supabase never had the old 0019; it gets 0022 with the integration PR.
- [ ] **Re-check matching thresholds.** Matching v3.1 reads content labels and profiles; after the
  re-score, re-check its thresholds and gates (eligibility, content fit) on the new distributions.
- [ ] **Activation coordinated with matching.** Switch the new model versions on together with
  matching's re-check, so matching never mixes old and new labels.
