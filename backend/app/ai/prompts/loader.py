"""Prompt text lives in versioned Markdown next to the code (Build Manual: prompts/*.md).

A prompt file has a header (purpose, input, output, checks) and one "## System prompt" section;
``system_prompt(name)`` returns that section's text. Changing the text means a new file and a new
prompt version (``explain_match_v2.md``), never an edit in place.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

MARKER = "## System prompt"


@cache
def system_prompt(name: str) -> str:
    text = Path(__file__).with_name(f"{name}.md").read_text(encoding="utf-8")
    if MARKER not in text:
        raise ValueError(f"{name}.md has no '{MARKER}' section")
    return text.split(MARKER, 1)[1].strip()
