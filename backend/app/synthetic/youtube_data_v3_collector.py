"""BrandBridge AI - YouTube Data API v3 collector for Indian creators (version 5, plan-driven).

Generalised from collector v4 (brandbridge_youtube_remaining_collector.py, which filled the 355-creator plan):
the targets now come from a plan file, so the same script serves every future collection run.

What it does
  * Targets = a plan of places per category x reach band (nano/micro/mid/macro/mega) plus a regional-language quota
    per category (Marathi, Kannada, Tamil, Telugu, Bengali). Already-filled places are subtracted: an optional
    manifest CSV of creators selected earlier (primary_category, reach_band, main_language) and every creator this
    collector already saved in --out. Re-runs continue where the last run stopped.
  * Language and category are VERIFIED from the channel's own recent uploads (audio language, script of the titles,
    keywords, YouTube categoryId); the search query language is only a hint.
  * Filters before any expensive call: India, visible subscribers >= 1k, active in the last 90 days, >= 5 uploads,
    not a brand / label / news / media house, not a faceless compilation or rhymes channel, not already known
    (any channel id found in the --exclude files/folders, e.g. the database export, earlier collections, step-16 removals).
  * Regional places are reserved: Hindi/English creators cannot take the places a row still needs for its regional quota.
  * Quota budget in units (search = 100, everything else = 1). Stops cleanly before the budget; rerun the next day.
  * Output: one UC<channel id>.json per accepted creator (metadata / authorized_channel / youtube_data_api_v3 / normalized),
    with metadata.brandbridge_category, subscriber_tier, main_language, plan_slot, category/language evidence and activity,
    plus _rejected.csv, _runs.json and the resumable state files. This is the input of synthetic_creator_generator.py
    (and of brandbridge_youtube_pipeline/01_ingest_youtube.py).

Plan file (JSON) - write a starting template with --write-plan-template plan.json:
  {"name": "regional_v1",
   "categories": {"food": {"tiers": [0, 6, 4, 2, 0], "regional": [3, 3, 2, 2, 2]}, ...}}
  tiers    = places per band  nano, micro, mid, macro, mega   (nano < 10k, micro 10k-100k, mid 100k-500k, macro 500k-1M, mega >= 1M subscribers)
  regional = how many of those places must be mr, kn, ta, te, bn creators (sum per category <= sum of tiers, plus overflow)
  Categories must be one of: music dance comedy film fitness kids yoga food tech lifestyle beauty fashion travel education parenting.

Run (Windows or macOS, Python 3.10+, pip install requests)
  python youtube_data_v3_collector.py --write-plan-template my_plan.json      # edit the numbers
  python youtube_data_v3_collector.py --plan my_plan.json --plan-only         # no API calls: show what is open
  python youtube_data_v3_collector.py --plan my_plan.json --env <REPO>/.env --units 9000 \
         --out ~/Downloads/youtube_collect/api_collected --exclude <db export of existing channel ids> <earlier collection folders>
  Without --plan the built-in DEFAULT_PLAN (regional_v1, 96 regional micro/mid creators) is used.
  The API key is read from YOUTUBE_API_KEY (environment or the --env file) or asked for (hidden); it is never printed or saved.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import re
import statistics
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

try:
    import requests
except ImportError as exc:  # pragma: no cover
    raise SystemExit("pip install requests") from exc

UTC = UTC
API_BASE = "https://www.googleapis.com/youtube/v3"
TIERS = ("nano", "micro", "mid", "macro", "mega")
REGIONAL = ("mr", "kn", "ta", "te", "bn")
LANG_NAME = {"mr": "Marathi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "bn": "Bengali", "hi": "Hindi", "en": "English",
             "ml": "Malayalam", "gu": "Gujarati", "pa": "Punjabi", "or": "Odia", "as": "Assamese", "ur": "Urdu", "bho": "Bhojpuri"}
NAME_TO_CODE = {v.lower(): k for k, v in LANG_NAME.items()}
INDIAN_LANGS = {"hi", "mr", "kn", "ta", "te", "bn", "ml", "gu", "pa", "or", "as", "ur", "bho", "sa", "kok", "mai", "ne"}
ACTIVE_DAYS = 90
MIN_UPLOADS = 5
MIN_SUBSCRIBERS = 1_000
UNIT_COST = {"search": 100}  # every other list call costs 1 unit

# ------------------------------------------------------------------------------------------- the plan
# Default plan "regional_v1": the biggest gap in the 6 Nov 2026 data is regional-language supply (Marathi 18 creators vs
# 125 campaigns, Kannada 11 vs 74). 96 places, every one reserved for a regional creator, micro and mid first.
DEFAULT_PLAN = {
    "name": "regional_v1",
    "categories": {c: {"tiers": [0, 6, 4, 2, 0], "regional": [3, 3, 2, 2, 2]}
                   for c in ("beauty", "fashion", "food", "lifestyle", "tech", "travel", "fitness", "comedy")},
}
PLAN_NAME = DEFAULT_PLAN["name"]
ADD_PLAN: dict[str, dict] = {}       # filled by load_plan() before anything runs


def load_plan(path: str | None) -> None:
    """Read the plan JSON (or DEFAULT_PLAN) into ADD_PLAN, checking categories and shapes."""
    global PLAN_NAME
    plan = json.loads(Path(path).expanduser().read_text(encoding="utf-8")) if path else DEFAULT_PLAN
    cats = plan.get("categories") or {}
    if not cats:
        raise SystemExit("the plan has no categories")
    ADD_PLAN.clear()
    for c, r in cats.items():
        c = c.strip().lower()
        if c not in CAT_TERMS:
            raise SystemExit(f"plan category '{c}' is not supported; use one of {sorted(CAT_TERMS)}")
        tiers, regional = list(r.get("tiers") or [0] * 5), list(r.get("regional") or [0] * 5)
        if len(tiers) != 5 or len(regional) != 5 or min(tiers + regional) < 0:
            raise SystemExit(f"plan category '{c}': tiers and regional need 5 non-negative numbers each")
        ADD_PLAN[c] = {"tiers": tuple(int(x) for x in tiers), "regional": tuple(int(x) for x in regional)}
    PLAN_NAME = str(plan.get("name") or Path(path or "plan").stem)


# Where a row may take regional creators beyond its band places (only when its regional quota no longer fits).
REGIONAL_OVERFLOW_TIERS = {"music": ("mid",), "default": ("micro", "mid")}

# ------------------------------------------------------------------------------------------- discovery queries
CAT_TERMS = {   # English terms; romanised queries are "<Language> <term>"
    "music": ["singer", "song cover", "music"], "dance": ["dance", "dance cover", "choreography"],
    "comedy": ["comedy", "funny videos", "comedy sketch"], "film": ["movie review", "cinema", "film explained"],
    "fitness": ["fitness", "workout", "gym"], "kids": ["kids activities", "kids vlog", "kids learning"],
    "yoga": ["yoga", "yoga for beginners", "meditation"], "food": ["cooking", "recipe", "food vlog"],
    "tech": ["tech", "mobile review", "gadgets"], "lifestyle": ["vlog", "daily vlog", "lifestyle"],
    "beauty": ["makeup", "skincare", "beauty"], "fashion": ["fashion", "saree styling", "outfit ideas"],
    "travel": ["travel vlog", "travel", "tour"], "education": ["education", "study", "exam preparation"],
    "parenting": ["parenting", "mom vlog", "baby care"],
}
NATIVE = {  # native-script phrases (from v3, extended)
    "music": {"hi": ["हिंदी गायक संगीत", "गाना कवर"], "mr": ["मराठी गाणी गायक"], "kn": ["ಕನ್ನಡ ಹಾಡು ಗಾಯಕ"], "ta": ["தமிழ் பாடல் பாடகர்"], "te": ["తెలుగు పాటలు గాయకుడు"], "bn": ["বাংলা গান গায়ক"]},
    "dance": {"hi": ["डांस वीडियो", "हिंदी डांस कोरियोग्राफी"], "mr": ["मराठी डान्स", "लावणी नृत्य"], "kn": ["ಕನ್ನಡ ಡಾನ್ಸ್"], "ta": ["தமிழ் டான்ஸ்"], "te": ["తెలుగు డాన్స్"], "bn": ["বাংলা নাচ"]},
    "comedy": {"hi": ["हिंदी कॉमेडी", "कॉमेडी वीडियो"], "mr": ["मराठी कॉमेडी", "मराठी विनोद"], "kn": ["ಕನ್ನಡ ಕಾಮಿಡಿ"], "ta": ["தமிழ் காமெடி"], "te": ["తెలుగు కామెడీ"], "bn": ["বাংলা কমেডি"]},
    "film": {"hi": ["फिल्म रिव्यू", "मूवी एक्सप्लेन"], "mr": ["मराठी चित्रपट समीक्षा"], "kn": ["ಕನ್ನಡ ಸಿನಿಮಾ ವಿಮರ್ಶೆ"], "ta": ["தமிழ் சினிமா விமர்சனம்"], "te": ["తెలుగు సినిమా రివ్యూ"], "bn": ["বাংলা সিনেমা রিভিউ"]},
    "fitness": {"hi": ["फिटनेस वर्कआउट", "जिम वर्कआउट हिंदी"], "mr": ["मराठी फिटनेस व्यायाम"], "kn": ["ಕನ್ನಡ ಫಿಟ್ನೆಸ್"], "ta": ["தமிழ் உடற்பயிற்சி"], "te": ["తెలుగు ఫిట్‌నెస్"], "bn": ["বাংলা ফিটনেস"]},
    "kids": {"hi": ["बच्चों के लिए गतिविधियाँ"], "mr": ["मुलांसाठी मराठी"], "kn": ["ಮಕ್ಕಳ ಕನ್ನಡ"], "ta": ["குழந்தைகள் தமிழ்"], "te": ["పిల్లల తెలుగు"], "bn": ["বাচ্চাদের বাংলা"]},
    "yoga": {"hi": ["योग हिंदी", "योगासन"], "mr": ["मराठी योग"], "kn": ["ಕನ್ನಡ ಯೋಗ"], "ta": ["தமிழ் யோகா"], "te": ["తెలుగు యోగా"], "bn": ["বাংলা যোগ ব্যায়াম"]},
    "food": {"hi": ["हिंदी रेसिपी", "खाना बनाने की विधि"], "mr": ["मराठी पाककृती", "मराठी रेसिपी"], "kn": ["ಕನ್ನಡ ಅಡುಗೆ"], "ta": ["தமிழ் சமையல்"], "te": ["తెలుగు వంటలు"], "bn": ["বাংলা রান্না"]},
    "tech": {"hi": ["हिंदी टेक", "मोबाइल रिव्यू हिंदी"], "mr": ["मराठी टेक"], "kn": ["ಕನ್ನಡ ಟೆಕ್"], "ta": ["தமிழ் டெக்"], "te": ["తెలుగు టెక్"], "bn": ["বাংলা টেক"]},
    "lifestyle": {"hi": ["हिंदी व्लॉग", "डेली व्लॉग"], "mr": ["मराठी व्लॉग"], "kn": ["ಕನ್ನಡ ವ್ಲಾಗ್"], "ta": ["தமிழ் வ்லாக்"], "te": ["తెలుగు వ్లాగ్"], "bn": ["বাংলা ভ্লগ"]},
    "beauty": {"hi": ["मेकअप हिंदी", "स्किनकेयर हिंदी"], "mr": ["मराठी मेकअप"], "kn": ["ಕನ್ನಡ ಮೇಕಪ್"], "ta": ["தமிழ் மேக்கப்"], "te": ["తెలుగు మేకప్"], "bn": ["বাংলা মেকআপ"]},
    "fashion": {"hi": ["फैशन हिंदी", "साड़ी स्टाइलिंग"], "mr": ["मराठी फॅशन", "नऊवारी साडी"], "kn": ["ಕನ್ನಡ ಫ್ಯಾಷನ್"], "ta": ["தமிழ் ஃபேஷன்"], "te": ["తెలుగు ఫ్యాషన్"], "bn": ["বাংলা ফ্যাশন"]},
    "travel": {"hi": ["हिंदी ट्रैवल व्लॉग"], "mr": ["मराठी प्रवास"], "kn": ["ಕನ್ನಡ ಪ್ರವಾಸ"], "ta": ["தமிழ் பயணம்"], "te": ["తెలుగు ప్రయాణం"], "bn": ["বাংলা ভ্রমণ"]},
    "education": {"hi": ["हिंदी शिक्षा", "पढ़ाई हिंदी"], "mr": ["मराठी शिक्षण", "मराठी अभ्यास"], "kn": ["ಕನ್ನಡ ಶಿಕ್ಷಣ"], "ta": ["தமிழ் கல்வி"], "te": ["తెలుగు విద్య"], "bn": ["বাংলা শিক্ষা"]},
    "parenting": {"hi": ["पेरेंटिंग हिंदी", "बच्चों की परवरिश"], "mr": ["मराठी पालकत्व"], "kn": ["ಕನ್ನಡ ಪೋಷಕತ್ವ"], "ta": ["தமிழ் பெற்றோர்"], "te": ["తెలుగు పేరెంటింగ్"], "bn": ["বাংলা প্যারেন্টিং"]},
}

# ------------------------------------------------------------------------------------------- classification lexicons
KW = {
    "music": ["song", "songs", "singer", "singing", "cover", "music", "unplugged", "bhajan", "ghazal", "rap", "rapper", "album", "gaana",
              "गाना", "गाने", "गाणे", "गाणी", "गीत", "பாடல்", "పాట", "ಹಾಡು", "গান"],
    "dance": ["dance", "dancer", "choreography", "choreo", "kathak", "bharatanatyam", "kuchipudi", "lavani", "bhangra", "garba",
              "डांस", "नृत्य", "डान्स", "நடனம்", "டான்ஸ்", "డాన్స్", "ನೃತ್ಯ", "ಡಾನ್ಸ್", "নাচ"],
    "comedy": ["comedy", "funny", "prank", "sketch", "standup", "stand-up", "stand up", "roast", "comedian", "spoof", "vines",
               "कॉमेडी", "विनोद", "காமெடி", "కామెడీ", "ಕಾಮಿಡಿ", "কমেডি"],
    "film": ["movie", "film", "cinema", "trailer", "box office", "bollywood", "tollywood", "kollywood", "sandalwood", "explained",
             "movie review", "फिल्म", "सिनेमा", "चित्रपट", "சினிமா", "படம்", "సినిమా", "ಸಿನಿಮಾ", "সিনেমা"],
    "fitness": ["workout", "fitness", "gym", "exercise", "fat loss", "weight loss", "bodybuilding", "abs", "cardio", "hiit", "muscle",
                "फिटनेस", "व्यायाम", "वजन", "உடற்பயிற்சி", "ఫిట్‌నెస్", "ಫಿಟ್ನೆಸ್", "ব্যায়াম"],
    "kids": ["kids", "children", "toddler", "toys", "baby", "bachche", "बच्चों", "मुलांसाठी", "குழந்தை", "పిల్లల", "ಮಕ್ಕಳ", "বাচ্চা"],
    "yoga": ["yoga", "asana", "pranayama", "meditation", "surya namaskar", "योग", "ध्यान", "प्राणायाम", "யோகா", "యోగా", "ಯೋಗ", "যোগ"],
    "food": ["recipe", "cooking", "kitchen", "food", "street food", "thali", "biryani", "masala", "chutney", "रेसिपी", "खाना", "पाककृती",
             "सामग्री", "சமையல்", "ரெசிபி", "వంట", "రెసిపీ", "ಅಡುಗೆ", "ರೆಸಿಪಿ", "রান্না", "রেসিপি"],
    "tech": ["tech", "smartphone", "mobile", "unboxing", "gadget", "laptop", "android", "iphone", "camera", "5g", "processor",
             "टेक", "मोबाइल", "டெக்", "మొబైల్", "ಮೊಬೈಲ್", "মোবাইল"],
    "lifestyle": ["vlog", "daily vlog", "routine", "day in my life", "family vlog", "lifestyle", "haul", "home tour", "व्लॉग", "ब्लॉग",
                  "வ்லாக்", "వ్లాగ్", "ವ್ಲಾಗ್", "ভ্লগ"],
    "beauty": ["makeup", "skincare", "skin care", "beauty", "haircare", "hair care", "grwm", "mehndi", "nail", "lipstick", "मेकअप",
               "ब्यूटी", "मेहंदी", "மேக்கப்", "మేకప్", "ಮೇಕಪ್", "মেকআপ"],
    "fashion": ["fashion", "outfit", "styling", "saree", "lehenga", "kurti", "lookbook", "ootd", "try on", "try-on", "meesho haul",
                "फैशन", "साड़ी", "साडी", "ஃபேஷன்", "புடவை", "ఫ్యాషన్", "చీర", "ಫ್ಯಾಷನ್", "ಸೀರೆ", "ফ্যাশন", "শাড়ি"],
    "travel": ["travel", "trip", "tour", "trek", "road trip", "places to visit", "explore", "yatra", "यात्रा", "ट्रैवल", "प्रवास",
               "பயணம்", "ప్రయాణం", "ಪ್ರವಾಸ", "ভ্রমণ"],
    "education": ["class", "lecture", "exam", "upsc", "ssc", "neet", "jee", "tutorial", "lesson", "study", "maths", "science", "gk",
                  "board exam", "chapter", "english speaking", "शिक्षा", "पढ़ाई", "अभ्यास", "கல்வி", "విద్య", "ಶಿಕ್ಷಣ", "শিক্ষা"],
    "parenting": ["parenting", "mom", "mother", "baby care", "pregnancy", "newborn", "motherhood", "mommy", "parents", "पेरेंटिंग",
                  "गर्भावस्था", "पालकत्व", "பெற்றோர்", "పేరెంటింగ్", "ಪೋಷಕ", "প্যারেন্টিং"],
}
YT_CATEGORY = {"10": ["music", "dance"], "23": ["comedy"], "1": ["film"], "27": ["education"], "28": ["tech"], "19": ["travel"],
               "17": ["fitness", "yoga"], "26": ["beauty", "fashion", "food", "lifestyle"], "22": ["lifestyle", "parenting"],
               "24": ["comedy", "film", "dance"]}
BRAND_TITLE = re.compile(r"\b(records|pvt\.?\s*ltd|private limited|limited|llp|news|television|network|films|cinemas|media|broadcast|label)\b", re.I)
BRAND_DESC = re.compile(r"\b(pvt\.?\s*ltd|private limited|llp|production house|record label|news channel|media company|music company|"
                        r"official channel of|official youtube channel of)\b", re.I)
FACELESS = re.compile(r"\b(nursery rhymes|rhymes|cartoons?|animation|animated|3d|whatsapp status|status video|lyrics|jukebox|"
                      r"compilation|top 10|facts|ringtone)\b", re.I)
SCRIPTS = {"ta": "஀-௿", "te": "ఀ-౿", "kn": "ಀ-೿", "bn": "ঀ-৿", "ml": "ഀ-ൿ",
           "gu": "઀-૿", "pa": "਀-੿", "or": "଀-୿", "deva": "ऀ-ॿ", "latin": "a-zA-Z"}
MARATHI_MARKERS = ["आहे", "नाही", "आणि", "मराठी", "कसे", "करा", "आपण", "आम्ही", "माझ्या", "तुम्ही", "ची ", "चा ", "चे ", "ला "]
ROMAN_HINDI = re.compile(r"\b(hai|hain|kaise|kya|nahi|mein|aur|kare|karo|wala|wali|bhai|yaar|apna|apni)\b", re.I)
ROMAN_LANG = {"ta": re.compile(r"\btamil\b", re.I), "te": re.compile(r"\btelugu\b", re.I), "kn": re.compile(r"\bkannada\b", re.I),
              "mr": re.compile(r"\bmarathi\b", re.I), "bn": re.compile(r"\b(bengali|bangla)\b", re.I)}
INDIA_HINT = re.compile(r"\b(india|indian|bharat|mumbai|delhi|bengaluru|bangalore|chennai|hyderabad|kolkata|pune|kerala|punjab|"
                        r"maharashtra|karnataka|tamil|telugu|marathi|kannada|bengali|bangla|hindi)\b", re.I)


# ------------------------------------------------------------------------------------------- helpers
def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def safe_int(v: Any, d: int = 0) -> int:
    try:
        return d if v in (None, "") else int(v)
    except (TypeError, ValueError):
        return d


def parse_dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def parse_duration_seconds(value: str | None) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not m:
        return 0
    d, h, mi, s = (safe_int(x) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def tier_of(subs: int | None) -> str | None:
    if subs is None or subs < MIN_SUBSCRIBERS:
        return None
    return "nano" if subs < 10_000 else "micro" if subs < 100_000 else "mid" if subs < 500_000 else "macro" if subs < 1_000_000 else "mega"


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
    except (OSError, json.JSONDecodeError):
        path.replace(path.with_suffix(path.suffix + ".corrupt"))
        return default


def save_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


def downloads_dir() -> Path:
    home = Path.home()
    for p in (home / "Downloads", home / "OneDrive" / "Downloads"):
        if p.exists():
            return p
    return home / "Downloads"


def read_api_key(env_path: str | None) -> str:
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key and env_path and Path(env_path).exists():
        for line in Path(env_path).read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*YOUTUBE_API_KEY\s*=\s*['\"]?([^'\"\s]+)", line)
            if m:
                key = m.group(1)
    if not key and sys.stdin.isatty():
        key = getpass.getpass("YouTube Data API v3 key (input hidden): ").strip()
    return key


def norm_lang(code: str | None) -> str | None:
    if not code:
        return None
    c = code.strip().lower().replace("_", "-").split("-")[0]
    if c in ("zxx", "und", ""):
        return None
    return NAME_TO_CODE.get(c, c)


# ------------------------------------------------------------------------------------------- API with a unit budget
class BudgetExhausted(RuntimeError):
    pass


class QuotaExceeded(RuntimeError):
    pass


class YouTube:
    def __init__(self, key: str, budget: int, delay: float = 0.1):
        self.key, self.budget, self.delay, self.used = key, budget, delay, 0
        self.calls = Counter()
        self.session = requests.Session()

    def get(self, resource: str, params: dict[str, Any]) -> dict[str, Any]:
        cost = UNIT_COST.get(resource, 1)
        if self.used + cost > self.budget:
            raise BudgetExhausted(f"unit budget {self.budget} reached ({self.used} used)")
        q = dict(params, key=self.key)
        for attempt in range(4):
            try:
                r = self.session.get(f"{API_BASE}/{resource}", params=q, timeout=30)
            except requests.RequestException as exc:
                if attempt == 3:
                    raise RuntimeError(f"{resource}: network error {type(exc).__name__}") from None
                time.sleep(2 ** attempt)
                continue
            finally:
                time.sleep(self.delay)
            self.used += cost
            self.calls[resource] += 1
            try:
                body = r.json()
            except ValueError:
                body = {"raw_text": r.text[:500]}
            if r.ok:
                return body
            text = json.dumps(body)[:2000].lower()
            if any(m in text for m in ("quotaexceeded", "dailylimitexceeded", "ratelimitexceeded", "resource_exhausted")):
                raise QuotaExceeded(f"{resource}: YouTube quota reached")
            if r.status_code >= 500 and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"{resource}: HTTP {r.status_code} {(body.get('error') or {}).get('message', '')}")
        raise RuntimeError(f"{resource}: failed after retries")


# ------------------------------------------------------------------------------------------- plan state
class Plan:
    """Open band places C[cat][tier], open regional quota L[cat][lang], overflow allowance per row."""

    def __init__(self, filled_cells: Counter, filled_lang: Counter, overflow_used: Counter, allow_overflow: bool, release_reserve: bool):
        self.C = {c: {t: max(0, r["tiers"][i] - filled_cells[(c, t)]) for i, t in enumerate(TIERS)} for c, r in ADD_PLAN.items()}
        self.L = {c: {lang: max(0, r["regional"][i] - filled_lang[(c, lang)]) for i, lang in enumerate(REGIONAL)} for c, r in ADD_PLAN.items()}
        self.allow_overflow, self.release = allow_overflow, release_reserve
        self.overflow_used = overflow_used

    def cells(self, c: str) -> int:
        return sum(self.C[c].values())

    def lang_open(self, c: str) -> int:
        return sum(self.L[c].values())

    def overflow(self, c: str) -> int:
        return max(0, self.lang_open(c) - self.cells(c)) if self.allow_overflow else 0

    def overflow_tiers(self, c: str) -> tuple[str, ...]:
        return REGIONAL_OVERFLOW_TIERS.get(c, REGIONAL_OVERFLOW_TIERS["default"])

    def hi_en_spare(self, c: str) -> int:
        return self.cells(c) if self.release else max(0, self.cells(c) - self.lang_open(c))

    def total_open(self) -> int:
        return sum(self.cells(c) + self.overflow(c) for c in ADD_PLAN)

    def tier_needed(self, tier: str) -> bool:
        return any(self.C[c][tier] > 0 or (self.overflow(c) > 0 and tier in self.overflow_tiers(c)) for c in ADD_PLAN)

    def try_assign(self, cats: list[str], tier: str, lang: str | None) -> tuple[str, str] | None:
        """Return (category, slot) and book it, or None. Regional creators fill their row's language quota first."""
        options = []
        cats = [c for c in cats if c in ADD_PLAN]          # categories outside the plan never take a place
        for rank, c in enumerate(cats):
            regional = lang in REGIONAL and self.L[c].get(lang, 0) > 0
            if regional and self.C[c][tier] > 0:
                options.append((0, rank, c, "cell", True))
            elif regional and self.overflow(c) > 0 and tier in self.overflow_tiers(c):
                options.append((1, rank, c, "regional_overflow", True))
            elif self.C[c][tier] > 0 and self.hi_en_spare(c) > 0:
                options.append((2, rank, c, "cell", False))
        if not options:
            return None
        _, _, c, slot, regional = min(options)
        if slot == "cell":
            self.C[c][tier] -= 1
        else:
            self.overflow_used[c] += 1
        if regional:
            self.L[c][lang] -= 1
        return c, slot

    def need_weight(self, c: str, lang: str) -> int:
        if lang in REGIONAL:
            return min(self.L[c][lang], self.cells(c) + self.overflow(c))
        return self.hi_en_spare(c)


def count_filled(manifest: Path | None, out_dir: Path) -> tuple[Counter, Counter, Counter, str]:
    cells, langs, overflow = Counter(), Counter(), Counter()
    source = "no manifest"
    if manifest and manifest.exists():
        with manifest.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                c, t = (row.get("primary_category") or "").strip().lower(), (row.get("reach_band") or "").strip().lower()
                lang = norm_lang(row.get("main_language"))
                if c in ADD_PLAN and t in TIERS:
                    cells[(c, t)] += 1
                    if lang in REGIONAL:
                        langs[(c, lang)] += 1
        source = f"manifest {manifest.name}"
    else:
        source = "no manifest (only this collector's own saves count as filled)"
    for p in out_dir.glob("UC*.json"):
        try:
            md = json.loads(p.read_text(encoding="utf-8")).get("metadata", {})
        except (OSError, json.JSONDecodeError):
            continue
        c, t, lang, slot = md.get("brandbridge_category"), md.get("subscriber_tier"), md.get("main_language"), md.get("plan_slot")
        if c in ADD_PLAN and t in TIERS:
            if slot == "regional_overflow":
                overflow[c] += 1
            else:
                cells[(c, t)] += 1
            if lang in REGIONAL:
                langs[(c, lang)] += 1
    return cells, langs, overflow, source


def load_excluded(paths: list[str], out_dir: Path) -> set[str]:
    """Channel ids to skip, from the given files/folders. The collector's own output folder is never scanned
    (its state files list the channels still to be checked)."""
    ids: set[str] = set()
    pat = re.compile(r"UC[0-9A-Za-z_-]{22}")
    out_res = out_dir.resolve()
    for p in paths:
        pp = Path(p).expanduser()
        if not pp.exists():
            print(f"  (exclude source not found, skipped: {pp})")
            continue
        files = list(pp.rglob("*")) if pp.is_dir() else [pp]
        for f in files:
            if out_res in f.resolve().parents:
                continue
            if f.is_file() and f.suffix.lower() in (".csv", ".txt", ".json", ".tsv"):
                try:
                    ids.update(pat.findall(f.read_text(encoding="utf-8", errors="ignore")))
                except OSError:
                    pass
    ids.update(p.stem for p in out_dir.glob("UC*.json"))
    return ids


# ------------------------------------------------------------------------------------------- classification
def classify_language(channel: dict, videos: list[dict]) -> tuple[str | None, str, bool]:
    """(code, evidence, confident). Audio-language majority > script majority > romanised language name."""
    titles = [((v.get("snippet") or {}).get("title") or "") for v in videos]
    audio = Counter(norm_lang((v.get("snippet") or {}).get("defaultAudioLanguage") or (v.get("snippet") or {}).get("defaultLanguage"))
                    for v in videos)
    audio.pop(None, None)
    n = max(1, len(videos))
    if audio:
        code, k = audio.most_common(1)[0]
        if k >= 3 and k / n >= 0.5:
            if code == "hi" and sum(any(m in t for m in MARATHI_MARKERS) for t in titles) >= 0.3 * n:
                return "mr", f"audio hi on {k}/{n} but Marathi words in titles", True
            return code, f"defaultAudioLanguage {code} on {k}/{n} uploads", True
    script = Counter()
    for t in titles:
        counts = {s: len(re.findall(f"[{rng}]", t)) for s, rng in SCRIPTS.items()}
        best = max(counts, key=counts.get)
        if counts[best] >= 3:
            script[best] += 1
    if script:
        s, k = script.most_common(1)[0]
        if k / n >= 0.4:
            if s == "deva":
                mr = sum(any(m in t for m in MARATHI_MARKERS) for t in titles)
                return ("mr", f"Devanagari titles {k}/{n}, Marathi words in {mr}", True) if mr >= 0.25 * n else ("hi", f"Devanagari titles {k}/{n}", True)
            if s == "latin":
                for code, rx in ROMAN_LANG.items():
                    hits = sum(bool(rx.search(t)) for t in titles)
                    if hits >= 0.4 * n:
                        return code, f"'{LANG_NAME[code]}' named in {hits}/{n} titles", True
                rh = sum(bool(ROMAN_HINDI.search(t)) for t in titles)
                return ("hi", f"romanised Hindi in {rh}/{n} titles", True) if rh >= 0.3 * n else ("en", f"Latin titles {k}/{n}", False)
            return s, f"{LANG_NAME.get(s, s)} script titles {k}/{n}", True
    ch = norm_lang((channel.get("snippet") or {}).get("defaultLanguage"))
    return (ch, "channel defaultLanguage only", False) if ch else (None, "no language evidence", False)


def kw_hits(text: str, words: list[str]) -> int:
    t = text.lower()
    n = 0
    for w in words:
        if re.match(r"^[a-z0-9 \-]+$", w):
            n += len(re.findall(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t))
        else:
            n += t.count(w.lower())
    return n


def classify_category(channel: dict, videos: list[dict], hint: str | None) -> tuple[list[str], dict, str]:
    sn = channel.get("snippet") or {}
    text = " ".join([sn.get("title") or "", sn.get("description") or ""] +
                    [((v.get("snippet") or {}).get("title") or "") + " " + " ".join(((v.get("snippet") or {}).get("tags") or [])[:10])
                     for v in videos])
    scores = {c: float(kw_hits(text, words)) for c, words in KW.items()}
    for v in videos:
        for c in YT_CATEGORY.get(str((v.get("snippet") or {}).get("categoryId")), []):
            scores[c] += 0.5
    top = max(scores.values()) if scores else 0
    if top < 2:
        return [], scores, "too little category evidence"
    plausible = [c for c, s in sorted(scores.items(), key=lambda kv: -kv[1]) if s >= 0.4 * top]
    if hint in plausible:
        plausible.remove(hint)
        plausible.insert(0, hint)
    ev = ", ".join(f"{c}:{scores[c]:.1f}" for c in plausible[:4])
    return plausible[:4], scores, ev


def screen_channel(ch: dict, excluded: set[str]) -> tuple[str | None, str, dict]:
    """Cheap checks on channels.list data. Returns (reject_reason or None, detail, facts)."""
    sn, st = ch.get("snippet") or {}, ch.get("statistics") or {}
    cid = ch.get("id")
    facts = dict(country=(sn.get("country") or "").upper() or None, subs=None, tier=None)
    if cid in excluded:
        return "already_known", "in an --exclude source or an earlier run", facts
    if st.get("hiddenSubscriberCount") or st.get("subscriberCount") in (None, ""):
        return "hidden_subscribers", "", facts
    subs = safe_int(st.get("subscriberCount"))
    facts.update(subs=subs, tier=tier_of(subs))
    if facts["tier"] is None:
        return "below_1k", str(subs), facts
    if facts["country"] and facts["country"] != "IN":
        return "not_indian", facts["country"], facts
    if safe_int(st.get("videoCount")) < MIN_UPLOADS:
        return "too_few_videos", st.get("videoCount", ""), facts
    m = BRAND_TITLE.search(sn.get("title") or "") or BRAND_DESC.search((sn.get("description") or "")[:500])
    if m:
        return "brand_or_media", m.group(0), facts
    if FACELESS.search(sn.get("title") or ""):
        return "faceless_or_compilation", FACELESS.search(sn.get("title") or "").group(0), facts
    return None, "", facts


# ------------------------------------------------------------------------------------------- collection (v3 schema)
def map_topic_url(topic_url: str) -> dict[str, str]:
    page = unquote(urlparse(topic_url or "").path.rsplit("/", 1)[-1]).replace("_", " ").strip()
    key = re.sub(r"[^a-z0-9]+", " ", page.lower()).strip()
    return {"source_url": topic_url, "wikipedia_topic": page or None, "category_id": re.sub(r"[^a-z0-9]+", "_", key).strip("_") or "unknown",
            "mapping_source": "NORMALIZED_WIKIPEDIA_TITLE"}


def derive_video(video: dict) -> dict:
    sn, cd, st = video.get("snippet") or {}, video.get("contentDetails") or {}, video.get("statistics") or {}
    views, likes, comments = safe_int(st.get("viewCount")), safe_int(st.get("likeCount")), safe_int(st.get("commentCount"))
    dur = parse_duration_seconds(cd.get("duration"))
    return {"id": video.get("id"), "title": sn.get("title"), "description": sn.get("description"), "published_at": sn.get("publishedAt"),
            "channel_id": sn.get("channelId"), "channel_title": sn.get("channelTitle"), "category_id": sn.get("categoryId"),
            "tags": sn.get("tags") or [], "hashtags": list(dict.fromkeys(h.lower() for h in re.findall(r"(?<!\w)#(\w+)", f"{sn.get('title') or ''} {sn.get('description') or ''}"))),
            "topic_categories": [map_topic_url(x) for x in (video.get("topicDetails") or {}).get("topicCategories", [])],
            "default_language": sn.get("defaultLanguage"), "default_audio_language": sn.get("defaultAudioLanguage"),
            "duration_iso8601": cd.get("duration"), "duration_seconds": dur, "caption_available": cd.get("caption"),
            "has_paid_product_placement": (video.get("paidProductPlacementDetails") or {}).get("hasPaidProductPlacement"),
            "statistics": st, "status": video.get("status", {}), "raw": video,
            "derived": {"short_form_heuristic": 0 < dur <= 180, "long_form_heuristic": dur > 180,
                        "engagement_rate_by_views": (likes + comments) / views if views else 0.0}}


def derive_metrics(channel: dict, videos: list[dict]) -> dict:
    now = datetime.now(UTC)
    views = [safe_int((v.get("statistics") or {}).get("viewCount")) for v in videos]
    likes = [safe_int((v.get("statistics") or {}).get("likeCount")) for v in videos]
    comments = [safe_int((v.get("statistics") or {}).get("commentCount")) for v in videos]
    durs = [parse_duration_seconds((v.get("contentDetails") or {}).get("duration")) for v in videos]
    ages = [(now - d).days for d in (parse_dt((v.get("snippet") or {}).get("publishedAt")) for v in videos) if d]
    mean = lambda x: float(statistics.mean(x)) if x else 0.0  # noqa: E731
    med = lambda x: float(statistics.median(x)) if x else 0.0  # noqa: E731
    subs = safe_int((channel.get("statistics") or {}).get("subscriberCount"))
    tags = Counter(t.lower() for v in videos for t in ((v.get("snippet") or {}).get("tags") or []) if isinstance(t, str))
    return {"subscriber_count": subs, "video_count_collected": len(videos), "average_views": mean(views), "median_views": med(views),
            "average_likes": mean(likes), "median_likes": med(likes), "average_comments": mean(comments), "median_comments": med(comments),
            "average_duration_seconds": mean(durs), "median_duration_seconds": med(durs),
            "engagement_rate_by_views": (mean(likes) + mean(comments)) / mean(views) if mean(views) else 0.0,
            "views_to_subscriber_ratio": mean(views) / subs if subs else 0.0,
            "videos_last_30_days": sum(a <= 30 for a in ages), "videos_last_90_days": sum(a <= 90 for a in ages),
            "upload_frequency_per_30_days": sum(a <= 30 for a in ages),
            "short_form_heuristic_ratio": sum(0 < d <= 180 for d in durs) / len(durs) if durs else 0.0,
            "long_form_heuristic_ratio": sum(d > 180 for d in durs) / len(durs) if durs else 0.0,
            "top_tags": [{"tag": t, "count": n} for t, n in tags.most_common(20)]}


# ------------------------------------------------------------------------------------------- collector
class Collector:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.out = Path(a.out).expanduser()
        self.out.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "_discovery_state.json"
        self.light_path = self.out / "_light_cache.json"
        self.state = load_json(self.state_path, {"version": 4, "candidates": {}, "queries": {}, "evaluated": {}})
        self.light = load_json(self.light_path, {})
        self.run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        manifest = Path(a.manifest).expanduser() if a.manifest else None
        cells, langs, overflow, self.filled_source = count_filled(manifest, self.out)
        self.plan = Plan(cells, langs, overflow, not a.no_regional_overflow, a.release_regional_reserve)
        self.excluded = load_excluded(a.exclude, self.out)
        self.saved, self.rejects = 0, Counter()
        self.reject_log = self.out / "_rejected.csv"
        self.yt: YouTube | None = None

    # ---- reporting
    def plan_table(self) -> str:
        lines = [f"{'category':10s} {'nano':>5s} {'micro':>5s} {'mid':>5s} {'macro':>5s} {'mega':>5s} | open  ovfl | "
                 + " ".join(f"{lang:>3s}" for lang in REGIONAL) + " | hi/en spare"]
        for c in ADD_PLAN:
            P = self.plan
            lines.append(f"{c:10s} " + " ".join(f"{P.C[c][t]:5d}" for t in TIERS) + f" | {P.cells(c):4d} {P.overflow(c):5d} | "
                         + " ".join(f"{P.L[c][lang]:3d}" for lang in REGIONAL) + f" | {P.hi_en_spare(c):4d}")
        tot_l = {lang: sum(self.plan.L[c][lang] for c in ADD_PLAN) for lang in REGIONAL}
        lines.append(f"open band places {sum(self.plan.cells(c) for c in ADD_PLAN)} + regional overflow "
                     f"{sum(self.plan.overflow(c) for c in ADD_PLAN)} = {self.plan.total_open()} | regional still open {tot_l}")
        return "\n".join(lines)

    def log_reject(self, cid: str, title: str, reason: str, detail: str = "") -> None:
        self.rejects[reason] += 1
        self.state["evaluated"][cid] = {"status": "rejected", "reason": reason, "at": utc_now()}
        new = not self.reject_log.exists()
        with self.reject_log.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["channel_id", "title", "reason", "detail", "run_id"])
            w.writerow([cid, title, reason, str(detail)[:200], self.run_id])

    def checkpoint(self) -> None:
        save_json(self.state_path, self.state)
        save_json(self.light_path, self.light)

    # ---- discovery
    def query_variants(self) -> list[tuple[float, str, dict]]:
        """(priority, key, spec) for every query that serves an open (category, language)."""
        out = []
        after60 = (datetime.now(UTC) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
        after30 = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for c in ADD_PLAN:
            big = self.plan.C[c]["macro"] + self.plan.C[c]["mega"]
            for lang in list(REGIONAL) + ["hi", "en"]:
                w = self.plan.need_weight(c, lang)
                if w <= 0:
                    continue
                if lang in REGIONAL:
                    qs = NATIVE[c].get(lang, []) + [f"{LANG_NAME[lang]} {t}" for t in CAT_TERMS[c]]
                    rel = lang
                elif lang == "hi":
                    qs = NATIVE[c].get("hi", []) + [f"hindi {t}" for t in CAT_TERMS[c][:2]]
                    rel = "hi"
                else:
                    qs = [f"{t} india" for t in CAT_TERMS[c]]
                    rel = "en"
                for q in qs:
                    specs = [("video", "relevance", after60)]
                    if big:
                        specs.insert(0, ("video", "viewCount", after30))
                        specs.append(("channel", "viewCount", None))
                    else:
                        specs.append(("channel", "relevance", None))
                    for kind, order, after in specs:
                        key = f"{c}|{lang}|{q}|{kind}|{order}"
                        st = self.state["queries"].get(key, {})
                        if st.get("complete") or st.get("pages", 0) >= self.a.max_pages_per_query:
                            continue
                        boost = 1.5 if (order == "viewCount" and big) else 1.0
                        prio = w * boost / (1 + st.get("pages", 0))
                        out.append((prio, key, dict(category=c, lang=lang, q=q, kind=kind, order=order, after=after, rel=rel)))
        out.sort(key=lambda x: (-x[0], x[1]))
        return out

    def run_search(self, key: str, spec: dict) -> int:
        st = self.state["queries"].setdefault(key, {"pages": 0, "next": None, "complete": False})
        params = {"part": "snippet", "type": spec["kind"], "q": spec["q"], "maxResults": 50, "regionCode": "IN",
                  "relevanceLanguage": spec["rel"], "order": spec["order"], "safeSearch": "none"}
        if spec["after"] and spec["kind"] == "video":
            params["publishedAfter"] = spec["after"]
        if st.get("next"):
            params["pageToken"] = st["next"]
        body = self.yt.get("search", params)
        new = 0
        for it in body.get("items", []):
            cid = (it.get("id") or {}).get("channelId") or (it.get("snippet") or {}).get("channelId")
            if not cid or cid in self.excluded:
                continue
            ev = {"category": spec["category"], "lang": spec["lang"], "q": spec["q"], "kind": spec["kind"], "order": spec["order"]}
            cand = self.state["candidates"].setdefault(cid, {"evidence": [], "first_seen": utc_now()})
            if ev not in cand["evidence"]:
                cand["evidence"].append(ev)
            new += cid not in self.state["evaluated"]
        st["pages"] += 1
        st["next"] = body.get("nextPageToken")
        st["complete"] = not st["next"]
        print(f"  search [{spec['category']}/{spec['lang']}/{spec['kind']}/{spec['order']}] '{spec['q']}' p{st['pages']}: {new} new channels")
        return new

    # ---- evaluation
    def light_fetch(self, ch: dict) -> list[dict]:
        cid = ch["id"]
        if cid in self.light:
            return self.light[cid]
        uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        if not uploads:
            self.light[cid] = []
            return []
        items = self.yt.get("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}).get("items", [])
        ids = [(i.get("contentDetails") or {}).get("videoId") for i in items if (i.get("contentDetails") or {}).get("videoId")]
        vids = self.yt.get("videos", {"part": "snippet,contentDetails,status", "id": ",".join(ids[:50])}).get("items", []) if ids else []
        slim = [{"id": v.get("id"), "snippet": {k: (v.get("snippet") or {}).get(k) for k in
                                                ("title", "publishedAt", "categoryId", "defaultAudioLanguage", "defaultLanguage")}
                 | {"tags": ((v.get("snippet") or {}).get("tags") or [])[:10]},
                 "status": {"madeForKids": (v.get("status") or {}).get("madeForKids")}} for v in vids]
        self.light[cid] = slim
        return slim

    def evaluate_batch(self, ids: list[str]) -> None:
        body = self.yt.get("channels", {"part": "id,snippet,contentDetails,statistics,topicDetails,status,brandingSettings,localizations",
                                        "id": ",".join(ids)})
        found = {c["id"]: c for c in body.get("items", [])}
        for cid in ids:
            ch = found.get(cid)
            if not ch:
                self.log_reject(cid, "", "not_found")
                continue
            title = (ch.get("snippet") or {}).get("title") or ""
            reason, detail, facts = screen_channel(ch, self.excluded)
            if reason:
                self.log_reject(cid, title, reason, detail)
                continue
            if not self.plan.tier_needed(facts["tier"]):
                self.log_reject(cid, title, "tier_full", facts["tier"])
                continue
            vids = self.light_fetch(ch)
            last = max((parse_dt(v["snippet"].get("publishedAt")) for v in vids if v["snippet"].get("publishedAt")), default=None)
            if len(vids) < MIN_UPLOADS:
                self.log_reject(cid, title, "too_few_videos", len(vids))
                continue
            if not last or (datetime.now(UTC) - last).days > ACTIVE_DAYS:
                self.log_reject(cid, title, "inactive", last.date().isoformat() if last else "no uploads")
                continue
            if sum(bool(v["status"].get("madeForKids")) for v in vids) >= 0.8 * len(vids) and \
                    sum(bool(FACELESS.search(v["snippet"].get("title") or "")) for v in vids) >= 0.3 * len(vids):
                self.log_reject(cid, title, "faceless_or_compilation", "madeForKids rhymes/cartoon uploads")
                continue
            lang, lang_ev, confident = classify_language(ch, vids)
            if not facts["country"] and not (lang in INDIAN_LANGS or INDIA_HINT.search(
                    f"{title} {(ch.get('snippet') or {}).get('description') or ''} " + " ".join(v["snippet"].get("title") or "" for v in vids[:15]))):
                self.log_reject(cid, title, "not_indian", "no country and no Indian language/place evidence")
                continue
            if lang in REGIONAL and not confident:
                lang = "other"
            hint = Counter(e["category"] for e in self.state["candidates"].get(cid, {}).get("evidence", [])).most_common(1)
            cats, scores, cat_ev = classify_category(ch, vids, hint[0][0] if hint else None)
            if not cats:
                self.log_reject(cid, title, "category_unverified", cat_ev)
                continue
            got = self.plan.try_assign(cats, facts["tier"], lang)
            if not got:
                self.log_reject(cid, title, "cell_full", f"{cats[:2]} {facts['tier']} {lang}")
                continue
            category, slot = got
            try:
                payload = self.collect(ch, category, slot, facts, lang, lang_ev, cat_ev, last)
            except (BudgetExhausted, QuotaExceeded):
                self.undo(category, slot, facts["tier"], lang)
                raise
            save_json(self.out / f"{cid}.json", payload)
            self.excluded.add(cid)
            self.state["evaluated"][cid] = {"status": "collected", "category": category, "tier": facts["tier"], "lang": lang, "slot": slot}
            self.saved += 1
            print(f"  + {title[:40]:40s} {category:9s} {facts['tier']:5s} {facts['subs']:>9,d} {LANG_NAME.get(lang, lang):9s} {slot}")
            if self.a.max_saves and self.saved >= self.a.max_saves:
                raise BudgetExhausted(f"--max-saves {self.a.max_saves} reached")

    def undo(self, c: str, slot: str, tier: str, lang: str) -> None:
        if slot == "cell":
            self.plan.C[c][tier] += 1
        else:
            self.plan.overflow_used[c] -= 1
        if lang in REGIONAL:
            self.plan.L[c][lang] += 1

    def collect(self, ch: dict, category: str, slot: str, facts: dict, lang: str, lang_ev: str, cat_ev: str, last: datetime) -> dict:
        cid, sn = ch["id"], ch.get("snippet") or {}
        uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        items, token = [], None
        while uploads and len(items) < self.a.max_videos:
            p = {"part": "id,snippet,contentDetails,status", "playlistId": uploads, "maxResults": min(50, self.a.max_videos - len(items))}
            if token:
                p["pageToken"] = token
            body = self.yt.get("playlistItems", p)
            items += body.get("items", [])
            token = body.get("nextPageToken")
            if not token:
                break
        vid_ids = [(i.get("contentDetails") or {}).get("videoId") for i in items if (i.get("contentDetails") or {}).get("videoId")]
        videos = []
        for s in range(0, len(vid_ids), 50):
            videos += self.yt.get("videos", {"part": "id,snippet,contentDetails,statistics,status,topicDetails,localizations,paidProductPlacementDetails",
                                             "id": ",".join(vid_ids[s:s + 50])}).get("items", [])
        playlists = self.yt.get("playlists", {"part": "id,snippet,contentDetails,status", "channelId": cid, "maxResults": 20}).get("items", [])
        topics = (ch.get("topicDetails") or {}).get("topicCategories", [])
        ts = utc_now()
        channel_block = {"id": cid, "title": sn.get("title"), "description": sn.get("description"), "custom_url": sn.get("customUrl"),
                         "published_at": sn.get("publishedAt"), "country": sn.get("country"), "default_language": sn.get("defaultLanguage"),
                         "statistics": ch.get("statistics", {}), "content_details": ch.get("contentDetails", {}), "status": ch.get("status", {}),
                         "branding": ch.get("brandingSettings", {}), "topic_details": ch.get("topicDetails", {}),
                         "topic_categories": [map_topic_url(x) for x in topics], "localizations": ch.get("localizations", {})}
        evidence = self.state["candidates"].get(cid, {}).get("evidence", [])
        return {
            "metadata": {"provider": "youtube", "channel_id": cid, "handle": sn.get("customUrl"),
                         "source": "BrandBridge AI public YouTube Data API v3 collector", "schema_version": "2.1-public",
                         "collector_version": "5.0-plan", "collected_at": ts, "collection_plan": PLAN_NAME,
                         "subscriber_tier": facts["tier"], "subscriber_count_at_preflight": facts["subs"],
                         "india_country_status": "CHANNEL_COUNTRY_IN" if facts["country"] == "IN" else "COUNTRY_UNKNOWN_INDIAN_EVIDENCE",
                         "brandbridge_category": category, "category_evidence": cat_ev,
                         "main_language": lang, "main_language_name": LANG_NAME.get(lang, lang), "language_evidence": lang_ev,
                         "regional": lang in REGIONAL, "plan_slot": slot,
                         "discovery_language": LANG_NAME.get(lang, lang), "discovery_query": evidence[0]["q"] if evidence else None,
                         "discovery_queries": evidence, "activity": {"last_upload": last.isoformat() if last else None, "active_days_rule": ACTIVE_DAYS}},
            "authorization": {"login_type": "api_key_public_data_only", "oauth_used": False, "analytics_enabled": False, "transcripts_enabled": False},
            "authorized_channel": channel_block,
            "youtube_data_api_v3": {"status": "success", "channel": ch, "uploads_playlist_id": uploads, "playlist_items": {"items": items},
                                    "videos": videos, "playlists": {"items": playlists}, "collection_timestamp": ts,
                                    "collection_config": {"max_videos": self.a.max_videos, "max_playlists": 20}},
            "youtube_analytics_api": {"status": "not_requested", "reason": "requires channel-owner OAuth"},
            "youtube_transcripts": {"status": "not_requested", "videos": []},
            "normalized": {"schema": {"name": "brandbridge.youtube.normalized", "version": "2.1-public"}, "provider": "youtube", "api_version": "v3",
                           "channel": channel_block, "videos": [derive_video(v) for v in videos], "channel_analytics": None, "demographics": None,
                           "audience_summary": None, "derived_creator_metrics": derive_metrics(ch, videos),
                           "provenance": {"channel_metadata": "PUBLIC_DATA_API_V3", "video_metadata": "PUBLIC_DATA_API_V3",
                                          "derived_metrics": "AI_DERIVED", "category": "KEYWORD_AND_CATEGORYID_RULES", "language": "AUDIO_LANGUAGE_OR_SCRIPT_RULES"}},
        }

    # ---- main loop
    def run(self) -> int:
        print(f"BrandBridge YouTube Data API v3 collector v5 (plan {PLAN_NAME}) | output {self.out} | filled from {self.filled_source} | excluded ids {len(self.excluded)}")
        print(self.plan_table())
        if self.a.plan_only:
            return 0
        key = read_api_key(self.a.env)
        if not key:
            print("ERROR: YOUTUBE_API_KEY not found (env var, --env file or prompt).")
            return 2
        self.yt = YouTube(key, self.a.units)
        status = "INCOMPLETE"
        try:
            while self.plan.total_open() > 0:
                pending = [cid for cid in self.state["candidates"] if cid not in self.state["evaluated"] and cid not in self.excluded]
                if pending:
                    self.evaluate_batch(pending[:50])
                    self.checkpoint()
                    continue
                variants = self.query_variants()
                if not variants:
                    print("No query variants left for the open places (raise --max-pages-per-query or add queries).")
                    break
                if self.yt.used + 100 + self.a.reserve_units > self.yt.budget:
                    print(f"Stopping searches: keeping {self.a.reserve_units} units for checking and collecting.")
                    break
                _, k, spec = variants[0]
                self.run_search(k, spec)
                self.checkpoint()
            else:
                status = "COMPLETE"
        except BudgetExhausted as exc:
            status = f"BUDGET_STOP ({exc})"
        except QuotaExceeded as exc:
            status = f"QUOTA_STOP ({exc})"
        except KeyboardInterrupt:
            status = "INTERRUPTED"
        finally:
            self.checkpoint()
        report = {"run_id": self.run_id, "finished_at": utc_now(), "status": status, "saved_this_run": self.saved,
                  "units_used": self.yt.used, "calls": dict(self.yt.calls), "rejects_this_run": dict(self.rejects),
                  "filled_source": self.filled_source, "open_after_run": {c: {"tiers": self.plan.C[c], "regional": self.plan.L[c],
                                                                            "overflow": self.plan.overflow(c)} for c in ADD_PLAN},
                  "total_open_after_run": self.plan.total_open(),
                  "candidates_cached": len(self.state["candidates"]), "evaluated_total": len(self.state["evaluated"])}
        runs = load_json(self.out / "_runs.json", [])
        runs.append(report)
        save_json(self.out / "_runs.json", runs)
        print("\n" + "=" * 70)
        print(f"{status} | saved {self.saved} | units {self.yt.used}/{self.yt.budget} | rejects {dict(self.rejects)}")
        print(self.plan_table())
        return 0 if status == "COMPLETE" else 1


def main() -> int:
    dl = downloads_dir()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", default=None, help="plan JSON (see --write-plan-template); default: the built-in regional_v1 plan")
    ap.add_argument("--write-plan-template", metavar="PATH", default=None, help="write the default plan as an editable JSON and exit")
    ap.add_argument("--out", default=str(dl / "youtube_collect" / "api_collected"), help="folder for the UC*.json files and run state")
    ap.add_argument("--manifest", default=None,
                    help="optional CSV of creators selected earlier for this plan (primary_category, reach_band, main_language)")
    ap.add_argument("--exclude", nargs="*", default=[],
                    help="files/folders whose YouTube channel ids must be skipped (database export, earlier collections, step-16 removals)")
    ap.add_argument("--env", default=".env", help="file with YOUTUBE_API_KEY=... (never printed)")
    ap.add_argument("--units", type=int, default=9000, help="YouTube API units to spend this run (daily quota is 10,000)")
    ap.add_argument("--reserve-units", type=int, default=1500, help="units kept for checking/collecting after the last search")
    ap.add_argument("--max-pages-per-query", type=int, default=3)
    ap.add_argument("--max-videos", type=int, default=100)
    ap.add_argument("--max-saves", type=int, default=0, help="stop after N saved creators (0 = no limit)")
    ap.add_argument("--plan-only", action="store_true", help="print the open places and exit (no API calls)")
    ap.add_argument("--no-regional-overflow", action="store_true")
    ap.add_argument("--release-regional-reserve", action="store_true",
                    help="let Hindi/English creators take places kept for regional quotas (use once regional supply is exhausted)")
    a = ap.parse_args()
    if a.write_plan_template:
        save_json(Path(a.write_plan_template).expanduser(), DEFAULT_PLAN)
        print(f"wrote {a.write_plan_template}: edit tiers [nano, micro, mid, macro, mega] and regional [mr, kn, ta, te, bn] per category")
        return 0
    load_plan(a.plan)
    print(f"plan {PLAN_NAME}: {sum(sum(r['tiers']) for r in ADD_PLAN.values())} places, "
          f"{sum(sum(r['regional']) for r in ADD_PLAN.values())} regional, categories {', '.join(ADD_PLAN)}")
    return Collector(a).run()


if __name__ == "__main__":
    raise SystemExit(main())
