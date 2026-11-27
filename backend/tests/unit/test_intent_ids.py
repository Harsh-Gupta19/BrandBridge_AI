"""Every intent id used in scoring-v1.yaml and in the test fixtures is a real intent of the shared
taxonomy file (app/core/taxonomy/brandbridge_taxonomy.json)."""

from __future__ import annotations

import re
from pathlib import Path

from app.core import taxonomy
from app.core.matching.config import load_matching_config

TESTS = Path(__file__).resolve().parents[1]
INTENTS = {t["id"] for t in taxonomy.load()["terms"] if t.get("kind") == "intent"}
# How the fixtures write an intent label.
PATTERNS = [
    re.compile(r'"intent":\s*\{\s*"id":\s*"([a-z_]+)"'),
    re.compile(r'"intent":\s*\{\s*"([a-z_]+)"(?!\s*:)'),  # a stub taxonomy's intent set
    re.compile(r'\bintent=(?:_label\()?"([a-z_]+)"'),
    re.compile(r'\bcorrection_intent="([a-z_]+)"'),
]


def fixture_intents() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in TESTS.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for pattern in PATTERNS:
            for value in pattern.findall(text):
                found.setdefault(value, set()).add(path.name)
    return found


def test_the_taxonomy_has_the_seven_intents():
    assert INTENTS == {"teach", "inform", "entertain", "share_experience", "inspire", "engage",
                       "unclear"}


def test_every_intent_in_the_scoring_config_exists_in_the_taxonomy():
    intent = load_matching_config().scoring.intent
    used = {i for shares in intent.objectives.values() for i in shares} | set(intent.brief_words)
    assert used <= INTENTS - {"unclear"}


def test_every_intent_in_the_fixtures_exists_in_the_taxonomy():
    found = fixture_intents()
    assert {"teach", "inspire"} <= set(found)  # the scan does find the fixtures
    unknown = {value: sorted(files) for value, files in found.items() if value not in INTENTS}
    assert unknown == {}
