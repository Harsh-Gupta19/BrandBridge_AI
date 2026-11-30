"""AI sample guidelines, Prompt 7: optional sections planned only with 2+ facts of their own,
the 2-line Hindi summary, the canary test, and the unattended run (stop conditions, verifier
choice, pacing, the STOP file, progress.md). Fake models, no network."""

from __future__ import annotations

import json

from scripts.guidelines_ai import canary, runner
from scripts.guidelines_ai import generate as gen
from scripts.guidelines_ai import validate as v
from scripts.guidelines_ai.budget import RESERVE_FILE, GroqBudget
from tests.unit.test_guideline_generate import FakeChat, good_output, plain_card, reasons, unit


def section(out: dict, key: str) -> dict:
    return next(s for s in out["sections"] if s["key"] == key)


# ---- optional sections ---------------------------------------------------------------------------


def test_an_optional_section_is_planned_only_with_two_facts_of_its_own():
    card = plain_card()
    card["style"]["optional_sections"] = ["brand_voice", "giveaway_rules",
                                          "regional_language_content"]
    card["policy"]["brand"]["languages"] = ["en"]
    assert len(v.optional_facts(card, "brand_voice")) >= 2          # tone and brand story
    assert v.optional_facts(card, "giveaway_rules") == []           # no rule mentions it
    assert v.optional_facts(card, "regional_language_content") == []  # one language
    view = v.plan_view(card)
    assert view["style"]["optional_sections"] == ["brand_voice"]
    assert view["style"]["unplanned_optional"] == ["giveaway_rules",
                                                   "regional_language_content"]
    assert card["style"]["optional_sections"] == ["brand_voice", "giveaway_rules",
                                                  "regional_language_content"]  # card unchanged
    text = gen.messages(view, 0)[1].content
    assert "- brand_voice:" in text and "giveaway_rules" not in text


def test_more_languages_plan_the_regional_section_and_its_facts_are_its_own():
    card = plain_card(languages=["en", "hi", "ta"])
    card["policy"]["campaigns"][0]["languages"] = ["en", "hi"]
    card["style"]["optional_sections"] = ["regional_language_content"]
    assert v.optional_facts(card, "regional_language_content") == ["brand.languages",
                                                                   "campaign.1"]
    assert v.outside_facts("regional_language_content", ["brand.languages", "do.1"], card) == [
        "do.1"]


def test_a_generated_document_never_has_an_unplanned_optional_section(tmp_path):
    card = plain_card(format="short_prose")
    card["style"]["optional_sections"] = ["giveaway_rules"]
    writer = gen.Writer(tmp_path, FakeChat(good_output(card)), "fake",
                        verifier=(FakeChat({"unsupported": [], "contradictions": []}), "v",
                                  None))
    result = gen.generate_one(card, writer, [])
    assert result["status"] == "passed" and "Giveaways" not in result["markdown"]
    assert result["planned_optional"] == [] and result["unplanned_optional"] == [
        "giveaway_rules"]


# ---- the Hindi summary ----------------------------------------------------------------------------


def test_the_hindi_summary_needs_two_lines():
    card = plain_card(noise={"devanagari_summary": True}, languages=["hi"], format="short_prose")
    two = good_output(card, devanagari_summary=[unit("फ़िल्टर न लगाएं।", ["do.1"]),
                                                unit("खुलासा ज़रूरी है।", ["do.1"])])
    assert "मुख्य नियम has" not in reasons(card, two)
    one = good_output(card, devanagari_summary=[unit("फ़िल्टर न लगाएं।", ["do.1"])])
    assert "मुख्य नियम has 1 lines (2-5)" in reasons(card, one)


def test_an_faq_about_takes_the_code_opening_plus_two_model_pairs():
    from scripts.guidelines_ai import phrasings as ph

    card = plain_card(format="faq")
    assert v.unit_counts("about", "qa", card) == (1, 3)
    assert v.unit_counts("dos", "qa", card)[1] == 2
    model = {"key": "about", "qa": [
        {"q": "What does the brand make?", "a": "Clean skincare for everyday use, made simply.",
         "fact_ids": ["brand.name"]},
        {"q": "Who is it for?", "a": "People who want an easy routine that feels gentle.",
         "fact_ids": ["brand.name"]}]}
    about = ph.with_about_opening(card, model, "qa")
    assert len(about["qa"]) == 3
    out = good_output(card)
    out["sections"] = [about if s["key"] == "about" else s for s in out["sections"]]
    assert not any(r.startswith("format: 3 qa") for r in reasons(card, out))


def test_a_brand_named_like_a_person_is_not_a_person_name():
    card = plain_card(format="short_prose")
    card["policy"]["brand"]["name"] = "Dr. Rashel"
    out = good_output(card)
    about = section(out, "about")
    about["sentences"] = [unit("Dr. Rashel makes gentle skincare for daily routines and shares "
                               "it with creators who film real, unfiltered skin.", ["brand.name"])]
    assert not any(r.startswith("person names") for r in reasons(card, out))
    about["sentences"].append(unit("Dr. Mehta reviews every post.", ["brand.name"]))
    assert "person names: ['Dr. Mehta']" in reasons(card, out)


# ---- the canary --------------------------------------------------------------------------------------


def test_canaries_are_planted_with_their_own_ids_and_scored():
    units = [{"id": "dos.1", "section": "dos", "text": "Film in daylight.", "fact_ids": ["do.1"],
              "written_by": "model"},
             {"id": "payment.1", "section": "payment", "text": "Paid in 7 days.",
              "fact_ids": [], "written_by": "code"}]
    us, planted = canary.plant(units, canary.CANARIES[:2])
    assert [u["id"] for u in us] == ["dos.1", "dos.90", "dos.91"]   # code text never sent
    raw = {"unsupported": [{"id": "dos.90", "kind": "payment", "why": "x"},
                           {"id": "dos.1", "kind": "rule", "why": "y"}], "contradictions": []}
    rows, false = canary.score(raw, us, planted)
    assert [r["caught"] for r in rows] == [True, False] and [f["id"] for f in false] == ["dos.1"]
    assert canary.passed({"caught": 9, "false_flags": [{}]})
    assert not canary.passed({"caught": 8, "false_flags": []})
    assert not canary.passed({"caught": 10, "false_flags": [{}, {}]})
    assert len(canary.CANARIES) == 10


# ---- the unattended run: helpers ------------------------------------------------------------------


def test_failure_kinds_lose_their_details():
    assert runner.kind_of("section has 19 words (30-120)") == "section has N words"
    assert runner.kind_of("verifier: unsupported promise: Adds a claim") == \
        "verifier: unsupported promise"
    assert runner.kind_of("verifier: contradicts the card (terms.exclusivity_days: 0)") == \
        "verifier: contradicts the card"
    assert runner.kind_of("cites facts outside its section: ['do.1']") == \
        "cites facts outside its section"


def entry(status="passed", reasons_=(), flags=0):
    return {"brand_id": "abcdef12", "status": status,
            "rounds": [{"code": [{"section": "about", "reason": r} for r in reasons_],
                        "verifier": [{"section": "about", "reason": "verifier: unsupported rule: x"}
                                     ] * flags}]}


def test_stop_conditions():
    known = set(runner.KNOWN_FAILURE_KINDS)
    ok = ["passed"] * 24 + ["rejected"] * 6
    assert runner.stop_reason(ok, entry(), known) is None                      # 20%: not above
    assert "7 of the last 30" in runner.stop_reason(ok[1:] + ["rejected"], entry(), known)
    assert runner.stop_reason(["rejected"] * 10, entry(), known) is None       # under 30 brands
    assert "failed 4 sentences" in runner.stop_reason(["passed"], entry(flags=4), known)
    assert runner.stop_reason(["passed"], entry(flags=3), known) is None
    assert "new failure type" in runner.stop_reason(
        ["passed"], entry(reasons_=["something brand new: x"]), known)
    assert runner.stop_reason(["passed"], entry(reasons_=["section has 9 words (12-120)"]),
                              known) is None


def test_the_first_verifier_with_budget_is_chosen(tmp_path):
    b = GroqBudget(tmp_path / "b.json", token_budgets={"a": 1000, "b": 10_000},
                   log_path=tmp_path / "log.jsonl")
    b.after_call("a", "ok", role="verifier", tokens_in=900, tokens_out=0)
    assert runner.choose_verifier(b, [("20b", "a"), ("120b", "b")], 500, {}) == "120b"
    assert runner.choose_verifier(b, [("20b", "a")], 500, {}) is None
    assert runner.choose_verifier(b, [("120b", "b")], 500, {"b": 0}) is None   # no request left


def test_pacing_and_the_stop_file(tmp_path):
    assert runner.per_minute_now(tmp_path) == 6
    (tmp_path / runner.RAG_EVAL_DONE).write_text("", encoding="utf-8")
    assert runner.per_minute_now(tmp_path) == 12
    clock = {"t": 0.0}
    slept = []

    def sleep(s):
        slept.append(s)
        clock["t"] += s
        if clock["t"] >= 120:
            (tmp_path / runner.STOP_FILE).write_text("", encoding="utf-8")

    assert runner.sleep_until(600, tmp_path, sleep, lambda: clock["t"]) is False
    assert slept and max(slept) <= 60


# ---- the unattended run, end to end ----------------------------------------------------------------


def test_run_until_done_with_fake_models(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "bb_data", str(tmp_path))
    base = tmp_path / "guidelines_ai_v1"
    (base / "reports").mkdir(parents=True)
    for name, ok in (("gpt-oss-20b", True), ("gpt-oss-120b", False)):
        (base / "reports" / f"canary_{name}.json").write_text(json.dumps(
            {"caught": 10 if ok else 5, "planted": 10, "false_flags": [], "passed": ok}),
            encoding="utf-8")
    (base / RESERVE_FILE).write_text("", encoding="utf-8")   # Qwen stays reserved
    cards = [plain_card(format="short_prose"), plain_card(format="bullets")]
    cards[1]["policy"]["brand"]["id"] = "00000000-0000-4000-8000-999999999999"
    writer_chat = FakeChat(*[good_output(c) for c in cards])
    built = []

    def build_verifier(name):
        built.append(name)
        return FakeChat(*[{"unsupported": [], "contradictions": []}] * 4), f"{name}@fake", None

    env = gen.guideline_settings()
    code = runner.run_until_done(base, {c["policy"]["brand"]["id"]: c for c in cards}, [],
                                 env, cards, sleep=lambda s: None,
                                 build_writer=lambda: (writer_chat, "gemini@fake", None),
                                 build_verifier=build_verifier)
    assert code == 0 and built == ["gpt-oss-20b"]          # 120b failed its canary; Qwen reserved
    manifest = gen._manifest(base)
    assert {m["status"] for m in manifest.values()} == {"passed"}
    assert {m["verifier_model"] for m in manifest.values()} == {"gpt-oss-20b@fake"}
    progress = (base / "reports" / "progress.md").read_text(encoding="utf-8")
    assert "State: finished" in progress and "Done 2 / 2" in progress
    assert "gpt-oss-120b: canary 5/10 caught" in progress and "FAILED (not used)" in progress
    # a second start skips what is done and makes no calls
    assert runner.run_until_done(base, {c["policy"]["brand"]["id"]: c for c in cards}, [], env,
                                 cards, sleep=lambda s: None,
                                 build_writer=lambda: (FakeChat(), "gemini@fake", None),
                                 build_verifier=build_verifier) == 0


def test_verifier_budgets_follow_the_groq_console():
    env = gen.guideline_settings()
    for name in ("gpt-oss-20b", "gpt-oss-120b", "qwen"):
        assert gen.verifier_budget(env, name) == 180_000
    assert env.guideline_verifier_per_day == 900
    assert env.guideline_verifier_tokens_per_minute == 7000


def test_a_verifier_is_paced_under_its_own_minute_limit(tmp_path):
    clock = {"t": 0.0}
    waits = []

    def sleep(s):
        waits.append(s)
        clock["t"] += s

    b = GroqBudget(tmp_path / "b.json", per_minute=30, per_day=None, tokens_per_minute=8000,
                   model_tokens_per_minute={"v": 7000}, clock=lambda: clock["t"], sleep=sleep)
    b.before_call("v", 4000)
    b.before_call("v", 3000)          # 7,000: fits
    assert waits == []
    b.before_call("v", 500)           # 7,500 > 7,000: waits for the minute
    assert waits and clock["t"] >= 60
    b.before_call("w", 4000)
    b.before_call("w", 3500)          # another model keeps the 8,000 default
    assert len(waits) == 1


def test_the_runner_rereads_budgets_after_a_wake_up(tmp_path, monkeypatch):
    from types import SimpleNamespace

    base = tmp_path / "guidelines_ai_v1"
    (base / "reports").mkdir(parents=True)
    (base / "reports" / "canary_gpt-oss-20b.json").write_text(json.dumps(
        {"caught": 10, "planted": 10, "false_flags": [], "passed": True}), encoding="utf-8")
    (base / "reports" / "canary_gpt-oss-120b.json").write_text(json.dumps(
        {"caught": 5, "planted": 10, "false_flags": [], "passed": False}), encoding="utf-8")
    (base / RESERVE_FILE).write_text("", encoding="utf-8")
    card = plain_card(format="short_prose")
    real = gen.guideline_settings()
    tight = SimpleNamespace(**{**real.model_dump(), "guideline_verifier_20b_daily_token_budget": 1})
    reloads = []

    def reload_env():
        reloads.append(1)
        return real

    clock = {"t": 1e9}

    def sleep(s):
        clock["t"] += s

    code = runner.run_until_done(base, {card["policy"]["brand"]["id"]: card}, [], tight, [card],
                                 sleep=sleep, now=lambda: clock["t"],
                                 build_writer=lambda: (FakeChat(good_output(card)), "g@f", None),
                                 build_verifier=lambda n: (FakeChat(
                                     {"unsupported": [], "contradictions": []}), f"{n}@f", None),
                                 reload_env=reload_env)
    assert code == 0 and reloads                     # waited on budget 1, then re-read 180,000
    assert {m["status"] for m in gen._manifest(base).values()} == {"passed"}


def test_a_verifier_running_out_mid_brand_hands_it_to_another(tmp_path, monkeypatch):
    base = tmp_path / "guidelines_ai_v1"
    (base / "reports").mkdir(parents=True)
    for name in ("gpt-oss-20b", "gpt-oss-120b"):
        (base / "reports" / f"canary_{name}.json").write_text(json.dumps(
            {"caught": 10, "planted": 10, "false_flags": [], "passed": True}), encoding="utf-8")
    (base / "reports" / "reverify_gpt-oss-120b_v8.json").write_text("{}", encoding="utf-8")
    (base / RESERVE_FILE).write_text("", encoding="utf-8")
    card = plain_card(format="short_prose")
    real = gen.generate_one
    used, slept = [], []

    def generate_one(c, writer, names):
        used.append(writer.verifier[1])
        if len(used) == 1:
            raise gen.Stop("The 24 h token budget for gpt-oss-20b@f is used up", 1e12)
        return real(c, writer, names)

    monkeypatch.setattr(gen, "generate_one", generate_one)
    code = runner.run_until_done(base, {card["policy"]["brand"]["id"]: card}, [],
                                 gen.guideline_settings(), [card], sleep=slept.append,
                                 build_writer=lambda: (FakeChat(good_output(card)), "g@f", None),
                                 build_verifier=lambda n: (FakeChat(
                                     {"unsupported": [], "contradictions": []}), f"{n}@f", None))
    assert code == 0 and used == ["gpt-oss-20b@f", "gpt-oss-120b@f"] and slept == []
    assert {m["status"] for m in gen._manifest(base).values()} == {"passed"}


def test_the_stop_file_ends_the_run_before_any_brand(tmp_path):
    base = tmp_path / "guidelines_ai_v1"
    (base / "reports").mkdir(parents=True)
    (base / runner.STOP_FILE).write_text("", encoding="utf-8")
    card = plain_card()
    chat = FakeChat()
    assert runner.run_until_done(base, {card["policy"]["brand"]["id"]: card}, [],
                                 gen.guideline_settings(), [card], sleep=lambda s: None,
                                 build_writer=lambda: (chat, "gemini@fake", None),
                                 build_verifier=lambda n: (FakeChat(), n, None)) == 0
    assert chat.calls == 0
    assert "stopped: STOP_GUIDELINES found" in (base / "reports" / "progress.md").read_text(
        encoding="utf-8")


def test_a_sleep_wakes_early_when_asked(tmp_path):
    clock = {"t": 0.0}

    def sleep(s):
        clock["t"] += s

    assert runner.sleep_until(3600, tmp_path, sleep, lambda: clock["t"],
                              wake=lambda: clock["t"] >= 120) is True
    assert clock["t"] < 200


def test_the_recheck_honours_optional_sections_dropped_after_the_repair(tmp_path):
    from scripts.guidelines_ai import phrasings as ph

    card = plain_card(format="short_prose")
    card["style"]["optional_sections"] = ["brand_voice"]
    out = ph.add_code_sections(card, good_output(card))
    out["sections"] = [s for s in out["sections"] if s["key"] != "brand_voice"]   # dropped
    b = card["policy"]["brand"]["id"]
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / f"{b}.md").write_text(v.render(card, out), encoding="utf-8")
    manifest = {b: {"brand_id": b, "status": "passed_optional_dropped",
                    "pipeline": runner.PREVIOUS_PIPELINE, "file": f"docs/{b}.md",
                    "final_units": v.units(card, out), "dropped_sections": ["brand_voice"]}}
    result = gen.recheck(tmp_path, {b: card}, manifest, [], runner.PREVIOUS_PIPELINE,
                         "archive", "recheck.json")
    assert result["kept"] == 1 and manifest[b]["pipeline"] == gen.PIPELINE
