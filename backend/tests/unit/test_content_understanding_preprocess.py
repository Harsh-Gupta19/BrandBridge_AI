"""preprocess_v2: golden captions, properties, learning and the real pinned tokenizer."""

import json
import os
import random
from pathlib import Path

import pytest
import regex

from app.ml.training.content_understanding import preprocess as pp
from app.ml.training.content_understanding.preprocess import build_input, learn
from app.ml.training.content_understanding.preprocess.segmenter import Segmenter

TOKEN = regex.compile(r"\w+|[^\w\s]")


class FakeTokenizer:
    """Word / punctuation tokens: enough to test budgets without model files."""

    def count(self, text: str) -> int:
        return len(TOKEN.findall(text))

    def head(self, text: str, n: int) -> str:
        if n <= 0:
            return ""
        ms = list(TOKEN.finditer(text))
        return text if len(ms) <= n else text[: ms[n - 1].end()].rstrip()


WORDS = "street food india paneer tikka recipe ghar ka khana easy breakfast foodie quick".split()
COUNTS = {w: 50 for w in WORDS}


@pytest.fixture(scope="module")
def assets():
    return pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[])


def run(assets, caption, stored=None):
    return pp.preprocess_post({"caption": caption, "stored_hashtags": stored or []}, assets)


LONG = " ".join(["paneer tikka is easy to make at home"] * 300)
MANY_TAGS = "Recipe\n" + " ".join(f"#tag{i}word" for i in range(100))

GOLDEN = [
    # id, caption, stored, expectations
    ("empty", "", None, {"gate": True, "body_empty": True}),
    ("none", None, None, {"gate": True}),
    ("emoji_only", "😂😂😂", None, {"gate": True, "body": "😂"}),
    ("disclosure_only", "#ad", None, {"disclosure": True, "tags_has": ["ad"], "gate": True}),
    ("two_disclosure", "#ad #sponsored", None, {"disclosure_tags": ["ad", "sponsored"]}),
    ("sponsored_line", "This video is sponsored by Acme", None, {"disclosure": True, "removed": 0}),
    (
        "paid_partnership",
        "Paid partnership with @brand",
        None,
        {"disclosure": True, "body_has": "@user", "mentions": 1},
    ),
    (
        "collab_line",
        "In collaboration with @brand for this look",
        None,
        {"disclosure": True, "removed": 0},
    ),
    ("thanks_sending", "Thanks to Acme for sending this!", None, {"disclosure": True}),
    ("gifted", "Gifted by @brand ❤️", None, {"disclosure": True}),
    ("coupon_code", "Use code SAVE20 for 20% off", None, {"coupon": True, "removed": 0}),
    ("coupon_colon", "Coupon code: GLOW10", None, {"coupon": True}),
    ("flat_off", "Flat ₹200 off on first order", None, {"coupon": True}),
    (
        "subscribe_line",
        "Great recipe\nPlease subscribe and hit the bell icon",
        None,
        {"rules": ["subscribe_ask"], "body_has": "Great recipe"},
    ),
    (
        "long_subscribe_content",
        "In this video I show how to stitch a kurti neck with a simple pattern that anyone can follow at home with basic tools and a little patience so do subscribe",
        None,
        {"removed": 0},
    ),
    (
        "chapters",
        "Paneer recipe\n0:00 Intro\n2:15 Gravy",
        None,
        {"rules": ["timestamp_chapter", "timestamp_chapter"]},
    ),
    ("time_of_day", "Open 10:30 am to 9 pm daily", None, {"removed": 0}),
    (
        "social_link",
        "Recipe below\nInstagram: https://instagram.com/x",
        None,
        {"rules": ["social_contact"]},
    ),
    ("email", "Recipe\nFor business enquiries: a@b.com", None, {"rules": ["social_contact"]}),
    ("music_credit", "Recipe\nMusic: Epidemic Sound", None, {"rules": ["gear_music_credits"]}),
    ("song_title_kept", "Song: Tum Hi Ho", None, {"removed": 0}),
    ("legal", "Recipe\nDisclaimer: not financial advice", None, {"rules": ["legal_disclaimer"]}),
    (
        "link_only_video",
        "https://youtube.com/watch?v=1",
        None,
        {"rules": ["link_only"], "gate": True},
    ),
    (
        "link_only_affiliate_kept",
        "https://amzn.to/abc",
        None,
        {"removed": 0, "body": "(affiliate link)", "affiliate": True},
    ),
    (
        "marketplace_tag_param",
        "Buy: https://www.amazon.in/dp/B0?tag=x-21",
        None,
        {"link_types": ["marketplace"], "affiliate": True},
    ),
    (
        "shopify",
        "Shop: https://mystore.myshopify.com/products/x",
        None,
        {"link_types": ["course_shop"]},
    ),
    (
        "creator_course_path",
        "Join: https://example-creator.in/courses/abc",
        None,
        {"link_types": ["course_shop"]},
    ),
    ("unknown_domain", "Read: https://unknown-site.example/page", None, {"link_types": ["other"]}),
    (
        "repeated_line",
        "Best biryani in town\nBest biryani in town",
        None,
        {"rules": ["repeated_line"]},
    ),
    ("short_repeat_kept", "ok\nok", None, {"removed": 0}),
    ("inline_tag", "Making #paneer tikka today", None, {"body_has": "Making paneer tikka today"}),
    (
        "trailing_tags",
        "Making tikka\n#paneer #viral",
        None,
        {"tags": ["paneer"], "generic": ["viral"], "body_lacks": "#"},
    ),
    ("stored_only_tag", "Hello world", ["foodie"], {"tags_has": ["foodie"]}),
    ("camel_case", "Dinner\n#StreetFood", None, {"tags_has": ["street food"]}),
    ("concatenated", "Dinner\n#streetfoodindia", None, {"tags_has": ["street food india"]}),
    ("unknown_concat_whole", "Dinner\n#xyzabcqwe", None, {"tags_has": ["xyzabcqwe"]}),
    ("devanagari_tag", "खाना\n#खाना", None, {"content_tags": ["खाना"]}),
    (
        "hinglish",
        "Aaj ghar ka khana bana rahe hai 😋\n#gharkakhana",
        None,
        {"tags_has": ["ghar ka khana"], "gate": False},
    ),
    ("devanagari_body", "आज हम पनीर बनाएंगे", None, {"body": "आज हम पनीर बनाएंगे", "gate": False}),
    ("zero_width", "pa​neer tikka", None, {"body": "paneer tikka"}),
    ("control_char", "hi\u0007 there", None, {"body": "hi there"}),
    ("repeated_punct", "Wow!!!!", None, {"body": "Wow!"}),
    ("long_dots", "Wait......", None, {"body": "Wait..."}),
    ("very_long", LONG + "\n#paneer", None, {"truncated_128": True, "tags_has": ["paneer"]}),
    ("many_tags", MANY_TAGS, None, {"tags_capped": True}),
    ("hashtag_only_content", "#foodie #paneer", None, {"gate": False, "body_empty": True}),
    ("generic_only", "#viral #fyp", None, {"gate": True}),
    ("mentions", "@a @b hi", None, {"mentions": 2, "body": "@user @user hi"}),
    ("tag_line_not_removed", "Yoga flow\n#yoga #like #subscribe #dance", None, {"removed": 0}),
    ("url_fragment_not_tag", "See https://x.example/#section now", None, {"n_hashtags": 0}),
    ("protected_repeat", "Sponsored by Acme brand\nSponsored by Acme brand", None, {"removed": 0}),
    (
        "protected_beats_subscribe",
        "Sponsored by Acme. Subscribe now!",
        None,
        {"removed": 0, "disclosure": True},
    ),
]


@pytest.mark.parametrize(
    ("case", "caption", "stored", "expect"), GOLDEN, ids=[g[0] for g in GOLDEN]
)
def test_golden(assets, case, caption, stored, expect):
    r = run(assets, caption, stored)
    checks = {
        "gate": lambda v: r["gate_unclear"] is v,
        "body_empty": lambda v: r["body_empty"] is v,
        "body": lambda v: r["body_clean"] == v,
        "body_has": lambda v: v in r["body_clean"],
        "body_lacks": lambda v: v not in r["body_clean"],
        "disclosure": lambda v: r["disclosure_present"] is v,
        "disclosure_tags": lambda v: r["hashtags_disclosure"] == v,
        "coupon": lambda v: r["coupon_present"] is v,
        "removed": lambda v: r["n_lines_removed"] == v,
        "rules": lambda v: r["removed_rules"] == v,
        "tags": lambda v: r["tags_section"] == v,
        "tags_has": lambda v: all(t in r["tags_section"] for t in v),
        "generic": lambda v: r["hashtags_generic"] == v,
        "content_tags": lambda v: r["hashtags_content"] == v,
        "affiliate": lambda v: r["affiliate_flag"] is v,
        "link_types": lambda v: [lk["type"] for lk in r["links"]] == v,
        "mentions": lambda v: r["mention_count"] == v,
        "n_hashtags": lambda v: r["n_hashtags"] == v,
        "truncated_128": lambda v: r["truncated_128"] is v and r["tokens_128"] <= 128,
        "tags_capped": lambda v: r["tags_kept_256"] < len(r["tags_section"]),
    }
    for key, value in expect.items():
        assert checks[key](value), f"{case}: {key} expected {value!r}"


def test_handles_only_in_private(assets):
    r = run(assets, "Thanks @real_handle for the tips")
    assert "real_handle" not in json.dumps(
        {k: v for k, v in r.items() if k != "private"}, default=str
    )
    assert r["private"]["raw_handles"] == ["@real_handle"]


def test_removed_lines_are_logged_with_rule(assets):
    r = run(assets, "Recipe\nPlease subscribe")
    assert r["private"]["removed_lines"] == [
        {"index": 1, "rule": "subscribe_ask", "text": "Please subscribe"}
    ]


def test_sections_and_separator_switch(assets):
    secs = {"tags": ["paneer"], "links": ["affiliate link"]}
    assert (
        build_input.render("body", secs, assets.cfg)
        == "query: body | Tags: paneer | Links: affiliate link"
    )
    assert (
        build_input.render("body", {"links": ["video link"]}, assets.cfg)
        == "query: body | Links: video link"
    )
    assert build_input.render("body", {}, assets.cfg) == "query: body"
    assert (
        build_input.render("", secs, assets.cfg) == "query: | Tags: paneer | Links: affiliate link"
    )
    alt = build_input.render("body", secs, assets.cfg, template="output01_sep")
    assert alt == "query: body </s> paneer </s> affiliate link"


def test_config_and_domains_are_pinned():
    assert pp.sha256_bytes(pp.CONFIG_FILE) == pp.CONFIG_SHA256
    assert pp.sha256_bytes(pp.DOMAINS_FILE) == pp.DOMAINS_SHA256


# ---------- properties ----------

FRAGMENTS = [
    "Paneer tikka recipe",
    "आज हम पनीर बनाएंगे",
    "Aaj ghar ka khana",
    "😂😂",
    "🔥",
    "",
    "https://amzn.to/x",
    "https://youtube.com/watch?v=1",
    "www.example.org/a?ref=me",
    "#foodie",
    "#StreetFood",
    "#viral",
    "#ad",
    "@someone",
    "0:00 Intro",
    "Please subscribe",
    "Instagram: https://instagram.com/x",
    "Music: Epidemic Sound",
    "Disclaimer: fair use",
    "Use code SAVE20",
    "Sponsored by Acme",
    "!!!!!",
    "​",
    "\u0007",
    "...",
    "x" * 300,
    "In collaboration with @brand",
    "Coupon code: ABC123",
    "Call 9876543210",
    "#खाना",
]
PROTECTED = [
    "Use code SAVE20",
    "Sponsored by Acme",
    "In collaboration with @brand",
    "Coupon code: ABC123",
]


def random_caption(rng: random.Random) -> str:
    lines = [
        " ".join(rng.choice(FRAGMENTS) for _ in range(rng.randint(0, 6)))
        for _ in range(rng.randint(0, 12))
    ]
    return "\n".join(lines)


def test_properties(assets):
    rng = random.Random(20261126)
    keys = None
    for _ in range(400):
        caption = random_caption(rng)
        stored = rng.sample(["foodie", "viral", "ad", "paneer"], rng.randint(0, 3))
        a, b = run(assets, caption, stored), run(assets, caption, stored)
        assert a == b, "not deterministic"
        keys = keys or set(a)
        assert set(a) == keys, "schema changed between posts"
        removed = [d["text"] for d in a["private"]["removed_lines"]]
        for line in removed:
            assert not any(p in line for p in PROTECTED), f"protected line removed: {line!r}"
        for length in assets.cfg["max_lengths"]:
            assert a[f"tokens_{length}"] <= length
        assert FakeTokenizer().count(", ".join(a["tags_section"][: a["tags_kept_256"]])) <= 32
        assert isinstance(a["body_clean"], str) and isinstance(a["gate_unclear"], bool)


# ---------- learning (train-only functions) ----------


def test_segmenter_needs_known_pieces():
    seg = Segmenter(
        {"street": 10, "food": 10},
        {
            "min_count": 5,
            "max_word_length": 20,
            "min_tag_length": 6,
            "unknown_penalty_per_char": 1.5,
            "split_margin": 2.0,
        },
    )
    assert seg.segment("streetfood") == "street food"
    assert seg.segment("streetfoodzz") == "streetfoodzz"


def test_generic_candidates_thresholds():
    cats = ["a", "b"]
    posts = [
        {"content_tags": ["even"], "creator_pid": f"c{i % 6}", "category": cats[i % 2]}
        for i in range(40)
    ]
    posts += [
        {"content_tags": ["skewed"], "creator_pid": f"c{i % 6}", "category": "a"} for i in range(40)
    ]
    out = learn.generic_candidates(
        posts, cats, {"min_posts": 30, "min_creators": 5, "min_normalised_entropy": 0.8}
    )
    assert [c["tag"] for c in out] == ["even"] and out[0]["reviewed"] is False


def test_hashtag_prior_excludes_own_creator_fold():
    cats = ["a", "b"]
    folds = {"folds": 2, "min_posts": 1, "smoothing_strength": 0.0}
    by_fold = {}
    for i in range(50):
        by_fold.setdefault(learn.creator_fold(f"c{i}", 2), f"c{i}")
    ca, cb = by_fold[0], by_fold[1]
    train = [
        {"post_id": "p1", "creator_pid": ca, "content_tags": ["x"], "category": "a"},
        {"post_id": "p2", "creator_pid": cb, "content_tags": ["x"], "category": "b"},
    ]
    val = [{"post_id": "v1", "creator_pid": "cv", "content_tags": ["x"], "category": None}]
    prior, table = learn.hashtag_prior(train, val, cats, folds)
    assert prior["p1"][0] == [0.0, 1.0]  # only the other creator's post
    assert prior["p2"][0] == [1.0, 0.0]
    assert prior["v1"][0] == [0.5, 0.5] and table["x"] == [0.5, 0.5]


def test_unigram_counts_ignore_tags_urls_handles():
    counts = learn.unigram_counts(["paneer paneer #paneer https://x.com/paneer @paneer"], 1)
    assert counts == {"paneer": 2}


# ---------- the real pinned tokenizer ----------

ENCODER = Path(
    os.environ.get(
        "OUTPUT01_ENCODER_DIR",
        Path(__file__).resolve().parents[3]
        / ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98",
    )
)


@pytest.mark.skipif(
    not (ENCODER / "tokenizer.json").exists(), reason="pinned encoder folder not staged"
)
def test_real_tokenizer_budgets():
    from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

    tok = PinnedTokenizer(ENCODER)
    a = pp.load_assets(tok, COUNTS, generic_extra=[])
    r = pp.preprocess_post(
        {"caption": LONG + "\n#paneer #streetfoodindia", "stored_hashtags": []}, a
    )
    for length in (128, 256, 512):
        assert r[f"tokens_{length}"] <= length and r[f"truncated_{length}"]
        assert (
            r[f"model_input_{length}"].startswith("query: ")
            and "| Tags: paneer" in r[f"model_input_{length}"]
        )


# ---------- shorteners, link-in-bio, URL shape, chapter mode ----------


@pytest.mark.parametrize(
    ("caption", "kind", "phrase"),
    [
        ("Watch: https://bit.ly/x", "shortener", "(shortened link)"),
        ("Recipe: https://tinyurl.com/abc", "shortener", "(shortened link)"),
        ("All links: https://linktr.ee/someone", "social", "(social link)"),
        ("Chat: https://wa.me/919999999999", "social", "(social link)"),
        ("Join: https://t.me/group", "social", "(social link)"),
        ("Buy: https://amzn.to/abc", "affiliate", "(affiliate link)"),
        ("Buy: https://fkrt.it/abc", "affiliate", "(affiliate link)"),
    ],
)
def test_public_shorteners_and_link_in_bio_are_typed(assets, caption, kind, phrase):
    r = run(assets, caption)
    assert [lk["type"] for lk in r["links"]] == [kind]
    assert r["links"][0]["source"] == "list" and phrase in r["body_clean"]


def test_url_shape_never_contains_the_domain():
    from app.ml.training.content_understanding.preprocess.links import url_shape

    assert url_shape("my-own-site.in", "/a/b", "x=1") == ".in | 2+ path segments | query"
    assert url_shape("weird.xyz", "", "") == "other TLD | domain only | no query"
    assert url_shape("10.0.0.1", "/p", "") == "IP address | 1 path segment | no query"


def test_chapter_mode_switch(assets):
    caption = "Paneer recipe\n0:00 Intro\n2:15 Making the gravy\nEnjoy"
    assert "Intro" not in run(assets, caption)["body_clean"]
    alt = pp.Assets(**{**assets.__dict__, "cfg": {**assets.cfg, "chapter_mode": "titles_one_line"}})
    r = pp.preprocess_post({"caption": caption, "stored_hashtags": []}, alt)
    assert "Chapters: Intro; Making the gravy" in r["body_clean"]
    assert r["removed_rules"] == ["timestamp_chapter", "timestamp_chapter"]
    assert r["body_clean"].index("Chapters") < r["body_clean"].index("Enjoy")


@pytest.mark.parametrize(
    ("caption", "body", "mentions"),
    [
        ("funny ads in entertainment@comedy fun", "funny ads in entertainment @user fun", 1),
        ("Hook Step | With @first@second_name.", "Hook Step | With @user @user .", 2),
        (
            "Write to a.b@mail.co.in for details on the recipe and the ingredients we used today",
            None,
            1,
        ),
        ("price @ 200 only", "price @ 200 only", 0),
    ],
)
def test_no_handle_or_email_reaches_the_model_text(assets, caption, body, mentions):
    r = run(assets, caption)
    public = json.dumps(
        {k: v for k, v in r.items() if k != "private"}, ensure_ascii=False, default=str
    )
    for raw in ("comedy", "first", "second_name", "a.b@mail"):
        assert "@" + raw not in public and raw + "@" not in public.replace("@user", "")
    assert r["mention_count"] == mentions
    if body is not None:
        assert r["body_clean"] == body


def test_inserted_values_never_fuse(assets):
    r = run(assets, "Look @name#paneer tikka")
    assert r["body_clean"] == "Look @user paneer tikka"


# ---------- Devanagari, keycap, truncated stored tags ----------


@pytest.mark.parametrize(
    ("caption", "stored", "content", "truncated"),
    [
        ("भोले बाबा\n#महाकाल", ["मह"], ["महाकाल"], 1),
        ("जय हो\n#हर_हर_महादेव", ["हर_हर_मह"], ["हर_हर_महादेव"], 1),
        ("पूजा\n#मंदिर #शिवलिंग", ["म", "श"], ["मंदिर", "शिवलिंग"], 2),
        ("दीया\n#दीपावली", ["दीपावली"], ["दीपावली"], 0),
        ("ok\n#क्\u200dष", [], ["क्\u200dष"], 0),
        ("Steps #️⃣ one two", [], [], 0),
        ("Views #1millionviews", [], ["1millionviews"], 0),
        ("Odd #_hidden tag", [], [], 0),
    ],
)
def test_devanagari_and_keycap_hashtags(assets, caption, stored, content, truncated):
    r = run(assets, caption, stored)
    assert r["hashtags_content"] == content
    assert r["n_stored_tags_truncated"] == truncated


def test_stored_tag_not_in_caption_is_kept(assets):
    assert "foodie" in run(assets, "Lunch", ["foodie"])["hashtags_content"]


# ---------- Links section ----------


def test_links_section_types_and_affiliate(assets):
    r = run(assets, "Buy: https://www.amazon.in/dp/B0?tag=x-21\nWatch: https://youtu.be/x")
    assert r["links_section"] == ["marketplace link", "video link", "affiliate link"]
    assert r["model_input_256"].endswith("| Links: marketplace link, video link, affiliate link")


def test_links_section_survives_truncation_and_budget(assets):
    r = run(assets, LONG + "\nBuy: https://amzn.to/x\n#paneer")
    for n in (128, 256, 512):
        assert r[f"truncated_{n}"] and "| Links: affiliate link" in r[f"model_input_{n}"]
    many = " ".join(
        f"https://{d}/x"
        for d in [
            "amzn.to",
            "youtu.be",
            "instagram.com",
            "topmate.io",
            "medium.com",
            "bit.ly",
            "unknown.example",
            "graphy.com",
        ]
    )
    assert (
        FakeTokenizer().count(
            ", ".join(
                run(assets, "Links " + many)["links_section"][
                    : run(assets, "Links " + many)["links_kept_256"]
                ]
            )
        )
        <= 8
    )


def test_no_links_no_section(assets):
    assert "Links:" not in run(assets, "Plain caption")["model_input_256"]


# ---------- ablations ----------


def test_registered_ablations():
    names = set(pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[]).cfg["ablations"])
    assert names == {"keep_chapter_titles", "keep_legal_lines", "output01_separator"}
    cap = "Paneer\n0:00 Intro\nDisclaimer: not financial advice\n#paneer"
    base = pp.preprocess_post(
        {"caption": cap}, pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[])
    )
    chap = pp.preprocess_post(
        {"caption": cap},
        pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[], ablation="keep_chapter_titles"),
    )
    legal = pp.preprocess_post(
        {"caption": cap},
        pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[], ablation="keep_legal_lines"),
    )
    sep = pp.preprocess_post(
        {"caption": cap},
        pp.load_assets(FakeTokenizer(), COUNTS, generic_extra=[], ablation="output01_separator"),
    )
    assert "Chapters: Intro" in chap["body_clean"] and "Intro" not in base["body_clean"]
    assert "Disclaimer" in legal["body_clean"] and "Disclaimer" not in base["body_clean"]
    assert "</s>" in sep["model_input_256"] and "| Tags:" in base["model_input_256"]
    assert base["ablation"] is None and legal["ablation"] == "keep_legal_lines"


# ---------- language hashtags ----------


def test_language_hashtags_flag_and_learning():
    a = pp.load_assets(
        FakeTokenizer(), COUNTS, generic_extra=["hindi"], language_tags=["hindi", "tamilsong"]
    )
    r = pp.preprocess_post({"caption": "Gaana\n#hindi #tamilsong #paneer"}, a)
    assert r["language_hashtags"] == ["hindi", "tamilsong"] and r["has_language_hashtag"]
    assert "hindi" not in r["tags_section"]  # generic: out of the model text, still a language flag
    posts = [{"tags": ["hindishorts", "food"], "creator_pid": f"c{i}"} for i in range(6)]
    posts += [{"tags": ["tamilx"], "creator_pid": "c1"} for _ in range(9)]
    out = learn.language_hashtags(posts, ["hindi", "tamil"], 5, 3)
    assert [o["tag"] for o in out] == ["hindishorts"]
