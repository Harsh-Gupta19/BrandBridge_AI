"""What a matching run stores, and the compact format (0020_match_storage_slim).

- Per campaign: its top ``MATCHING_STORE_PER_CAMPAIGN`` (200) ELIGIBLE creators in rank order,
  each with the rank it has in the full ranking (E01 order and scores unchanged).
- Per creator: her top ``MATCHING_STORE_PER_CREATOR`` (3) campaigns in Opportunities order (B11).
- Only those pairs get a row. Every other pair is scored live when E02 / E04 ask for it, and is
  never listed on E01.
- A row's evidence is one compact JSONB list (no match_evidence rows), in the order the old
  evidence query returned (kind, label, id under the database collation); the components carry
  no "versions" copy (match_runs holds them once per run) and the pair's REVIEW reasons in
  ``components["review"]``.
- Per campaign one summary row: the counts of the full run (candidates, eligible, review,
  excluded, by rule), the best reciprocal scores (the recovery suggestion's threshold) and the
  compact exclusion list E03 reads (each left-out creator once, grouped by her set of FAIL /
  REVIEW rule codes; no detail text).

Layer rule (Build Manual §3.1): pure functions, no SQL and no transaction.
"""

from __future__ import annotations

import base64
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.config import settings
from app.repositories.match_repo import (  # noqa: F401  (the stored format)
    EVIDENCE_KEYS,
    StoredEvidence,
    evidence_from_json,
    evidence_json,
)

TOP_SCORES = 20  # the recovery suggestion compares against the 20th best reciprocal score


def per_campaign() -> int:
    return max(0, int(settings.matching_store_per_campaign))


def per_creator() -> int:
    return max(0, int(settings.matching_store_per_creator))


def _status(value: Any) -> str:
    return str(getattr(value, "value", value))


# ---- selection ----------------------------------------------------------------------------


def campaign_selection(ranked: Sequence[Any], limit: int | None = None) -> list[tuple[int, Any]]:
    """(rank in the full ranking, result) of the top ``limit`` ELIGIBLE pairs, in rank order."""
    limit = per_campaign() if limit is None else limit
    out = []
    for rank, result in enumerate(ranked, 1):
        if len(out) >= limit:
            break
        if _status(result.eligibility_status) == "PASS":
            out.append((rank, result))
    return out


class CreatorTops:
    """Each creator's best ``limit`` campaigns by ``key`` (the Opportunities order), over every
    campaign a run scores. ``item`` is what the caller needs back (a PairResult, or a stored
    row it may keep)."""

    def __init__(self, key: Callable[[Any], tuple], limit: int | None = None) -> None:
        self._key = key
        self.limit = per_creator() if limit is None else limit
        self._by_creator: dict[UUID, list[tuple[tuple, Any]]] = {}

    def add(self, creator_id: UUID, item: Any) -> None:
        entries = self._by_creator.setdefault(creator_id, [])
        entries.append((self._key(item), item))
        if len(entries) > 2 * max(self.limit, 1):
            entries.sort(key=lambda e: e[0])
            del entries[self.limit:]

    def would_enter(self, creator_id: UUID, item: Any) -> bool:
        """Would ``item`` be in the creator's top ``limit`` now? Keys are unique per creator
        (they end with the campaign id), so an item outside the current top never reaches the
        final one (T5_EVIDENCE_LAZY builds the full result only for items that do)."""
        if self.limit <= 0:  # top() is always empty then
            return False
        entries = self._by_creator.get(creator_id, [])
        if len(entries) < self.limit:
            return True
        kth = sorted(key for key, _ in entries)[self.limit - 1]
        return self._key(item) < kth

    def creators(self) -> list[UUID]:
        return list(self._by_creator)

    def top(self, creator_id: UUID) -> list[Any]:
        entries = sorted(self._by_creator.get(creator_id, []), key=lambda e: e[0])
        return [item for _, item in entries[:self.limit]]


# ---- components -------------------------------------------------------------------------------


def slim_components(components: Mapping[str, Any],
                    review: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The stored components: no "versions" copy (match_runs), the pair's REVIEW reasons."""
    out = {k: v for k, v in components.items() if k != "versions"}
    out["review"] = [dict(r) for r in review]
    return out


def full_components(components: Mapping[str, Any] | None,
                    versions: Mapping[str, Any] | None) -> dict[str, Any]:
    """The components as readers knew them: versions back in, the review list out."""
    out = {k: v for k, v in (components or {}).items() if k != "review"}
    if "versions" not in out and versions is not None:
        out["versions"] = dict(versions)
    return out


# ---- the campaign summary ---------------------------------------------------------------------


def summary_counts(run: Any, ranked: Sequence[Any], stored: int, *,
                   fail: Any, review: Any) -> tuple[dict[str, Any], list[float]]:
    """(counts, top_scores) of one campaign's full run."""
    status = run.status_counts()
    outcomes = [o for r in run.pairs.values() for o in r.outcomes]
    counts = {
        "candidates": len(run.pairs), "eligible": status["ELIGIBLE"],
        "review": status["REVIEW"], "excluded": status["EXCLUDED"],
        "excluded_by_rule": dict(Counter(o.code for o in outcomes if o.outcome == fail)),
        "review_by_rule": dict(Counter(o.code for o in outcomes if o.outcome == review)),
        "stored": stored,
    }
    # As stored in match_scores.reciprocal_score (Numeric(6, 5)), so the threshold is the same.
    top = sorted((float(Decimal(str(r.reciprocal_score)).quantize(Decimal("0.00001")))
                  for r in ranked if r.reciprocal_score is not None), reverse=True)
    return counts, top[:TOP_SCORES]


# ---- the compact exclusion list (E03) ---------------------------------------------------------


def _id_text(creator_id: UUID) -> str:
    return base64.urlsafe_b64encode(creator_id.bytes).decode("ascii").rstrip("=")


def _id_from(text: str) -> UUID:
    return UUID(bytes=base64.urlsafe_b64decode(text + "=="))


ID_CHARS = 22  # 16 bytes as url-safe base64 without padding


def exclusion_list(flagged: Mapping[UUID, Sequence[tuple[str, str]]]) -> dict[str, Any]:
    """The summary's ``exclusions``: per creator her flagged (rule_code, outcome) pairs, stored
    as {"groups": [["CODE:OUTCOME,...", "<ids>"], ...]}, each creator once, in a fixed order."""
    groups: dict[str, list[UUID]] = defaultdict(list)
    for creator_id, pairs in flagged.items():
        if pairs:
            groups[",".join(f"{c}:{o}" for c, o in sorted(set(pairs)))].append(creator_id)
    return {"groups": [[key, "".join(_id_text(i) for i in sorted(groups[key]))]
                       for key in sorted(groups)]}


def exclusion_entries(stored: Mapping[str, Any] | None) -> list[tuple[UUID, str, str]]:
    """(creator_id, rule_code, outcome) for every stored FAIL / REVIEW, unordered."""
    out = []
    for key, ids in (stored or {}).get("groups", []):
        pairs = [tuple(p.split(":", 1)) for p in key.split(",") if p]
        for start in range(0, len(ids), ID_CHARS):
            creator_id = _id_from(ids[start:start + ID_CHARS])
            out.extend((creator_id, code, outcome) for code, outcome in pairs)
    return out
