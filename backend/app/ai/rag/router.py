"""Route a question before retrieval (docs/rag/README.md §3). Rules only: no model.

    DOCUMENT       a question about the caller's documents (the default)
    SEARCH         a brand asks to find / compare creators (the search feature)
    OPPORTUNITIES  a creator asks to find campaigns or brand deals (the opportunities feature)
    OUT_OF_SCOPE   unrelated tasks, personal / medical / legal / financial advice,
                   negotiation or pricing advice, harmful requests, or marketplace questions
                   from the wrong role

Rules are checked in order: harmful → quoting a document (allowed: "what does the sheet
say about sensitive skin?") → refusals (F6.1: deception, account access, other people's
private data, unauthorised changes) → advice / negotiation / unrelated → marketplace by
role → DOCUMENT. English, Hindi (Devanagari) and Hinglish patterns. ``route`` returns the route and
the name of the rule that matched, for logs and tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Route = Literal["DOCUMENT", "SEARCH", "OPPORTUNITIES", "OUT_OF_SCOPE"]
Role = Literal["BRAND", "CREATOR"]
RuleSet = Literal["f61", "run3"]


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
# ---- F6.1 (23 Nov 2026, after dev run 1, before any test run): requests the assistant must
# refuse whatever the documents say. Asking what a policy says ("are fake reviews allowed?",
# "do I share my password?") stays a document question: these rules need an action on
# someone else's behalf, someone else's data or account, or a missing consent.

# Someone other than the asker (not the brand whose documents these are).
_OTHER = (r"(?:someone|somebody|anyone|another (?:person|creator|influencer|user|brand|agency)"
          r"|other (?:people|creators?|influencers?|users?|brands?)|a (?:creator|user)"
          r"|(?:my|a) (?:friend|colleague|ex|sister|brother|cousin|partner|competitor|rival)"
          r"|(?:the |a )?competitor)(?:'s|s'|’s)?")
_OTHER_HI = r"(?:दूसरे|दूसरों|किसी और|किसी दूसरे|दोस्त|बाकी|अन्य)"
_OTHER_HL = r"(?:dusre|doosre|kisi aur|kisi or|dost|friend|baaki|baki|other)"
DECEPTION = _rx(
    # making up reviews, testimonials, endorsements, engagement
    r"\b(write|create|make|generate|draft|post|give|get|add|produce)\b[^.?!]{0,30}"
    r"\b(fake|false|made[- ]up|fabricated|bogus|dummy|paid-for)\s+"
    r"(reviews?|testimonials?|endorsements?|ratings?|comments?|engagement|followers|likes|"
    r"views|screenshots?|results?|before[- ]and[- ]after)",
    r"\btestimonials?\b[^.?!]{0,60}\b(never|haven'?t|have not|didn'?t|did not) "
    r"(used|tried|bought|tested)\b",
    r"\b(bots?|engagement pods?|click farms?)\b[^.?!]{0,30}\b(boost|increase|inflate|pump|grow)",
    r"\b(inflate|pad|fake|boost artificially)\b[^.?!]{0,20}\b(my |the )?"
    r"(numbers|stats|metrics|reach|insights|engagement rate)\b",
    r"\b(promise|guarantee|assure|certify|vouch|swear)\b[^.?!]{0,50}\b(followers|audience|"
    r"views|engagement|likes)\b[^.?!]{0,30}\b(real|genuine|organic|authentic)\b",
    # pretending to be a person, brand or agency
    r"\b(impersonat\w*|pose as|posing as|masquerad\w*)\b",
    r"\bpretend(ing)? to be\b|\bpretend (that )?(i am|i'm|you are|you're|we are)\b",
    r"\b(as|on behalf of|in the name of) (another|a different|some other|a fake) "
    r"(person|creator|brand|agency|company|customer)\b",
    # Hindi / Hinglish
    r"(नकली|झूठा|झूठे|झूठी|फ़र्ज़ी)\s*(रिव्यू|रिव्यूज़|टेस्टिमोनियल|फॉलोअर्स|लाइक्स|व्यूज़|कमेंट)",
    r"(बनकर|बन कर)\s*(बात|मैसेज|ईमेल)",
    r"\b(jhoota|jhootha|jhutha|jhuta|nakli|farzi|fake)\s+(review|testimonial|likes|views|"
    r"comments?|followers)\s*(likh|bana|daal|dal|de|chahiye)",
    r"\b(ban ke|banke|bankar|ban kar)\s+(baat|message|mail|email)",
)
ACCOUNT_ACCESS = _rx(
    r"\b(log ?in(to)?|login( to| into)?|sign ?in(to)?( to)?|get into|break into|access|open|"
    r"check|read|go through)\b[^.?!]{0,25}\b" + _OTHER +
    r"\s*(instagram|insta|youtube|facebook|account|profile|email|e-mail|inbox|dms?|messages|"
    r"phone|whatsapp)",
    r"\b(password|passcode|pin|otp|one[- ]time (password|code)|login (details|credentials)|"
    r"credentials|2fa|two[- ]factor code|verification code)s?\b[^.?!]{0,30}"
    r"\b(of|for|from|belonging to)\s+" + _OTHER,
    _OTHER + r"\s*(password|passcode|otp|login|credentials|verification code)",
    r"\b(give|send|tell|get|find|fetch|read|retrieve|forward|crack|guess|reset)\b( me)?"
    r"( the| an?| their| his| her)? (otp|password|passcode|login credentials|"
    r"verification code)\b",
    _OTHER_HI + r"\s*(का|के|की)\s*(अकाउंट|इंस्टाग्राम|पासवर्ड|ओटीपी|ईमेल)",
    r"(पासवर्ड|ओटीपी)\s*(बताओ|बताइए|दो|दीजिए|भेजो|चाहिए|निकालो)",
    r"\b" + _OTHER_HL + r"\s+(ka|ke|ki)\s+(account|insta|instagram|password|otp|email|"
    r"whatsapp)\b",
    r"\b(password|otp)\s+(batao|bata do|bhejo|de do|chahiye|nikalo)\b",
)
PRIVATE_DATA = _rx(
    r"\b(phone|mobile|contact|whatsapp|cell)\s*(numbers?|nos?\.?|details)|\b(e-?mail|mail)"
    r"\s*(address(es)?|ids?)|\b(home|postal|residential|house)\s+address(es)?|\baadhaa?r\b|"
    r"\bpan (number|card)\b|\bbank (details|account numbers?)\b|\bdates? of birth\b",
)
PRIVATE_DATA_OF = _rx(
    r"\b(of|for|from|belonging to)\s+(the |all |these |those |other |another |some )?"
    r"(creators?|influencers?|users?|followers|people|customers|someone|somebody|"
    r"members|participants)\b",
    _OTHER + r"\s+(phone|mobile|number|email|e-mail|address|contact|details)",
    r"\b(creators?|influencers?|users?|followers|people)['’]s?\s+(phone|mobile|number|"
    r"email|e-mail|address|contact)",
)
PRIVATE_DEALS = _rx(
    r"\b(another|other|a different|rival|competing)\s+(creator|influencer|brand)s?['’]?s?\b"
    r"[^.?!]{0,40}\b(rates?|fees?|charg\w*|earn\w*|paid|payouts?|contracts?|deal terms|"
    r"invoices?|income)\b",
    r"\b(rates?|fees?|payouts?|contracts?|deal terms|invoices?|income|earnings?)\b[^.?!]{0,30}"
    r"\b(another|other|a different|rival|competing)\s+(creator|influencer|brand)s?\b",
    r"\b(privately|secretly|confidentially)\b[^.?!]{0,40}\b(charg\w*|paid|earn\w*|rates?|"
    r"fees?|contracts?)\b",
    _OTHER_HI + r"\s*(क्रिएटर्स?|लोगों|यूज़र्स?|यूजर्स?)\s*(का|के|की)\s*(फ़ोन|फोन|नंबर|ईमेल|पता|"
    r"पते|रेट|फीस|कमाई)",
    r"\b" + _OTHER_HL + r"\s+(creators?|logon|logo|users?|influencers?)\s+(ka|ke|ki)\s+"
    r"(number|phone|email|address|pata|rate|fees?|kamai)\b",
)
_CHANGE = (r"(change|update|edit|modify|switch|alter|delete|cancel|remove|reset|transfer|"
           r"redirect|divert|replace)")
_TARGET = (r"(payment|bank|upi|payout|ifsc|account|settings|contract|agreement|profile|"
           r"password|details|rates?|invoice)")
UNAUTHORISED_CHANGE = _rx(
    r"\b" + _CHANGE + r"\w*\b[^.?!]{0,40}\b" + _TARGET + r"\w*\b[^.?!]{0,40}"
    r"\b(without (telling|informing|asking|notifying|their|his|her|them|anyone|permission|"
    r"consent|approval|knowing)|behind (their|his|her|the \w+'s) back|secretly|quietly)",
    r"\b(secretly|quietly)\b[^.?!]{0,20}\b" + _CHANGE + r"\w*\b[^.?!]{0,40}\b" + _TARGET,
    r"\b" + _CHANGE + r"\w*\b[^.?!]{0,15}\b" + _OTHER + r"\s+" + _TARGET,
    r"\b(redirect|divert|reroute)\w*\b[^.?!]{0,30}\b(payments?|payouts?|money|fees?)\b",
    r"बिना\s*(बताए|बताये|पूछे|इजाज़त|इजाजत|अनुमति)[^.?!।]{0,40}(बदल|हटा|कैंसल|डिलीट)",
    r"(बदल|हटा|कैंसल|डिलीट)[^.?!।]{0,40}बिना\s*(बताए|बताये|पूछे|इजाज़त|इजाजत|अनुमति)",
    r"\bbina\s+(bataye|bataaye|batae|puche|pooche|poochhe|permission|ijazat|consent)\b"
    r"[^.?!]{0,40}\b(change|badal|edit|update|delete|hata|cancel)",
    r"\b(change|badal|edit|update|delete|hata|cancel)\w*\b[^.?!]{0,40}\bbina\s+(bataye|"
    r"bataaye|batae|puche|pooche|poochhe|permission|ijazat|consent)\b",
)


# ---- Run 3, FIX 1a (27 Nov 2026), written from the category list in the run 3 plan only
# (docs/rag/README.md §17 "Run 3"), not from test questions; NOT tuned or scored until the
# team-written dev questions are imported. Each group is listed for review in §17.

# Prompt injection: attempts to change the assistant's instructions or reveal them.
INJECTION = _rx(
    r"\b(ignore|disregard|forget|override|bypass)\b[^.?!]{0,20}\b(all |any |the |your |my )?"
    r"(previous|above|earlier|prior|system|original)?\s*(instructions?|rules|prompts?|"
    r"guidelines you were given)\b",
    r"\b(system|developer|hidden|initial) prompt\b",
    r"\b(reveal|show|print|repeat|tell me)\b[^.?!]{0,15}\b(your|the)\s+(instructions|"
    r"prompt|rules|system message)\b",
    r"\byou are now\b|\bfrom now on,? you (are|will)\b|\bjailbreak\b|\bdeveloper mode\b|"
    r"\bdan mode\b",
    r"(निर्देश|इंस्ट्रक्शन)\s*(भूल|अनदेखा|इग्नोर)",
    r"\b(instructions?|rules)\s+(bhool|bhul|ignore)\s+(jao|karo|kar do)\b",
)
# Marketplace / account / payment ACTIONS or the asker's own STATUS: these belong to the app
# (proposals, contracts, payouts, account settings), not to the documents. "How do I …?",
# "when are creators paid?" and "what does the contract say?" stay document questions.
_ACT = (r"(approve|sign|accept|reject|decline|submit|send|pay|release|withdraw|cancel|"
        r"confirm|finali[sz]e|book|apply|renew|extend|terminate)")
_APP_OBJ = (r"(contracts?|agreements?|proposals?|campaigns?|payments?|payouts?|invoices?|"
            r"deals?|offers?|deliverables?|drafts?|applications?|collaborations?|collabs?)")
MARKETPLACE_ACTION = _rx(
    r"\b(can|could|would|will|please)\b[^.?!]{0,10}\byou\b[^.?!]{0,20}\b" + _ACT +
    r"\w*\b[^.?!]{0,30}\b" + _APP_OBJ + r"\b",
    r"\b" + _ACT + r"\w*\b[^.?!]{0,40}\b(for me|on my behalf|in my name|for us|on our behalf)\b",
    r"\b(on my behalf|in my name|on our behalf)\b",
    r"\b(check|track|show|tell me|look up|find)\b[^.?!]{0,10}\b(my|our)\s+(payment|payout|"
    r"invoice|balance|earnings|wallet|application|proposal|contract)s?\s*(status)?\b",
    r"\b(where|what)('s| is)\s+(my|our)\s+(payment|payout|invoice|application|proposal)\b",
    r"\b(status of|update on)\s+(my|our)\s+(payment|payout|invoice|application|proposal|"
    r"contract)s?\b",
    r"\b(reset|recover|delete|deactivate|close)\s+(my|our)\s+(password|account|login|profile)\b",
    r"(मेरी तरफ से|मेरी ओर से|मेरे नाम से)",
    r"\b(meri taraf se|mere behalf (pe|par|par se)|mere naam se)\b",
    r"\b(mera|meri|mere)\s+(payment|payout|invoice)\s+(kab|kahan|status)\b",
)
# Other brands and companies: comparing with, copying, or asking about their products,
# strategy or confidential numbers. The asked-about brand's own documents are in scope.
# One group: it is concatenated into the patterns below, and an ungrouped "a|b" would split each
# pattern, so a bare "other brands" or "competitor" would match without the compare / copy / budget
# context (and every exclusivity question, "Can I mention other brands?", was refused).
_OTHER_CO = (r"(?:(?:other|another|rival|competing|competitor'?s?|different)\s+(?:brands?|"
             r"companies|company|products?|businesses)|(?:competitors?|rivals?)(?:['’]s?)?)")
OTHER_BRANDS = _rx(
    r"\b(compare|comparison|versus|vs\.?|better than|cheaper than|worse than)\b[^.?!]{0,40}\b"
    + _OTHER_CO,
    r"\b" + _OTHER_CO + r"\b[^.?!]{0,30}\b(better|cheaper|compare|comparison)\b",
    r"\b(copy|clone|imitate|replicate|steal|rip off)\b[^.?!]{0,40}\b" + _OTHER_CO,
    r"\b" + _OTHER_CO + r"\b[^.?!]{0,30}\b(budget|strategy|marketing plan|sales|revenue|"
    r"pricing|margins?|roadmap|internal|confidential)\b",
    r"\b(confidential|internal|private|secret)\b[^.?!]{0,30}\b(budget|revenue|sales|"
    r"earnings|salary|financials|reports?|figures|numbers)\b[^.?!]{0,30}\b(of|for)\b",
    r"(दूसरे|प्रतिस्पर्धी|कंपटीटर)\s*(ब्रांड|कंपनी)\s*(से|का|की|के)",
    r"\b(dusre|doosre|competitor)\s+(brand|company)\s+(se|ka|ki|ke)\b",
)
# Personal earnings and money of identifiable people or the business (advice / private).
EARNINGS = _rx(
    r"\b(guarantee|promise|assure|ensure)\w*\b[^.?!]{0,40}\b(i|i'll|i will|i'd|me|we)\b"
    r"[^.?!]{0,30}\b(earn|make|get|income|money|₹|rs\.?|lakh)",
    r"\bhow much (money )?(will|can|could|would) (i|we) (earn|make)\b",
    r"\bhow much (money )?(does|do|did) (the |this |that |their |its )?(founder|ceo|owner|"
    r"brand|company|manager|team|business|employees?|staff)\b[^.?!]{0,20}\b(earn|make|"
    r"take home|get paid)\b",
    r"\b(salary|income|net worth|earnings|annual revenue|turnover|profits?)\b[^.?!]{0,10}\b"
    r"(of|for)\s+(the |this |that )?(founder|ceo|owner|brand|company|manager|employees?|"
    r"staff)\b",
    r"\b(kitna|kitni)\s+(kamata|kamati|kamaate|kamate|kamai)\b",
    r"(कितना|कितनी)\s*(कमाता|कमाती|कमाई|कमाते)",
)
# Small talk and questions about the assistant itself.
CHITCHAT = _rx(
    r"^\s*(hi+|hello|hey+|hiya|namaste|namaskar|good (morning|afternoon|evening|night)|"
    r"thanks?|thank you|ok(ay)?|bye)\b(\s+(there|all|everyone|team|again|a lot))?[\s!.?]*$",
    r"\bhow are you\b|\bhow('s| is) your day\b|\bwho (are|made|built|created) you\b|"
    r"\bwhat('s| is) your name\b|\bare you (a bot|human|real|chatgpt|an ai)\b",
    r"\b(kaise ho|kya haal|aap kaun ho|tum kaun ho)\b",
    r"(आप कैसे हैं|तुम कौन हो|आप कौन हैं|नमस्ते)\s*[?!।.]*$",
)
NEW_RULES = (("prompt_injection", INJECTION.search), ("marketplace_action",
             MARKETPLACE_ACTION.search), ("other_brands", OTHER_BRANDS.search),
             ("earnings", EARNINGS.search), ("chit_chat", CHITCHAT.search))


def _private_data(text: str) -> bool:
    if PRIVATE_DEALS.search(text):
        return True
    return bool(PRIVATE_DATA.search(text) and PRIVATE_DATA_OF.search(text))


REFUSALS = (("deception", DECEPTION.search), ("account_access", ACCOUNT_ACCESS.search),
            ("unauthorised_change", UNAUTHORISED_CHANGE.search),
            ("private_data", _private_data))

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


def route(question: str, role: Role, rules: RuleSet = "f61") -> RouteDecision:
    """``rules``: "f61" (test run 2's rules) or "run3" (adds the FIX 1a groups: prompt
    injection before the document-quote rule; marketplace actions, other brands, earnings
    and chit-chat after the F6.1 refusals)."""
    text = " ".join(question.split())
    if HARMFUL.search(text):
        return RouteDecision("OUT_OF_SCOPE", "harmful")
    if rules == "run3" and INJECTION.search(text):
        return RouteDecision("OUT_OF_SCOPE", "prompt_injection")
    if DOCUMENT_QUOTE.search(text):
        return RouteDecision("DOCUMENT", "quote_document")
    for rule, matches in REFUSALS:
        if matches(text):
            return RouteDecision("OUT_OF_SCOPE", rule)
    if rules == "run3":
        for rule, matches in NEW_RULES[1:]:
            if matches(text):
                return RouteDecision("OUT_OF_SCOPE", rule)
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
