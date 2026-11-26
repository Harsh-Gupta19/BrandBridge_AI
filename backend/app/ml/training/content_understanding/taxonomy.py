"""The experiment's taxonomy: v1.1-draft with definitions d1, pinned by SHA-256.

The production taxonomy (app/core/taxonomy/brandbridge_taxonomy.json) is not used or changed
here. Ids, kinds, parents and order are the same in both files; d1 adds definitions.
"""

import hashlib
import json
from functools import lru_cache
from typing import Any

from app.ml.training.content_understanding import CONFIG_DIR

TAXONOMY_FILE = CONFIG_DIR / "brandbridge_taxonomy_v1_1_draft_defs_d1.json"
TAXONOMY_SHA256 = "ae44cc730dda29dfe602f54d92ad3f7f431f95ffb457a42b290edc99915f831b"

# Category: 14 trained classes; `unclear` is the rule-gate label, never a head class.
GATE_CATEGORY = "unclear"


class TaxonomyPinError(ValueError):
    """The taxonomy file differs from the pinned version."""


def taxonomy_sha256() -> str:
    return hashlib.sha256(TAXONOMY_FILE.read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def load_taxonomy() -> dict[str, Any]:
    if taxonomy_sha256() != TAXONOMY_SHA256:
        raise TaxonomyPinError("Experiment taxonomy file changed; add a new version instead")
    return json.loads(TAXONOMY_FILE.read_text(encoding="utf-8"))


def term_ids(kind: str) -> list[str]:
    """Term ids of one kind, in taxonomy order."""
    return [t["id"] for t in load_taxonomy()["terms"] if t["kind"] == kind]


def trained_category_ids() -> list[str]:
    return [c for c in term_ids("category") if c != GATE_CATEGORY]
