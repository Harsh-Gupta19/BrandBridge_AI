# Testing guide: everything built since the main pull of 16 Nov 2026

A tester's walk through every module, in a simple order: start things, sign in, click, then
check the database. Each section says **where** (page, request or SQL), **who** (which test
account), **what to do** and **what you should see**. SQL runs in DBeaver or `psql`.

---

## 0. Start here

### 0.1 Three databases on this machine

| Name | DBeaver connection | What it is |
|---|---|---|
| Local copy | host `localhost`, port `5432`, db `brandbridge`, user `brandbridge`, password `brandbridge` | The app's database (same schema as Supabase). The API on port 8001 uses it. Migration 0015 |
| Work DB | host `127.0.0.1`, port `5436`, db `brandbridge`, user `postgres`, password = `WORK_POSTGRES_PASSWORD` in the root `.env` | Writable copy of the frozen research data (v2) with all vectors, scores and experiment rows. Migration 0015 |
| Freeze v2 | host `127.0.0.1`, port `5435`, db `brandbridge`, user `trainer`, password from `.env.freeze` | Read-only team image (`freeze_v2`); nothing in this guide writes here |
| Freeze v1 | host `127.0.0.1`, port `5433` | Read-only; kept for comparison only |

Start them (Docker Desktop running):

```powershell
docker compose up -d postgres
docker compose --env-file .env -f infra/docker/docker-compose.work.yml up -d
```

### 0.2 Start the servers

Run the API from the ML container (it has the encoder, LangGraph and the chart library):

```powershell
docker compose --profile ml run --rm -p 8001:8001 -e ENABLE_ML_PROBES=true ml uvicorn app.main:app --host 0.0.0.0 --port 8001
cd frontend; npm run dev          # http://localhost:5173 (already pointed at :8001)
```

`GET http://localhost:8001/health` → `{"status":"ok", ...}`.

### 0.3 Test accounts (local copy only, password `Test@12345`)

| Email | Role | Use for |
|---|---|---|
| `aman.thakur@example.com` | Brand (Taj Hotels) | Brand screens; has a PUBLISHED campaign with a vector and stored scores |
| `lax.brandtest@example.com` | Brand (lax.brandtest) | "Not your campaign" checks |
| `kabita@example.com` | Creator (Kabita Singh) | Creator screens and the feed |
| `laxmisoroutc5n@example.com` | Brand + Creator | Dual-role checks |

To give another seeded account a password (local copy only):
`cd backend; .venv\Scripts\python ..\local_test\set_local_password.py <email> Test@12345`

### 0.4 Automated tests

```powershell
# backend on the host (one blocked plugin, hence the flag; LangGraph tests skip here)
cd backend; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD=1; .venv\Scripts\python -m pytest -q
# backend in the ML container (everything, including LangGraph and Parquet tests)
docker compose --profile ml run --rm --no-deps -w /work/backend ml sh -c "pip install -q pytest; python -m pytest -q"
# frontend
cd frontend; npm run lint; npm run build
```

Expected: container suite all green (578 passed on 16 Nov); frontend lint and build pass. Four
frontend test files (`authSession`, `brandSetupFlow`, `socialConnect`, `authPages`) fail on this
machine before and after this work (`localStorage` is undefined in that test environment).

### 0.5 Free LLM key (optional)

Everything works without a key: explanations and drafts come from templates and say so on
screen. To see real text, create a free key at console.groq.com (no card), open the root
`.env`, and set `LLM_API_KEY=gsk_...`. The provider, URL and model are already set. Restart
the API. The ML container needs `pip install langchain-openai` once, or a rebuild.

---

## 1. Shared vocabulary

**Where:** creator setup. **Who:** `kabita@example.com`.

1. Creator Portal → setup → **What you create**: the category chips are the 20 shared ones
   (music, dance, comedy, film, fitness, yoga, nutrition, kids, food, tech, lifestyle, beauty,
   fashion, travel, education, parenting, gaming, auto, finance, art). No "health".
2. **Values**: the one-tap exclusions are the 14 canonical tags. Type `alcohol` in lower case
   and save.

```sql
-- stored as the canonical spelling
SELECT excluded_categories FROM creator_preferences pr
JOIN creator_profiles p ON p.id = pr.creator_id JOIN users u ON u.id = p.user_id
WHERE u.email = 'kabita@example.com';
-- every stored category is one of the 20; every exclusion one of the 14
SELECT t, count(*) FROM creator_profiles, jsonb_array_elements_text(categories::jsonb) t GROUP BY t ORDER BY 2 DESC;
```

The rules: `pytest tests/unit/test_eligibility_rules.py -k "equivalent or sensitive"` shows R3
accepting a carousel rate for an Instagram post brief and R6 blocking an alcohol campaign for
a creator who typed "alcohol".

## 2. Migrations 0014 (main, Global Search) and 0015 (ours)

Main's `0014_search_representations` (merged 16 Nov evening) created `brand_representations`
and `campaign_representations` with the E5 role column. Our work is now `0015` on top of it:
product vectors, discovery's three columns on the shared campaign table, score pinning,
`gender_visible`, `ai_assisted`.

```sql
SELECT version_num FROM alembic_version;      -- 0015_representations_and_labels
SELECT table_name FROM information_schema.tables
WHERE table_name IN ('brand_representations','brand_product_representations','campaign_representations');   -- 3 rows
-- discovery's rows carry role 'query'; Global Search's rows (when its indexer runs) role 'passage'
SELECT embedding_role, count(*) FROM campaign_representations WHERE is_current GROUP BY 1;
SELECT column_name FROM information_schema.columns
WHERE (table_name, column_name) IN (('match_scores','campaign_representation_version'),
  ('creator_profiles','gender_visible'), ('pair_labels','ai_assisted'));               -- 3 rows
```

**Screen:** creator setup → **About you**: the **Show it on my card** switch under Gender,
disabled until a gender is chosen. Save and check `gender_visible` on `creator_profiles`.

## 3. Campaign and product vectors

**Who:** `aman.thakur@example.com`. **Where:** Campaigns → a published campaign.

1. API: `GET /api/v1/campaigns/{id}/representation` → version `multilingual-e5-small/camp-r1`,
   `text_source`, and the exact `source_text` with the brand masked as `[BRAND]`, no money, no
   dates. Unpublished campaign → 404; another brand → 403.
2. Publishing a new campaign (Describe → Check the brief → Publish) writes the vector in the
   same transaction; the first publish after a restart takes about 20 s.

```sql
SELECT c.title, r.representation_version, r.text_source, left(r.source_text, 200)
FROM campaign_representations r JOIN campaigns c ON c.id = r.campaign_id WHERE r.is_current
ORDER BY r.created_at DESC LIMIT 5;
-- exactly one current row per campaign and per product (both 0)
SELECT count(*) - count(DISTINCT campaign_id) FROM campaign_representations WHERE is_current;
SELECT count(*) - count(DISTINCT product_id) FROM brand_product_representations WHERE is_current;
```

Work DB counts after the backfill: 1,648 creator, 1,294 product, 216 campaign vectors.

## 4. Discovery, brand side (E01 to E03 and the campaign page)

**Who:** `aman.thakur@example.com`.

| Step | Where | What you should see |
|---|---|---|
| 1 | **Campaigns** → click a campaign | The campaign page: status, requirements, the brief, buttons **Left out**, **Discover creators**, **Invite with approval** |
| 2 | **Discover creators** → **Find creators** | About 8 s. The strip shows eligible / excluded / review / scored, the profile, `feat-v1 · rules-v1` and both vector versions. Rows show Sr with Sb, Sc and the content similarity, followers and an Eligible or Review badge |
| 3 | **Why** on a row | Scores, brand-side and creator-side components, the review penalty when flagged, the stored features, the evidence rows, the warnings, and the **In plain words** card with the explanation and "N numbers checked" |
| 4 | **Left out** | One tab per rule with counts; each decision with its reason in words |

```sql
-- the stored ranking with its four version strings
SELECT m.final_rank, p.display_name, m.eligibility_status, m.semantic_score, m.structured_score,
       m.brand_side_score, m.creator_side_score, m.reciprocal_score, m.feature_version,
       m.model_version, m.representation_version, m.campaign_representation_version
FROM match_scores m JOIN creator_profiles p ON p.id = m.creator_id
WHERE m.campaign_id = '<campaign id>' AND m.direction = 'BRAND_TO_CREATOR' ORDER BY m.final_rank;
-- every row pins both vectors (expect 0)
SELECT count(*) FROM match_scores WHERE representation_version IS NULL OR campaign_representation_version IS NULL;
-- evidence behind the top 10 and WARNING rows of REVIEW pairs
SELECT m.final_rank, e.kind, e.label, e.value_text, e.value_numeric
FROM match_evidence e JOIN match_scores m ON m.id = e.match_score_id
WHERE m.campaign_id = '<campaign id>' ORDER BY m.final_rank, e.kind;
-- the explanation stored on the row, and its log
SELECT components->'explanation'->>'status', components->'explanation'->>'text'
FROM match_scores WHERE campaign_id = '<campaign id>' AND components ? 'explanation';
SELECT workflow_type, status, error_category, prompt_version, input_tokens, latency_ms, created_at
FROM ai_execution_logs ORDER BY created_at DESC LIMIT 20;
```

Script on the work DB (research data):

```powershell
docker run --rm --network brandbridge-work_default -v "${PWD}:/work" -e PYTHONPATH=/work/backend `
  -e DATABASE_URL=postgresql+psycopg://postgres:<WORK_POSTGRES_PASSWORD>@brandbridge-work:5432/brandbridge `
  -w /work brandbridge_ai-ml:latest python scripts/run_discovery.py --title "Black Friday Sale – Pickles" --generate --show 10
```

## 5. Discovery, creator side (B10 to B16)

**Who:** `kabita@example.com`.

| Step | Where | What you should see |
|---|---|---|
| 1 | **Creator Portal** | B10: completeness bar, the top three opportunities, links to profile, availability and the feed |
| 2 | **See all opportunities** | B11: published / blocked / under gate / shown; one row per campaign with Sr, Sc, similarity and the first reason. **Refresh** recomputes (about 6 s) |
| 3 | Click a campaign | B12: terms, fit from both sides, the reasons, the **In plain words** card, **Ask the brand's guidelines** |
| 4 | Click the brand name | B16: the brand's other campaigns in your feed |
| 5 | **My profile**, **Availability** | B13 and B14 from the stored profile |

```sql
SELECT final_rank, c.title, semantic_score, reciprocal_score, components->'why' AS why
FROM match_scores m JOIN campaigns c ON c.id = m.campaign_id
WHERE m.direction = 'CREATOR_TO_BRAND' AND m.creator_id = '<creator id>' ORDER BY final_rank;
-- the same pair seen from both sides agrees on the semantic score (expect 0 rows)
SELECT a.campaign_id, a.creator_id FROM match_scores a JOIN match_scores b
  ON b.campaign_id = a.campaign_id AND b.creator_id = a.creator_id
WHERE a.direction = 'BRAND_TO_CREATOR' AND b.direction = 'CREATOR_TO_BRAND'
  AND abs(a.semantic_score - b.semantic_score) > 0.001;
```

## 6. Grounded explanations (F9)

Covered by the **In plain words** card on E02 and B12. What to check:

- Without a key the badge says **Template** and the text still quotes only stored numbers.
- **Write it again** regenerates; with a Groq key the badge turns to **AI, checked** when the
  model's numbers all match the stored data, and falls back to Template when they do not.
- API: `GET /api/v1/campaigns/{id}/recommendations/{creatorId}/explanation` and
  `GET /api/v1/creators/me/opportunities/{campaignId}/explanation`.

```sql
SELECT status, error_category, count(*) FROM ai_execution_logs
WHERE workflow_type = 'EXPLANATION' GROUP BY 1, 2;      -- GENERATED vs FALLBACK and why
```

## 7. RAG over brand documents (F11)

**Who:** `aman.thakur@example.com` (brand), then `kabita@example.com` (creator).

1. Brand setup → **Products & guidelines** → upload a PDF with text. In the ML-container API the
   chunks are built on upload; the document shows a sections count. (Host API without the
   encoder: run `docker compose --profile ml run --rm ml python scripts/ingest_documents.py`.)
2. API as the brand: `POST /api/v1/knowledge/query` with
   `{"owner_type":"BRAND","owner_id":"<your brand id from GET /brands/me>","question":"Do I need a disclosure?"}`
   → `status` ANSWER (with a key) or FALLBACK (quoted passages with page numbers). An off-topic
   question → REFUSED with "I can't find this in the uploaded documents".
3. As the creator: B12 → **Ask the brand's guidelines** → B15. Only brands whose campaign is in
   the feed can be asked; another brand's id → 403.

```sql
SELECT d.filename, d.ingest_status, d.page_count, count(c.id) AS chunks
FROM documents d LEFT JOIN document_chunks c ON c.document_id = d.id GROUP BY d.id ORDER BY d.created_at DESC;
SELECT status, error_category, count(*) FROM ai_execution_logs WHERE workflow_type = 'RAG_QUERY' GROUP BY 1, 2;
```

## 8. LangGraph workflow with human approval (F12)

**Who:** `aman.thakur@example.com`. **Where:** E01 → **Invite with approval** (E05).

1. **Run the workflow**: about a minute the first time (it re-runs discovery and writes five
   explanations). Status becomes **Waiting for your approval**; the shortlist shows rank, Sr
   and an explanation per creator; the strip shows the versions and how many guideline
   passages were read.
2. Untick one creator, **Approve and draft**: status **Drafts ready to review**, a draft
   invitation appears under each approved creator. Nothing is sent anywhere.
3. Run again and **Reject**: status **Rejected, nothing drafted**.

```sql
SELECT status, correlation_id AS run_id, latency_ms, created_at FROM ai_execution_logs
WHERE workflow_type = 'MATCH_WORKFLOW' ORDER BY created_at DESC;
SELECT p.display_name, components->'proposal_draft'->>'text' FROM match_scores m
JOIN creator_profiles p ON p.id = m.creator_id WHERE components ? 'proposal_draft';
```

Runs live in the API process: restarting the API forgets open runs (a database checkpointer
is the follow-up).

## 8b. Proposals and collaborations

**Who:** `aman.thakur@example.com` (brand) and `kabita@example.com` (creator), two browser
windows or one in a private tab.

| Step | Who | Where | What you should see |
|---|---|---|---|
| 1 | Brand | E02 (**Why** on a ranked creator) → **Invite this creator** → message, amount → **Send the invitation** | Badge **Invitation sent** and a link to the proposal. A second invitation to the same creator is refused: "already an open proposal" |
| 2 | Creator | **Proposals** in the nav → tab **Received** | The invitation, status Submitted, "with Taj Hotels". Open it: **It is your turn**, buttons Accept / Counter / Reject (no Withdraw) |
| 3 | Creator | **Counter** → new amount, note → **Send the counter-offer** | Status Counter-offer, **v2**, history shows v1 by the Brand and v2 by the Creator |
| 4 | Brand | **Proposals** → the same proposal | **It is your turn** again (the creator made the last offer). **Accept** → Accepted, button **Open the collaboration** |
| 5 | Either | **Collaborations** in the nav | The kanban: the card is under **Agreed** with the accepted amount |
| 6 | Brand | Open the card → **Draft the agreement** | Numbered clauses with both names, the amount and the deliverables; **Template** badge without an LLM key; "grounded in N stored sources" |
| 7 | Both | **Approve this draft** on each side | After the second approval the badge says **Agreement approved** |
| 8 | Creator | **Move to In production**, then **Move to In review** | The stage path fills; the brand cannot make these moves (409 if forced) |
| 9 | Brand | **Move to Completed**, **Record the payment** | Completed column; "Payment recorded on …" |
| 10 | Creator | B12 → **Pitch this campaign** on another campaign | Pitch sent; the brand sees it under **Received**; **Reject** closes it; a new pitch is allowed afterwards |
| 11 | Brand | E05 after approving drafts → **Send invitations** | "N invitations sent (M already had an open proposal)" and the proposals list |

```sql
SELECT p.status, p.initiated_by, p.current_version, p.commercial_offer, p.ai_assisted, c.title, cp.display_name
FROM proposals p JOIN campaigns c ON c.id = p.campaign_id
JOIN creator_profiles cp ON cp.id = p.creator_profile_id ORDER BY p.updated_at DESC;
SELECT proposal_id, version_no, amount, created_by_role, message FROM proposal_versions ORDER BY proposal_id, version_no;
SELECT status, agreed_amount, paid_at, starts_on, ends_on FROM collaborations;
SELECT collaboration_id, version, status, generated_by, brand_approved_at, creator_approved_at,
       jsonb_array_length(evidence_refs) AS refs FROM agreements;
SELECT proposal_id, collaboration_id, body, created_at FROM messages ORDER BY created_at;
```

API (same checks without the screens): `POST /campaigns/{id}/invitations`,
`POST /campaigns/{id}/proposals`, `GET /proposals?box=incoming`, `POST /proposals/{id}/counter`,
`/accept`, `/reject`, `/withdraw`, `/messages`; `GET /collaborations`, `PATCH /collaborations/{id}`
with `{"status": "...", "paid": true}`, `POST /collaborations/{id}/agreement/draft`, `/approve`.

## 8c. The Wall

**Who:** `aman.thakur@example.com` (brand) and `kabita@example.com` (creator).

| Step | Who | Where | What you should see |
|---|---|---|---|
| 1 | Brand | **Wall** in the nav → kind **Open call** → text, topics `millets, pune` → **Post** | The post appears at the top as "Taj Hotels · Brand · Open call" with #millets #pune |
| 2 | Creator | **Wall** | The same post; **Everything / Idea / Open call…** chips filter it; the heart reacts (a second tap does not double-count); **Follow** then **Only who I follow** narrows the feed |
| 3 | Creator | **N replies** → the thread → **Reply** | The reply shows with "Kabita Singh · Creator"; the count on the post goes up |
| 4 | Creator | **+ Collab** on the right (paste a campaign id from the brand's Campaigns page when the post has no linked campaign) | You land on the new proposal: Submitted, initiated by the Creator, the message ends with "From the Wall thread …" |
| 5 | Brand | **Proposals** → Received | The pitch from the thread; the F10 machine continues as in 8b |
| 6 | Either | **Remove** on your own post | It leaves the feed; others get "Post not found" on its thread |

```sql
SELECT author_role, post_kind, left(body, 60), topics, reply_count, reaction_count, status
FROM wall_posts ORDER BY created_at DESC;
SELECT post_id, author_role, left(body, 60) FROM wall_comments ORDER BY created_at;
SELECT follower_user_id, followed_profile_id, followed_kind FROM wall_follows;
SELECT count(*) FROM wall_reactions;
```

The isolation claim: `pytest tests/unit/test_wall.py -k isolated` fails if any module under
`app/ml` or `app/services/discovery.py` imports the Wall, or the Wall imports them.

## 8d. Global search

**Who:** anyone signed in. **Where:** the search box in the header (any page).

| Step | What to type | What you should see |
|---|---|---|
| 1 | `kabita` | Creators: Kabita Singh with the **Name match** badge, categories and platforms as tags |
| 2 | `taj` | Brands: Taj Hotels (name match); Campaigns: the Taj campaigns |
| 3 | `wedding photography in Rajasthan` | Meaning matches with **Similar · 0.xx** badges in every group, ranked separately; the note under the box says "Names and meaning (intfloat/multilingual-e5-small)" |
| 4 | `शादी के वीडियो` (or any Hindi / Hinglish phrase) | Meaning matches still appear: the encoder is multilingual |
| 5 | `k` | "Type at least two characters" |

Links: creators open the creator profile; campaigns open the campaign (brand) or the feed
item (creator); brands and products open the brand view through a published campaign for
creators. Only discoverable, published rows are ever returned.

```sql
-- what name search sees for a word (same filters as the API)
SELECT display_name, headline FROM creator_profiles
WHERE is_discoverable AND status = 'PUBLISHED' AND (display_name ILIKE '%kabita%' OR headline ILIKE '%kabita%');
-- the vectors meaning search reads
SELECT 'creators', count(*) FROM creator_representations WHERE is_current
UNION ALL SELECT 'campaigns', count(*) FROM campaign_representations WHERE is_current AND embedding_role = 'query'
UNION ALL SELECT 'products', count(*) FROM brand_product_representations WHERE is_current
UNION ALL SELECT 'brands', count(*) FROM brand_representations WHERE is_current;
```

API: `GET /api/v1/search?q=millet%20snacks&kind=campaign&limit=5` (main's ranked search; this branch's own grouped search was removed on 21 Nov 2026). It answers 503 until main's search index is built (`docs/search/README.md`).

## 8e. E04: a creator as a brand sees them

**Who:** `aman.thakur@example.com`. **Where:** E02 (**Why** on a ranked creator) → **Open
profile**, or a creator hit in search.

| Step | What you should see |
|---|---|
| 1 | Name, headline, city; category, language and format chips; completeness and collaboration counts |
| 2 | **Reach**: each connected account with followers, engagement, average views, posts read. **Rates**: the offered rows and bundles. **Values and availability** |
| 3 | **Invite to a campaign**: your published campaigns as buttons; pick one and the invitation form appears (same as E02) |
| 4 | **Recent posts**: the eight newest with counts |
| 5 | A creator who is not published or not discoverable answers "Creator profile not found"; signed in as that creator, the page still opens (`is_me`) |

Gender shows only when the creator turned on **Show it on my card** (section 2).

```sql
SELECT display_name, status, is_discoverable, gender, gender_visible FROM creator_profiles
WHERE display_name ILIKE '%kabita%';
```

API: `GET /api/v1/creators/{creator_id}` with any signed-in account.

## 8f. Content clusters and topics

**Where:** the ML container against the local copy (or the work DB for the research data).

```powershell
docker compose --profile ml run --rm --no-deps ml python scripts/build_clusters.py --limit 20
```

What you should see: per run `built`, `skipped` (no captions or no representation) and
`topics_written` (creators whose empty `content_topics` were filled). Then, as
`kabita@example.com`, **My profile** (B13) shows the topics; the brand's E04 view shows them too.

To see the clusters themselves: as `aman.thakur@example.com`, open a creator's E04 profile
(section 8e). The card **What they actually make** lists each cluster label with a bar for its
share of the creator's posts, largest first. A creator without clusters shows "Not enough posts
read yet to group their content." The same list is `clusters` in
`GET /api/v1/creators/{creator_id}`. The local app database (port 5432) has them too: 1,367 of 1,380 discoverable creators, 6,827 clusters.

```sql
SELECT p.display_name, c.label, c.share, c.item_count
FROM creator_content_clusters c
JOIN creator_representations r ON r.id = c.representation_id AND r.is_current
JOIN creator_profiles p ON p.id = r.creator_id ORDER BY p.display_name, c.share DESC;
SELECT display_name, content_topics FROM creator_profiles WHERE display_name ILIKE '%kabita%';
SELECT topic_metadata->'clusters' FROM creator_representations WHERE is_current LIMIT 3;
-- a creator who typed topics keeps them: content_topics unchanged, clusters still built
```

```sql
-- how many creators have clusters, and how the labels were chosen
SELECT count(*) AS clusters, count(DISTINCT r.creator_id) AS creators
FROM creator_content_clusters c
JOIN creator_representations r ON r.id = c.representation_id AND r.is_current;
SELECT l->>'kind' AS kind, count(*)
FROM creator_representations r, jsonb_array_elements(r.topic_metadata->'clusters'->'labels') l
WHERE r.is_current GROUP BY 1;
```

Evaluation on the work DB (`--evaluate`): `docs/ml/report/cluster_runs.md` and the
`content-clusters` row in `experiment_runs`. Expected: 6,815 clusters for 1,365 creators
(categories 5,591, hashtags 1,040, "topic-N" 184); precision 0.562, recall 0.564, F1 0.536 over
1,200 creators.

## 8g. The nightly sync

```powershell
# once, capped, to see it work
docker compose --profile ml run --rm --no-deps ml python scripts/nightly_sync.py --limit 3
# the schedule (02:30 UTC every night)
docker compose --profile jobs up -d nightly ; docker logs -f brandbridge-nightly
```

```sql
SELECT subject_type AS step, status, model AS counts, latency_ms, error_category, created_at
FROM ai_execution_logs WHERE workflow_type = 'NIGHTLY_SYNC' ORDER BY created_at DESC LIMIT 12;
-- the opt-in posts step logs one row per account
SELECT platform, status, error_category, created_at FROM integration_sync_logs
WHERE request_class = 'NIGHTLY_REFRESH' ORDER BY created_at DESC LIMIT 10;
```

What you should see: one row per step with `SUCCESS` and counts such as
`built=0 unchanged=1657` on a second run (nothing changed, nothing re-embedded); a step that
fails shows `FAILED` with the reason and the later steps still have rows.

## 9. The model report and experiments (work DB)

| What | Where |
|---|---|
| Retrieval, ranker and category tables | `docs/ml/report/retrieval_runs.md`, `ranker_runs.md`, `category_runs.md` |
| Charts | `docs/ml/report/charts/*.png` |
| The reading of the numbers | `docs/ml/report/README.md` sections 8 to 10 |

```sql
SELECT created_at, run_name, variant, metrics->>'ndcg@5' AS ndcg5, metrics->>'auc' AS auc,
       metrics->>'feature_set' AS feature_set, model_version
FROM experiment_runs ORDER BY created_at;
SELECT model_version, algorithm, feature_version, is_active, artifact_path FROM model_versions;
```

Re-run any table in the ML container with `scripts/run_experiment.py`, `scripts/train_ladder.py`,
`scripts/compare_category_models.py`, `scripts/compare_encoders.py`, then `scripts/report_charts.py`.

The one-time test run (step 19) and its follow-ups, all on the work DB in the ML container
(mount the v2 data folder at `/data` for the labels):

| What | Command | Where it lands |
|---|---|---|
| Weak labels on test | `python scripts/run_experiment.py --variant all --split test --allow-test` | `retrieval_runs.md`, `experiment_runs` (`retrieval-test`) |
| Ladder on test | `python scripts/train_ladder.py --eval-split test --allow-test --no-register --feature-set rubric_blind` (and `full`) | `ranker_runs.md` (`ranker-test`) |
| Human labels | `python scripts/human_eval.py --labels /data/eval/pair_labels_v2.json` | `human_eval.md` (`human-test`) |
| Clusters vs caption categories | `python scripts/build_clusters.py --evaluate` | `cluster_runs.md` (`content-clusters`) |
| Fine-tuned encoder (validation only) | `python scripts/finetune_encoder.py --epochs 1 --batch-size 8` | `retrieval_runs.md` (`semantic/e5-small-ft-v1`), weights under `backend/models/encoder/`. Result: P@5 0.719 to 0.956, NDCG@5 0.472 to 0.872 on validation weak labels; not adopted (report section 11) |

Run one encoder job at a time: three of them in parallel exhausted the container memory.

```sql
SELECT run_name, variant, metrics->>'ndcg@5' AS ndcg5, metrics->>'auc' AS auc, created_at
FROM experiment_runs WHERE run_name IN ('retrieval-test','ranker-test','human-test','content-clusters')
ORDER BY run_name, created_at;
```

Section 7 of `docs/ml/report/README.md` records the decision these numbers led to.

## 10. One-page checklist

| # | Check | Pass when |
|---|---|---|
| 1 | `alembic_version` on both local DBs | `0015_representations_and_labels` |
| 2 | Categories and exclusions in creator setup | 20 values; 14 values; "alcohol" stored as "Alcohol" |
| 3 | Campaign representation endpoint | 200 with `[BRAND]` masked text; 404 before publish; 403 other brand |
| 4 | Find creators on E01 | Strip filled, rows ranked, four versions on every `match_scores` row |
| 5 | Why on E02 | Scores, components, evidence, explanation card |
| 6 | Left out E03 | Tabs per rule with reasons |
| 7 | Creator feed B11 | Rows with reasons; same semantic score as the brand side for a shared pair |
| 8 | Explanation logs | `ai_execution_logs` rows with status and error category |
| 9 | Knowledge query | FALLBACK or ANSWER on a covered question; REFUSED off topic; 403 across brands |
| 10 | Workflow E05 | Waits for approval; drafts only the approved; reject drafts nothing |
| 11 | Backend suite in the container | All green |
| 12 | Frontend lint and build | Pass |
