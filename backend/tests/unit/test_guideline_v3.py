"""AI sample guidelines, Prompts 3-4 pipeline (scripts/guidelines_ai/generate.py, verify.py,
budget.py), with fake models and no network: the fact list and writer message, fact id drops,
section-only repair, deletes after the repair, the verifier on passing sections only, the caches,
resuming, the writer setting, Gemini pacing, the 24 h token budgets and the budget stop, the
judge reserve, 429 handling, diversity and the daily report."""

from __future__ import annotations

import copy
import json

import pytest

from app.ai.prompts.loader import system_prompt
from scripts.guidelines_ai import cards as gc
from scripts.guidelines_ai import generate as gen
from scripts.guidelines_ai import validate as v
from scripts.guidelines_ai import verify as ver
from scripts.guidelines_ai.budget import (
    RESERVE_FILE,
    WINDOW_SECONDS,
    DailyCapReached,
    GroqBudget,
    quota_day,
    reserved,
)
from scripts.guidelines_ai.phrasings import CODE_SECTIONS
from tests.unit.test_guideline_generate import (
    FakeChat,
    good_output,
    plain_card,
    unit,
    with_unit,
)


def verdict(*findings, contradictions=()):
    return {"unsupported": [{"id": i, "why": "not on the card", "kind": k} for i, k in findings],
            "contradictions": [{"id": i, "card_says": "30 days"} for i in contradictions]}


def section(out: dict, key: str) -> dict:
    return next(s for s in out["sections"] if s["key"] == key)


# ---- inputs -----------------------------------------------------------------------------------------


def test_the_card_is_sent_as_a_fact_list_without_budgets_dates_or_code_fields():
    card = plain_card()
    text = gen.messages(card, 0)[1].content
    facts = text.split("Facts (cite their ids in fact_ids):\n")[1]
    assert facts.splitlines()[0] == "brand.name: Glow Lab"
    for gone in ("150000", "2026-12-05", "25000", "has_published_campaign", "writing_rules",
                 card["policy"]["brand"]["id"], card["policy"]["faq"][0]["q"], "{"):
        assert gone not in facts, gone
    assert "numbers_allowed: " in text and "Style: tone" in text
    before = json.dumps(card, ensure_ascii=False, sort_keys=True, indent=1)  # as v3 first sent it
    assert len(facts) < 0.5 * len(before)
    assert gen.fact_lines(card, ["terms.payment_"]).splitlines() == [
        f"terms.payment_terms_days: {card['policy']['terms']['payment_terms_days']}",
        f"terms.payment_trigger: {v.plain_words(card['policy']['terms']['payment_trigger'])}"]


def test_writer_message_plans_only_the_model_sections():
    card = plain_card(format="numbered_checklist")
    text = gen.messages(card, 0)[1].content
    assert "never write the words \"campaign\"" not in text
    code = [k for k in v.writable_keys(card) if k in CODE_SECTIONS]
    assert f"Code writes these sections; do not write them: {', '.join(code)}." in text
    assert "- about: code writes the opening: " in text and "cite only: brand.name" in text
    for key in v.writable_keys(card):
        line = f"- {key}: \"items\""
        if key == "about":
            continue
        if key in CODE_SECTIONS:
            assert line not in text
        else:
            lo, hi = v.unit_counts(key, "items", card)
            assert (f"{line}, {lo}-{hi} items, at least {v.section_minimum(card, key)} words"
                    in text)
    card["policy"]["campaigns"] = []
    assert "This brand has no campaign: never write the words \"campaign\" or \"brief\"" in \
        gen.messages(card, 0)[1].content


def test_prompt_has_the_card_writing_rules_verbatim():
    prompt = system_prompt(gen.PROMPT_VERSION)
    for n, rule in enumerate(gc.WRITING_RULES, start=1):
        assert f"{n}. {rule}" in prompt


def test_repair_message_holds_only_the_failing_sections_and_their_facts():
    card = plain_card(format="short_prose")
    out = with_unit(good_output(card), "dos", "We pay by bank transfer.", card)
    failing = v.by_section(v.issues(card, out, ["Glow Lab"]))
    assert list(failing) == ["dos"]
    text = gen.repair_messages(card, out, failing)[1].content
    assert "rewrite only these sections and return only them, in the same JSON shape: dos." \
        in text
    assert "[dos.4] \"We pay by bank transfer.\": invented or forbidden detail" in text
    assert "[about.1]" not in text and "- dos: \"sentences\"" in text
    facts = text.split("Facts (cite their ids in fact_ids):\n")[1].splitlines()
    ids = {f.split(":")[0] for f in facts}
    assert {"brand.name", "style.tone", "do.1"} <= ids
    assert not [i for i in ids if i.startswith(("terms.", "must_not.", "product."))]
    assert "(facts: brand.name)" in text


# ---- one brand: pass, repair, reject ---------------------------------------------------------------


def test_pass_first_try_records_tokens(tmp_path):
    card = plain_card(format="bullets")
    writer = gen.Writer(tmp_path, FakeChat(good_output(card)), "fake",
                        verifier=(FakeChat(verdict()), "fake-v", None))
    result = gen.generate_one(card, writer, ["Glow Lab"])
    assert (result["status"], result["repair_rounds"], result["repaired_sections"]) == (
        "passed", 0, [])
    assert result["tokens"] == {"writer_in": 900, "writer_out": 700, "verifier_in": 900,
                                "verifier_out": 700}


def test_a_code_failure_repairs_that_section_then_one_verifier_call(tmp_path):
    card = plain_card(format="short_prose")
    out = good_output(card)
    bad = with_unit(out, "dos", "We pay by bank transfer.", card)
    writer_chat = FakeChat(bad, {"sections": [section(out, "dos")]})
    verifier_chat = FakeChat(verdict())
    writer = gen.Writer(tmp_path, writer_chat, "fake", verifier=(verifier_chat, "v", None))
    result = gen.generate_one(card, writer, ["Glow Lab"])
    assert (result["status"], result["repaired_sections"]) == ("passed_repair", ["dos"])
    assert writer_chat.calls == 2 and verifier_chat.calls == 1      # one verifier call
    sent = verifier_chat.sent[0]
    assert "[dos.1]" in sent and "[about.2]" in sent and "[about.1]" not in sent  # opening
    assert "[payment." not in sent and "[approval." not in sent    # code-written: not sent
    assert "bank transfer" not in result["markdown"]


def test_a_verifier_flag_repairs_that_section_and_only_changed_sentences_are_resent(tmp_path):
    card = plain_card(format="short_prose")
    out = good_output(card)
    kept = [x["text"] for x in section(out, "dos")["sentences"][1:]]
    repaired = {"sections": [{"key": "dos", "sentences": [unit(x) for x in (
        "Show the real shade of the serum in daylight.", *kept)]}]}
    writer_chat = FakeChat(out, repaired)
    verifier_chat = FakeChat(verdict(("dos.1", "timeline"), ("about.1", "wording")), verdict())
    writer = gen.Writer(tmp_path, writer_chat, "fake", verifier=(verifier_chat, "v", None))
    result = gen.generate_one(card, writer, ["Glow Lab"])
    assert (result["status"], result["repaired_sections"]) == ("passed_repair", ["dos"])
    assert "[dos.1]" in writer_chat.sent[1] and "unsupported timeline" in writer_chat.sent[1]
    second = verifier_chat.sent[1].split("<sentences>")[1]
    assert second.count("[") == 1 and "[dos.1]" in second   # the 2 unchanged dos lines cached
    assert result["rounds"][0]["verifier"][0]["id"] == "dos.1"   # wording isn't failing


def test_a_unit_still_flagged_after_the_repair_is_deleted_and_the_brand_accepted(tmp_path):
    card = plain_card(format="short_prose")
    bad = with_unit(good_output(card), "dos", "We pay by bank transfer.", card)
    writer_chat = FakeChat(bad, {"sections": [section(bad, "dos")]})
    writer = gen.Writer(tmp_path, writer_chat, "fake", verifier=(FakeChat(verdict()), "v", None))
    result = gen.generate_one(card, writer, [])
    assert result["status"] == "passed_deletes" and writer_chat.calls == 2
    assert [d["id"] for d in result["deleted"]] == ["dos.4"]
    assert "bank transfer" not in result["markdown"]
    assert result["section_words"]["dos"] >= v.section_minimum(card, "dos")


def test_deletes_that_break_a_minimum_reject_the_brand(tmp_path):
    card = plain_card(format="short_prose")
    out = good_output(card)
    disclosure = section(out, "disclosure")
    disclosure["sentences"] = [unit("Use the tag on every post."),
                               unit("We pay by bank transfer and you send your GST details.")]
    writer_chat = FakeChat(out, {"sections": [copy.deepcopy(disclosure)]})
    writer = gen.Writer(tmp_path, writer_chat, "fake", verifier=(FakeChat(verdict()), "v", None))
    result = gen.generate_one(card, writer, [])
    assert result["status"] == "rejected" and result["markdown"] is None
    assert [d["id"] for d in result["deleted"]] == ["disclosure.2"]
    reasons = " | ".join(i["reason"] for i in result["rounds"][-1]["after_deletes"])
    assert "section has 6 words (12-120)" in reasons


def test_units_without_fact_ids_are_dropped_before_the_verifier(tmp_path):
    card = plain_card(format="short_prose")
    out = good_output(card)
    section(out, "about")["sentences"].append(unit("We reply to every message in an hour.", []))
    section(out, "dos")["sentences"].append(unit("Use our app to upload.", ["tools.app"]))
    verifier_chat = FakeChat(verdict())
    writer = gen.Writer(tmp_path, FakeChat(out), "fake", verifier=(verifier_chat, "v", None))
    result = gen.generate_one(card, writer, [])
    assert result["status"] == "passed"
    # the code-written opening is about.1, so the model's units start at about.2
    assert [(d["id"], d["type"]) for d in result["drops"]] == [("about.5", "empty"),
                                                               ("dos.4", "unknown")]
    assert "an hour" not in verifier_chat.sent[0] and "our app" not in result["markdown"]


def test_verifier_ids_it_invented_are_ignored():
    us = [{"id": "about.1", "section": "about", "text": "Hi.", "role": "sentences"}]
    assert ver.findings(verdict(("about.9", "rule")), us) == []
    assert ver.findings(verdict(("about.1", "wording")), us) == []
    assert ver.findings(verdict(contradictions=["about.1"]), us)[0]["section"] == "about"


def test_caches_make_a_rerun_free(tmp_path):
    card = plain_card(format="short_prose")
    out = good_output(card)
    bad = with_unit(out, "payment", "We pay by bank transfer.", card)
    first = gen.Writer(tmp_path, FakeChat(bad, {"sections": [section(out, "payment")]}), "fake",
                       verifier=(FakeChat(verdict(), verdict()), "v", None))
    one = gen.generate_one(card, first, [])
    writer_chat, verifier_chat = FakeChat(), FakeChat()
    again = gen.Writer(tmp_path, writer_chat, "fake", verifier=(verifier_chat, "v", None))
    two = gen.generate_one(card, again, [])
    assert writer_chat.calls == verifier_chat.calls == 0
    assert one["markdown"] == two["markdown"] and two["tokens"] == {}


def test_record_and_resume_skip_only_finished_brands_of_this_pipeline(tmp_path):
    card = plain_card()
    writer = gen.Writer(tmp_path, FakeChat(good_output(card)), "fake")
    entry = gen.record(gen.generate_one(card, writer, []), writer, tmp_path)
    assert b"\r\n" not in (tmp_path / entry["file"]).read_bytes()
    assert {"brand_id", "sha256", "card_sha256", "model", "status", "pipeline", "rounds",
            "tokens", "repaired_sections", "writer", "drops", "deleted",
            "section_words"} <= set(entry)
    assert entry["writer"] == "gemini"
    assert gen.finished(entry)
    assert not gen.finished({**entry, "pipeline": "older"})
    assert not gen.finished({**entry, "status": "call_failed"})
    assert gen.finished({**entry, "status": "rejected"})
    assert not gen.finished(None)


# ---- budgets ------------------------------------------------------------------------------------------


class Clock:
    def __init__(self, now: float = 0.0):
        self.now, self.slept = now, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def test_six_requests_per_minute_and_the_token_window(tmp_path):
    clock = Clock()
    b = GroqBudget(tmp_path / "b.json", clock=clock, sleep=clock.sleep)
    for i in range(6):
        b.before_call("a" if i % 2 else "b", 10)
        b.after_call("a", "ok", 10)
    assert clock.slept == []
    b.before_call("c", 10)
    assert clock.now >= 60
    clock2 = Clock()
    t = GroqBudget(tmp_path / "t.json", clock=clock2, sleep=clock2.sleep)
    t.before_call("writer", 5000)
    t.after_call("writer", "ok", 6000)
    t.before_call("verifier", 5000)
    assert clock2.slept == []
    t.before_call("writer", 3000)
    assert clock2.now >= 60


def test_daily_cap_counts_only_successes_and_old_files_load(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"days": {quota_day(): 1}}), encoding="utf-8")
    clock = Clock()
    b = GroqBudget(path, per_day=2, clock=clock, sleep=clock.sleep)
    b.before_call("m", 10)
    b.after_call("m", "rate_limited")
    b.before_call("m", 10)
    b.after_call("m", "ok")
    assert b.today() == {"ok": 2, "rate_limited": 1}
    with pytest.raises(DailyCapReached):
        b.before_call("m", 10)


def test_rolling_24h_budget_from_our_call_log(tmp_path):
    wall = Clock(1_000_000.0)
    b = GroqBudget(tmp_path / "b.json", token_budgets={"qwen": 10_000, "oss": 5_000},
                   log_path=tmp_path / "log.jsonl", wall=wall)
    b.after_call("qwen", "ok", role="writer", tokens_in=3000, tokens_out=1000)
    wall.now += 3600
    b.after_call("qwen", "ok", role="repair", tokens_in=4000, tokens_out=500)
    b.after_call("oss", "ok", role="verifier", tokens_in=2000, tokens_out=1500)
    assert (b.used_24h("qwen"), b.used_24h("oss")) == (8500, 3500)   # tracked separately
    assert b.fits("qwen", 1500) and not b.fits("qwen", 2000)
    assert b.resume_at("qwen", 2000) == 1_000_000.0 + WINDOW_SECONDS  # when the first call ends
    assert b.resume_at("qwen", 20_000) == float("inf")
    wall.now = 1_000_000.0 + WINDOW_SECONDS + 1
    assert b.used_24h("qwen") == 4500
    lines = (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["role"] for x in lines] == ["writer", "repair", "verifier"]


def test_the_budget_stops_a_call_before_it_is_made(tmp_path):
    card = plain_card()
    budget = GroqBudget(tmp_path / "b.json", token_budgets={"fake": 100},
                        log_path=tmp_path / "log.jsonl")
    chat = FakeChat(good_output(card))
    writer = gen.Writer(tmp_path, chat, "fake", budget)
    with pytest.raises(gen.Stop, match="24 h token budget for fake is used up.*never at this"):
        gen.generate_one(card, writer, [])
    assert chat.calls == 0
    wall = Clock(3_000_000.0)
    budget = GroqBudget(tmp_path / "c.json", token_budgets={"fake": 6000},
                        log_path=tmp_path / "log2.jsonl", wall=wall)
    budget.after_call("fake", "ok", role="writer", tokens_in=5000, tokens_out=0)
    with pytest.raises(gen.Stop, match="used up \\(5000/6000\\); resume after 19"):
        gen.generate_one(card, gen.Writer(tmp_path / "w", chat, "fake", budget), [])
    assert chat.calls == 0


def test_a_brand_that_does_not_fit_stops_with_the_resume_time(tmp_path):
    card = plain_card()
    wall = Clock(2_000_000.0)
    budget = GroqBudget(tmp_path / "b.json", token_budgets={"w": 10_000, "o": 10_000},
                        log_path=tmp_path / "log.jsonl", wall=wall)
    assert gen.budget_stop(card, budget, "w", "o") is None
    budget.after_call("w", "ok", role="writer", tokens_in=7000, tokens_out=0)
    stop = gen.budget_stop(card, budget, "w", "o")
    assert stop and "needs about" in stop and "writer 7000/10000" in stop
    assert "Resume after" in stop and "--resume" in stop
    assert gen.budget_stop(card, budget, "w", None) == stop.replace(", verifier 0/10000", "")


def test_judge_reserve_by_setting_environment_or_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GUIDELINE_RESERVE_FOR_JUDGE", raising=False)
    assert reserved(tmp_path) is None
    assert "GUIDELINE_RESERVE_FOR_JUDGE" in reserved(tmp_path, True)
    monkeypatch.setenv("GUIDELINE_RESERVE_FOR_JUDGE", "1")
    assert reserved(tmp_path)
    monkeypatch.delenv("GUIDELINE_RESERVE_FOR_JUDGE")
    (tmp_path / RESERVE_FILE).write_text("", encoding="utf-8")
    assert RESERVE_FILE in reserved(tmp_path)


def test_judge_reserve_stops_before_any_call(tmp_path):
    card = plain_card()
    chat = FakeChat(good_output(card))
    writer = gen.Writer(tmp_path, chat, "fake", reserve=lambda: "RESERVE_FOR_JUDGE exists",
                        writer_name="qwen")
    with pytest.raises(gen.Stop, match="Reserved for the run 3 judge"):
        gen.generate_one(card, writer, [])
    assert chat.calls == 0


def test_main_with_qwen_and_the_reserve_reads_nothing_and_calls_nothing(tmp_path, monkeypatch,
                                                                       capsys):
    from app.core.config import settings

    monkeypatch.setattr(settings, "bb_data", str(tmp_path))
    monkeypatch.setenv("GUIDELINE_RESERVE_FOR_JUDGE", "1")
    monkeypatch.setenv("GUIDELINE_WRITER", "qwen")

    def no_model(*args):
        raise AssertionError("a model was built")

    monkeypatch.setattr(gen, "writer_model", no_model)
    monkeypatch.setattr(gen, "groq_model", no_model)
    assert gen.main(["run", "--pilot"]) == 0
    assert "Qwen is reserved for the run 3 judge" in capsys.readouterr().out


def test_the_reserve_never_blocks_the_gemini_writer_and_qwen_is_never_built(tmp_path,
                                                                            monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "bb_data", str(tmp_path))
    monkeypatch.setenv("GUIDELINE_WRITER", "gemini")
    (tmp_path / "guidelines_ai_v1").mkdir()
    (tmp_path / "guidelines_ai_v1" / RESERVE_FILE).write_text("", encoding="utf-8")
    built = []

    def gemini():
        built.append("gemini")
        raise SystemExit("stop here")

    def qwen():
        raise AssertionError("Qwen was built")

    monkeypatch.setattr(gen, "gemini_model", gemini)
    monkeypatch.setattr(gen, "groq_model", qwen)
    monkeypatch.setattr("scripts.guidelines_ai.cards.read_cards", lambda base: [])
    with pytest.raises(SystemExit, match="stop here"):
        gen.main(["run", "--ids", "none"])
    assert built == ["gemini"]
    # and a Qwen writer is stopped by the reserve before its first call
    chat = FakeChat(good_output(plain_card()))
    writer = gen.Writer(tmp_path, chat, "fake", writer_name="qwen",
                        reserve=lambda: "RESERVE_FOR_JUDGE exists")
    with pytest.raises(gen.Stop, match="Reserved for the run 3 judge"):
        gen.generate_one(plain_card(), writer, [])
    assert chat.calls == 0


def test_writer_setting_is_in_the_cache_key_and_unknown_writers_stop():
    assert gen.cache_key("b", "c", "m", 0, "gemini") != gen.cache_key("b", "c", "m", 0, "qwen")
    with pytest.raises(SystemExit, match="GUIDELINE_WRITER"):
        gen.writer_model("claude")


def test_gemini_request_cap_and_budget_stop(tmp_path):
    clock = Clock()
    b = GroqBudget(tmp_path / "b.json", per_day=None, request_caps={"gem": 3},
                   clock=clock, sleep=clock.sleep)
    for outcome in ("ok", "rate_limited", "ok"):  # every request sent counts, a 429 too
        b.before_call("gem", 10)
        b.after_call("gem", outcome)
    assert b.requests_today("gem") == 3
    with pytest.raises(DailyCapReached, match="Daily request cap for gem reached: 3/3"):
        b.before_call("gem", 10)
    card = plain_card()
    two_left = GroqBudget(tmp_path / "c.json", per_day=None, request_caps={"gem": 3})
    two_left.after_call("gem", "ok")
    assert gen.budget_stop(card, two_left, "gem", None) is None
    two_left.after_call("gem", "ok")
    stop = gen.budget_stop(card, two_left, "gem", None)
    assert stop and "2/3 requests today" in stop and "Resume after" in stop


def test_a_gemini_429_stops_at_once_with_the_time_to_resume(tmp_path):
    slept = []
    chat = LimitedChat("429 RESOURCE_EXHAUSTED. Please retry in 37.5s. 'retryDelay': '37s'")
    writer = gen.Writer(tmp_path, chat, "gemini-x", sleep=slept.append, writer_name="gemini")
    with pytest.raises(gen.Stop, match="per-minute request limit.*Resume after"):
        gen.generate_one(plain_card(), writer, [])
    assert slept == [] and chat.calls == 1
    daily = LimitedChat("429 Quota exceeded for metric: generate_content_free_tier_requests, "
                        "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    writer = gen.Writer(tmp_path / "d", daily, "gemini-x", sleep=slept.append)
    with pytest.raises(gen.Stop, match="Gemini daily request quota"):
        gen.generate_one(plain_card(), writer, [])


def test_gemini_rate_limit_parser():
    import time as _time

    from scripts.guidelines_ai.budget import gemini_rate_limit, next_quota_day_start

    what, at = gemini_rate_limit("Please retry in 37.5s.")
    assert "per-minute" in what and 30 < at - _time.time() < 40
    what, at = gemini_rate_limit("GenerateRequestsPerDayPerProjectPerModel")
    assert "daily" in what and at == next_quota_day_start()
    assert 0 < next_quota_day_start() - _time.time() <= 24 * 3600 + 3600


# ---- 429s ------------------------------------------------------------------------------------------


TPD_ERROR = ("Error code: 429 - {'error': {'message': 'Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_x` service tier `on_demand` on tokens per day (TPD): Limit 200000, Used 198834, Requested 2923. Please try again in {wait}. Need more tokens? Upgrade', 'type': 'tokens'}}")


class RateLimited(Exception):
    status_code = 429


class LimitedChat:
    """Every call raises a 429 with ``message`` (Groq's text for its daily limit, or not)."""

    def __init__(self, message: str = "429 Too Many Requests"):
        self.calls, self.message = 0, message

    def with_structured_output(self, schema, *, method, include_raw):
        chat = self

        class Runnable:
            def invoke(self, messages):
                chat.calls += 1
                raise RateLimited(chat.message)

        return Runnable()


def test_groq_daily_token_limit_with_a_long_wait_stops_at_once(tmp_path):
    """The real call's error text says it is Groq's daily limit (read through ErrorCapture, no
    extra request); 2 h is too long to wait: a clean stop with the time, no backoff."""
    slept = []
    chat = LimitedChat(TPD_ERROR.replace("{wait}", "2h0m0s"))
    writer = gen.Writer(tmp_path, chat, "fake", sleep=slept.append, writer_name="qwen")
    with pytest.raises(gen.Stop, match="daily token limit.*Used 198834, Requested 2923.*resume "
                                       "after"):
        gen.generate_one(plain_card(), writer, [])
    assert slept == [] and chat.calls == 1 and writer.calls["rate_limited"] == 1


class LimitedThenOk(LimitedChat):
    def __init__(self, output):
        super().__init__()
        self.output = output

    def with_structured_output(self, schema, *, method, include_raw):
        if self.calls == 0:
            return super().with_structured_output(schema, method=method, include_raw=include_raw)
        return FakeChat(self.output).with_structured_output(schema, method=method,
                                                            include_raw=include_raw)


def test_groq_daily_window_that_frees_soon_is_waited_for(tmp_path):
    card = plain_card()
    slept = []
    chat = LimitedThenOk(good_output(card))
    chat.message = TPD_ERROR.replace("{wait}", "2m0s")
    writer = gen.Writer(tmp_path, chat, "fake", sleep=slept.append, writer_name="qwen")
    assert gen.generate_one(card, writer, [])["status"] == "passed"
    assert slept == [125.0]


def test_retry_seconds_reads_groq_messages():
    from scripts.guidelines_ai.budget import retry_seconds

    assert retry_seconds("Please try again in 3m4.464s. Need more") == pytest.approx(184.464)
    assert retry_seconds("try again in 1h2m3s") == 3723
    assert retry_seconds("try again in 45.2s") == pytest.approx(45.2)
    assert retry_seconds("no time here") is None


def test_groq_daily_limit_parser():
    from scripts.guidelines_ai.budget import groq_daily_limit

    text, wait = groq_daily_limit(TPD_ERROR.replace("{wait}", "12m39.024s"))
    assert text == "TPD Limit 200000, Used 198834, Requested 2923. Please try again in 12m39.024s"
    assert wait == pytest.approx(759.024) and "org_" not in text
    assert groq_daily_limit("429 tokens per minute (TPM)") is None and groq_daily_limit(None) is None


def test_other_429s_back_off_then_stop(tmp_path):
    slept = []
    writer = gen.Writer(tmp_path, LimitedChat(), "fake", sleep=slept.append, writer_name="qwen")
    with pytest.raises(gen.Stop, match="keeps rate-limiting"):
        gen.generate_one(plain_card(), writer, [])
    assert slept == list(gen.BACKOFF_SECONDS) and writer.calls["rate_limited"] == 4


# ---- diversity and reports -------------------------------------------------------------------------


def test_shingles_drop_card_phrases_and_jaccard():
    a = v.shingles("show real skin in good light every time you post", drop=["show real skin"])
    assert "show real skin in good" not in a and "in good light every time" in a
    assert v.jaccard(a, a) == 1.0 and v.jaccard(a, set()) == 0.0
    nn = gen.jaccard_neighbours({"x": a, "y": a, "z": v.shingles("one two three four five six")})
    assert nn["x"] == ("y", 1.0) and nn["z"][1] == 0.0


def test_model_written_leaves_out_faq_contact_markers_and_brand_name():
    card = plain_card(noise={"faq_section": True}, format="numbered_checklist")
    md = v.render(card, good_output(card))
    text = gen.model_written(md, card)
    assert card["policy"]["faq"][0]["a"] not in text and "1. " not in text
    assert card["policy"]["terms"]["contact"] not in text and "Glow Lab" not in text


def test_daily_report_adds_up_runs(tmp_path):
    gen.daily_report(tmp_path, "2026-11-27", {"writer_calls": 3, "status": {"passed": 1}})
    path = gen.daily_report(tmp_path, "2026-11-27", {"writer_calls": 2, "status": {"rejected": 1}})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["totals"] == {"writer_calls": 5, "status_passed": 1, "status_rejected": 1}


def test_merge_swaps_only_the_named_sections():
    card = plain_card(noise={"off_topic_paragraph": True})
    out = good_output(card)
    new = copy.deepcopy(out)
    for s in new["sections"]:
        s.update({k: ["Changed."] * 3 for k in ("sentences", "items") if k in s})
    new["off_topic"] = ["Changed story."]
    merged = gen.merge(out, new, ["dos", "off_topic"])
    assert section(merged, "dos") == section(new, "dos")
    assert section(merged, "about") == section(out, "about")
    assert merged["off_topic"] == ["Changed story."]
