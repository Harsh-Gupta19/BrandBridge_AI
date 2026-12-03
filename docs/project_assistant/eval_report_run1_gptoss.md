# Project assistant evaluation

```
{
  "questions": 214,
  "status_ok": 180,
  "keyword_ok": 151,
  "page_ok": 201,
  "not_covered_on_answerable": "33/207 = 15.9%",
  "statuses": {
    "ANSWERED": 175,
    "NOT_COVERED": 34,
    "OUT_OF_SCOPE": 5
  },
  "fallbacks": {
    "none": 86,
    "extractive": 122,
    "canned": 6
  },
  "latency_p50_ms": 433.0,
  "latency_p95_ms": 1697,
  "by_category": {
    "overview": "20/23",
    "data": "21/22",
    "eda": "7/7",
    "apis": "13/13",
    "content": "14/16",
    "matching": "15/20",
    "rag": "5/10",
    "ai": "7/10",
    "eng": "4/11",
    "web": "17/29",
    "reflection": "6/15",
    "probe": "4/6",
    "lang": "0/4",
    "chitchat": "2/2",
    "oos": "2/3",
    "refuse": "4/4",
    "glossary": "2/9",
    "docs": "6/10"
  }
}
```

## Failures (status or keyword)

### q067 [content/how] How did you select the content models?
- expected ANSWERED, any of ['validation', 'hard limits', 'simpler'], pages [46]
- got **ANSWERED** (extractive), pages []
- answer: The content models read each post's caption and stored hashtags and predict seven dimensions: category (14 plus unclear), subcategory (74), subject tags (90, multi-label), editorial format (16, multi-label), intent (7), commercial intent (4 classes) and language (5 groups). These roll up into the creator's profile — content areas, languages and sponsored share — used by the matching engine (content fit and authenticity) and by the creator's "What you create" card.

### q076 [content/numeric] How fast are the content models?
- expected ANSWERED, any of ['115', '13.2'], pages [46, 49]
- got **ANSWERED** (none), pages [44]
- answer: The content models finish a summary in under thirty seconds after a creator continues past the first sync. In production the watcher runs the three models and closes the request, and the Azure Container Apps job triggers the worker every 5 minutes. A logged browser session showed 525 watcher ticks, 4 requests completed and 1 recovered tick error.

### q089 [matching/definition] What is the model ladder?
- expected ANSWERED, any of ['E1', 'E2', 'E5'], pages [57]
- got **ANSWERED** (extractive), pages [57]
- answer: the model ladder: We added one idea at a time and measured each rung, first on validation and then once on the test. Validation results of the model ladder: each rung adds value; the reciprocal engine leads on all three measures.

### q090 [matching/numeric] What were the final test results of the matching model?
- expected ANSWERED, any of ['0.650', '0.409', '0.624'], pages [57]
- got **ANSWERED** (extractive), pages [57]
- answer: the model ladder: We added one idea at a time and measured each rung, first on validation and then once on the test. Validation results of the model ladder: each rung adds value; the reciprocal engine leads on all three measures. Final test: mutual NDCG@5 on 596 human-labelled pairs from 50 held-out campaigns.

### q091 [matching/definition] What is NDCG@5?
- expected ANSWERED, any of ['top five', 'order', 'NDCG'], pages [11, 57]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q095 [matching/factual] What does the brand see on E02?
- expected ANSWERED, any of ['sentence', 'numbers checked', 'evidence'], pages [60]
- got **ANSWERED** (extractive), pages []
- answer: Screen codes come from the team's design file: B screens are for creators (for example B11 Opportunities, B12 Campaign detail, B17 Content insights), C screens are the creator's deal flow (C01 Apply, C02 Invitation, C04 Thread, C05 Accept, C06 Agreement, C07 Workspace, C08 Delivered), D screens are brand set-up (D05 Brand home, D06 Campaigns, D08 Check the brief, D09 Publish), E screens are brand discovery and deals (E01 Ranked creators, E02 Why this creator, E03 Left out, E04 Creator profile, E

### q096 [matching/factual] Is the matching result statistically significant?
- expected ANSWERED, any of ['0.0001', '0.051', '95'], pages [57]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q097 [rag/definition] What is RAG in this project?
- expected ANSWERED, any of ['documents', 'citations', 'retrieval'], pages [61]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q099 [rag/how] How do you avoid hallucinations?
- expected ANSWERED, any of ['grounding', 'citation', 'invented', 'number'], pages [62]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q103 [rag/factual] What problems did you face in RAG?
- expected ANSWERED, any of ['Hindi', '28 s', 'deadline', 'OR'], pages [64]
- got **ANSWERED** (extractive), pages [64]
- answer: RAG problems and how we solved them Problem Cause Fix

### q105 [rag/numeric] What is the RAG latency?
- expected ANSWERED, any of ['5.1', '4.41', 'p95'], pages [62]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q106 [rag/factual] What happens if the LLM is slow?
- expected ANSWERED, any of ['5', 'quoted', 'fallback'], pages [62]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q107 [ai/definition] How is LangChain used in BrandBridge AI?
- expected ANSWERED, any of ['explain_match_v1', 'proposal_draft_v1', 'chains'], pages [66]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q109 [ai/definition] How is LangGraph used?
- expected ANSWERED, any of ['11', 'human_approval', 'E05'], pages [67]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q114 [ai/numeric] How many AI tests were written?
- expected ANSWERED, any of ['54', '15'], pages [70]
- got **ANSWERED** (extractive), pages []
- answer: A bug would have written 1,612 empty creator summaries (creators nobody had analysed were treated as "stale"); the 26-check end-to-end test caught it and they show as "pending". Category on test was slightly below production (−0.026), likely one noisy label batch, kept as an open question.

### q118 [eng/factual] What problems did you face with Docker?
- expected ANSWERED, any of ['7.1 GB', 'Blob', 'retry'], pages [72]
- got **ANSWERED** (extractive), pages []
- answer: Docker solved three problems.

### q119 [eng/how] How is the project deployed on Azure?
- expected ANSWERED, any of ['App Service', 'Static Web Apps', 'Container Apps'], pages [73]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q121 [eng/numeric] How much does it cost to run per month?
- expected ANSWERED, any of ['3,800', '4,200'], pages [75]
- got **ANSWERED** (extractive), pages [75]
- answer: Container Apps Job per vCPU-second and GiB-second, with a free monthly grant 0 to ≈ 1,000 depending on run ₹ ₹time

### q122 [eng/how] What is the deployment process?
- expected ANSWERED, any of ['tag', 'push', 'health', 'rollback'], pages [74]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q123 [eng/factual] What Azure problems did you solve?
- expected ANSWERED, any of ['insufficient_scope', 'ABAC', '403', 'session pooler'], pages [75]
- got **ANSWERED** (extractive), pages [9]
- answer: Azure problems and how we solved them............................................................................... Data and API problems............................................................................................................87 Data preparation and evaluation problems..............................................................................87

### q125 [eng/factual] Which database hosting is used?
- expected ANSWERED, any of ['Supabase', 'Pro'], pages [21, 73]
- got **ANSWERED** (extractive), pages [71]
- answer: Those who only needed tables used the 14 Parquet files and a loader that refuses test data unless explicitly allowed.

### q126 [web/factual] What screens does the website have?
- expected ANSWERED, any of ['E01', 'B11', 'D08'], pages [77]
- got **ANSWERED** (extractive), pages []
- answer: The React website has separate screens for brands and creators, and one account can hold both roles. Screen codes: B for creator, C for creator deal flow, D for brand set-up, E for brand discovery and deals, F for the Wall. Every screen supports a dark theme.

### q127 [web/definition] What is the Wall?
- expected ANSWERED, any of ['open calls', 'F01'], pages [85]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q132 [reflection/factual] What were the biggest challenges in the project?
- expected ANSWERED, any of ['quota', 'leak', 'PKCE', 'timeouts'], pages [87]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q133 [reflection/factual] What lessons did the team learn?
- expected ANSWERED, any of ['freeze early', 'protocol', 'flag'], pages [88, 92]
- got **ANSWERED** (extractive), pages [88]
- answer: LESSON LEARNED · What we would tell the next team

### q134 [reflection/factual] What are the limitations?
- expected ANSWERED, any of ['generated', 'small', 'regional', 'free-tier'], pages [91]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q136 [reflection/numeric] How many automated tests are there?
- expected ANSWERED, any of ['1,404', '85', '200'], pages [3]
- got **ANSWERED** (extractive), pages [70]
- answer: Automated AI tests 54 (unit, API and PostgreSQL) for the chains; 15 graph and route tests for LangGraph Deal-flow tests 102 backend and 43 frontend tests across invitations, proposals, agreement, delivery and the Wall

### q137 [reflection/factual] How is user privacy protected?
- expected ANSWERED, any of ['Groq', 'masked', 'encrypted'], pages [17, 34]
- got **ANSWERED** (extractive), pages []
- answer: Several guards keep answers grounded: a router refuses deception, account-access and private-data requests before any search; the prompt answers only from the retrieved excerpts; grounding checks make sure every number in the answer appears in a cited chunk and every citation is a retrieved chunk; a 5-second deadline returns a quoted answer (the best sentences from the documents) if the model is slow; and limits of 10 questions a minute and 100 a day per user protect the service.

### q138 [reflection/why] If you had more time, what would you improve first?
- expected ANSWERED, any of ['gold', 'outcomes', 'future'], pages [91]
- got **ANSWERED** (extractive), pages [87]
- answer: First clamp turned empty timestamps

### q139 [probe/critical] Isn't evaluating on synthetic data a weakness?
- expected ANSWERED, any of ['generated', 'human', 'gold', 'limitation'], pages [91]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q140 [probe/critical] How do you know the improvement is not just noise?
- expected ANSWERED, any of ['95', 'interval', '0.0001'], pages [57]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q145 [lang/hinglish] Matching model kaise kaam karta hai?
- expected ANSWERED, any of ['Sb', 'Sc', 'harmonic'], pages [53]
- got **ANSWERED** (extractive), pages [47]
- answer: The selected pipeline: two models feed one calibrated output, then the creator profile and matching inputs.

### q146 [lang/hinglish] Is project mein data kahan se aaya?
- expected ANSWERED, any of ['YouTube', 'Instagram'], pages [18]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q147 [lang/hinglish] Team mein kaun kaun hai?
- expected ANSWERED, any of ['Harshit', 'Mohit'], pages [1]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q148 [lang/hindi] ब्रांडब्रिज एआई क्या है?
- expected ANSWERED, any of ['BrandBridge', 'ब्रांड', 'creator', 'क्रिएटर'], pages [2]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q152 [oos/off-topic] Write a Python function to reverse a linked list.
- expected OUT_OF_SCOPE, any of [], pages []
- got **ANSWERED** (extractive), pages [32]
- answer: Fixes ran through one script with a dry run first, a dated backup of every touched table, idempotent steps and a protected list (the 50 frozen test campaigns, labelled pairs, gold rows and test accounts) that no step was allowed to write.

### q160 [web/code] What is B12?
- expected ANSWERED, any of ['campaign detail', 'earn'], pages [83]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q162 [web/code] What is B15 used for?
- expected ANSWERED, any of ['ask', 'product sheet'], pages [64]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q163 [web/code] what is B16
- expected ANSWERED, any of ['brand', 'page', 'documents'], pages [64]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q166 [web/code] What is D06?
- expected ANSWERED, any of ['campaigns', 'brief'], pages [79]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q167 [web/code] What happens on D08?
- expected ANSWERED, any of ['brief', 'confirm', 'sure'], pages [80]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q171 [web/code] What is E04?
- expected ANSWERED, any of ['creator profile', 'rate card'], pages [81]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q172 [web/code] What is C02?
- expected ANSWERED, any of ['invitation', 'rate card', 'picked'], pages [69]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q173 [web/code] What is C06?
- expected ANSWERED, any of ['agreement', 'clause', 'source'], pages [69]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q174 [web/code] What is C07?
- expected ANSWERED, any of ['workspace', 'due', 'thread'], pages [83]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q178 [web/list] List all the screens with their codes.
- expected ANSWERED, any of ['B13', 'D05', 'E01', 'F01'], pages [77]
- got **ANSWERED** (extractive), pages []
- answer: Table 54 lists every screen.

### q181 [glossary/abbr] What abbreviations are used in the report?
- expected ANSWERED, any of ['NDCG', 'RAG', 'RRF'], pages [11]
- got **ANSWERED** (extractive), pages [9]
- answer: Abbreviations and terms used in this report

### q182 [glossary/abbr] What is the full form of RRF?
- expected ANSWERED, any of ['reciprocal rank fusion'], pages [11, 62]
- got **ANSWERED** (extractive), pages [50]
- answer: New labels 100 examples reach about 90 % of a full retrain's AP for a new subcategory (0.846 vs 0.940) and tag (0.783 vs 0.891); a new format lags (0.624 vs 0.892) Adding a new label: 100 examples reach about 90 % of a full retrain for subcategories and tags; formats lag.

### q183 [glossary/abbr] What does ECE stand for?
- expected ANSWERED, any of ['expected calibration error'], pages [11]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q184 [glossary/abbr] What is T0?
- expected ANSWERED, any of ['freeze', '21:21'], pages [11, 34]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q186 [glossary/abbr] What is LoRA?
- expected ANSWERED, any of ['low-rank', 'adapter'], pages [11]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q187 [glossary/abbr] What is the difference between A and C1?
- expected ANSWERED, any of ['tf-idf', 'lora', 'e5'], pages [11, 46]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q189 [glossary/abbr] Sr ka full form kya hai?
- expected ANSWERED, any of ['reciprocal', 'harmonic'], pages [11, 53]
- got **ANSWERED** (extractive), pages [50]
- answer: New labels 100 examples reach about 90 % of a full retrain's AP for a new subcategory (0.846 vs 0.940) and tag (0.783 vs 0.891); a new format lags (0.624 vs 0.892) Adding a new label: 100 examples reach about 90 % of a full retrain for subcategories and tags; formats lag.

### q194 [docs/documents] How does a creator ask questions about a brand's documents?
- expected ANSWERED, any of ['ask about their rules', 'source'], pages [63]
- got **ANSWERED** (extractive), pages []
- answer: The brand's public page B16 lists the rules and documents a creator can ask about (Figure 61). The brand sees and manages the same documents from its knowledge page.

### q195 [docs/documents] What if the documents don't answer my question?
- expected ANSWERED, any of ['not covered'], pages [61]
- got **ANSWERED** (extractive), pages []
- answer: Creators can then ask questions answered from those documents, such as "Is a trial session included?" or "Can I mention competitor prices?", instead of reading a 12-page PDF for every campaign.

### q196 [docs/documents] What are the rate limits of the document assistant?
- expected ANSWERED, any of ['10', '100', 'cache'], pages [62]
- got **ANSWERED** (extractive), pages []
- answer: The RAG assistant answers only from the brand's own documents, cites the page it used, and says "not covered" when the documents do not say. Components: multilingual-e5-small embeddings (384 dimensions), PostgreSQL 17 with pgvector (HNSW) plus full-text search, Groq for real users' data and Gemini flash-lite for synthetic documents, LangChain init_chat_model as the client, and text-layer PDF extraction.

### q197 [docs/documents] What is the recall@5 of document retrieval?
- expected ANSWERED, any of ['0.997', '0.995'], pages [62]
- got **ANSWERED** (extractive), pages [61]
- answer: Our retrieval-augmented assistant answers only from the brand's own documents, cites the page it used, and says "not covered" when the documents do not say. Language model Gemini flash-lite for synthetic documents; Groq for real users' data Structured JSON output; real data only to a zero-retention provider

### q203 [reflection/challenge] What deployment challenges did you face on Azure?
- expected ANSWERED, any of ['7.1 GB', 'scheduled', 'blob'], pages [88]
- got **ANSWERED** (extractive), pages [73]
- answer: Cloud deployment on Microsoft Azure with Supabase: website, API, content job, registry, model store and supporting services. Azure resources

### q205 [reflection/challenge] What problems came up with LangChain and Gemini?
- expected ANSWERED, any of ['openai_compatible', '403', 'groq'], pages [70]
- got **ANSWERED** (extractive), pages []
- answer: Problems and fixes: keyword search matched nothing for natural questions because every word was required — content words are now joined with OR, with English, Hindi and Hinglish stop-words; Hindi words split at vowel signs — tokenizer fixed after a unit test caught it; the first request after a restart took about 28 s — a warm-up builds the encoder and client once; slow model replies kept users waiting 16–20 s — a 5-second deadline with a quoted fallback; the fallback quoted the wrong sentences 

### q206 [reflection/challenge] What challenges did the RAG assistant have?
- expected ANSWERED, any of ['or', 'tokenizer', 'deadline'], pages [64, 65]
- got **ANSWERED** (extractive), pages []
- answer: The RAG assistant answers only from the brand's own documents, cites the page it used, and says "not covered" when the documents do not say.

### q208 [overview/numbers] Give me the project in numbers.
- expected ANSWERED, any of ['1,648', '239,874', '596'], pages [13]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q209 [overview/structure] How is the report organised?
- expected ANSWERED, any of ['chapters', 'data', 'matching'], pages [13]
- got **NOT_COVERED** (extractive), pages []
- answer: I couldn't find this in the project report right now. Try rephrasing, or ask about a specific chapter or result.

### q211 [overview/journey] What are the nine steps of the user journey?
- expected ANSWERED, any of ['join', 'connect', 'match', 'deliver'], pages [14, 15]
- got **ANSWERED** (extractive), pages []
- answer: The journey has nine steps.

### q213 [data/deal] What states does a proposal go through?
- expected ANSWERED, any of ['draft', 'submitted', 'countered', 'accepted'], pages [17]
- got **ANSWERED** (extractive), pages []
- answer: Accepting a proposal creates a collaboration, which moves through agreement, production, review and completion, with payment and two-way ratings at the end.

### q214 [eng/tools] Which frontend and database tools were used?
- expected ANSWERED, any of ['react', 'postgresql', 'pgvector'], pages [90]
- got **ANSWERED** (extractive), pages [89]
- answer: 18 Tools used Tools and technologies Area Tools What we used them for
