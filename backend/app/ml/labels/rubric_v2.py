"""pair-rubric-v2 (lenient, negotiation-aware) rule engine, ported from the engine that produced the
507 rubric labels (pairs-v2-rubric) so that train and validation pairs are labelled by the same rules.

Pure functions, no database: ``features(card)`` computes the objective facts of one pair from its
card ({"id", "campaign": {...}, "creator": {...}}, the shape the Data Studio cards used) and
``suggest(features)`` returns (brand_rating, creator_rating, brand_reasons, creator_reasons), each
rating 0-3. Rules: docs/matching/labels.md and RUBRIC_pair-rubric-v2_and_LOAD.md.

The only change from the original engine: a pair whose campaign has no deal type on record, or
whose creator lists none, is treated as "deal type unknown" (a note, not a refusal). Everything
else is byte-for-byte the same rules; tests/unit/test_rubric_v2.py pins the outputs.

Labels from this engine are RUBRIC labels, never human labels.
"""

import re  # noqa: F401  (kept from the original engine)

RUBRIC_VERSION = "pair-rubric-v2"
ENGINE_VERSION = "rubric-v2-engine-port-1"

CT = {
    "REEL": ["INSTAGRAM_REEL"],
    "STORY": ["INSTAGRAM_STORY"],
    "POST": ["INSTAGRAM_POST"],
    "CAROUSEL": ["INSTAGRAM_CAROUSEL", "INSTAGRAM_POST"],
    "SHORT": ["YOUTUBE_SHORT"],
    "VIDEO": ["YOUTUBE_VIDEO"],
}
PLAT_OF = {
    "REEL": "INSTAGRAM",
    "STORY": "INSTAGRAM",
    "POST": "INSTAGRAM",
    "CAROUSEL": "INSTAGRAM",
    "SHORT": "YOUTUBE",
    "VIDEO": "YOUTUBE",
}
TIERS = ["nano", "micro", "mid", "macro", "mega"]

# ---- category relevance (direct / adjacent creator categories; categories a creator would accept) ----
V_DIRECT = {
    "beauty": {"beauty", "skincare", "makeup", "haircare", "fragrance"},
    "fashion": {"fashion", "luxury"},
    "travel": {"travel", "adventure", "wildlife", "culture"},
    "fitness": {
        "fitness",
        "yoga",
        "nutrition",
        "weight_loss",
        "strength_training",
        "sports",
        "healthy_recipes",
    },
    "food": {"food", "recipes", "baking", "restaurants", "healthy_recipes", "nutrition"},
    "tech": {"tech", "gaming"},
    "kids": {"kids", "parenting", "pregnancy"},
    "entertainment": {"music", "comedy", "film", "dance"},
    "lifestyle": {"education", "finance", "lifestyle"},
}
V_ADJ = {
    "beauty": {"fashion", "lifestyle"},
    "fashion": {"lifestyle", "beauty", "makeup"},
    "travel": {"lifestyle", "food"},
    "fitness": {"lifestyle", "food", "dance"},
    "food": {"lifestyle", "travel"},
    "tech": {"education"},
    "kids": {"education"},
    "entertainment": {"lifestyle"},
    "lifestyle": {"tech", "comedy"},
}
V_ACCEPT = {
    "beauty": {"Beauty & Personal Care", "Skincare", "Haircare"},
    "fashion": {"Fashion & Accessories", "Footwear", "Jewellery", "E-commerce"},
    "travel": {
        "Travel & Hospitality",
        "Airlines",
        "Luggage & Travel Gear",
        "Travel cards & Fintech",
    },
    "fitness": {
        "Health & Fitness",
        "Sportswear",
        "Nutrition & Supplements",
        "Wellness",
        "Health & Wellness",
        "Wearables",
        "Organic & Natural",
    },
    "food": {
        "Food & Beverages",
        "Kitchen & Appliances",
        "Grocery & Delivery",
        "Restaurants & Cafes",
        "Home cooking",
        "Organic & Natural",
    },
    "tech": {
        "Consumer Electronics",
        "Gadgets & Technology",
        "Apps & Software",
        "Telecom",
        "Cameras & Creator Gear",
    },
    "kids": {"Baby & Kids Products", "Toys & Games", "Children's Books", "Education"},
    "entertainment": {"Entertainment & OTT", "Music & Audio"},
    "lifestyle": {"Education", "Fintech", "Apps & Software"},
}
P_DIRECT = {
    "Banquet & events": {"food", "restaurants"},
    "Herbal tea": {"fitness", "yoga", "wellness"},
    "Charge Vitamin C": {"food"},
    "CCTV installation": set(),
    "Millet cookies": {"food", "recipes", "baking", "healthy_recipes"},
    "Cereal for kids": {"food", "recipes", "healthy_recipes"},
    "Official merchandise T-shirt": {"fashion"},
    "Membership community (yearly)": {"finance", "education"},
    "Mentorship programme": {"education"},
    "Book / e-book": {"education"},
}
P_ACCEPT = {
    "Banquet & events": {"Restaurants & Cafes", "Food & Beverages"},
    "Herbal tea": {"Wellness", "Health & Wellness", "Nutrition & Supplements"},
    "Charge Vitamin C": {"Food & Beverages"},
    "Detox tea": {"Food & Beverages"},
    "CCTV installation": {"Home & Living"},
    "Millet cookies": {"Food & Beverages", "Grocery & Delivery", "Organic & Natural"},
    "Cereal for kids": {"Food & Beverages", "Grocery & Delivery", "Organic & Natural"},
    "Official merchandise T-shirt": {"Fashion & Accessories", "E-commerce"},
    "Membership community (yearly)": {"Travel cards & Fintech", "Banking & Insurance", "Education"},
    "Catering service (per plate)": {"Restaurants & Cafes"},
}
STATE = {
    c: s
    for s, cs in {
        "IN-MH": "Mumbai Pune Nagpur Thane Nashik",
        "IN-DL": "Delhi|New Delhi",
        "IN-UP": "Noida Ghaziabad Lucknow Kanpur Varanasi Agra Prayagraj Meerut",
        "IN-HR": "Gurugram Faridabad",
        "IN-KA": "Bengaluru Mysuru Mangaluru",
        "IN-TN": "Chennai Coimbatore Madurai",
        "IN-TG": "Hyderabad",
        "IN-WB": "Kolkata",
        "IN-CH": "Chandigarh",
        "IN-RJ": "Jaipur Udaipur Jodhpur",
        "IN-GJ": "Ahmedabad Surat Vadodara",
        "IN-MP": "Indore Bhopal",
        "IN-BR": "Patna",
        "IN-KL": "Kochi Thiruvananthapuram",
        "IN-OD": "Bhubaneswar",
        "IN-PB": "Amritsar Ludhiana",
        "IN-AS": "Guwahati",
    }.items()
    for c in (cs.split("|") if "|" in cs else cs.split())
}
LOCAL = {
    "Gym membership (monthly)",
    "Catering service (per plate)",
    "CCTV installation",
    "Phone repair service",
    "Bridal makeup service",
}
APPAREL = {
    "Casual shirts",
    "Relaxed-fit trousers",
    "Party dresses",
    "Women's western wear",
    "Kurta sets",
}
FAST_FASHION = {"Party dresses", "Women's western wear", "Casual shirts", "Relaxed-fit trousers"}


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def features(card):
    """Objective facts of one pair from its card: {"id", "campaign": {...}, "creator": {...}}."""
    p = card
    c, k = p["campaign"], p["creator"]
    f = {
        "pid": p.get("id"),
        "vertical": c["vertical"],
        "product": c["product"],
        "comp": c["compensation"],
        "tier": c["tier"],
    }
    cap = num(c.get("max_rate_inr"))
    fee = num(k.get("min_rate_inr"))
    rates = k.get("rates") or {}
    acct = {"INSTAGRAM": k.get("instagram"), "YOUTUBE": k.get("youtube")}
    f["plat_acct"] = {pl: bool(acct[pl]) for pl in c["platforms"]}
    unit, missing_type = {}, []
    for t in c["content_types"]:
        r = next((rates[x] for x in CT.get(t, []) if x in rates), None)
        if r is None:
            missing_type.append(t)
        else:
            unit[t] = r
    f["unit"], f["missing_type"] = unit, missing_type
    f["cap"], f["fee"] = cap, fee
    raw = (max(unit.values()) / cap) if (cap and unit) else None
    f["raw_rate_ratio"], f["adjusted"] = raw, False
    if raw and raw > 2.0 and len(unit) >= 2:
        top = max(unit, key=unit.get)
        rest_t = [t for t in unit if t != top]
        rest = [unit[t] for t in rest_t]
        swap_ok = len(c["content_types"]) >= 3 or (
            top == "VIDEO" and any(t in ("REEL", "SHORT") for t in rest_t)
        )
        if swap_ok and max(rest) / cap <= 1.5:
            raw, f["adjusted"] = max(rest) / cap, True  # swap/drop the one over-priced deliverable
    f["rate_ratio"] = raw
    f["fee_ratio"] = (cap / fee) if (cap and fee) else None
    mf = num(c.get("min_followers")) or 0
    fol = []
    if acct.get("INSTAGRAM") and "INSTAGRAM" in c["platforms"]:
        fol.append(acct["INSTAGRAM"].get("followers") or 0)
    if acct.get("YOUTUBE") and "YOUTUBE" in c["platforms"]:
        fol.append(acct["YOUTUBE"].get("subscribers") or 0)
    f["fol_ratio"] = (max(fol) / mf) if (mf and fol) else (None if not mf else 0.0)
    ig = acct.get("INSTAGRAM") if "INSTAGRAM" in c["platforms"] else None
    f["er"] = num(ig.get("engagement_rate")) if ig else None
    act = []
    if ig:
        act.append(num(ig.get("posts_30d")))
    yt = acct.get("YOUTUBE") if "YOUTUBE" in c["platforms"] else None
    if yt:
        act.append(num(yt.get("uploads_30d")))
    f["inactive"] = (
        bool(act) and all(a == 0 for a in act if a is not None) and any(a is not None for a in act)
    )
    f["yt_views"] = num(yt.get("avg_views")) if yt else None
    f["yt_subs"] = num(yt.get("subscribers")) if yt else None
    f["tier_gap"] = (
        (TIERS.index(k["reach_band"]) - TIERS.index(c["tier"]))
        if k.get("reach_band") in TIERS
        else 0
    )
    f["band"] = k.get("reach_band")
    f["er_rule"] = any("engagement rate" in x for x in (c.get("constraints") or []))
    f["lang"] = bool(set(c["languages"]) & set(k.get("languages") or []))
    f["country"] = k.get("country")
    geos = set(c.get("geographies") or [])
    city = k.get("city")
    ncr = {"Delhi", "New Delhi", "Noida", "Gurugram", "Ghaziabad", "Faridabad"}
    f["city_match"] = (
        ("IN" in geos)
        or (city in geos)
        or (STATE.get(city) in geos)
        or (city in ncr and bool(geos & ncr))
    )
    f["local"] = c["product"] in LOCAL
    f["hindi_rule"] = any(
        "Hindi-speaking" in x for x in (c.get("constraints") or [])
    ) and "hi" not in (k.get("languages") or [])
    cg, kg = (c.get("gender") or "all").lower(), (k.get("gender") or "").lower()
    f["gender_mismatch"] = (
        c["product"] in APPAREL
        and cg in ("male", "female")
        and kg in ("male", "female")
        and cg != kg
    )
    kc = set(k.get("categories") or [])
    wanted = set(c.get("creator_categories") or [])
    direct = V_DIRECT[c["vertical"]] | P_DIRECT.get(c["product"], set()) | wanted
    f["open_brief"] = not wanted
    f["cat"] = "direct" if kc & direct else ("adjacent" if kc & V_ADJ[c["vertical"]] else "none")
    f["kids_audience"] = (
        "kids" in kc and c["vertical"] != "kids" and not (kc & (direct - {"education"}))
    )
    acc = set(k.get("accepted_categories") or [])
    f["accepts"] = bool(acc & (V_ACCEPT[c["vertical"]] | P_ACCEPT.get(c["product"], set())))
    f["own_niche"] = bool(kc & (V_DIRECT[c["vertical"]] | P_DIRECT.get(c["product"], set())))
    pref = set(k.get("preferred_models") or [])
    comp = c["compensation"]
    if comp is None or not pref:
        f["deal"] = "unknown"  # V3 port: no deal type on record
    elif comp in pref:
        f["deal"] = "ok"
    # Kept only for parity with the original pair-rubric-v2 engine: BARTER_PLUS_FEE is not a
    # supported model, and after the deal-model remap (scripts/deal_models.py) these never fire.
    elif comp == "BARTER_PLUS_FEE" and "PAID" in pref:
        f["deal"] = "negotiable"
    elif comp == "PAID" and "BARTER_PLUS_FEE" in pref:
        f["deal"] = "ok"
    else:
        f["deal"] = "no"
    vals = (k.get("values_statement") or "").lower()
    ref = set(k.get("excluded_categories") or [])
    f["values_conflict"] = c["product"] == "Detox tea" and any(
        w in vals for w in ("shortcut", "detox", "unsafe supplement")
    )
    f["soft_refusal"] = (c["product"] == "Detox tea" and "Weight-loss pills" in ref) or (
        c["product"] in FAST_FASHION and "Fast fashion" in ref
    )
    return f


def suggest(f):
    rb, rc = [], []  # reasons
    # ---------------- brand side ----------------
    if not any(f["plat_acct"].values()):
        b = 0
        rb.append("no account on any required platform")
    elif f["fol_ratio"] is not None and f["fol_ratio"] < 0.10:
        b = 0
        rb.append(f"followers {f['fol_ratio']:.0%} of minimum")
    elif f["kids_audience"]:
        b = 0
        rb.append("children's channel for a non-kids product")
    elif f["cat"] == "none" and not f["open_brief"]:
        b = 0
        rb.append("content unrelated to the brief's categories")
    else:
        b = 3 if f["cat"] == "direct" else 2
        if f["cat"] == "none":
            b = 1
            rb.append("off-niche for an open brief")
        if f["cat"] == "adjacent":
            rb.append("adjacent category")
        miss = []
        if f["rate_ratio"] is not None and f["rate_ratio"] > 2.0:
            miss.append(f"rate {f['rate_ratio']:.1f}× cap (beyond negotiation)")
        if f["fol_ratio"] is not None and f["fol_ratio"] < 0.5:
            miss.append(f"followers {f['fol_ratio']:.0%} of minimum")
        if not all(f["plat_acct"].values()):
            miss.append("a required platform is missing")
        if not f["lang"]:
            miss.append("no language overlap")
        if f["inactive"]:
            miss.append("inactive (0 posts/uploads in 30 days)")
        if f["local"] and not f["city_match"]:
            miss.append("local service, creator outside the service city")
        if f["gender_mismatch"]:
            miss.append("try-on apparel for the other gender")
        if f["hindi_rule"]:
            miss.append("brief requires Hindi-speaking creators")
        weak = f["er"] is not None and (
            f["er"] < 0.005 or (f["er"] < 0.01 and f["band"] in ("nano", "micro", "mid"))
        )
        if weak and f["er_rule"]:
            miss.append(f"ER {f['er']:.1%} far below the brief's 2% rule")
        if abs(f["tier_gap"]) >= 2 and f["rate_ratio"] is not None and f["rate_ratio"] > 1.5:
            miss.append("tier far off and over budget")
        if miss:
            b = min(b, 1)
            rb += miss
        else:
            minor = []
            if f["adjusted"]:
                minor.append(f"one deliverable {f['raw_rate_ratio']:.1f}× cap - swap/drop it")
            if f["rate_ratio"] is not None and f["rate_ratio"] > 1.0:
                minor.append(f"rate {f['rate_ratio']:.1f}× cap (negotiable)")
            if f["missing_type"]:
                minor.append("no rate for " + ",".join(f["missing_type"]) + " (can be added)")
            if f["fol_ratio"] is not None and f["fol_ratio"] < 1.0:
                minor.append(f"followers {f['fol_ratio']:.0%} of minimum")
            if abs(f["tier_gap"]) >= 1:
                minor.append(f"tier {'+' if f['tier_gap'] > 0 else ''}{f['tier_gap']}")
            if not f["city_match"]:
                minor.append("city outside listed geos")
            if f["country"] != "IN":
                minor.append("country unknown")
            if weak:
                minor.append(f"weak ER {f['er']:.1%}")
            elif f["er"] is not None and f["er"] < 0.02:
                minor.append(f"ER {f['er']:.1%}")
            strong = (f["er"] is not None and f["er"] >= 0.025) or (
                f["er"] is None
                and f["yt_views"]
                and f["yt_subs"]
                and f["yt_views"] >= 0.05 * f["yt_subs"]
            )
            if b == 3 and (minor or not strong):
                b = 2
            rb += minor
            if b == 3:
                rb.append("direct niche, within budget, strong signals")
    # ---------------- creator side ----------------
    if f["values_conflict"]:
        c = 0
        rc.append("values statement conflicts with the product")
    elif f["fee_ratio"] is not None and f["fee_ratio"] < 0.33:
        c = 0
        rc.append(f"cap {f['fee_ratio']:.2f}× lowest fee (no room)")
    else:
        c = 3 if (f["accepts"] and f["own_niche"]) else 2 if (f["accepts"] or f["own_niche"]) else 1
        if c == 1:
            rc.append("category neither accepted nor their content")
        miss = []
        if f["deal"] == "no":
            miss.append(f"{f['comp']} not in their deal types")
        if not any(f["plat_acct"].values()):
            miss.append("cannot deliver on the required platform")
        if f["fee_ratio"] is not None and f["fee_ratio"] < 0.70:
            miss.append(f"cap {f['fee_ratio']:.2f}× lowest fee")
        if f["rate_ratio"] is not None and f["rate_ratio"] > 1 / 0.70:
            miss.append(f"cap {1 / f['rate_ratio']:.2f}× their rate")
        if f["soft_refusal"]:
            miss.append("product close to a refused category")
        if miss:
            c = min(c, 1)
            rc += miss
        else:
            if f["deal"] == "negotiable":
                rc.append("fee+barter vs paid: negotiable")
            if f["deal"] == "unknown":
                rc.append("deal type unknown")
            if f["adjusted"]:
                rc.append("one deliverable needs swapping")
                c = min(c, 2)
            if f["rate_ratio"] is not None and f["rate_ratio"] > 1.0:
                rc.append(f"cap {1 / f['rate_ratio']:.2f}× their rate (negotiable)")
            if c == 3 and (
                (f["rate_ratio"] is not None and f["rate_ratio"] > 1.0)
                or f["deal"] != "ok"
                or not all(f["plat_acct"].values())
                or f["missing_type"]
            ):
                c = 2
            if c == 3:
                rc.append("squarely their niche, cap covers rate")
    return b, c, rb, rc
