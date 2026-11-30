"""Code-written guideline sections (Prompt 5): payment, usage rights, exclusivity, posting and
approval are written from the card by code, with no model call.

Each section has 6 phrasings, 2 per register: "formal" (we / creators; tones formal, premium),
"friendly" (you; tones friendly, playful) and "direct" (short; tone no_nonsense). A brand may use
the 2 phrasings of its own register and the 2 of one neighbouring register (formal and friendly
also take direct; direct takes friendly), and its seed (cards.block_seed(brand, "phrasing:<key>"))
picks one of those 4. Every phrasing states each card value of the section exactly once, adds no
process, and opens with one framing sentence that states nothing checkable. Values are written as
plain words (cards keep the codes; validate.py checks the text against the codes).

Edge values: 0-day payment ("on delivery once the content is live"), 0 exclusivity days ("no
competitor exclusivity"), usage rights of 0 days or none ("with no end date"), several platforms
and content types ("Instagram and YouTube").
"""

from __future__ import annotations

from typing import Any

CODE_SECTIONS = ("payment", "usage_rights", "exclusivity", "posting", "approval")
REGISTER = {"formal": "formal", "premium": "formal", "friendly": "friendly", "playful": "friendly",
            "no_nonsense": "direct"}
NEIGHBOUR = {"formal": "direct", "friendly": "direct", "direct": "friendly"}

TRIGGER = {"after_content_live": "once the content is live",
           "after_invoice": "of us receiving your invoice",
           "after_approval": "after we approve the content"}
SCOPE = {"organic_only": "in organic posts only, not in paid ads",
         "organic_and_paid_ads": "in organic posts and in paid ads"}
WINDOW = {"weekdays": "on weekdays", "weekday_evenings": "on weekday evenings",
          "weekends": "at weekends", "festive_season": "during the festive season",
          "any_time": "at any time"}
PLATFORM = {"INSTAGRAM": "Instagram", "YOUTUBE": "YouTube", "LINKEDIN": "LinkedIn",
            "FACEBOOK": "Facebook", "TIKTOK": "TikTok", "X": "X"}
CONTENT = {"INSTAGRAM_POST": "Instagram posts", "INSTAGRAM_REEL": "Instagram Reels",
           "INSTAGRAM_STORY": "Instagram Stories", "REEL": "Reels", "STORY": "Stories",
           "POST": "posts", "YOUTUBE_VIDEO": "YouTube videos", "YOUTUBE_SHORT": "YouTube Shorts",
           "SHORT": "Shorts", "VIDEO": "videos", "LIVE": "live streams"}


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _content(code: str) -> str:
    if code in CONTENT:
        return CONTENT[code]
    words = code.lower().split("_")
    head = PLATFORM.get(code.split("_")[0], words[0])
    return " ".join([head, *words[1:]]) + "s"


def values(card: dict[str, Any]) -> dict[str, Any]:
    """The card values the code-written sections state, as words, with their fact ids."""
    p = card["policy"]
    t = p["terms"]
    days = t.get("payment_terms_days")
    trigger = t.get("payment_trigger")
    pay_when = None
    if days is not None:
        pay_when = ("on delivery once the content is live" if days == 0
                    else f"within {days} days {TRIGGER[trigger or 'after_content_live']}")
    usage_days = t.get("usage_rights_days")
    rounds = t.get("revision_rounds")
    platforms, types = [], []
    for c in p["campaigns"]:
        platforms += [PLATFORM.get(x, x.title()) for x in c.get("platforms") or []]
        types += [_content(x) for x in c.get("content_types") or []]
    campaign_ids = [f"campaign.{n}" for n in range(1, len(p["campaigns"]) + 1)]
    return {
        "pay_when": pay_when,
        "usage_for": (None if t.get("usage_scope") is None and usage_days is None else
                      "with no end date" if not usage_days else f"for {usage_days} days"),
        "usage_scope": SCOPE.get(t.get("usage_scope") or "", None),
        "exclusivity": t.get("exclusivity_days"),
        "window": WINDOW.get(t.get("posting_window") or "", None),
        "platforms": _join(list(dict.fromkeys(platforms))) if platforms else None,
        "types": _join(list(dict.fromkeys(types))) if types else None,
        "campaign_ids": campaign_ids,
        "lead": t.get("draft_lead_hours"), "review": t.get("approval_working_days"),
        "rounds": (None if rounds is None else
                   f"{rounds} revision round{'s' if rounds != 1 else ''}"),
    }


# A phrasing: (register, question for the FAQ format, framing sentence, [(sentence, fact_ids)]).
# Sentences whose value is missing on the card are skipped (a withheld term is never written).

PAY = ["terms.payment_terms_days", "terms.payment_trigger"]
USE = ["terms.usage_rights_days", "terms.usage_scope"]


def _payment(v: dict[str, Any]) -> list[tuple]:
    w = v["pay_when"]
    return [
        ("formal", "When are creators paid?", "Our payment terms for creators are set out here.",
         [(f"Creators are paid {w}.", PAY)]),
        ("formal", "What are the payment terms?", "This is how payment works for this "
         "collaboration.", [(f"We pay you {w}.", PAY)]),
        ("friendly", "When do I get paid?", "Here is how payment works for you.",
         [(f"You get paid {w}.", PAY)]),
        ("friendly", "How does payment work?", "Let's talk about payment for your content.",
         [(f"You will be paid {w}.", PAY)]),
        ("direct", "When is payment made?", "The payment rule is short.",
         [(f"You are paid {w}.", PAY)]),
        ("direct", "Payment?", "Payment for your work in one line.",
         [(f"Payment: you are paid {w}.", PAY)]),
    ]


def _usage(v: dict[str, Any]) -> list[tuple]:
    f, s = v["usage_for"], v["usage_scope"]
    return [
        ("formal", "How do you reuse my content?", "Our usage rights for creator content are set "
         "out here.", [(f"We may reuse your content {f}, {s}.", USE)]),
        ("formal", "What usage rights do you take?", "These are the usage rights we take.",
         [(f"The brand may reuse the content {f}, {s}.", USE)]),
        ("friendly", "Can you reuse my content?", "Here is how we reuse what you make.",
         [(f"Your usage rights cover reuse {f}, {s}.", USE)]),
        ("friendly", "What happens to my content after it goes up?", "A quick word on usage "
         "rights and reuse.", [(f"We can reuse your content {f}, {s}.", USE)]),
        ("direct", "Usage rights?", "Usage rights, in short.",
         [(f"We may reuse your content {f}, {s}.", USE)]),
        ("direct", "How long can you reuse my content?", "The usage rights rule is short.",
         [(f"Reuse is allowed {f}, {s}.", USE)]),
    ]


def _exclusivity(v: dict[str, Any]) -> list[tuple]:
    e = v["exclusivity"]
    ex = ["terms.exclusivity_days"]
    if e == 0:
        say = [("There is no competitor exclusivity in this collaboration.", ex),
               ("This collaboration has no competitor exclusivity.", ex),
               ("You have no competitor exclusivity with us.", ex),
               ("There is no competitor exclusivity for you.", ex),
               ("No competitor exclusivity applies to this collaboration.", ex),
               ("This collaboration comes with no competitor exclusivity.", ex)]
    else:
        say = [(f"Creators must not promote competing brands for {e} days.", ex),
               (f"For {e} days, creators must not promote competing brands.", ex),
               (f"For {e} days, you must not promote competing brands.", ex),
               (f"You must not promote competing brands for {e} days.", ex),
               (f"Do not promote competing brands for {e} days.", ex),
               (f"Competitor exclusivity: do not promote competing brands for {e} days.", ex)]
    return [
        ("formal", "Is there competitor exclusivity?", "Our terms on competing brands are set "
         "out here.", [say[0]]),
        ("formal", "Can I work with competing brands?", "This is what we ask about competitor "
         "exclusivity.", [say[1]]),
        ("friendly", "Can I promote other brands?", "Here is what we ask about competing brands.",
         [say[2]]),
        ("friendly", "What about competing brands?", "A quick word on competitor exclusivity.",
         [say[3]]),
        ("direct", "Exclusivity?", "Competing brands, in one line.", [say[4]]),
        ("direct", "Do you ask for exclusivity?", "The exclusivity rule is short.", [say[5]]),
    ]


def _posting(v: dict[str, Any]) -> list[tuple]:
    w, p, t, ids = v["window"], v["platforms"], v["types"], v["campaign_ids"]
    win = ["terms.posting_window"]
    where = [(f"The content is published on {p}.", ids)] if p else []
    what = [(f"The content types for this collaboration are {t}.", ids)] if t else []
    where_you = [(f"You publish your content on {p}.", ids)] if p else []
    what_you = [(f"The content you make for us is {t}.", ids)] if t else []
    return [
        ("formal", "When should creators post?", "Our posting window and channels for creator "
         "content are set out here.", [(f"Creators post their content {w}.", win), *where,
                                       *what]),
        ("formal", "When do you want the content posted?", "This section explains when and "
         "where we ask you to post.", [(f"We ask you to post your content {w}.", win), *where,
                                       *what]),
        ("friendly", "When should I post?", "Here is when and where to post your content for "
         "us.", [(f"Post your content {w}.", win), *where_you, *what_you]),
        ("friendly", "When does my content go up?", "A quick word on posting, timing and where "
         "your content goes.", [(f"Your content goes up {w}.", win), *where_you, *what_you]),
        ("direct", "Posting window?", "Posting, in short: when and where your content goes up.",
         [(f"Post your content {w}.", win), *where, *what]),
        ("direct", "When do I post?", "The posting rule for your content is short and simple.",
         [(f"The posting window is {w}.", win), *where, *what]),
    ]


def _approval(v: dict[str, Any]) -> list[tuple]:
    lead = ([(f"Submit your draft at least {v['lead']} hours before posting.",
              ["terms.draft_lead_hours"])] if v["lead"] is not None else [])
    review = ([(f"We review it within {v['review']} working days.",
                ["terms.approval_working_days"])] if v["review"] is not None else [])
    rounds = v["rounds"]
    r = ["terms.revision_rounds"]
    return [
        ("formal", "How does approval work?", "Our approval steps for creators are set out here.",
         [*lead, *review, *([(f"Creators get {rounds}.", r)] if rounds else [])]),
        ("formal", "How is my draft reviewed?", "This is how we review your draft.",
         [*lead, *review, *([(f"The review allows {rounds}.", r)] if rounds else [])]),
        ("friendly", "How do I get my draft approved?", "Here is how approval works for you.",
         [*lead, *review, *([(f"You get {rounds}.", r)] if rounds else [])]),
        ("friendly", "What happens to my draft?", "A quick word on review and approval.",
         [*lead, *review, *([(f"You have {rounds} if changes are needed.", r)]
                            if rounds else [])]),
        ("direct", "Approval?", "Approval, in short.",
         [*lead, *review, *([(f"Revisions: {rounds}.", r)] if rounds else [])]),
        ("direct", "How long is review?", "The approval rule is short.",
         [*lead, *review, *([(f"You get {rounds}.", r)] if rounds else [])]),
    ]


def about_values(card: dict[str, Any]) -> dict[str, Any]:
    """Brand, category, products and languages in plain words, with their fact ids."""
    from scripts.guidelines_ai.validate import language_names

    p = card["policy"]
    b = p["brand"]
    vertical = str(b["vertical"]).replace("_", " ")
    products = [x["name"] for x in p["products"]]
    return {"name": b["name"], "vertical": vertical,
            "a": "an" if vertical[:1].lower() in "aeiou" else "a",
            "products": _join(products) if products else None,
            "languages": language_names(b.get("languages") or []) or None,
            "ids": ["brand.name", "brand.vertical",
                    *(["brand.languages"] if b.get("languages") else []),
                    *(f"product.{n}" for n in range(1, len(products) + 1))]}


def _about(card: dict[str, Any]) -> list[tuple]:
    """The about section's opening sentence (Prompt 6); the model adds 1-2 sentences after it."""
    v = about_values(card)
    n, vert, a, prod, lang, ids = (v["name"], v["vertical"], v["a"], v["products"],
                                   v["languages"], v["ids"])
    offers = f" offering {prod}" if prod else ""
    sells = f" selling {prod}" if prod else ""
    for_lang = f", for audiences who speak {lang}" if lang else ""
    speak = f", and our audiences speak {lang}" if lang else ""
    return [
        ("formal", f"What is {n}?", "", [(f"{n} is {a} {vert} brand{offers}{for_lang}.", ids)]),
        ("formal", f"Who is {n}?", "", [(f"{n} works in the {vert} category{offers}{speak}.",
                                         ids)]),
        ("friendly", f"Who is {n}?", "", [(f"Meet {n}, {a} {vert} brand{offers}{for_lang}.",
                                            ids)]),
        ("friendly", f"What does {n} make?", "", [(f"{n} is the {vert} brand behind "
                                                  f"{prod or 'our range'}{speak}.", ids)]),
        ("direct", f"What is {n}?", "", [(f"{n} is {a} {vert} brand{sells}{for_lang}.", ids)]),
        ("direct", f"What does {n} sell?", "", [(f"{n} sells {prod or 'its range'} in the {vert} "
                                                 f"category{for_lang}.", ids)]),
    ]


BUILDERS = {"payment": _payment, "usage_rights": _usage, "exclusivity": _exclusivity,
            "posting": _posting, "approval": _approval}


def about_opening(card: dict[str, Any]) -> tuple[int, str, str, list[str]]:
    """(phrasing index, question for the FAQ format, sentence, fact ids) of the about opening."""
    from scripts.guidelines_ai.cards import block_seed

    options = _about(card)
    register = REGISTER.get(card["style"]["tone"], "friendly")
    allowed = [n for n, x in enumerate(options) if x[0] in (register, NEIGHBOUR[register])]
    pick = allowed[block_seed(card["policy"]["brand"]["id"], "phrasing:about") % len(allowed)]
    _register, question, _framing, [(sentence, ids)] = options[pick]
    return pick, question, sentence, ids


def phrasings(card: dict[str, Any], key: str) -> list[tuple]:
    return BUILDERS[key](values(card))


def choose(card: dict[str, Any], key: str) -> tuple[int, tuple]:
    """(index, phrasing) for this brand: its tone's register and the neighbouring one (4
    phrasings), picked by the brand seed."""
    from scripts.guidelines_ai.cards import block_seed

    register = REGISTER.get(card["style"]["tone"], "friendly")
    allowed = [n for n, x in enumerate(phrasings(card, key))
               if x[0] in (register, NEIGHBOUR[register])]
    pick = allowed[block_seed(card["policy"]["brand"]["id"], f"phrasing:{key}") % len(allowed)]
    return pick, phrasings(card, key)[pick]


def code_section(card: dict[str, Any], key: str, shape: str) -> dict[str, Any]:
    """The section as the writer's structured output would hold it, marked written_by=code."""
    index, (_register, question, framing, sentences) = choose(card, key)
    ids = sorted({i for _, f in sentences for i in f})
    if shape == "qa":
        answer = " ".join([framing, *(s for s, _ in sentences)])
        return {"key": key, "written_by": "code", "phrasing": index,
                "qa": [{"q": question, "a": answer, "fact_ids": ids, "written_by": "code"}]}
    units = [{"text": framing, "fact_ids": ids, "written_by": "code"},
             *({"text": s, "fact_ids": f, "written_by": "code"} for s, f in sentences)]
    return {"key": key, "written_by": "code", "phrasing": index, shape: units}


def with_about_opening(card: dict[str, Any], section: dict[str, Any] | None,
                       shape: str) -> dict[str, Any]:
    """The about section with the code-written opening first and the model's units after it
    (a previous opening is replaced, so this can run again after a repair)."""
    index, question, sentence, ids = about_opening(card)
    section = dict(section or {"key": "about"})
    opening = {"text": sentence, "fact_ids": ids, "written_by": "code"}
    if shape == "qa":
        pairs = [x for x in section.get("qa") or [] if x.get("written_by") != "code"]
        section["qa"] = [{"q": question, "a": sentence, "fact_ids": ids, "written_by": "code"},
                         *pairs]
    else:
        other = "sentences" if shape == "items" else "items"
        model = [x for x in (section.get(shape) or section.get(other) or [])
                 if not (isinstance(x, dict) and x.get("written_by") == "code")]
        section.pop(other, None)
        # model units keep no positional id: the opening is unit 1, the model's 2, 3, ...
        section[shape] = [opening, *({k: val for k, val in x.items() if k != "id"}
                                     if isinstance(x, dict) else x for x in model)]
    section.update(key="about", written_by="code+model", opening_phrasing=index)
    return section


def add_code_sections(card: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    """The writer's output with the code-written sections in place (any the model wrote for
    these keys are replaced) and the about section's code-written opening first."""
    from scripts.guidelines_ai.validate import shape, writable_keys

    keys = [k for k in writable_keys(card) if k in CODE_SECTIONS]
    sections = [s for s in out.get("sections", []) if s.get("key") not in CODE_SECTIONS]
    if "about" in writable_keys(card):
        about = next((s for s in sections if s.get("key") == "about"), None)
        sections = [s for s in sections if s.get("key") != "about"]
        sections.insert(0, with_about_opening(card, about, shape(card, "about")))
    sections += [code_section(card, k, shape(card, k)) for k in keys]
    return {**out, "sections": sections}
