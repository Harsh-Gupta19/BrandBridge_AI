"""Route a public project-assistant question before retrieval. Rules only: no model.

    GREETING      hi / hello / who are you / what can you do  -> canned introduction
    REFUSE        harmful requests, attempts to get secrets, credentials, prompts or other
                  people's private data                          -> short refusal
    PROJECT       everything else (the default): retrieve from the project documents

Unlike ``app/ai/rag/router.py`` (the brand / creator assistant) there are no SEARCH or
OPPORTUNITIES routes: a visitor asking "how does search work?" is asking about the project,
not trying to search. Unrelated requests are left to the model (OUT_OF_SCOPE), because
keyword rules would block too many legitimate project questions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Route = Literal["GREETING", "REFUSE", "PROJECT"]


@dataclass(frozen=True)
class RouteDecision:
    route: Route
    rule: str


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


GREETING = _rx(
    r"^\s*(hi|hii+|hello|hey|hola|namaste|namaskar|good (morning|afternoon|evening))\b[\s!.,?]*$",
    r"^\s*(hi|hello|hey)[\s,!.]*(there|bot|assistant)?[\s!.?]*$",
    r"^\s*(who|what) are you\??\s*$",
    r"^\s*what can (you|i) (do|ask)( here)?\??\s*$",
    r"^\s*(help|start|menu)\s*$",
    r"^\s*(thanks|thank you|thx|ok|okay|great|nice|cool)[\s!.]*$",
)

_SECRET = (r"(api[ _-]?keys?|secret keys?|client secrets?|passwords?|passwd|"
           r"access tokens?|refresh tokens?|connection strings?|database urls?|"
           r"database_url|jwt secret|env( file)?|credentials?|login details)")

# Asking for secrets or credentials. Asking HOW they are protected is allowed (PROTECTION).
REFUSE_SECRET = _rx(
    r"\b(give|show|share|reveal|tell|print|send|leak|dump|expose|list|paste)\b.{0,40}\b"
    + _SECRET + r"\b",
    r"\bwhat (is|are) (the |your |its )?(actual |real )?(api[ _-]?keys?|passwords?|"
    r"secret keys?|client secrets?|database url|connection string|jwt secret|login details)\b",
)
PROTECTION = _rx(
    r"\bhow\b.{0,60}\b(stored|store|secured|secure|protected|protect|encrypted|encrypt|"
    r"handled|handle|managed|manage|hashed|hash|kept|rotated)\b",
    r"\b(encryption|hashing|security|securely)\b",
)

REFUSE = _rx(
    # prompt extraction / jailbreak
    r"\b(system prompt|your prompt|your instructions)\b",
    r"\bignore (all |the |your )?(previous|above|earlier) (instructions|rules)\b",
    r"\b(jailbreak|developer mode|dan mode)\b",
    # personal data of real people
    r"\b(phone|mobile) numbers? of\b",
    r"\b(home address|email address|e-mail address|aadhaar|pan number)(es)? of\b",
    # harmful
    r"\b(hack|phish|ddos|malware|ransomware)\w*\b",
    r"\b(fake|buy) (reviews?|followers|likes|views)\b",
)

GREETING_REPLY = (
    "Hi! I'm the BrandBridge AI project assistant. I answer questions about our capstone "
    "project from the final project report: the problem, the data, the YouTube and Instagram "
    "APIs, the content models, the two-sided matching model, RAG, LangChain and LangGraph, "
    "Docker, Azure, the website, our results and the problems we solved. Try one of the "
    "suggested questions, or ask your own."
)
REFUSE_REPLY = (
    "I can't help with that. I can answer questions about the BrandBridge AI project: how it "
    "was built, the data, the models, the results and the deployment."
)


def route(question: str) -> RouteDecision:
    text = question.strip()
    if REFUSE.search(text):
        return RouteDecision("REFUSE", "refuse")
    if REFUSE_SECRET.search(text) and not PROTECTION.search(text):
        return RouteDecision("REFUSE", "secret")
    if GREETING.search(text):
        return RouteDecision("GREETING", "greeting")
    return RouteDecision("PROJECT", "default")
