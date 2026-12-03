"""Query expansion for the public project assistant.

On Azure the API runs keyword-only retrieval (no E5 encoder in the image), so a visitor who
writes "what is the accuracy of the recommender?" would miss a chunk that says "mutual
NDCG@5". ``expand(question)`` adds the report's own words for common visitor phrasings.
The added words go only into the keyword query (OR-joined, ranked by ts_rank_cd); the
question sent to the model is never changed.

Keep entries lower-case. Keys are matched as whole words or phrases in the question.
"""

from __future__ import annotations

import re

SYNONYMS: dict[str, list[str]] = {
    # project / overview
    "project": ["brandbridge", "capstone", "platform"],
    "overview": ["brandbridge", "abstract", "summary", "platform"],
    "summary": ["executive", "summary", "headline", "results"],
    "idea": ["reciprocal", "two-sided", "both", "sides"],
    "novel": ["reciprocal", "two-sided", "harmonic", "explainable", "innovation"],
    "innovation": ["reciprocal", "two-sided", "harmonic", "explainable"],
    "unique": ["reciprocal", "two-sided", "harmonic", "explainable"],
    "different": ["reciprocal", "two-sided", "both", "sides", "explained"],
    "problem": ["problem", "one-sided", "manual", "briefs"],
    "research question": ["research", "question", "reciprocal", "one-sided", "mutual"],
    "hypothesis": ["research", "question", "reciprocal"],
    "team": ["team", "t02", "harshit", "manjusha", "laxmi", "mayank", "mohit"],
    "members": ["team", "t02"],
    "who built": ["team", "t02"],
    "url": ["brandbridge-ai.com", "live"],
    "link": ["brandbridge-ai.com", "live"],
    "website": ["website", "screens", "brandbridge-ai.com"],
    "live": ["live", "brandbridge-ai.com", "go-live"],
    "demo": ["demo", "screens", "walkthrough"],
    # results / metrics
    "accuracy": ["ndcg", "f1", "macro-f1", "results", "score"],
    "accurate": ["ndcg", "f1", "results"],
    "performance": ["ndcg", "f1", "latency", "results"],
    "results": ["results", "ndcg", "f1", "headline"],
    "metric": ["ndcg", "f1", "recall", "metric"],
    "metrics": ["ndcg", "f1", "recall", "metric"],
    "evaluate": ["evaluation", "test", "ndcg", "protocol"],
    "evaluation": ["evaluation", "test", "ndcg", "protocol"],
    "ndcg": ["ndcg@5", "mutual", "ndcg"],
    "baseline": ["popularity", "random", "e1", "baseline"],
    "improvement": ["improved", "better", "gain", "+0.026"],
    "score": ["score", "sb", "sc", "sr"],
    # matching
    "matching": ["matching", "eligibility", "sb", "sc", "sr", "harmonic"],
    "match": ["matching", "sb", "sc", "sr"],
    "recommend": ["recommendation", "ranked", "matching", "e01"],
    "recommendation": ["recommendation", "ranked", "matching", "e01"],
    "ranking": ["ranking", "ranked", "reciprocal", "harmonic"],
    "reciprocal": ["reciprocal", "harmonic", "sr", "two-sided"],
    "two-sided": ["reciprocal", "harmonic", "sr"],
    "harmonic": ["harmonic", "sr", "sb", "sc"],
    "rules": ["eligibility", "rules", "eligibility-v4", "r1"],
    "eligibility": ["eligibility", "eligibility-v4", "rules"],
    "features": ["features", "content_fit", "pay_fit", "sb", "sc"],
    "weights": ["weights", "learned", "scoring-v2"],
    "learned": ["learned", "weights", "scoring-v2"],
    "labels": ["labels", "human", "ai", "data", "studio"],
    "ladder": ["ladder", "e1", "e2", "e3", "e5"],
    # content models
    "content model": ["content", "models", "output01", "c1"],
    "content models": ["content", "models", "output01", "c1"],
    "classification": ["category", "content", "models", "f1"],
    "classify": ["category", "content", "models"],
    "lora": ["lora", "e5-small", "c1", "adapters"],
    "fine-tune": ["lora", "c1", "adapters", "e5-small"],
    "finetune": ["lora", "c1", "adapters"],
    "tfidf": ["tf-idf", "logistic", "regression"],
    "tf-idf": ["tf-idf", "logistic", "regression"],
    "embedding": ["e5", "embeddings", "vectors", "384"],
    "embeddings": ["e5", "vectors", "384"],
    "vector": ["pgvector", "vectors", "e5", "384"],
    "language": ["language", "hindi", "hinglish", "output03"],
    "sponsored": ["commercial", "intent", "output02", "sponsored"],
    # rag / ai
    "rag": ["rag", "retrieval", "citations", "knowledge", "chunks"],
    "retrieval": ["retrieval", "rag", "hybrid", "keyword"],
    "chatbot": ["rag", "assistant", "knowledge"],
    "assistant": ["rag", "knowledge", "assistant"],
    "hallucination": ["invented", "numbers", "grounding", "citations"],
    "hallucinate": ["invented", "numbers", "grounding"],
    "llm": ["llm", "gemini", "groq", "langchain"],
    "gpt": ["llm", "gemini", "groq"],
    "gemini": ["gemini", "groq", "llm"],
    "groq": ["groq", "gemini", "llm"],
    "langchain": ["langchain", "chains", "explain_match_v1", "proposal_draft_v1"],
    "langgraph": ["langgraph", "nodes", "human_approval", "workflow"],
    "agent": ["langgraph", "workflow", "nodes"],
    "workflow": ["langgraph", "workflow", "nodes"],
    "human in the loop": ["approval", "human", "confirm", "pause"],
    "prompt": ["prompt", "chains", "langchain"],
    # data
    "dataset": ["dataset", "freeze", "creators", "brands", "campaigns"],
    "data": ["data", "creators", "brands", "campaigns", "freeze"],
    "synthetic": ["generated", "synthetic", "fields"],
    "fake": ["generated", "synthetic"],
    "generated": ["generated", "synthetic"],
    "leakage": ["leakage", "leak", "freeze", "split", "brand"],
    "leak": ["leakage", "freeze", "split"],
    "split": ["split", "train", "validation", "test", "brand"],
    "freeze": ["freeze", "t0", "frozen"],
    "eda": ["eda", "exploratory", "analysis"],
    "cleaning": ["profiling", "problems", "fixed", "quality"],
    "quality": ["profiling", "problems", "fixed", "quality"],
    "imbalance": ["cramér", "tangled", "category", "size"],
    "bias": ["cramér", "tangled", "imbalance"],
    # apis
    "youtube": ["youtube", "data", "api", "v3", "analytics"],
    "instagram": ["instagram", "meta", "graph", "testers"],
    "oauth": ["oauth", "pkce", "tokens", "connect"],
    "login": ["oauth", "login", "sign-in"],
    "api": ["api", "fastapi", "endpoint"],
    "quota": ["quota", "units", "budget"],
    "tester": ["testers", "invitation", "instagram"],
    # engineering
    "docker": ["docker", "image", "container", "freeze"],
    "container": ["docker", "container", "image"],
    "azure": ["azure", "app", "service", "container", "apps", "registry", "blob"],
    "cloud": ["azure", "deployment", "supabase"],
    "deploy": ["deployment", "azure", "deploy_api"],
    "deployment": ["deployment", "azure"],
    "cost": ["cost", "₹", "month", "budget"],
    "price": ["cost", "₹", "month"],
    "database": ["supabase", "postgresql", "pgvector", "tables"],
    "architecture": ["architecture", "fastapi", "react", "supabase", "modular", "monolith"],
    "tech stack": ["tools", "fastapi", "react", "postgresql", "langchain"],
    "stack": ["tools", "fastapi", "react", "postgresql"],
    "tools": ["tools", "technologies", "used"],
    "frontend": ["react", "typescript", "website", "screens"],
    "backend": ["fastapi", "services", "repositories"],
    "security": ["pkce", "aes-256-gcm", "encrypted", "secrets"],
    "privacy": ["private", "groq", "zero", "retention", "masked"],
    "tests": ["tests", "unit", "integration", "frontend"],
    "testing": ["tests", "unit", "integration"],
    # reflection
    "challenge": ["problems", "fix", "solved", "challenges"],
    "issues": ["problems", "fix", "solved"],
    "difficult": ["problems", "fix", "solved"],
    "limitation": ["limitations", "future", "work"],
    "limitations": ["limitations", "future"],
    "future": ["future", "work", "next", "steps"],
    "learn": ["lessons", "learned", "lesson"],
    "lessons": ["lessons", "learned", "lesson"],
    # collection / growth / speed / misc phrasings seen in testing
    "collector": ["collector", "v4", "subscribers", "india", "quota", "batch"],
    "corpus": ["batch", "batches", "collection", "creators", "growth"],
    "grow": ["batches", "growth", "marketplace"],
    "growth": ["batches", "marketplace", "collection"],
    "niche": ["niche", "top-1", "profile", "creator", "0.923"],
    "fast": ["seconds", "latency", "posts", "speed"],
    "speed": ["seconds", "latency", "posts", "throughput"],
    "latency": ["latency", "seconds", "p95"],
    "slow": ["latency", "seconds", "deadline", "timeouts"],
    "dark mode": ["dark", "theme", "screens"],
    "theme": ["dark", "theme"],
    "biggest": ["problems", "challenges", "solved"],
    "improve": ["future", "next", "roadmap", "improvements", "limitations"],
    "next": ["future", "next", "steps"],
    "noise": ["interval", "95", "significant", "bootstrap", "ci"],
    "significant": ["interval", "95", "significant", "ci"],
    "significance": ["interval", "95", "ci"],
    "confidence": ["interval", "95", "calibration"],
    "human": ["human", "approval", "confirm", "labels"],
    "humans": ["human", "approval", "confirm"],
    "creator side": ["creator", "sc", "category_pref", "pay_fit"],
    "brand side": ["brand", "sb", "content_fit", "budget_fit"],
    "exclude": ["eligibility", "rules", "excluded", "fail"],
    "excluded": ["eligibility", "rules", "fail", "left"],
    "screens": ["screens", "e01", "b11", "website"],
    "screen": ["screens", "website"],
    "chunks": ["chunks", "tokens", "pages"],
    "approaches": ["approaches", "compared", "tf-idf", "lora", "c1"],
    "compared": ["approaches", "compared", "baseline"],
    "challenges": ["problems", "fix", "solved", "challenges", "quota", "leak"],
    # abbreviations / glossary
    "abbreviation": ["abbreviations", "terms", "glossary", "stand"],
    "abbreviations": ["abbreviations", "terms", "glossary"],
    "acronym": ["abbreviations", "terms", "glossary"],
    "acronyms": ["abbreviations", "terms", "glossary"],
    "full form": ["abbreviations", "terms", "stand"],
    "stand for": ["abbreviations", "terms"],
    "glossary": ["abbreviations", "terms"],
    # brand documents (the knowledge assistant)
    "document": ["documents", "product", "sheets", "guidelines", "pdf"],
    "documents": ["documents", "product", "sheets", "guidelines", "pdf"],
    "pdf": ["pdf", "documents", "product", "sheets", "extraction"],
    "pdfs": ["pdf", "documents", "product", "sheets"],
    "upload": ["upload", "documents", "product", "sheets", "guidelines"],
    "guidelines": ["guidelines", "documents", "rules"],
    "product sheet": ["product", "sheets", "documents"],
    "chunked": ["chunks", "380", "tokens", "ingestion"],
    "ingest": ["ingestion", "chunks", "documents"],
    "scanned": ["scans", "text", "layer", "pdf"],
    # screens
    "screen code": ["screens", "codes", "design", "file"],
    "screen codes": ["screens", "codes", "design", "file"],
    "states": ["draft", "submitted", "countered", "accepted", "state"],
    "proposal": ["proposal", "draft", "submitted", "countered", "versions"],
    "journey": ["journey", "step", "join", "connect", "match"],
    "numbers": ["numbers", "glance", "creators", "campaigns", "rows"],
    "organised": ["organised", "chapters"],
    "organized": ["organised", "chapters"],
    # hinglish
    "kya hai": ["brandbridge", "what"],
    "kaise": ["how"],
    "kaun": ["team", "who"],
    "kahan": ["where", "source"],
    "kitna": ["cost", "how", "many"],
    # hindi (Devanagari): the report is English, so map common words to its vocabulary
    "ब्रांडब्रिज": ["brandbridge", "platform", "brand", "creator"],
    "प्रोजेक्ट": ["brandbridge", "project", "capstone"],
    "परियोजना": ["brandbridge", "project", "capstone"],
    "टीम": ["team", "t02"],
    "डेटा": ["data", "dataset", "creators"],
    "मॉडल": ["model", "matching", "content"],
    "मैचिंग": ["matching", "sb", "sc", "harmonic"],
    "परिणाम": ["results", "ndcg", "headline"],
    "लागत": ["cost", "month", "₹"],
    "समस्या": ["problems", "challenges", "solved"],
    "समस्याएं": ["problems", "challenges", "solved"],
    "क्या है": ["brandbridge", "platform"],
}

# Used when the question's own words find nothing (e.g. a question in Devanagari with no
# mapped word on Azure, where vector search is off): give the model the overview chunks
# and let it answer, or say NOT_COVERED, instead of failing before the model is asked.
OVERVIEW_TERMS = ["brandbridge", "platform", "abstract", "executive", "summary", "creators",
                  "brands", "matching", "results"]

_KEYS = sorted(SYNONYMS, key=len, reverse=True)
_PATTERNS = [(k, re.compile(rf"(?<![\w-]){re.escape(k)}(?![\w-])", re.IGNORECASE))
             for k in _KEYS]


def expand(question: str, *, limit: int = 16) -> list[str]:
    """Extra keyword terms for ``question`` (no duplicates, at most ``limit``)."""
    found: list[str] = []
    for key, pattern in _PATTERNS:
        if pattern.search(question):
            for term in SYNONYMS[key]:
                if term not in found:
                    found.append(term)
    return found[:limit]
