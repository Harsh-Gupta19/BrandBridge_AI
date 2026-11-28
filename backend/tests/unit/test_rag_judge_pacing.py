"""The judge's token pacer: at most N tokens in any 60 s, every call logged (no network)."""

import json

from scripts.rag_judge import Pacer


def test_the_pacer_keeps_any_minute_under_the_limit_and_logs_tokens(tmp_path):
    clock = {"t": 0.0}
    waits = []

    def sleep(s):
        waits.append(s)
        clock["t"] += s

    log = tmp_path / "judge_tokens.jsonl"
    pacer = Pacer(7000, log, clock=lambda: clock["t"], sleep=sleep)
    pacer.before(3400)
    pacer.before(3400)          # 6,800: fits
    assert waits == []
    pacer.before(3400)          # 10,200 > 7,000: waits for the first to leave the window
    assert len(waits) == 1 and clock["t"] >= 60
    pacer.after("qwen@groq", 1900, 700)
    row = json.loads(log.read_text(encoding="utf-8"))
    assert (row["model"], row["in"], row["out"], row["role"]) == ("qwen@groq", 1900, 700, "judge")
    assert pacer.waited == sum(waits)


def test_a_call_bigger_than_the_limit_still_goes_alone():
    clock = {"t": 0.0}
    pacer = Pacer(1000, None, clock=lambda: clock["t"], sleep=lambda s: None)
    pacer.before(5000)          # alone in the window: sent, never an endless wait
    assert len(pacer.window) == 1
