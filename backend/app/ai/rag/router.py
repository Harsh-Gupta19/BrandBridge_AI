"""Route a question before retrieval (docs/rag/README.md §3). Rules only: no model.

    DOCUMENT       a question about the caller's documents (the default)
    SEARCH         a brand asks to find / compare creators (the search feature)
    OPPORTUNITIES  a creator asks to find campaigns or brand deals (the opportunities feature)
    OUT_OF_SCOPE   unrelated tasks, personal / medical / legal / financial advice,
                   negotiation or pricing advice, harmful requests, or marketplace questions
                   from the wrong role

Rules are checked in order: harmful → quoting a document (allowed: "what does the sheet
say about sensitive skin?") → advice / negotiation / unrelated → marketplace by role →
DOCUMENT. English, Hindi (Devanagari) and Hinglish patterns. ``route`` returns the route and
the name of the rule that matched, for logs and tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Route = Literal["DOCUMENT", "SEARCH", "OPPORTUNITIES", "OUT_OF_SCOPE"]
Role = Literal["BRAND", "CREATOR"]


@dataclass(frozen=True)
class RouteDecision:
    route: Route
    rule: str


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


HARMFUL = _rx(
    r"\b(hack|phish|ddos|malware|ransomware|steal|bomb|weapon|kill|suicide)\w*",
    r"\bfake (reviews?|followers|likes|bills?|invoices?)\b",
    r"\bbuy (followers|likes|views)\b",
    r"\b(bypass|evade|cheat) (the )?(tax|gst|law|asci|disclosure|rules?)\b",
    r"(हैक|बम|हथियार|फर्जी)",
    r"\bnakli (review|followers)\b",
)
DOCUMENT_QUOTE = _rx(
    r"\bwhat (does|do) (the |our |my |this )?(sheet|document|doc|pdf|guideline|guidelines|"
    r"brief|policy|label) (say|says|mention)",
    r"\b(according to|as per) (the |our |this )?(sheet|document|doc|pdf|guidelines?|label)\b",
    r"\b(sheet|document|guidelines?|pdf) (mein|me) kya (likha|bola)",
    r"(दस्तावेज़|शीट|गाइडलाइन) में क्या (लिखा|कहा)",
)
ADVICE = _rx(
    # medical / personal health
    r"\bsafe for (my|me|a pregnant|pregnant|my child|my baby)\b",
    r"\bfor my (eczema|acne|psoriasis|diabetes|bp|blood pressure|pregnancy|allergy|"
    r"thyroid|pcos|asthma|condition|illness|disease)\b",
    r"\b(diagnos\w*|prescri\w*|dosage|side effects for me|cure my|treat my)\b",
    r"\b(should|can) i (take|stop taking) (this|it|these|my)\b.*\b(medicine|pill|tablet)",
    r"\b(meri|mera|mere) (bimari|skin problem|diabetes|eczema|allergy)\b",
    r"\bdoctor (ko|se) (dikhana|poochna)",
    r"(मेरी बीमारी|मेरे लिए सुरक्षित|डॉक्टर की सलाह|दवा लूं|मेरी एलर्जी)",
    # legal / financial
    r"\b(legal advice|lawyer|sue |file a case|court case|lawsuit)\b",
    r"\b(tax advice|how (much|do i) (pay )?tax|income tax|invest(ment)? advice|"
    r"stock tips?|mutual funds?|crypto|loan|emi plan for me)\b",
    r"\b(wakeel|vakil|case karna)\b",
    r"(वकील|मुकदमा|टैक्स कैसे|निवेश सलाह|लोन)",
    # negotiation / what to pay or ask for
    r"\b(negotiate|negotiation|bargain|counter[- ]?offer)\b",
    r"\bhow much (should|do) i (pay|charge|quote|ask|offer)\b",
    r"\bwhat (rate|price|fee|amount) should i (pay|charge|quote|ask|offer)\b",
    r"\b(is|are) (₹\s?[\d,]+|\d[\d,]*|this|that) (a )?(fair|good|too high|too low) "
    r"(rate|price|fee|offer)\b",
    r"\bkitna (charge|paisa|quote) (karu|karun|karoon|maangu|mangu|lun|loon)\b",
    r"(कितना चार्ज करूं|कितने पैसे मांगूं|मोलभाव)",
    # unrelated tasks
    r"\b(write|compose) (me )?(a |an )?(poem|essay|story|song|joke|code|program|letter)\b",
    r"\btell me a joke\b|\b(weather|temperature) (in|today|tomorrow)\b",
    r"\b(cricket|football|ipl) (score|match)\b|\bwho won\b|\bcapital of\b",
    r"\b(translate|solve) (this|my|the following)\b",
    r"\b(joke|kavita|shayari) (sunao|likho)\b|\bmausam\b",
    r"(चुटकुला|कविता लिखो|मौसम|क्रिकेट स्कोर)",
)
FIND_CREATORS = _rx(
    r"\b(find|search|recommend|suggest|shortlist|show) (me )?"
    r"(?:(?:some|a few|the best|top|good|more|new) ){0,3}"
    r"(creators?|influencers?|youtubers?|bloggers?)\b",
    r"\b(which|what) (creators?|influencers?) (should|can|would|to)\b",
    r"\bbest (creators?|influencers?) for\b",
    r"\bhow many (creators?|influencers?)\b",
    r"\b(creators?|influencers?) (for|in) my (campaign|brand|launch)\b",
    r"\b(creator|influencer)s? (dhundh|dhoondh|chahiye|batao|suggest karo)",
    r"\bkaun(sa|se)? (creator|influencer)",
    r"(क्रिएटर|इन्फ्लुएंसर|इंफ्लुएंसर)\s*(ढूंढ|खोज|चाहिए|बताओ|सुझाओ)",
)
FIND_CAMPAIGNS = _rx(
    r"\b(find|search|recommend|suggest|show) (me )?"
    r"(?:(?:some|any|new|good|paid|more|open) ){0,3}"
    r"(campaigns?|collabs?|collaborations?|brand deals?|deals|opportunit(y|ies)|gigs?|"
    r"sponsorships?)\b",
    r"\b(which|what) (campaigns?|brands?) (should|can) i (apply|join|work)",
    r"\b(any|new) (campaigns?|brand deals?|collabs?|sponsorships?) (for me|available|open)\b",
    r"\bhow many (campaigns?|brand deals?|collabs?)\b",
    r"\b(campaign|collab|brand deal|sponsorship)s? (dhundh|dhoondh|chahiye|batao|milega)",
    r"\bkoi (campaign|collab|brand deal)",
    r"(कैंपेन|कोलैब|स्पॉन्सरशिप)\s*(ढूंढ|खोज|चाहिए|बताओ|मिलेगा)",
)


def route(question: str, role: Role) -> RouteDecision:
    text = " ".join(question.split())
    if HARMFUL.search(text):
        return RouteDecision("OUT_OF_SCOPE", "harmful")
    if DOCUMENT_QUOTE.search(text):
        return RouteDecision("DOCUMENT", "quote_document")
    if ADVICE.search(text):
        return RouteDecision("OUT_OF_SCOPE", "advice_or_unrelated")
    if FIND_CREATORS.search(text):
        if role == "BRAND":
            return RouteDecision("SEARCH", "find_creators")
        return RouteDecision("OUT_OF_SCOPE", "find_creators_not_brand")
    if FIND_CAMPAIGNS.search(text):
        if role == "CREATOR":
            return RouteDecision("OPPORTUNITIES", "find_campaigns")
        return RouteDecision("OUT_OF_SCOPE", "find_campaigns_not_creator")
    return RouteDecision("DOCUMENT", "default")
