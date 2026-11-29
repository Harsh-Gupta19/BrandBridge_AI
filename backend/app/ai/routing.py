"""Which LLM a chain call may use, decided from the data in it (chains and LangGraph, not RAG).

    all synthetic data         -> "main"      LLM_* (Gemini); its usual LLM_FALLBACK_* retry stays
    any real or gold data      -> "fallback"  LLM_FALLBACK_* (Groq) only, and only when
                                              GROQ_ZDR_CONFIRMED=true (zero data retention); never
                                              Gemini, not even as a retry
    anything else              -> "none"      no LLM call: the chain's plain-code template

The rule protects the personal data of real users, not public company names.

- synthetic (Gemini allowed): the seeded brands and their seeded campaigns, briefs and product
  sheets (team-written data), and the synthetic creators.
- real (Groq with ZDR confirmed, else the template): the real public creators, creator sign-ups,
  gold (the test split and human-labelled pairs), brands that signed up through the app and
  everything they created, and any text a user typed or uploaded (``Subjects.user_text``).

How it is told apart without a migration (app/repositories/ai_routing_repo.py): the seed import
writes version-5 UUIDs and the app always writes version-4 ones, so a brand is seeded when its id
and its owner's id are version 5 and it has no uploaded document; a campaign when its id is
version 5 and its brand is seeded; a creator is synthetic when its id is version 5 and its
``data_provenance`` is SYNTHETIC. On 2026-11-28: 326 seeded / 13 signed-up brands, 648 seeded /
2 app-created campaigns, 147 synthetic / 1,501 public / 14 signed-up creators.

Names: ``Placeholders`` swaps person and brand names for tokens before the call and restores them
in the output, so no name reaches a provider.

Layer rule (Build Manual §3.1): no transaction and no database here. The marks are read by
app/repositories/ai_routing_repo.py and turned into kinds by app/services/ai_data_router.py
(DataRouter), which then calls ``decide``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from app.core.config import Settings, settings

RouteName = Literal["main", "fallback", "none"]
ROUTE_NAMES: frozenset[str] = frozenset({"main", "fallback", "none"})
# Why that route: whitelisted in ai_execution_logs.details.llm_route_reason (no ids, no text).
ROUTE_REASONS: frozenset[str] = frozenset({
    "all_synthetic", "real_data_zdr", "real_data_no_zdr", "real_data_no_fallback", "no_subjects",
})


class DataKind(StrEnum):
    SYNTHETIC = "SYNTHETIC"
    REAL = "REAL"
    GOLD = "GOLD"


@dataclass(frozen=True)
class Route:
    name: RouteName
    reason: str

    @property
    def calls_llm(self) -> bool:
        return self.name != "none"


@dataclass(frozen=True)
class Subjects:
    """The records whose data goes into one call. ``user_text``: the call carries text a user
    typed or uploaded (a message, proposal, agreement input or document); it always counts as
    real."""
    creator_ids: tuple[UUID, ...] = ()
    brand_ids: tuple[UUID, ...] = ()
    campaign_ids: tuple[UUID, ...] = ()
    user_text: bool = False

    @classmethod
    def of(cls, *, creators: Iterable[UUID | None] = (), brands: Iterable[UUID | None] = (),
           campaigns: Iterable[UUID | None] = (), user_text: bool = False) -> Subjects:
        return cls(tuple(c for c in creators if c), tuple(b for b in brands if b),
                   tuple(c for c in campaigns if c), user_text)

    @property
    def empty(self) -> bool:
        return not (self.creator_ids or self.brand_ids or self.campaign_ids or self.user_text)


def decide(kinds: Iterable[DataKind], config: Settings | None = None, *,
           fallback_ready: bool | None = None) -> Route:
    """The one routing rule. ``kinds`` holds one entry per subject in the call."""
    from app.ai.llm.provider import fallback2_configured, fallback_configured

    config = config or settings
    kinds = list(kinds)
    if not kinds:
        return Route("none", "no_subjects")
    if all(k is DataKind.SYNTHETIC for k in kinds):
        return Route("main", "all_synthetic")
    if not config.groq_zdr_confirmed:
        return Route("none", "real_data_no_zdr")
    if fallback_ready is None:
        fallback_ready = fallback_configured(config) or (
            config.ai_provider_order == "groq_first" and fallback2_configured(config))
    ready = fallback_ready
    return Route("fallback", "real_data_zdr") if ready else Route("none", "real_data_no_fallback")


# ---- placeholders -------------------------------------------------------------------------------

MIN_NAME = 3  # shorter strings would match inside ordinary words


@dataclass
class Placeholders:
    """``{"Mamaearth": "BRAND_1", "Priya Sharma": "PERSON_1"}``: names out, tokens in, and back.
    Matching ignores case; the longest name is replaced first so "Nykaa Beauty" wins over
    "Nykaa"."""

    tokens: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, *, brands: Iterable[str | None] = (),
              people: Iterable[str | None] = ()) -> Placeholders:
        tokens: dict[str, str] = {}
        for prefix, names in (("BRAND", brands), ("PERSON", people)):
            n = 0
            for name in names:
                name = (name or "").strip()
                if len(name) < MIN_NAME or name.lower() in {t.lower() for t in tokens}:
                    continue
                n += 1
                tokens[name] = f"{prefix}_{n}"
        return cls(tokens)

    def _pattern(self, keys: Iterable[str]) -> re.Pattern[str] | None:
        keys = sorted(keys, key=len, reverse=True)
        if not keys:
            return None
        return re.compile("|".join(rf"(?<!\w){re.escape(k)}(?!\w)" for k in keys), re.IGNORECASE)

    def hide(self, text: str) -> str:
        pattern = self._pattern(self.tokens)
        if pattern is None or not text:
            return text
        lookup = {k.lower(): v for k, v in self.tokens.items()}
        return pattern.sub(lambda m: lookup[m.group(0).lower()], text)

    def restore(self, text: str) -> str:
        reverse = {v: k for k, v in self.tokens.items()}
        if not reverse or not text:
            return text
        return re.sub(r"\b(?:BRAND|PERSON)_\d+\b", lambda m: reverse.get(m.group(0), m.group(0)),
                      text)

    def hide_value(self, value: Any) -> Any:
        return _map_strings(value, self.hide)

    def restore_value(self, value: Any) -> Any:
        return _map_strings(value, self.restore)

    def hide_model[M: BaseModel](self, model: M) -> M:
        return type(model).model_validate(self.hide_value(model.model_dump()))

    def restore_model[M: BaseModel](self, model: M | None) -> M | None:
        if model is None:
            return None
        return type(model).model_validate(self.restore_value(model.model_dump()))


def _map_strings(value: Any, fn) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, Mapping):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_map_strings(v, fn) for v in value)
    return value
