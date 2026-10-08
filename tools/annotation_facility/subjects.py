"""Suggested subject vocabulary; arbitrary supported caption subjects remain allowed."""

import json
from pathlib import Path

SUBJECT_CATALOG = json.loads(
    (Path(__file__).parent / "subject_catalog.json").read_text(encoding="utf-8")
)


def add_subject(existing, subject):
    """Add a reusable tag without duplicate spelling/case variants or losing custom tags."""
    tags = [tag.strip() for tag in existing.split(";") if tag.strip()]
    subject = subject.strip()
    if subject and subject.casefold() not in {tag.casefold() for tag in tags}:
        tags.append(subject)
    return "; ".join(tags)
