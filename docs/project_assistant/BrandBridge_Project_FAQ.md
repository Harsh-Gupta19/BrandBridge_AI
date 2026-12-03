# BrandBridge AI — Project FAQ

This FAQ answers common questions about the BrandBridge AI capstone project in short, self-contained answers. It restates facts from the BrandBridge AI Final Project Report (92 pages, December 2026) and points to the report chapter and page for details. BrandBridge AI is a team project by Team T02.

# What is BrandBridge AI?

Also asked as: project overview, what does the app do, what did you build, explain the project, BrandBridge kya hai, summary of the project.

BrandBridge AI is a web platform for brands and creators in India that recommends a collaboration only when it suits both sides, and explains every recommendation. Brands describe a campaign in their own words, confirm the requirements the system reads from it, and get a ranked, explained list of creators who fit the campaign and for whom the deal is good. Creators connect YouTube or Instagram, see what the content models learned about their posts, and get opportunities ranked the same two-sided way. Invitations, negotiation, agreement, delivery, payment, ratings and a community Wall complete the loop. It is live at brandbridge-ai.com. See the Abstract (page 2), the Executive summary (page 3) and Chapter 1 (page 12).

# Who built BrandBridge AI? Who are the team members?

Also asked as: team names, team T02, who made this, group members, kaun hai team mein.

BrandBridge AI was built by Team T02 as the capstone project of the IIT Bombay (CMInDS, ePGD) AI/ML in Practice programme. The team members are Harshit Gupta, Manjusha Deore, Laxmi Goswami, Mayank Sanghi and Mohit Gupta. The report describes the work as a team project and does not split credit for parts of the system by person.

# Which course and institute is this project for?

Also asked as: which programme, IIT Bombay capstone, course name, submission date.

BrandBridge AI is the capstone project for the IIT Bombay CMInDS ePGD programme, course AI/ML in Practice. The final project report is dated December 2026. The live application is at brandbridge-ai.com.

# Where can I try BrandBridge AI? What is the live URL?

Also asked as: website link, demo link, deployment link, is it live, how do I test it.

The application is live at brandbridge-ai.com. The website runs on Azure Static Web Apps and the API on Azure App Service, with Supabase PostgreSQL as the database. Anyone can open the site and use this project assistant without signing in. Signing up as a brand or a creator opens the brand and creator screens. Connecting a real Instagram account currently needs a tester invitation from the team because the Meta app is in development mode (see Chapter 7, page 29).

# What problem does BrandBridge AI solve?

Also asked as: motivation, why this project, pain points, problem statement, what is wrong today.

Finding the right creator in India is manual, one-sided and unexplained. The report names four problems: one-sided discovery (brands rank by followers and creators get offers outside their niche, price or values); messy briefs (budgets, dates and deliverables hidden in WhatsApp-style text in English, Hindi and Hinglish); black-box results (no reason why a creator is shown or left out); and slow deal-making (offers, counters and agreements spread over chat and e-mail). BrandBridge AI answers these with two-sided scoring, a confirmed brief, a reason for every result and one deal flow. See Chapter 1.1 (page 12).

# What is the research question of the project?

Also asked as: hypothesis, research contribution, what did you try to prove, academic question.

The research question is: does two-sided (reciprocal) ranking improve how well a recommendation suits both sides, compared with the usual one-sided ranking, without losing relevance for the brand? It was answered on a pre-registered test with human labels. The answer is yes: mutual NDCG@5 rose from 0.409 for popularity ranking to 0.624 with hand-set weights and 0.650 with learned brand-side weights, and brand-side relevance also went up. See Chapter 1.3 (page 13) and Chapter 11.6 (page 57).

# What makes BrandBridge AI different or novel?

Also asked as: innovation, unique selling point, what is new, contribution, why is it better than other tools.

Four things make BrandBridge AI different. Both sides count: a pair ranks high only when it is good for the brand and for the creator (harmonic mean of Sb and Sc). Every decision is explained: each exclusion names the rule that caused it, and each AI sentence has its numbers checked against the evidence. People stay in control: the brand confirms the brief before matching and approves invitations before any message is written. Evaluation is honest: data frozen and split by brand, the test protocol locked before any model ran, and the test set read once. See the Executive summary (page 3).

# What are the headline results of the project?

Also asked as: key numbers, results summary, achievements, outcomes, what did you achieve.

Headline results from the report: the frozen dataset has 1,934 users, 1,648 creators, 326 brands, 648 campaigns and 239,874 rows; 20 data problems were found and 17 fixed before the freeze. The new content pipeline is better than production on 6 of 7 dimensions on a sealed test of 7,060 posts. The matching model reached mutual NDCG@5 of 0.650 on 596 human-labelled pairs from 50 held-out campaigns, against 0.409 for popularity and 0.477 for random order. The RAG assistant had 0 invented numbers, 66 / 66 valid citations and 77.3 % fully correct answers. One campaign is scored in 1.7–2.7 s. The system costs about ₹3,800–4,200 a month. See Table 1 in the Executive summary (page 3).

# How does BrandBridge AI work end to end?

Also asked as: user journey, flow of the app, how a brand and a creator use it, step by step.

The journey has nine steps. Join: one account can hold brand and creator roles. Connect: OAuth to YouTube and Instagram reads profiles, posts and statistics. Understand: the brief reader suggests requirements and content models label every post. Confirm: nothing is matched until a person confirms the brief. Match: 13 rules with reasons, then Sb, Sc and Sr scores stored once for both sides. Explain: a checked AI sentence (E02), who was left out and why (E03), and RAG answers. Invite: LangGraph drafts invitations only after the brand approves. Agree: every counter-offer is a new version and the agreement is drafted from accepted terms. Deliver: workspace, review, payment and two-way ratings, stored as learning signals. See Chapter 2.1 (page 14) and the flowchart in Figure 2.

# What is the system architecture?

Also asked as: architecture diagram, how is the system designed, components, modular monolith, layers.

BrandBridge AI is a modular monolith: one React website, one FastAPI backend, one PostgreSQL database with the pgvector extension, and one scheduled worker that runs the content models. Inside the backend, routes only check input and roles, services hold the business rules and own the transaction, repositories hold all SQL, and machine-learning modules receive typed data from services and never read the database themselves. The team chose a monolith because a five-person team on a fixed timeline gains more from one codebase, one transaction and one place to debug than from micro-services. See Chapter 2.2 (page 15) and Figure 3.

# What technology stack does BrandBridge AI use?

Also asked as: tech stack, frameworks, languages, libraries, tools used, technologies.

Languages: Python 3.12, TypeScript and SQL. Backend: FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg 3, Uvicorn and JWT sign-in. Frontend: React 18, Vite, React Router, TanStack Query, shadcn/ui on Tailwind and Radix. Database: PostgreSQL 17 with pgvector 0.8 (HNSW) and full-text search on Supabase Pro. Machine learning: scikit-learn, NumPy, pandas, PyTorch, Hugging Face Transformers, LoRA adapters and multilingual e5-small. LLM: LangChain, LangGraph, Groq and Gemini flash-lite. Social APIs: YouTube Data API v3, YouTube Analytics API, Instagram API with Instagram Login and Bluesky. Containers: Docker, Docker Compose and Buildx. Cloud: Azure App Service, Container Apps Jobs, Container Registry, Blob Storage, Static Web Apps, Log Analytics and Cost Management. Testing: pytest, ruff, frontend tests, Playwright and GitHub Actions. See Chapter 18 (page 90).

# What design principles did the team follow?

Also asked as: guiding principles, philosophy, rules the team followed, design decisions.

The report lists seven principles. Deterministic first, AI second, human always: rules and stored scores decide, language models only write text about facts they are given, and people confirm the brief and approve invitations. Explain everything. Both sides are first-class: the same stored scores feed brand Discover and creator Opportunities. No leakage: data frozen at T0 and split by brand, test read once. Real data stays private: real users' data goes only to Groq (zero retention) and Gemini sees synthetic data only. Safe roll-out: every feature sits behind a backend and a frontend flag. Secrets never in code: keys live in environment settings and tokens are encrypted at rest. See Chapter 2.4 (page 17).

# How does a deal move from proposal to payment?

Also asked as: deal lifecycle, proposal states, collaboration states, state machine, negotiation flow.

One state machine serves both directions. A proposal moves from DRAFT to SUBMITTED and then to COUNTERED, ACCEPTED, REJECTED or WITHDRAWN. Every counter-offer creates a new version; earlier versions are never edited. Accepting a proposal creates a collaboration, which moves through agreement, in production, in review and completed. The payment is recorded and both sides rate each other; ratings and outcomes are stored for the next model version. See Chapter 2.3 (page 17) and Figure 4.

# What data does BrandBridge AI use?

Also asked as: dataset, data sources, where does the data come from, how much data, data description.

The project uses three kinds of data, and every row says which kind it is. Live API data comes from the YouTube Data API v3 (creator and brand channels, statistics, about 70 recent videos, topics and languages) and is never edited. Public observed data covers 107 Instagram creators with 3,005 posts and 76 Instagram brand pages. Generated fields (rates, bundles, availability, preferences, products, budgets, campaigns and briefs) are derived from each record's own real context. A fourth kind, gold data, comes from real users who sign up after the freeze and is kept for the final test. The frozen dataset has 1,934 users, 1,648 creators, 326 brands, 648 campaigns and 239,874 rows. See Chapter 3 (page 18).

# Why did you generate synthetic data? Is the data fake?

Also asked as: synthetic data, generated data, why not real data, is it realistic, fake rate cards.

No platform publishes a creator's rate card, accepted categories, minimum price or calendar, yet the creator-side score and the eligibility rules need exactly these fields. Leaving them empty would make the research question untestable, and random values would be unlearnable noise. So every generated value is derived from the record's own real context — reach, engagement, category, language, region and posting rhythm — with a fixed seed, so a nano food creator in Pune gets a nano-food-Pune rate card. Identities, followers, posts and statistics are real. Every row is labelled as live, observed or generated. See Chapter 3.3 (page 19) and Chapter 8.1 (page 31).

# How was the creator dataset collected?

Also asked as: data collection, batches, how many creators, marketplace growth, scraping.

At the mid-semester review the corpus had 100 YouTube creators and 100 Bluesky creators. The teaching assistants suggested about 1,500 creators and 300 campaigns, so the team scaled the YouTube collector in five batches: batches 1–2 (29–30 Oct) kept 709 + 504 channels, about 1,002 after removing non-Indian creators; batches 3–4 (3–4 Nov) added 386 + 83 micro and mid creators; batch 5 (5–6 Nov) added 174 creators aimed at empty category × size cells and regional languages. Instagram added 107 public creators with 3,005 posts, and the brand collectors added 250 YouTube and 76 Instagram brand accounts. See Chapter 3.2 (page 18) and Chapter 5.2 (page 24).

# What brands and campaigns are in the data?

Also asked as: number of brands, verticals, campaigns, briefs, categories of brands.

326 brands across beauty, tech, fashion, fitness, entertainment, lifestyle, travel, food and kids run 648 campaigns. Beauty, tech and fashion hold about half of the brands. Campaigns are spread over 16 months, five objectives and several deal types (paid, gifting, barter and affiliate). Briefs are written in English, Hindi and Hinglish, and 70 % carry realistic noise such as typos, a missing budget or contradictions. See Chapter 3.4 (page 20).

# What database and tables does BrandBridge AI use?

Also asked as: database schema, Supabase, PostgreSQL, tables, where are vectors stored, pgvector.

All data lives in one PostgreSQL schema on Supabase (Pro plan, 8 GB). It started with 40 tables in nine domains — users and roles, creator and brand profiles, social accounts and metric snapshots, content items, campaigns and requirements, matching, proposals and collaborations, documents, and AI logs — and grew with each migration (content predictions, match scores and exclusions, discovery policies, the Wall and the active role). Vectors are stored next to the rows they describe in VECTOR(384) columns with HNSW indexes, so there is no separate vector store to keep in sync. See Chapter 3.5 (page 21).

# How do creators and brands connect their social accounts?

Also asked as: social connection, OAuth flow, connect Instagram, connect YouTube, PKCE, login with Google.

Connecting an account uses one secure flow for creators and brands. The user clicks Connect; the API saves the state and a PKCE verifier in the social_connections table (single use, so a sign-in survives a server restart); the provider shows a read-only consent screen; the one-time code comes back and is exchanged on the server, so the browser never sees a token; tokens are encrypted with AES-256-GCM; an identity check makes sure the authorised channel id or Instagram username matches the account the user selected; then the adapters read the profile, followers and recent posts. See Chapter 4 (page 22) and Figure 11.

# How are tokens and credentials protected?

Also asked as: security, encryption, how are secrets stored, AES, token storage, privacy of credentials.

OAuth tokens are exchanged on the server and never reach the browser, and they are stored encrypted with AES-256-GCM, so a database copy alone does not reveal a usable token. The OAuth state and PKCE verifier are single use. Scopes are read-only and minimal. Keys and connection strings live only in environment settings and job secrets, never in code or in Docker images. Passwords are hashed (PBKDF2-SHA256). Real users' data is sent only to Groq, which has zero data retention. See Chapter 4.2 (page 22) and Chapter 2.4 (page 17).

# How is the YouTube Data API v3 used?

Also asked as: YouTube API calls, which endpoints, search.list, videos.list, quota, YouTube data.

The YouTube Data API v3 is the main source of real creator and brand data, used for public look-ups with an API key (to build the research corpus) and for owner connections through Google OAuth. Four calls are used: search.list (100 quota units) to find candidates by category, size and language; channels.list (1 unit) for title, country, subscribers, views, uploads playlist and topics; playlistItems.list (1 unit) for the latest uploads, 50 per page; and videos.list (1 unit) for duration, views, likes, comments and status. Data lands in social_accounts, social_metric_snapshots, content_items and creator_profiles. See Chapter 5 (page 24).

# What rules did the YouTube collector follow?

Also asked as: collector v4, filters, how were creators selected, quota budget, data collection rules.

Collector version 4 kept only creators in India with at least 1,000 visible subscribers, an upload in the last 90 days and at least five uploads. It rejected brand and faceless channels by title, description and naming patterns; verified language from the audio-language field, the script or Marathi markers; verified category by keywords plus the YouTube category id; kept a regional reserve with overflow into neighbouring size tiers; used an explicit quota budget (search = 100 units, other calls = 1) with a resumable state file so a quota stop never lost work; and stored only the fields used. See Chapter 5.2 (page 24).

# What is the YouTube Analytics API used for?

Also asked as: owner analytics, verified metrics, 30 day views, YouTube Analytics.

Public statistics show what everybody can see; the YouTube Analytics API gives the channel owner's numbers for the last 30 days — views, likes and comments by day — after the owner signs in with Google and grants read-only access. The call is reports.query for the authorised channel, and the authorised channel id must equal the channel the user selected. The numbers give a "verified" trust badge, engagement evidence (converted to a percentile within platform and reach band) and a yardstick for calibrating generated engagement. Setting it up needs both APIs enabled in Google Cloud, a consent screen in testing mode with test users and an OAuth client with exact redirect URIs. See Chapter 6 (page 27).

# How is the Instagram API set up?

Also asked as: Meta app, Instagram Login, Instagram Graph API, BrandBridgeAI-IG, tester invitation, Instagram permissions.

Instagram data comes through the Instagram API with Instagram Login, which works for professional (business or creator) accounts. The Meta developer app is called BrandBridgeAI-IG. Set-up steps: create a business app and add Instagram Login; request read-only basic profile and media permission; register the exact published-site redirect URI (Meta rejects localhost, so local development forwards the code from the published site); invite each creator as an Instagram tester; the creator accepts on the Instagram website under Settings → Apps and websites → Tester invitations; keep the app id and secret only in environment settings. See Chapter 7.1 (page 29).

# Why does the Instagram tester invitation only work on desktop?

Also asked as: tester invite not showing on phone, how to accept Instagram invitation, mobile app issue.

While the Meta app is in development mode, only invited testers can connect. Tester invitations are not shown in the Instagram mobile app; they appear only on the Instagram website (Settings → Apps and websites → Tester invitations). The team's onboarding note therefore tells creators to accept the invitation on a laptop or desktop browser first. See Chapter 7.1 (page 29) and Figure 14.

# What Instagram data does BrandBridge AI read?

Also asked as: Instagram token flow, long-lived token, Instagram media, fields fetched.

After consent, the one-time code is exchanged for a short-lived token at api.instagram.com and then for a long-lived token of about 60 days at graph.instagram.com, which is encrypted. The returned username must match the handle the user typed. The /me endpoint gives id, username, account type, followers, follows and media count; /me/media gives up to 100 items with caption, media type (image, video, carousel, reel), timestamp, permalink, likes and comments. These feed content items, engagement and captions for the content models. See Chapter 7.2–7.3 (pages 29–30).

# What problems came up with the social APIs and how were they fixed?

Also asked as: integration issues, OAuth errors, API errors, YouTube 403, Instagram 400.

The report lists these integration problems and fixes: a YouTube 403 (key from another Google Cloud project, API not enabled) — fixed by enabling YouTube Data API v3 and Analytics API in the right project; Google sign-in blocked (account not a test user) — test users added; callback lost its PKCE verifier (kept in memory, server restarted) — state moved into the database, single use; Instagram HTTP 400 on token exchange (mixed endpoint families) — code exchange on api.instagram.com and token and data calls on graph.instagram.com; Meta rejects localhost redirects — the published site forwards the code; Bluesky accepted e-mail-like input — handle or URL required; Connect opened a profile but saved nothing — separate look-up and connect endpoints. See Chapter 4.4 (page 23).

# How was the data prepared and cleaned?

Also asked as: data preparation, preprocessing, cleaning, data quality, profiling, fixes.

Data preparation had four parts. First, generating what platforms do not publish (rate cards, availability, preferences, products, campaigns and budgets) from each record's own real context. Second, read-only profiling found 20 problems and a fix script (dry run first, dated backups, idempotent steps and a protected list) fixed 17 before the freeze. Third, the freeze: one snapshot at T0 = 6 Nov 2026 21:21:12 UTC with 25 image checks and 18 Parquet checks. Fourth, a split by brand so no brand spans training and test. See Chapter 8 (page 31).

# Which data problems were found and fixed?

Also asked as: twenty problems, seventeen fixed, data issues, data quality problems, step G, step E.

Main problems and fixes: category was tangled with creator size (Cramér's V 0.257) — a planned batch into empty cells brought V to 0.165; regional supply was far below demand (Marathi: 14 creators vs 129 campaigns) — language became preferred, not hard; generated Instagram engagement was flat at 7.9–10.2 % for every tier — re-drawn per tier, from 5.9 % (nano) to 1.5 % (mega); engagement was computed on reach — 4,836 snapshots recomputed on followers; no campaign was linked to a product — 648 / 648 linked; "entertainment" was not a creator category — split into comedy, music and film; format names differed — one shared vocabulary; education and parenting campaigns far exceeded supply — campaigns 682 → 648; 62 % of starts were in Oct–Nov 2026 — spread so the top two months hold 29.3 %; fixes could damage the test set — 50 / 50 frozen campaigns unchanged. See Chapter 8.3 (page 32).

# What does "category tangled with size" mean? Give an example.

Also asked as: Cramér's V, category size correlation, bias in data, problem 1 example.

Before batch 5, a creator's category almost told you their size. 46 % of food creators (62 of 135) were mega (1M+ followers) while only 15 % of all creators were mega; 61 % of music creators were micro and only 2 of 107 were macro or mega; dance and yoga had no macro or mega creators at all. A model could learn "food means big" instead of real fit, and a music label wanting a big music creator would find almost no candidates. Cramér's V measured this at 0.257 (target below 0.20). Batch 5 aimed 355 slots at the empty category × size cells; 174 creators were found and V fell to 0.215, then 0.165 on the frozen dataset. See Chapter 5.3 (page 25) and Chapter 8.3 (page 32).

# How did you stop briefs from leaking templates?

Also asked as: paraphrasing, template leakage, brief noise, generated briefs.

The first generated briefs shared openings: 14.2 % began with the same six words, so a model could learn the template instead of the language. The team paraphrased briefs, captions and product sheets with a language model pinned to one version, cached every response by hash, and ran a deterministic fact checker that rejected any paraphrase that changed a number, date, product or platform. After paraphrasing and noise, the most common opening covers only 4.6 % of briefs and 85.2 % of openings are distinct. See Chapter 8.2 (page 31).

# Was the generated engagement realistic?

Also asked as: too perfect engagement, audit of generated data, synthetic engagement problem.

An honest audit after the freeze compared 1,218 generated Instagram accounts with 103 publicly observed ones. Generated likes were almost a formula of followers (Spearman ρ 0.99 against 0.66 for real accounts), engagement versus followers was −0.74 against −0.09, and no generated account had engagement below 0.5 % while 17 % of real accounts did. The freeze was not rebuilt; instead engagement enters the model only as a percentile within platform and reach band, small samples are shrunk toward the tier median, and results are reported separately for creators with real evidence. See Chapter 8.4 (page 34).

# What is the data freeze and why was it needed?

Also asked as: T0, frozen dataset, reproducibility, snapshot, freeze v1, brandbridge-freeze.

A recommender trained and tested on a changing database produces numbers nobody can reproduce, and the live database contains future information and brand identity that could leak between training and test. So the dataset was frozen at T0 = 6 Nov 2026 21:21:12 UTC. Steps: a raw dump (55.4 MB, private) with SHA-256 and a restore test; cleaning into 41 tables with e-mails and personal details masked; a brand-grouped split file; 14 Parquet files with 239,874 rows and 18 checks; the brandbridge-freeze:v1 Docker image (amd64 + arm64) with 25 checks on start and restart; and a copy checker that fails on a one-byte change. See Chapter 8.5 (page 34).

# How did you prevent data leakage?

Also asked as: leakage, train test split, split by brand, why not random split, avoiding overfitting to brands.

Leakage was prevented in four ways. The data was frozen at one instant (T0) and nothing dated after it can reach training. The split is by brand group (a brand plus the same user's creator profile), so no brand ever spans two splits — a random pair split would put the same campaign's requirements in training and test, and a campaign split would still leak the brand's taste. 173 test-only creators never become training labels. Gold data from real users is identified by id, encrypted and opened once. For content models a second, creator-level split keeps all posts of a creator in one split. The test sets were read once by locked scripts. See Chapter 8.5–8.7 (pages 34–36).

# How was the data split into train, validation and test?

Also asked as: split sizes, train validation test, 397 87 164, creator split.

Campaigns were split by brand: train 231 brands and 397 campaigns (61.3 %), validation 51 brands and 87 campaigns (13.4 %), test 44 brands and 164 campaigns (25.3 %). Brands of the 50 human-labelled campaigns were forced into test, which is why the test share is 25 % rather than 15 %. 173 creators are test-only. The content models use a second, creator-level split of 1,105 / 237 / 237 creators, built with a stratified planner whose worst balance gap was 3.3 percentage points. See Chapter 8.6 (page 35).

# What is gold data?

Also asked as: real users data, gold test set, final test with real users.

Gold data means real creators and brands who sign up on the hosted app after T0. They are identified by id, not by date (19 synthetic brands carry dates after T0, so a date rule would fail), matched against the freeze by YouTube channel id, Instagram handle and brand name, stored in an encrypted archive, split into 30 % calibration and 70 % final test, and opened once. See Chapter 8.7 (page 36).

# What did the exploratory data analysis (EDA) find?

Also asked as: EDA findings, insights, analysis results, key observations.

The EDA ran fifteen steps on the Parquet export under the leakage rules (test campaigns only counted, never explored). Main findings: 14 tables and 239,874 rows with 0 duplicate ids and 0 orphans; all 11 train-versus-validation tests similar; median followers 42k with skewness 8.9; generated rates follow followers (Spearman ρ 0.90–0.98); median budget ₹1.51 lakh and median maximum rate ₹15,000; briefs median 125 words and 12.4 % Hinglish; median eligible pool 87 with thin regional languages; Cramér's V 0.165; 50 % of 23,199 eligible pairs suit only the brand; text topics agree with categories (NMI 0.65). See Chapter 9 (page 38).

# What decisions came out of the EDA?

Also asked as: EDA decisions, feature engineering, how EDA changed the model.

Each finding became a modelling rule: skewed followers → log10 or a percentile within platform; engagement falls with tier → percentile within platform and reach band; rates are a formula of followers → price ratios, not raw rates; thin regional supply → language preferred, not hard, and slices reported; 10 campaigns with a pool below 10 → excluded from ranking metrics; 39 near-duplicate numeric pairs → keep one of each; 50 % brand-only pairs → the headroom for reciprocal ranking; accepted-category vocabulary mismatch (2 % overlap) → map brand-vertical terms to the creator taxonomy; schedule dates after T0 → no "days since" features; gender known for 17 % → not a ranking feature. See Chapter 9.7 (page 42).

# What is the reciprocity check?

Also asked as: brand-only pairs, headroom, why two-sided ranking is needed, 50 percent pairs.

Using quick proxy scores on 23,199 eligible pairs, half of all pairs suit the brand but not the creator. That is exactly the room reciprocal ranking can use. The same step exposed a vocabulary problem: only 2 % of pairs had the campaign category in the creator's accepted list, because accepted categories used brand-vertical words ("Consumer Electronics") while campaigns used the creator taxonomy ("tech"); a mapping table fixed it. See Chapter 9.5 (page 41).

# What do the content models do?

Also asked as: content understanding, post classification, NLP models, caption models, what do models predict.

The content models read each post's caption and stored hashtags and predict seven dimensions: category (14 plus unclear), subcategory (74), subject tags (90, multi-label), editorial format (16, multi-label), intent (7), commercial intent (4 classes) and language (5 groups). These roll up into the creator's profile — content areas, languages and sponsored share — used by the matching engine (content fit and authenticity) and by the creator's "What you create" card. See Chapter 10.1 (page 43).

# What are Output01, Output02 and Output03?

Also asked as: production content models, version 1.1 models, model registry.

These are the three content models put into production in version 1.1. Output01 labels what a post is about using a frozen multilingual E5-small encoder (128 tokens) with one small head per dimension. Output02 decides whether a post is sponsored, affiliate, self-promotion or organic using rules first (for example a paid-partnership disclosure) and otherwise logistic regression on the Output01 vector plus 13 caption features. Output03 detects the language group with script rules and a character TF-IDF logistic regression. A model registry refuses to activate a model without an approval date and a validation report. Validation scores: category 0.752, intent 0.608, subject tags 0.501, subcategory 0.419, editorial format 0.378, Hinglish 0.53. See Chapter 10.2 (page 43).

# How do the content models run in production?

Also asked as: run on continue, content worker, watcher, how fast are content insights ready.

The first live runs analysed 346 posts of 10 creators and wrote 1,038 current predictions on Supabase, after a 26-check local end-to-end test that caught a bug which would have written 1,612 empty summaries. Models run when a creator continues past the first sync: the card asks, the API records a request, the watcher runs the three models and closes it, and a pending card becomes a ready summary in under thirty seconds. A logged browser session showed 525 watcher ticks, 4 requests completed and 1 recovered tick error. In the cloud the worker runs as an Azure Container Apps Job every 5 minutes. See Chapter 10.2 (pages 43–46).

# What is the new content-understanding pipeline?

Also asked as: CU pipeline, A and C1, LoRA model, dataset_v1, improved content models.

The new pipeline was built under a protocol locked before any model ran. dataset_v1 (frozen on 26 Nov 2026) holds 98,377 annotated posts from 1,601 creators, split by creator: train 75,007 posts, validation 16,310, test 7,060. Two systems were selected: A, TF-IDF (word and character n-grams) plus logistic regression, for category, commercial intent and language; and C1, multilingual e5-small with LoRA adapters (base frozen, one multi-task model with six heads), for subcategory, subject tags, editorial format and intent. See Chapter 10.3 (page 46).

# What was the evaluation protocol for the content models?

Also asked as: locked protocol, how were models selected, hard limits, sealed test.

Rules locked before any model ran: the protocol's SHA-256 was recorded and later changes are dated deviations; every choice was made on validation, with at most 20 tuning trials per approach; 95 % intervals resample creators, not posts, and a difference counts only when the interval excludes 0; hard limits were calibration error at most 0.05, no platform drop of more than 3 F1 and at least 5 posts per second on one 6-thread CPU; ties go to the simpler family (A before B before C); and the sealed test file was read once by a script locked to the selection record. See Chapter 10.3 (page 46).

# Which content-model approaches were compared?

Also asked as: model comparison, baselines, B0, Z, A, B, C1, C2, zero-shot.

Six families were compared on the same input: B0 (majority class) and Z (zero-shot similarity to label names) as floors; A, TF-IDF plus logistic regression (115.2 posts per second), selected for category, commercial intent and language; B and B+, linear, kNN or MLP heads on frozen e5-small vectors (22.4 posts per second), not selected; C1, e5-small with LoRA adapters and six heads (13.2 posts per second), selected for subcategory, tags, format and intent; and C2, with the top four encoder layers unfrozen, not selected. The simple word-count model A was the strongest baseline on six of seven dimensions. See Chapter 10.3 (pages 46–49).

# What were the content model results on the test set?

Also asked as: content model accuracy, F1 scores, sealed test results, improvement over production.

On the sealed test set of 7,060 posts the new pipeline is significantly better than production on 6 of 7 dimensions: subject tags 0.677 (+0.247, C1), editorial format 0.812 (+0.183, C1), commercial intent 0.696 (+0.073, A with a rule), intent 0.746 (+0.043, C1), subcategory 0.636 (+0.040, C1) and language 0.735 (+0.032, A). Category is the exception at 0.815 (−0.026, A), traced to one noisy test label batch and to be settled on a fresh, double-annotated test set. Scores are macro-F1, except micro-F1 for editorial format. See Chapter 10.4 (page 49).

# How fast are the content models?

Also asked as: content model speed, posts per second, throughput, inference speed, CPU, GPU, latency of the content models, how long to re-score all posts.

Model A (TF-IDF plus logistic regression) scores about 115 posts per second. C1 (e5-small with LoRA adapters) scores 13.2 posts per second on a CPU and 1,724 posts per second on an L4 GPU. A full re-score of 155,607 posts takes about 8.6 hours overnight at the 5 posts per second budget. For a single creator, the models finish a summary in under thirty seconds after the creator continues past the first sync. See the content-model results (page 49) and Chapter 10.2 (pages 43–46).

# How well do the content models build a creator profile?

Also asked as: creator niche accuracy, calibration, abstain, speed, new labels, learning curve.

Top-1 niche matches the label-based profile for 92.3 % of 234 test creators (interval 88.9 to 95.7), and top-2 for 95.7 %. After temperature scaling the calibration error is 0.004–0.021 for every chosen system. Abstaining on 8–14 % of test posts cuts the error on the rest by a quarter (subcategory) to a half (category). With only 20 posts, top-1 agreement with the full profile is 0.985 (random posts). A runs at 115 posts per second and C1 at 13.2 on CPU. A new label needs about 100 examples to reach about 90 % of a full retrain for a subcategory (0.846 vs 0.940) and a tag (0.783 vs 0.891). See Chapter 10.4 (page 49).

# What did the team learn from the content models?

Also asked as: content model lessons, label noise, Devanagari hashtags, rules vs models.

About half of the errors on the weak heads were label problems, so label quality limits the headline. The platform adapters cut Devanagari hashtags at the first vowel sign (97.6 % of stored Devanagari tags were fragments), so the new preprocessing reads full tags from the caption. Rules add transparency more than accuracy and are kept as auditable overrides. A reserved hashtag budget and typed links help (the YouTube affiliate signal kept in the input rose from 78 % to 98 %), while 512 tokens did not help. Next steps are a blind, double-annotated gold set and settling A versus C1 for category and commercial intent. See Chapter 10.5 (page 51).

# How does the matching model work?

Also asked as: matching algorithm, recommendation engine, how are creators ranked, Sb Sc Sr, reciprocal ranking explained.

For every campaign and creator the engine answers two questions separately: how good is this creator for the brand (Sb), and how good is this campaign for the creator (Sc)? It combines them with the harmonic mean, Sr = 2·Sb·Sc / (Sb + Sc), which stays close to the lower of the two, so a pair cannot rank high by being excellent for one side and poor for the other. Matching runs in three steps: 13 eligibility rules with reasons (eligibility-v4), a pair engine with seven features per side, and a discovery batch that scores once and is read by both sides. See Chapter 11 (page 53).

# Why use the harmonic mean?

Also asked as: why harmonic mean, why not average, reciprocal score formula, Sr formula.

The harmonic mean rewards pairs that are good for both sides. Example from the report: Pair A has Sb 0.95 and Sc 0.20 — great for the brand, but the creator would refuse; Pair B has Sb 0.76 and Sc 0.74 — good for both, so the deal happens. Brand-only ranking puts A first, while the harmonic mean gives A 0.33 and B 0.75, so B ranks first. A creator-side gate also drops pairs whose Sc is too low before ranking. See Chapter 11.1 (page 53) and Figure 46.

# What are the 13 eligibility rules?

Also asked as: eligibility-v4, hard filters, rules engine, R1 to R13, why was a creator excluded.

eligibility-v4 has 13 rules, each returning PASS, REVIEW or FAIL with a readable sentence: R1 Geography, R2 Platform, R3 Content type, R4 Language, R5 Budget, R6 Creator block, R7 Availability, R8 Followers, R9 Competitor, R10 Deal model (soft), R11 Content rules (soft), R12 Exclusivity and R13 Workload (soft). For example R5 fails a creator whose package price is over the stretch limit and sends one between the budget and the limit to REVIEW; R4 fails no language overlap and sends a preferred-language-only overlap to REVIEW. The brand's "Who was left out" screen (E03) shows every exclusion grouped by rule. See Chapter 11.2 (page 54).

# How were the eligibility rules tuned?

Also asked as: shadow runs, rule fixes, geography rule, false exclusions.

The rules were tuned in shadow runs against AI-labelled good pairs. The draft geography rule wrongly failed 202 good pairs because it excluded anyone outside the target cities; the final rule fails only another country or a required physical presence elsewhere (GEOGRAPHY FAIL 1,133 → 0 on a sample campaign). The content-type rule changed from "every required type must be covered" to "the main deliverable decides" (PASS 631 → 1,172). The availability rule now fails only when a creator is away for the whole window (REVIEW 952 → 634). See Chapter 11.2 (page 54).

# What features does the matching model use?

Also asked as: brand side features, creator side features, content_fit, pay_fit, feature list.

Brand side (Sb): content_fit (campaign versus the creator's content areas), category_fit, reach_fit (percentile of followers on the campaign's platforms), engagement (percentile within the follower band), cluster_engagement, authenticity (1.0 up to 35 % sponsored posts, falling to 0.7 for an all-ads feed) and budget_fit (1.0 within budget, 0.5 at the stretch limit). Creator side (Sc): category_pref, pay_fit, deal_model_fit, rules_fit, values_fit (not stored yet, neutral prior), workload_fit and brand_pref. Missing features fall back to a neutral 0.5 and are listed on E02. See Chapter 11.3 (page 55).

# Can you give a worked example of a match score?

Also asked as: example calculation, Sb 0.780, Sc 0.975, Sr 0.867, how is the score computed.

For one creator and a whey-protein sales campaign: content_fit 0.733 × 0.30 = 0.220, category_fit 0.667 × 0.10 = 0.067, reach_fit 0.884 × 0.05 = 0.044, engagement 0.992 × 0.15 = 0.149, budget_fit 1.000 × 0.20 = 0.200, and two features at the 0.500 prior × 0.20 = 0.100, giving Sb = 0.780. On the creator side category_pref, pay_fit, deal_model_fit and workload_fit are all 1.0 and Sc = 0.975. Sr = 2 × 0.780 × 0.975 / (0.780 + 0.975) = 0.867. See Chapter 11.3 (page 56).

# How fast is matching and how is it stored?

Also asked as: discovery batch, generate all, latency of matching, storage size, score once read both sides.

When a brand confirms and publishes a campaign, a discovery batch runs the rules and the pair engine over every creator and stores one set of scores, evidence rows and exclusions in one transaction. The brand's Discover screens (E01–E03) and the creator's Opportunities (B11, B12) read the same rows. One campaign takes 1.7–2.7 seconds; a slim storage design cut the data from 284 MB to 37 MB; a generate-all dry run scored 54 campaigns in 142 s; and at go-live 2,924 + 3,669 score rows were written on Supabase. See Chapter 11.4 (page 56).

# How were the matching labels created?

Also asked as: human labels, AI labels, Data Studio, labelling, ground truth for matching.

Weights were fitted on blind AI labels: 1,456 train and 312 validation pairs, each rated from the brand's and the creator's side with 98.6–100 % self-agreement. The final test used only human labels collected in the team's own labelling tool, BrandBridge Data Studio: 1,192 human ratings, with 82 adjudicated pairs overriding the first pass, giving 596 test pairs from 50 held-out campaigns. AI ratings were never stored under a human label set. See Chapter 11.5 (page 57).

# What is the model ladder?

Also asked as: E1 E2 E3 E4 E5 E5b, ablation, baselines for matching, validation results.

The team added one idea at a time and measured each rung: E1 ranks by popularity (followers) with no rules; E2 adds the rules; E3 adds profile cosine similarity; E4 adds the full brand-side score Sb; E5 is the reciprocal engine Sr with hand weights and the creator gate; E5b uses learned weights. On validation (78 campaigns) mutual NDCG@5 rose from 0.674 (E1) to 0.741, 0.809, 0.819, 0.887 (E5) and 0.919 (E5b). See Chapter 11.6 (page 57).

# What were the final matching test results?

Also asked as: final test, NDCG results, mutual NDCG@5, 0.650, accuracy of the recommender, matching accuracy.

On the pre-registered final test (596 human-labelled pairs from 50 held-out campaigns, run once), mutual NDCG@5 was 0.477 for random order, 0.409 for E1 popularity, 0.541 for E2 rules plus popularity, 0.616 for E3 rules plus cosine, 0.624 for E5 reciprocal with hand weights, 0.640 for E5b with both sides learned and 0.650 for E5b-brand (learned brand side), which was adopted as scoring-v2. Brand-side NDCG@5 rose from 0.469 (popularity) to 0.668. The learned brand weights added +0.026 over E5 (95 % CI +0.0001 to +0.051); learning the creator side did not help. See Chapter 11.6 (page 57) and Table 39.

# What is NDCG@5 and mutual NDCG@5?

Also asked as: evaluation metric, what does NDCG mean, ranking metric explained.

NDCG@5 (normalised discounted cumulative gain of the top five) measures how good the first five results are, where 1.0 means a perfect order. Mutual NDCG@5 counts a pair as relevant only if both the brand side and the creator side rated it good, so it rewards rankings that suit both sides — exactly what the research question is about. It was the deciding metric of the final test. See Abbreviations (page 11) and Chapter 11.6 (page 57).

# What does the brand see on the matching screens?

Also asked as: E01, E02, E03, explanation screen, why this creator, creators left out.

E01 shows ranked creators with fit for each side, price against the brand's cap, flags and a count of who was left out. E02 "Why this creator" shows an AI-written sentence whose numbers are checked against the evidence ("3 numbers checked"), the evidence list and the two sides scored separately. E03 "Creators left out" shows every exclusion grouped by rule with readable reasons. See Chapter 11.7 (page 60) and Chapter 16.2 (page 79).

# What is the RAG knowledge assistant?

Also asked as: RAG, retrieval augmented generation, ask the documents, brand documents chatbot, knowledge base.

Brands upload product sheets and guidelines, and creators need answers from them. The RAG assistant answers only from the brand's own documents, cites the page it used, and says "not covered" when the documents do not say. On Supabase it serves 1,086 product sheets from 268 brands — 4,911 chunks, none missing an embedding. Components: multilingual-e5-small embeddings (384 dimensions), PostgreSQL 17 with pgvector (HNSW) plus full-text search, Groq for real users' data and Gemini flash-lite for synthetic documents, LangChain init_chat_model as the client, and text-layer PDF extraction. See Chapter 12 (page 61).

# How does RAG retrieval work?

Also asked as: hybrid search, vector search, keyword search, reciprocal rank fusion, chunking, RRF.

Each PDF is split by headings into chunks of at most 380 tokens that keep their page range and section title, and each chunk gets an E5 vector and a full-text entry. A question runs two searches — vector search for meaning and keyword search for exact words — and the lists are merged with reciprocal rank fusion (20 candidates each, RRF constant 30, top 5 kept). Access rules are enforced inside the SQL query, so one brand never sees another brand's documents. Test recall@5 was 0.997 (English 0.998, Hindi 0.997, Hinglish 0.990); keyword-only search, as on Azure, had recall@5 0.977; search time p95 100 ms. See Chapter 12.2–12.3 (pages 61–62).

# How does the RAG assistant avoid hallucinations?

Also asked as: hallucination, grounding, invented numbers, citations, safety of RAG answers.

Several guards keep answers grounded: a router refuses deception, account-access and private-data requests before any search; the prompt answers only from the retrieved excerpts; grounding checks make sure every number in the answer appears in a cited chunk and every citation is a retrieved chunk; a 5-second deadline returns a quoted answer (the best sentences from the documents) if the model is slow; and limits of 10 questions a minute and 100 a day per user protect the service. On 66 team-written questions there were 0 invented numbers and 66 / 66 valid citations. See Chapter 12.4–12.5 (page 62).

# What were the RAG results?

Also asked as: RAG evaluation, RAG accuracy, out of scope recall, RAG latency.

On 66 team-written questions with targets fixed before the run: invented numbers 0 (target 0, met); citation validity 66 / 66 (target 100 %, met); fully correct answers 34 / 44 = 77.3 % (target 70 %, met); out-of-scope recall 3 / 9 in the graded run and 8 / 9 after router fixes (target 0.90, nearly met); p95 latency 5.1 s and then 4.41 s (target under 3 s, not met because of the free-tier provider); retrieval recall@5 0.997. A cached answer returns in 81–176 ms. See Chapter 12.5 (page 62).

# What problems came up in RAG and how were they solved?

Also asked as: RAG issues, RAG challenges, Hindi tokenizer, slow answers, Gemini 503.

Problems and fixes: keyword search matched nothing for natural questions because every word was required — content words are now joined with OR, with English, Hindi and Hinglish stop-words; Hindi words split at vowel signs — tokenizer fixed after a unit test caught it; the first request after a restart took about 28 s — a warm-up builds the encoder and client once; slow model replies kept users waiting 16–20 s — a 5-second deadline with a quoted fallback; the fallback quoted the wrong sentences — it now scores sentences across all chunks; Gemini 503 errors — one retry inside the deadline and a re-run of the unchanged system; two migration heads — renumbered and merged before go-live. See Chapter 12.7 (page 64).

# How is LangChain used?

Also asked as: LangChain chains, LLM usage, AI text generation, explain_match_v1, proposal_draft_v1, agreement drafting.

Language models in BrandBridge AI never decide who matches — rules and stored scores do. Models only write text about facts they are given, through four LangChain chains: explain_match_v1 writes the E02 "In a sentence" explanation from scores, signals, rules and flags; proposal_draft_v1 drafts invitations (E05) and applications (C01); agreement_draft_v1 drafts C06 agreement clauses from the accepted proposal version, brand rules and guideline excerpts; campaign_parser_v1 reads briefs. If the model fails, each chain falls back to a template or rule-based output. See Chapter 13.1 (page 66).

# What guardrails protect the LLM outputs?

Also asked as: LLM safety, number check, fallback chain, data routing, Groq vs Gemini.

Every chain receives typed facts (a Pydantic object) and must return a JSON schema. A number check makes sure every number in the output exists in the facts — E02 shows "3 numbers checked". A fallback chain goes from the primary provider to a secondary provider to a template. Data routing sends real users' data only to Groq (zero data retention); synthetic data may use the free Gemini tier. Every call writes an ai_execution_logs row, and feature flags such as AI_CHAINS_ENABLED switch parts off without a deploy. See Chapter 13.2 (page 66).

# How is LangGraph used?

Also asked as: LangGraph workflow, agent, invitation workflow, human in the loop, 11 nodes, human approval.

Inviting a shortlist (screen E05) is an 11-node LangGraph graph with one human pause. Nodes: parse_campaign, validate_requirements, search_creators, load_cached_metrics, calculate_ml_match, calculate_semantic_similarity, combine_reciprocal, generate_explanation, retrieve_brand_guidelines (RAG, when enabled), human_approval and generate_proposal_draft. The graph reads stored match results without re-scoring, explains each creator, then pauses before node 11 with its state saved (waiting_for_approval). Only when the brand clicks Invite does it resume and write one draft per creator, saved as a DRAFT the brand can still edit. See Chapter 13.3 (page 67) and Figure 63.

# What were the LangChain and LangGraph results?

Also asked as: AI layer results, AI tests, latency of drafts, Groq speed.

The chains have 54 AI tests (unit, API and PostgreSQL) and LangGraph has 15 graph and route tests; the deal flows have 102 backend and 43 frontend tests. At go-live, real-data drafts on Groq take 1–3 s while synthetic data on Gemini takes 7–15 s (E05 drafts earlier took 5–19 s). No invitation is drafted before approval and no message is sent before the brand clicks Send. See Chapter 13.4 (page 70).

# How is Docker used in the project?

Also asked as: Docker images, containers, freeze image, local copies, dockerization.

Docker solved three problems. The research data image brandbridge-freeze:v1 (PostgreSQL 17 + pgvector with the frozen data, a read-only trainer role and split views) gives every teammate the same data on Windows (amd64) and Mac (arm64), with 25 start-up checks and a database bound to 127.0.0.1 only. Local and throwaway copies (pgvector/pgvector:pg17) allow safe experiments, migration tests and browser runs; integration tests use their own empty container. Application images brandbridge-api (Azure App Service) and brandbridge-worker (Azure Container Apps Job) are tagged by date and commit. The rule kept: experiments and backfills never write to production. See Chapter 14 (page 71).

# What Docker problems were solved?

Also asked as: Docker issues, large image, push timeout, multi-architecture.

The worker image with models baked in was 7.1 GB, so the models (about 477 MB) moved to Blob Storage and are downloaded and SHA-256 verified at run time. Push timeouts on a 1.41 GB layer were solved with a retry loop that skips finished layers. Teammates on Windows and Mac got a multi-architecture freeze image. The risk of exposing a database was removed by binding Compose to 127.0.0.1 and never pulling the data image from a registry. Images tagged by date and commit make any version easy to roll back. See Chapter 14.3 (page 72).

# How is BrandBridge AI deployed on Azure?

Also asked as: Azure deployment, cloud architecture, hosting, App Service, Static Web Apps, Container Apps.

BrandBridge AI runs in Microsoft Azure (Central India) with the database on Supabase. Resources: brandbridgeai-api on App Service B1 (Linux container, 1 core, 1.75 GB) for the FastAPI backend; a Static Web App (Free) for the React site at brandbridge-ai.com, built by GitHub Actions on every push; Container Registry Basic for the API and worker images; a Storage account with the model release; a Container Apps Job (1 vCPU / 2 GiB) that runs the content models every 5 minutes; Log Analytics with a 0.1 GB daily cap; and a ₹2,000 monthly budget alert. See Chapter 15.1 (page 73).

# How does the content-analysis job work on Azure?

Also asked as: scheduled job, Container Apps Job, worker in cloud, every 5 minutes.

Instead of an always-on worker (which would have cost ₹4,500–14,500 a month), a Container Apps Job starts every 5 minutes, checks the queue and exits at once if there is nothing to do. When there is work it downloads the model release from Blob Storage with its managed identity, verifies every file's SHA-256, analyses the queued creators and writes predictions to Supabase. A typical run takes about a minute with a peak memory of 1.72 GiB. The database URL and JWT secret are job secrets, never in the image. See Chapter 15.2 (page 73).

# How are new versions deployed?

Also asked as: deployment process, CI/CD, rollback, health check, deploy script.

Deployment steps: build the API image locally and tag it with the date and commit; push it to Azure Container Registry; point the App Service at the new tag and restart; check /health and /health/ready, rolling back automatically to the previous tag if either fails; check the log stream; enable new features by flipping the backend flag first and then the frontend flag (the website rebuilds on push). At go-live the database was backed up, migrations applied, feature flags switched on, a generate-all scoring run completed and every go-live check passed. See Chapter 15.3 (page 74).

# How much does BrandBridge AI cost to run?

Also asked as: monthly cost, Azure bill, pricing, budget, cost breakdown.

The whole system costs about ₹3,800–4,200 a month. App Service B1 is about ₹1,234 a month (₹1.71 an hour), Container Registry Basic about ₹480 (₹16 a day), the Container Apps Job between ₹0 and about ₹1,000 depending on run time, Blob Storage, Log Analytics and Static Web Apps about ₹1, and Supabase Pro about $25. Azure alone is about ₹1,700 a month, with a ₹2,000 budget alert. Gemini and Groq run on free tiers. See Chapter 15.4 (page 75).

# What Azure problems were solved?

Also asked as: Azure issues, registry permission error, ABAC, image pull unauthorized, deployment challenges.

Azure problems and fixes: an always-on worker would cost ₹4,500–14,500 a month — replaced by a scheduled job; docker push failed with "insufficient_scope" because the registry uses per-repository (ABAC) permissions — pushed with registry admin credentials and added repository writer and catalog lister roles; portal job creation failed with image pull unauthorised — created the job from the command line; the first two job runs failed without a database URL — secrets added; HTTP 403 downloading models — Storage Blob Data Reader granted to the job identity; database connection errors — the Supabase session pooler on port 5432; SAS tokens limited to 7 days — managed identity used instead. See Chapter 15.5 (page 75).

# What screens does the website have?

Also asked as: website pages, UI, screens list, brand screens, creator screens, frontend features.

The React website has separate screens for brands and creators, and one account can hold both roles. Screen codes: B for creator, C for creator deal flow, D for brand set-up, E for brand discovery and deals, F for the Wall. Account: sign-up, role menu and header search. Creator: B13 My profile, B04 / B17 Content insights, B10 Home, B11 Opportunities, B12 Campaign detail, B15 Ask and B16 Brand page. Brand: D05 Home, D06 Campaigns, D08 Check the brief, D09 Publish, D10 / D11 Brand profile and knowledge, E01 Ranked creators, E02 Why this creator, E03 Left out, E04 Creator profile. Deals: E05, E06 / C03, C01, C02, C04, C05, C06. Delivery: E07, C07, C08, E08. Community: F01–F05 the Wall. Every screen supports a dark theme. See Chapter 16 (page 77).

# What is the Wall?

Also asked as: community feature, open calls, social feed, F01.

The Wall (screens F01–F05) is the community part of BrandBridge AI: brands post open calls, results and updates, creators answer open calls, comment, like and follow. Answering an open call starts a proposal. See Chapter 16.5 (page 85).

# How does the role switch work?

Also asked as: dual role, one account two roles, switch between brand and creator, active role.

One account can hold a creator and a brand profile. The active role is stored on the server, so every screen and every API call knows who is acting; the role menu in the header switches between them. A profile is published once it is at least 60 % complete. See Chapter 16.1 (page 78).

# What were the biggest problems faced in the project?

Also asked as: challenges, difficulties, problems faced, solutions applied, what went wrong.

The report lists more than forty problems. Highlights: YouTube quota ran out and brand or faceless channels slipped in — unit budget, resumable collector and filters; category tangled with size — planned batch, Cramér's V 0.257 → 0.165; generated engagement "too perfect" — within-band percentiles; synthetic timestamps after T0 and brand taste across splits — clamping, a guard on every date column and a brand-grouped split; PKCE verifier lost, Meta rejecting localhost and an Instagram HTTP 400 — state in the database, a published-site redirect and one host per step; a bug that would have written 1,612 empty summaries — caught by a 26-check test; a geography rule that failed 202 good pairs — shadow runs and a rewrite; free-tier LLM timeouts — Groq for real data and a 5-second deadline; a 7.1 GB image and an expensive always-on worker — models in Blob and a scheduled job. See Chapter 17 (page 87).

# What lessons did the team learn?

Also asked as: lessons learned, takeaways, what would you do differently, advice for future teams.

Lessons from the report: freeze early — every result became reproducible the day the data was frozen; write the test protocol before training anything; keep AI on facts — rules and stored scores decide, models only write about given facts and their numbers are checked; put every new feature behind a flag, so work can be merged early and switched on in order at go-live; and measure the cost before choosing the architecture — a scheduled job cut the worker bill by an order of magnitude. The broader lesson: the hard parts of applied AI are clean, leak-proof data, honest evaluation, explanations people can trust and an engineering setup a small team can run. See Chapter 17 (page 88) and Chapter 19.4 (page 92).

# What are the limitations of the project?

Also asked as: weaknesses, limitations, what is missing, known issues, shortcomings.

Limitations listed in the report: the commercial data is generated from real context, and generated engagement is "too perfect"; the human test is small (596 pairs from 50 campaigns), so intervals are wide and the learned gain is just above zero; regional supply is thin (Marathi, Kannada, Gujarati), so those results are less certain; free-tier providers add latency, and the small API plan runs keyword-only retrieval; and the category drop on the content test points to label noise that needs a double-annotated gold set. See Chapter 19.2 (page 91).

# What is the future work?

Also asked as: next steps, roadmap, future improvements, what next.

Future work in order: collect gold data from real creators and brands and re-calibrate; learn from outcomes (accepted, delivered, rated) for the next scoring version; switch the content worker to the new A + C1 pipeline; build a blind, double-annotated test set and settle A versus C1 for category and commercial intent; use a paid or regional LLM tier and the E5 encoder on the API for lower latency and hybrid retrieval in production; move documents to Blob Storage with a shared cache and limits; add notifications and universal search; and add audience data and values vectors for the creator side. See Chapter 19.3 (page 91).

# How was the project tested?

Also asked as: testing, unit tests, integration tests, test coverage, QA, browser tests.

Testing ran at several levels: 1,404 unit, 85 integration and 200 frontend tests for profiles and knowledge; 102 backend and 43 frontend tests for the deal flows; 54 AI tests for the LangChain chains and 15 graph and route tests for LangGraph; integration tests on a throwaway PostgreSQL container; browser test runs with Playwright on local copies of Supabase; a 26-check local end-to-end test for the content models; 25 checks in the freeze image and 18 in the Parquet export; and go-live checks on Azure. See the Executive summary (page 3) and Chapter 13.4 (page 70).

# How does BrandBridge AI handle privacy and real users' data?

Also asked as: privacy, personal data, data protection, masking, GDPR-like care.

Real users' data is sent only to Groq, which has zero data retention; the free Gemini tier sees synthetic data only. In the freeze, e-mails became placeholder addresses, password hashes were replaced and personal details were masked in 395 bios, 16,449 captions and 58 brand descriptions. AI logs store the question only as a hash and never store document text. Tokens are encrypted and secrets are never in code. Screenshots in the report have test e-mail addresses blurred. See Chapter 2.4 (page 17) and Chapter 8.5 (page 34).

# What is the project assistant (this chatbot)?

Also asked as: how does this chatbot work, what are you, how do you answer, is this RAG.

This assistant uses the same RAG pipeline as the brand knowledge assistant, pointed at the BrandBridge AI final project report and this FAQ. Each question is searched in the report chunks (keyword search with report-specific synonyms, plus vector search where the encoder is available), the best excerpts are given to the language model with strict rules — answer only from the excerpts, copy numbers exactly, cite the pages — and the answer is checked so every number appears in a cited excerpt. If the model is slow or an answer fails the check, the assistant quotes the best sentences from the report instead.

# How does BrandBridge AI support Hindi and Hinglish?

Also asked as: Indian languages, multilingual, Hindi support, Hinglish briefs, regional languages.

Briefs are written in English, Hindi and Hinglish (12.4 % Hinglish in the data). The multilingual e5-small encoder understands Hindi and Hinglish, the RAG keyword search has Hindi and Hinglish stop-words and a fixed Devanagari tokenizer, and the RAG assistant replies in the language of the question. Output03 detects language groups (English, Hindi, Hinglish, other Indian, unclear). Regional-language creators are scarce, so regional languages are treated as preferred rather than hard requirements. See Chapters 9, 10 and 12.

# Why did the team choose these tools instead of alternatives?

Also asked as: why FastAPI, why Supabase, why pgvector, why not microservices, why not a vector database.

Choices from the report: a modular monolith instead of micro-services, because a five-person team gains more from one codebase and one transaction; vectors in PostgreSQL with pgvector next to the rows they describe, so there is no separate vector store to keep in sync; Python and FastAPI because the ML and LLM libraries are Python; multilingual e5-small because it is free, runs on CPU and understands Hindi and Hinglish; Groq for real data because of zero retention and 1–3 s answers; a scheduled Container Apps Job instead of an always-on worker because it costs far less; and the smallest Azure plans that do the job. See Chapters 2.2, 12.1 and 15.

# What is Data Studio?

Also asked as: labelling tool, annotation tool, human labels tool.

BrandBridge Data Studio is the team's own labelling tool. People used it to rate brand–creator pairs from both sides, producing the human labels for the matching model's final test (1,192 human ratings and 82 adjudicated pairs, giving 596 test pairs from 50 campaigns). See Chapter 11.5 (page 57).

# What are the screen codes like B11, E01 and C06?

Also asked as: screen naming, what is E05, what is D08, what is C07.

Screen codes come from the team's design file: B screens are for creators (for example B11 Opportunities, B12 Campaign detail, B17 Content insights), C screens are the creator's deal flow (C01 Apply, C02 Invitation, C04 Thread, C05 Accept, C06 Agreement, C07 Workspace, C08 Delivered), D screens are brand set-up (D05 Brand home, D06 Campaigns, D08 Check the brief, D09 Publish), E screens are brand discovery and deals (E01 Ranked creators, E02 Why this creator, E03 Left out, E04 Creator profile, E05 Invite, E06 Proposals, E07 Collaborations board, E08 Campaign results) and F screens are the Wall (F01–F05). See Chapter 16 (page 77).

# What is screen B03? What about codes that are not in the report?

Also asked as: B03, B01, B02, B05, B06, B07, B08, B09, B14, D01, D02, D03, D04, D07, what is B03 screen, unknown screen code, missing screen number.

The report does not describe a screen called B03 (nor B01, B02, B05–B09, B14, D01–D04 or D07). Screen codes follow the team's design file, and only the screens below appear in the report. Creator (B) screens in the report: B04 / B17 Content insights, B10 Home, B11 Opportunities, B12 Campaign detail, B13 My profile, B15 Ask and B16 Brand page. Brand set-up (D) screens: D05 Home, D06 Campaigns, D08 Check the brief, D09 Publish, D10 / D11 Brand profile and knowledge. See Chapter 16, Table 54 (page 77).

# What is the full list of screens and their codes?

Also asked as: screen inventory, Table 54, all screen codes, list of screens, B C D E F screens, screen map.

Table 54 lists every screen. Account: sign-up, role menu, header search. Creator profile: B13 My profile, B04 / B17 Content insights. Creator discovery: B10 Home, B11 Opportunities, B12 Campaign detail, B15 Ask, B16 Brand page. Brand set-up: D05 Home, D06 Campaigns, D08 Check the brief, D09 Publish, D10 / D11 Brand profile and knowledge. Brand discovery: E01 Ranked creators, E02 Why this creator, E03 Left out, E04 Creator profile. Deals: E05 Invite, E06 / C03 Proposals, C01 Apply, C02 Invitation, C04 Thread, C05 Accept, C06 Agreement. Delivery: E07 Board, C07 Workspace, C08 Delivered, E08 Results. Community: F01 Feed, F02 Open call, F03 New post, F04 Brand Wall, F05 My activity. Letters: B creator, C creator deal flow, D brand set-up, E brand discovery and deals, F the Wall. See Chapter 16 (page 77).

# What do the creator screens B10, B11, B12, B13, B15, B16 and B17 do?

Also asked as: creator screens, creator side UI, B10, B11, B12, B13, B15, B16, B17, B04.

B10 is the creator's Home. B11 Opportunities lists campaigns ranked by the same reciprocal score, with why each one suits the creator (Figure 81). B12 Campaign detail shows what the brand wants, what the creator would earn and the two-sided match (Figure 82). B13 My profile shows completeness, accounts, rates and availability; the profile becomes discoverable once published at 60 % or more (Figure 73). B04 / B17 Content insights show content areas, languages and paid share from the content models, post by post (Figure 79). B15 Ask lets a creator ask about a campaign's product, with answers citing the brand's product sheet (Figure 60). B16 is the brand's public page listing the rules and documents a creator can ask about (Figure 61). See Chapter 16.3 (pages 81–83).

# What is B13 My profile?

Also asked as: B13, creator profile screen, profile completeness, publish profile, 60 percent.

B13 My profile is the creator's own profile screen: completeness, connected accounts, rates and availability. The profile is discoverable by brands once it is published, and publishing needs a profile at least 60 % complete. See Figure 73 in Chapter 16.1 (page 78).

# What is B17 Content insights, and can a creator correct the model?

Also asked as: B17, B04, content insights, fix this post's topic, correct the model, creator feedback on labels.

B17 (and B04) Content insights shows what the content models learned: content areas, languages and paid share, post by post. A creator can use "Fix this post's topic" to correct the model; corrections are applied on the next run. See Figures 79 and 80 in Chapter 16.3 (pages 81–82).

# What are the brand screens D05, D06, D08, D09, D10 and D11?

Also asked as: brand screens, brand set-up, D05, D06, D08, D09, D10, D11, brand home, brand dashboard.

D05 Brand home shows what needs a decision, live campaigns, active collaborations and budget used (Figure 74). D06 Campaigns lists every brief with its state and its matched, invited and signed counts (Figure 75). D08 Check the brief shows everything the system read from the brief, each with its source words and a "Sure / Please check" badge; nothing is matched until the brand confirms (Figure 76). D09 is Publish, and D10 / D11 are the brand profile and its knowledge (documents) page. See Chapter 16.2 (pages 79–80) and Table 54 (page 77).

# What is D08 Check the brief?

Also asked as: D08, brief reader, confirm requirements, campaign parser, sure please check badge, human confirms brief.

D08 Check the brief shows everything the system read from the brand's plain-language brief — each requirement with its source words and a "Sure / Please check" badge. Nothing is matched until the brand confirms. The brief reader is the campaign_parser_v1 LangChain chain, with a rule-based reader as fallback. See Figure 76 (page 80) and Table 44 (page 66).

# What are E01, E02, E03 and E04?

Also asked as: E01, E02, E03, E04, ranked creators, why this creator, creators left out, creator profile brand view, brand discovery screens.

E01 Ranked creators shows the fit for each side, price against the cap, flags and a count of who was left out (Figure 77). E02 "Why this creator" shows the AI sentence, the evidence list and the two sides scored separately; its "In a sentence" card comes from explain_match_v1 and shows "3 numbers checked" (Figures 56 and 62). E03 "Creators left out" shows every exclusion grouped by rule, with counts and readable reasons (Figure 57). E04 is the creator profile as the brand sees it: what they make, recent work, rate card and availability (Figure 78). See Chapters 11.7 and 16.2 (pages 60, 80–81).

# What is E05 and how are invitations drafted?

Also asked as: E05, invite shortlist, invitation drafts, invite creators, LangGraph invite screen.

E05 is where a brand invites its shortlist. It runs the 11-node LangGraph invitation workflow: it reads the stored match results, explains each creator, optionally fetches brand guidelines through RAG, then pauses with the state saved. Only when the brand clicks Invite does it write one draft per creator, saved as a DRAFT invitation the brand can still edit; no message is sent before the brand clicks Send. See Chapter 13.3 (pages 67–68), Figures 63 and 64.

# What are the deal screens C01 to C08 and E06 to E08?

Also asked as: C01, C02, C03, C04, C05, C06, C07, C08, E06, E07, E08, deal flow screens, proposals, agreement, workspace, results.

Deals: C01 Apply (creator), C02 Invitation, C03 / E06 Proposals, C04 Thread (counter-offers), C05 Accept and C06 Agreement. C02 shows the offer against the creator's own rate card, the brand's AI-assisted message and "Why they picked you" (Figure 65). C06 is drafted by agreement_draft_v1, and every clause carries a source chip; template clauses are marked (Figure 66). Delivery: C07 Active workspace shows what is done, what is due next and the thread with the brand (Figure 83); C08 Delivered; E07 Collaborations board shows each collaboration in its column with dates and spend (Figure 84); E08 Campaign results shows rank, match, amount paid and rating for every creator (Figure 85). See Chapters 13 and 16.4 (pages 69, 83–84).

# What are the Wall screens F01 to F05?

Also asked as: F01, F02, F03, F04, F05, feed, open call, new post, brand wall, my activity, community screens.

The Wall screens are F01 Feed, F02 Open call, F03 New post, F04 Brand Wall and F05 My activity. F01 is the creator's feed with a brand's open call; answering an open call starts a proposal (Figure 86). The Wall supports open calls, results, comments and follows. See Table 54 (page 77) and Chapter 16.5 (page 85).

# How do header search and dark mode work?

Also asked as: search, global search, header search, dark theme, theme tokens, night mode.

Header search finds campaigns, creators and brands in one place, filtered by what the active role may see (Figure 87). Every screen supports a dark theme, and all colours come from theme tokens (Figure 88). See Chapter 16.6 (pages 85–86).

# What abbreviations and terms are used in the report?

Also asked as: abbreviations, acronyms, glossary, terms, Table 2, what does it stand for, full form.

Table 2 (page 11): Sb / Sc / Sr — brand-side utility, creator-side utility and their reciprocal (harmonic-mean) score. NDCG@5 — normalised discounted cumulative gain of the top five. Mutual NDCG@5 — NDCG@5 where a pair counts as relevant only if both sides rated it good. Eligibility-v4 — the 13 deterministic eligibility rules. scoring-v2 — the adopted scoring version with learned brand-side weights. Output01/02/03 — the three content models in production. A / C1 — the two systems of the new content pipeline. LoRA — low-rank adaptation. E5 — intfloat/multilingual-e5-small. RAG — retrieval-augmented generation. RRF — reciprocal rank fusion. ECE — expected calibration error. OAuth / PKCE — delegated sign-in and code-exchange protection. T0 — the freeze instant. Gold data — rows created by real users after T0. ACR, ACA, SWA — Azure Container Registry, Azure Container Apps, Azure Static Web Apps.

# What do Sb, Sc and Sr mean?

Also asked as: Sb, Sc, Sr, brand-side utility, creator-side utility, reciprocal score, full form of Sr.

Sb is the brand-side utility (how good the creator is for the brand), Sc is the creator-side utility (how good the campaign is for the creator) and Sr is their reciprocal score, the harmonic mean Sr = 2·Sb·Sc / (Sb + Sc). See Abbreviations (page 11) and Chapter 11.1 (page 53).

# What is T0?

Also asked as: T0, freeze instant, freeze time, cut-off time, what is the freeze date.

T0 is the freeze instant, 6 Nov 2026 21:21:12 UTC. All data up to T0 was frozen into one dataset (239,874 rows); rows created by real users after T0 are gold data, kept for the final test only. See Abbreviations (page 11) and Chapter 8.5 (page 34).

# What is RRF (reciprocal rank fusion)?

Also asked as: RRF, reciprocal rank fusion, hybrid search merge, how are vector and keyword results combined.

RRF (reciprocal rank fusion) merges a vector search and a keyword search by rank. In the RAG assistant, 20 candidates are taken from each search, merged with RRF constant 30, and the top 5 are kept. See Abbreviations (page 11) and Chapter 12.3 (page 62).

# What is ECE?

Also asked as: ECE, expected calibration error, calibration, confidence calibration.

ECE (expected calibration error) measures how far a model's confidence is from its real accuracy; lower is better. The content-model protocol set a hard limit of calibration error ≤ 0.05, and every chosen system reached an expected calibration error of 0.004–0.021 after temperature scaling. See Abbreviations (page 11), Chapter 10.3 (page 46) and Table 33 in Chapter 10.4 (page 50).

# What are LoRA, E5, A and C1?

Also asked as: LoRA full form, what is E5, e5-small, what is A and C1, low-rank adaptation, multilingual-e5-small.

LoRA (low-rank adaptation) trains small adapter weights on top of a frozen model. E5 is intfloat/multilingual-e5-small, a 384-dimensional sentence encoder that understands Hindi and Hinglish. A and C1 are the two systems of the new content pipeline: A is TF-IDF + logistic regression, and C1 is LoRA-tuned e5-small. See Abbreviations (page 11) and Chapter 10.3 (page 46).

# What are OAuth, PKCE, ACR, ACA and SWA?

Also asked as: OAuth, PKCE, ACR, ACA, SWA, Azure abbreviations, Azure Container Registry, Container Apps, Static Web Apps.

OAuth is the standard delegated sign-in used to connect YouTube and Instagram; PKCE protects the code exchange. ACR is Azure Container Registry, ACA is Azure Container Apps and SWA is Azure Static Web Apps. See Abbreviations (page 11).

# What is scoring-v2?

Also asked as: scoring-v2, scoring version, adopted model, E5b-brand, learned brand weights.

scoring-v2 is the adopted scoring version with learned brand-side weights. It is E5b-brand on the model ladder, which reached mutual NDCG@5 0.650 on the final test. See Abbreviations (page 11) and Chapter 11.6 (page 57).

# What documents can a brand upload, and what are they used for?

Also asked as: brand documents, product sheets, guidelines PDF, upload documents, knowledge documents, which files, document types.

Brands upload product sheets and guidelines (PDFs) — during set-up the brand adds its company profile, a guidelines PDF and its social accounts. Creators can then ask questions answered from those documents, such as "Is a trial session included?" or "Can I mention competitor prices?", instead of reading a 12-page PDF for every campaign. PDF extraction reads the text layer with section headings and page numbers; product sheets have a text layer, and scanned PDFs fail cleanly. Guideline excerpts are also used when drafting agreements (agreement_draft_v1) and can be fetched in the E05 invitation workflow. See Chapters 2.1, 12.1 and 13 (pages 15, 61, 66–67).

# How are documents ingested and chunked?

Also asked as: ingestion, chunking, chunk size, how documents are stored, embeddings for documents, 4,911 chunks.

Each PDF is split into sections by its headings, then into chunks of at most 380 tokens that keep their page range and section title. Every chunk gets an E5 vector and a full-text index entry, stored in PostgreSQL with pgvector — no separate vector store. On Supabase the assistant serves 1,086 product sheets from 268 brands — 4,911 chunks, none missing an embedding (32 MB). A backup was taken and a restore tested before the migration. See Chapter 12.2 (pages 61–62).

# Who can see which documents?

Also asked as: document access control, document security, can a brand see another brand's documents, creator document access, permissions.

Access is enforced inside the SQL query: a creator only sees documents of brands whose campaigns they are linked to, and one brand never sees another brand's documents. A brand can see and manage its own documents from its knowledge page. See Chapter 12.3 (page 62) and 12.6 (page 63).

# How does a creator ask about a brand's documents?

Also asked as: ask about their rules, B15, B16, ask the brand's documents, knowledge assistant in the product, where is the document chat.

A creator opens a campaign and clicks "Ask about their rules". The answer appears with its source chips (B15, Figure 60). The brand's public page B16 lists the rules and documents a creator can ask about (Figure 61). The brand sees and manages the same documents from its knowledge page. See Chapter 12.6 (pages 63–64).

# What happens when the documents do not answer a question?

Also asked as: not covered, unanswerable question, documents do not say, out of scope, refusal, harmful requests.

The assistant answers only from the brand's own documents, cites the page it used, and says "not covered" when the documents do not say. A router runs first and refuses requests for deception, account access or private data before any search. See Chapters 12.1 and 12.4 (pages 61–62).

# What limits and fallbacks does the document assistant have?

Also asked as: rate limits, questions per day, cache, timeout, 5 second deadline, quoted answer, fallback answer, knowledge_answer_v1.

One prompt (knowledge_answer_v1) answers in at most 120 words, only from the five retrieved chunks, citing each claim. Grounding checks require every number to appear in a cited chunk and every citation to point to a retrieved chunk. A hard 5-second deadline applies: if the model is slow, the user gets a quoted answer — the best sentences from the documents. Limits are 10 questions a minute and 100 a day per user, and answers are cached for a day (a cache hit returns in 81–176 ms). See Chapter 12.4 (page 62).

# Which components does the document assistant use?

Also asked as: RAG components, Table 40, embedding model, vector database, which LLM for RAG, PDF extraction.

Table 40: embedding model intfloat/multilingual-e5-small (384 dimensions, pinned revision) — free, runs on CPU, understands Hindi and Hinglish; PostgreSQL 17 + pgvector 0.8 (HNSW) and full-text search — one database, access rules in SQL; Gemini flash-lite for synthetic documents and Groq for real users' data; LangChain init_chat_model as one LLM client for every text feature; and text-layer PDF extraction with section headings and page numbers. See Chapter 12.1 (page 61).

# How accurate is document retrieval?

Also asked as: recall@5, retrieval quality, Table 41, search time, retrieval accuracy, keyword-only recall.

Table 41: test recall@5 (run once) 0.997 — English 0.998, Hindi 0.997, Hinglish 0.990. The final set-up on dev (hybrid) reached recall@5 0.995 and recall@1 0.728. Keyword-only on dev (as on the small Azure plan) reached recall@5 0.977. Search time was p50 58 ms and p95 100 ms. See Chapter 12.3 (page 62).

# How was the document assistant evaluated?

Also asked as: RAG evaluation, Table 42, 66 questions, RAG targets, fully correct answers, out-of-scope recall, RAG latency.

It was evaluated on 66 team-written questions (44 answerable, plus out-of-scope and "not covered" items), with targets fixed before the run. Run 2 (graded): 0 invented numbers, citation validity 66 / 66, fully correct answers 34 / 44 = 77.3 % (target ≥ 70 %), out-of-scope recall 3/9, p95 latency 5.1 s (p50 2.3 s). Run 3 after adding router categories: out-of-scope recall 8 / 9 = 0.889 and p95 4.41 s. The latency target of under 3 s was not met because of the free-tier provider. See Chapter 12.5 (pages 62–63).

# What were the YouTube and data-collection challenges?

Also asked as: YouTube quota problem, faceless channels, brand channels, regional language creators scarce, collection challenges.

The YouTube quota ran out and brand or faceless channels slipped in, because of unbudgeted search calls (100 units each) and weak filters; the fix was an explicit unit budget, resumable state, brand and faceless filters and verified language. Regional-language creators were too few (28 of 200 slots) because they are genuinely scarce in search results; language was treated as preferred, not hard, and those slices are reported separately. Search also returned big food and travel channels but small music channels, tangling category with size (Cramér's V 0.257); a planned batch into empty category × size cells brought it to 0.165. See Chapter 17.1 (page 87).

# What were the social-login and Instagram challenges?

Also asked as: PKCE verifier lost, Meta localhost redirect, HTTP 400, Instagram tester on phone, Devanagari hashtags, OAuth problems.

The PKCE verifier was lost after a restart because it was kept in process memory — state and verifier now live in the database, single use. Meta rejects localhost redirects and returned HTTP 400 on the exchange (provider policy, mixed endpoint families) — a published-site redirect forwards the code, with the correct hosts per step. Instagram tester invitations are only shown on the Instagram website, so onboarding says to accept on a desktop browser. Devanagari hashtags were stored as fragments (97.6 %) because adapters cut tags at the first vowel sign; new preprocessing reads full tags from the caption. See Chapter 17.1 (page 87).

# What were the data-preparation and evaluation challenges?

Also asked as: timestamps after T0, leak guard failed, LEAST NULL, protecting the test set, re-tuning after test, provider overload during test, evaluation honesty.

401 synthetic timestamps after T0 failed the leak guard because generators wrote future dates; they were clamped to T0 in exports and the guard was extended to every date column. The first clamp turned empty timestamps into T0 (LEAST() with NULL); it was fixed with CASE WHEN col > T0 and a byte-identical re-export check. Random or campaign splits would leak brand taste, so the split is by brand group (25 % test share). Fixes could have damaged the frozen test set, so dry runs, backups, idempotent steps and a protected list kept 50 / 50 test campaigns unchanged. A free-tier LLM overloaded during a run, so the unchanged system was re-run once and both runs reported. To avoid re-tuning after seeing test numbers, the protocol was locked by hash and the test read once by a script. See Chapter 17.2 (page 87).

# What were the model, matching and AI challenges?

Also asked as: 1,612 empty summaries, category mapping, match storage size, 284 MB, slow AI drafts, category below production, model problems.

A bug would have written 1,612 empty creator summaries (creators nobody had analysed were treated as "stale"); the 26-check end-to-end test caught it and they show as "pending". The geography rule failed 202 good pairs and was rewritten; the content-type rule was too strict and now the main deliverable decides. Accepted categories matched only 2 % of campaigns because of two vocabularies; a mapping table to the creator taxonomy fixed it. Match storage was 284 MB because every evidence row was stored per pair; slim storage brought it to 37 MB. Slow AI drafts (5–19 s) and provider errors came from free-tier Gemini timeouts and 503s; Groq is used for real data, Gemini as fallback for synthetic data, and a template last. Category on test was slightly below production (−0.026), likely one noisy label batch, kept as an open question. See Chapter 17.3 (page 88).

# What were the engineering and deployment challenges?

Also asked as: migration heads, 7.1 GB image, always-on worker cost, registry permissions, ABAC, empty card, 28 second first request, duplicate pull requests.

Two migration heads after parallel branches were renumbered and merged into one head before go-live. A 7.1 GB worker image (models baked in) was replaced by models in Blob Storage, verified by SHA-256 at run time. An always-on 24/7 worker was too expensive, so a scheduled job runs every 5 minutes and exits when idle. Registry push and pull were refused because of per-repository (ABAC) permissions; admin credentials and a catalog lister role fixed it. An empty card in the first browser test came from a missing frontend feature flag; flags are now documented per screen. The first request after a restart took about 28 s, fixed with a warm-up at start-up. Duplicate pull requests from parallel work streams were closed or retargeted to main. See Chapter 17.4 (page 88).

# What were the LangChain and LangGraph challenges?

Also asked as: openai_compatible provider, Gemini 403, free tier not available, known issues, LangGraph timestamps, invite during re-score.

LangChain has no provider called "openai_compatible", so an adapter maps it to the OpenAI provider with the provider's base URL. Gemini returned 403 "free tier not available for this project", fixed with a new AI Studio project and key. Gemini timeouts and 503s made drafts slow (5–19 s), so Groq became primary for real data. Two items were recorded as known: inviting while a publish re-score is running failed on a missing score id, and LangGraph step rows shared a timestamp and looked out of order in the database viewer. See Table 47 in Chapter 13.4 (page 70).

# What were the RAG (document assistant) challenges?

Also asked as: RAG problems, keyword search matched nothing, Hindi tokenizer, Gemini 503, quoted fallback wrong sentences, slow replies, Table 43.

Keyword search matched nothing for natural questions because every word was required (AND); content words are now joined with OR, with English, Hindi and Hinglish stop-words. Hindi words split wrongly because Devanagari vowel signs were treated as separators; the tokenizer was fixed (found by a unit test). The first request after a restart took about 28 s; a warm-up builds the encoder and chat client once. Slow replies kept users waiting 16–20 s (8 s timeout plus a silent retry); now a 5 s hard deadline with a quoted answer as fallback. The quoted fallback picked the wrong sentences; it now scores sentences across all chunks and ignores title words. Harmful requests got quoted text, so router rules were added. Two migration heads were merged before go-live. See Chapter 12.7 (pages 64–65).

# What does the project look like in numbers?

Also asked as: project at a glance, key numbers, statistics, Table 4, how many creators, how many tests, how big.

Table 4: 1,648 creators in the frozen dataset; 326 brands and 648 campaigns; 239,874 rows frozen at T0; 98,377 labelled posts from 1,601 creators for content models; 7 content dimensions predicted; 13 eligibility rules (eligibility-v4); 7 + 7 brand and creator features; 596 human-labelled test pairs from 50 campaigns; 1,086 product sheets for RAG (4,911 chunks); 4 LangChain chains and 11 LangGraph nodes; 1,404 backend unit tests (latest run); monthly running cost about ₹3,800–4,200. See Chapter 1.4 (page 13).

# How is the report organised?

Also asked as: report structure, chapters, table of contents summary, which chapter covers what, Table 5.

Chapters 1–2: the problem, the idea, the journey of a brand, campaign and creator, and the architecture. Chapters 3–7: data, social connection, YouTube Data API v3, YouTube Analytics API and the Instagram API. Chapters 8–9: data preparation and exploratory data analysis. Chapters 10–13: content models, the matching model, RAG, LangChain and LangGraph. Chapters 14–16: Docker, Azure deployment and the website screen by screen. Chapters 17–19: problems and solutions, tools used, and conclusion and future work. See Chapter 1.5 (page 13).

# What are the four problems BrandBridge AI set out to solve?

Also asked as: Table 3, one-sided discovery, messy briefs, black-box results, slow deal-making.

Table 3: one-sided discovery — brands rank by followers and creators get irrelevant offers; BrandBridge scores every pair from both sides and ranks by the harmonic mean. Messy briefs — budgets, dates and deliverables hidden in free text; it reads the brief, shows what it understood and asks the brand to confirm. Black-box results — no reason why a creator is shown or left out; it names the rule behind every exclusion and checks every AI number. Slow deal-making — offers and agreements spread over chat and email; one flow: invite → negotiate → agree → deliver → pay → rate. See Chapter 1.1 (page 12).

# What happens at each step of the user journey?

Also asked as: Table 6, journey steps, join connect understand confirm match explain invite agree deliver, step by step flow.

Table 6 has nine steps. 1 Join — one account, two roles. 2 Connect — brand adds company profile, guidelines PDF and social accounts; creator connects YouTube / Instagram and sets rates, availability and preferences, via secure OAuth. 3 Understand — the brief reader suggests requirements and content models label the creator's posts. 4 Confirm — the brand confirms every requirement and the creator publishes (≥ 60 % complete). 5 Match — 13 rules, Sb and Sc, harmonic mean Sr; E01 for the brand, B11 for the creator. 6 Explain — E02, E03, B12 and "Ask about their rules". 7 Invite — E05 with LangGraph drafts; creator applies (C01) or receives an invitation (C02). 8 Agree — proposals (E06), counter and accept (C04, C05), agreement (C06). 9 Deliver — E07, E08, C07, C08; outcomes and ratings are stored as learning signals. See Chapter 2.1 (pages 14–15).

# What states does a proposal go through?

Also asked as: proposal states, deal lifecycle, DRAFT SUBMITTED COUNTERED ACCEPTED, collaboration states, state machine.

A proposal moves from DRAFT to SUBMITTED and then to COUNTERED, ACCEPTED, REJECTED or WITHDRAWN; every counter-offer creates a new version and earlier versions are never edited. Accepting a proposal creates a collaboration, which moves through agreement, production, review and completion, with payment and two-way ratings at the end. See Chapter 2.3 (page 17) and Figure 4.

# What are the four LangChain chains?

Also asked as: explain_match_v1, proposal_draft_v1, agreement_draft_v1, campaign_parser_v1, chains list, Table 44.

Table 44: explain_match_v1 writes the E02 "In a sentence" card from whole-percent scores, signals, rules and flags (if the model fails, the card is hidden and the evidence list is still shown). proposal_draft_v1 drafts invitations and applications on E05 and C01 (fallback: a template letter). agreement_draft_v1 drafts the C06 agreement from template clauses, the accepted proposal version, brand rules and guideline excerpts (fallback: template clauses). campaign_parser_v1 is the brief reader (fallback: a rule-based reader). See Chapter 13.1 (page 66).

# What tools and technologies were used, by area?

Also asked as: Table 59, tools used, libraries, frameworks, languages, cloud services, testing tools.

Table 59: languages Python 3.12, TypeScript and SQL; backend FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg 3, Uvicorn and JWT auth; frontend React 18, TypeScript, Vite 5, React Router, TanStack Query and shadcn/ui on Tailwind and Radix; database PostgreSQL 17, pgvector 0.8 (HNSW), full-text search and Supabase Pro; ML scikit-learn, NumPy, pandas, PyTorch, Hugging Face Transformers and LoRA adapters; embeddings intfloat/multilingual-e5-small; LangChain and LangGraph; Groq and Google Gemini flash-lite; YouTube Data API v3, YouTube Analytics API, Instagram API with Instagram Login and Bluesky AT Protocol; Parquet, Matplotlib and Google Colab (T4 / L4 GPUs); BrandBridge Data Studio for labelling; Docker, Docker Compose and Buildx; Azure App Service, Container Apps Jobs, Container Registry, Blob Storage, Static Web Apps, Log Analytics and Cost Management; pytest, ruff, Playwright and GitHub Actions. See Chapter 18 (page 90).
