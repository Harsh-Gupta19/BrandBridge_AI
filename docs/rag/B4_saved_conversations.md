# B4: saved Ask conversations

Behind two flags, both default off: `RAG_CONVERSATIONS_ENABLED` (API) and
`VITE_RAG_CONVERSATIONS_ENABLED` (frontend build). Off, nothing is stored and nothing changes.

## What it does
- Table `rag_messages` (migration `0023_rag_messages`, `down_revision = 0022_content_account_index`).
  A thread = the rows with one `conversation_id`; it has no table of its own. Rows belong to a user
  and a role and go with the user (`ON DELETE CASCADE`).
- `POST /knowledge/ask` takes an optional `conversation_id` and returns it. A short follow-up
  (up to 8 words) is searched and answered together with the thread's last two questions, by plain
  text, with no extra model call. A follow-up keeps the thread's campaign / product unless it names
  its own (checked like any request).
- `GET /knowledge/conversations`, `GET /knowledge/conversations/{id}`,
  `DELETE /knowledge/conversations/{id}`: your own threads for the active role. Anything else is a
  plain 404.
- Stored as shown: answer, citations (with `source_kind`) and the B2 label (`disclaimer`).
- Answer cache: the key already holds the question text, the scope and every retrieved chunk, and
  the follow-up text is built before it, so no answer crosses users, roles or threads.
- Real users' text never goes to Gemini: B4 adds no model call and no new route.
- Retention: `python -m scripts.ops.rag_conversations_retention` (dry run by default; `--apply`,
  phrase `delete old conversations`): threads idle for more than 90 days, then the least recent
  beyond 50 per user.

## Deploy (in this order)
1. Backup (pg_dump custom format, session pooler 5432); check with `pg_restore -l`.
2. `alembic upgrade 0023_rag_messages` (from `backend/`; one new table, no data change).
3. Deploy the API image (flags still off). Check `/health/ready`.
4. **Update the nightly job image** (`bb-matching-nightly`) to the same tag.
5. GitHub variable `VITE_RAG_CONVERSATIONS_ENABLED=true`, then re-run the latest SWA workflow.
6. App Service setting `RAG_CONVERSATIONS_ENABLED=true` (one save; the app restarts).
7. Smoke test: as a brand and as a creator, ask, follow up ("And for how long?"), reload the page,
   open the saved thread (label and "AI sample" are as before), delete it; a second account sees
   none of it.

## Rollback
`RAG_CONVERSATIONS_ENABLED=false` on App Service (the endpoints answer 404, `ask` stores nothing).
Saved rows stay. To remove the table: `alembic downgrade 0022_content_account_index` (drops every
saved thread).
