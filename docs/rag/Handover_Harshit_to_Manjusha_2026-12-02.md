# Handover report: Harshit → Manjusha (2 Dec 2026)

Reply to `Handover_Manjusha_to_Harshit_2026-11-30.md`. No secrets are in this file; settings are listed by name only.

## 1. Where things stand

| Item | State |
|---|---|
| main | `e3da473` (B3, B4, open-campaign fix, two frontend CI fixes, B5 findings, `other_brands` fix all merged) |
| Production DB | alembic **`0023_rag_messages`** (one head) |
| API (`brandbridgeai-api`) | `brandbridge-api:2026-12-02-e3da473`, healthy, 0 5xx |
| Nightly job `bb-matching-nightly` | Same image `2026-12-02-e3da473`. Command, cron `30 21 * * *` and secret `database-url` unchanged, state Succeeded. First run on this image: 03:00 IST |
| Worker `bb-content-job` | Unchanged (`2026-11-29-de8cbc9`) |
| Frontend (SWA) | Built from main with the B4 and open-campaign changes |
| Flags on in Azure | `RAG_SAMPLE_GUIDELINES_ENABLED=true`, `RAG_CONVERSATIONS_ENABLED=true`, `LLM_FALLBACK2_*` set. GitHub variables `VITE_RAG_SAMPLE_GUIDELINES_ENABLED` and `VITE_RAG_CONVERSATIONS_ENABLED` set to true |
| Rollback target | `2026-11-30-c138c4e`, never older |

## 2. What was done

### B3: AI sample guidelines (done, live)
- New backup, dry run, then `scripts.guidelines_ai.load --apply`; post-load checks run.
- Flags turned on in the handover's order (GitHub variable, SWA re-run, then App Service in one save with `LLM_FALLBACK2_*`).
- Smoke test passed.

### B4: saved Ask conversations (done, live)
- Migration `0023_rag_messages` (one table, user FK with ON DELETE CASCADE, two indexes). Applied to production after a backup.
- Backend: list / history / delete own threads (`GET /knowledge/conversations`, `GET/DELETE /knowledge/conversations/{id}`), `conversation_id` on ask, follow-ups of 8 words or fewer carry the last 2 questions, B2 label and `source_kind` stored with answers, no cache sharing across users or threads. Everything behind `RAG_CONVERSATIONS_ENABLED` (default off).
- Retention: `backend/scripts/ops/rag_conversations_retention.py` (90 days, 50-thread cap). Dry run by default; `--apply` needs the typed phrase "delete old conversations".
- Frontend: conversation history UI behind `VITE_RAG_CONVERSATIONS_ENABLED`.
- Postgres integration tests added. Deploy steps and rollback: `docs/rag/B4_saved_conversations.md`.

### Extra fix: any creator can ask about a published campaign's product sheet
Requested by me after local testing: the "Ask about their rules" button was disabled for creators who had not applied.
- New `OPEN_CAMPAIGNS` access path: published, discoverable campaign + discoverable brand + product. It opens **only the shared product sheet**, and only when the creator names the campaign. Linked campaigns (proposals, collaborations, match PASS) work as before.
- Open campaigns are listed (`link="open"`, askable) in the campaigns list.
- Notes: `docs/rag/open_product_questions.md`.

### Frontend CI fixes (after the B4 merge)
1. A missing i18n key (`creatorKnowledge.home.why.open`) broke the build. Added it.
2. Lint failed on `react-refresh/only-export-components` (`--max-warnings 0`), which also skipped the build. Moved `isSample` into `flags.ts`.

### B5: streaming (spike done, **not built**, by decision)
- Spike script `backend/scripts/rag_streaming_spike.py`; findings in `docs/rag/B5_streaming_findings.md`.
- Groq returns a json_schema response as a single chunk, so streaming it gives nothing. Plain text does stream. Model calls already take 0.5–1.2 s.
- Decision: close B5 and not build `/knowledge/ask/stream`.

### `other_brands` router bug (done, live)
- Cause: an ungrouped regex alternation in `app/ai/rag/router.py`, so bare "other brands" or "competitor" matched.
- Fix: grouped `_OTHER_CO`. "Can I mention other brands?" now searches the documents; "How does this compare with other brands?" is still refused.
- Tests added in `tests/unit/test_rag_router_run3.py`.

## 3. Things to know
- Always deploy with `PATH="/usr/bin:$PATH" pwsh -NoProfile -File scripts/deploy_api.ps1` on my Mac (the x86 git gave "Bad CPU type").
- Update the nightly job image after every API deploy. I ran the `az containerapp job update` myself each time.
- The backend settings read the **repo-root `.env`**, not `backend/.env`.
- `.env` has `LLM_FALLBACK2_MODEL` and `LLM_FALLBACK2_*` twice. Harmless, but worth cleaning.
- Ask uses only the first Groq model today. `LLM_FALLBACK2_*` (gpt-oss-120b) is configured but not used by Ask.
- `tsc --noEmit -p .` is a no-op here. Use `npm run build`, `npx tsc -b` and `npx eslint . --max-warnings 0`.
- Local `.env` flags leak into unit tests, so tests pin flags explicitly.

## 4. Still open
**Optional engineering**
1. Check `infra/deployment/nightly_matching_job.ps1` (the two bugs in your note; likely fixed by #77).
2. Wire gpt-oss-120b into the Ask path (second chance after a Groq 429, before quoted passages).
3. B6 judge run (`python -m scripts.rag_judge --db rag-work --results f6_test_full_run3.jsonl --tokens-per-minute 7000`). Needs the `rag_eval` data from your machine.
4. Next-cycle matching ideas (719 creators with no live tops).

**Housekeeping**
- Check the first nightly run on the new image (after 03:00 IST on 3 Dec).
- Delete the conversation threads created in smoke testing.
- Rotate the Groq and Gemini keys and the Supabase database password (they appeared in a shared chat).
- Your side: worktrees `C:\BrandBridgeAI\ops-main` and `status-check`, container `bb-guidelines-local`, and `Keys.txt` into a password manager.
- Consider making the CI frontend check required on `main`.
