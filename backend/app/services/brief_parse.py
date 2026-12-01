"""The LLM brief parser (Build Manual F6): a pre-fill on top of the rule-based campaign flow.

``POST /campaigns/{id}/parse-brief``, for the campaign's brand. The brief stored verbatim on the
campaign (D07) is read by the chain (campaign_parser_v1) into a draft of the requirements with a
confidence and the source words per field. Code then checks every value:

- numbers (budget, ages, followers, rate, exclusivity days) must be written in the brief, and a
  date's day and year too;
- platforms and content types are fixed values (the output schema), categories must be taxonomy
  category ids, languages ISO codes;
- text (constraints, audience, key messages, unmapped phrases) must carry no number that is not in
  the brief.

Anything that fails is dropped (``NUMBER_NOT_IN_FACTS`` in the log). The result is a list of
suggestions for D08: the brand applies or ignores each one, and only the D08 confirmation writes
requirements. This endpoint never writes requirement values (F6); it stores the AI confidence map
in ``campaign_requirements.extraction_confidence["ai"]`` (a research artifact) and logs the run.
With the model off, it answers with no suggestions and a note: D08 keeps the rule-based reading.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.campaign_parser import parse_campaign_brief
from app.ai.chains.grounding_numbers import numbers_in, ungrounded_numbers
from app.ai.prompts.campaign_parser_v1 import PROMPT_VERSION, BriefDraftOutput
from app.ai.routing import Placeholders, Subjects
from app.core import taxonomy
from app.models.user import User
from app.observability.steps import step, timed_step
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.schemas.ai import BriefDraftOut, BriefSuggestion
from app.services.ai_chain_support import log_chain, note_for
from app.services.ai_data_router import DataRouter

WORKFLOW = "BRIEF_PARSE"
SURE = 0.7  # below: "Please check" (the same threshold as the rule-based reading)
DEFAULT_CONFIDENCE = 0.5  # a field the model filled without a reading
MIN_BRIEF = 20
LANGUAGE = re.compile(r"^[a-z]{2,3}$")
NUMBER_FIELDS = ("budget_min", "budget_max", "max_rate_inr", "min_followers", "target_age_min",
                 "target_age_max", "exclusivity_days")
DATE_FIELDS = ("starts_on", "ends_on")
# The D08 form's own limits (app/schemas/campaign.py RequirementsFields), applied here because the
# output schema carries none (Gemini rejects the schema with them).
RANGES = {"target_age_min": (13, 99), "target_age_max": (13, 99), "exclusivity_days": (0, 365)}
LIST_LIMITS = {"geographies": 40, "languages": 20, "preferred_categories": 20,
               "mandatory_constraints": 20, "key_messages": 5, "unmapped_text": 10}
TEXT_LIMIT = 300


class BriefParseNotFound(Exception):
    """Not the actor's campaign (or no such campaign)."""


class BriefParseRejected(Exception):
    """The campaign has no brief to read yet."""


def _plain(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _written(value: float, brief_numbers: set[str]) -> bool:
    return f"{value:.2f}".rstrip("0").rstrip(".") in brief_numbers


def check_draft(draft: BriefDraftOutput, brief: str,
                category_ids: frozenset[str]) -> tuple[list[BriefSuggestion], dict[str, Any],
                                                       list[str]]:
    """(suggestions, text fields, violations): only what the brief and the vocabularies back."""
    written = numbers_in(brief)
    lower = brief.lower()
    readings = {r.field: r for r in draft.readings}
    violations: list[str] = []
    values: dict[str, Any] = {}

    if draft.objective:
        values["objective"] = draft.objective
    for name in NUMBER_FIELDS:
        value = getattr(draft, name)
        if value is None:
            continue
        low, high = RANGES.get(name, (0, float("inf")))
        if not low <= value <= high:
            continue
        if _written(float(value), written):
            values[name] = value
        else:
            violations.append("NUMBER_NOT_IN_FACTS")
    for name in DATE_FIELDS:
        day = getattr(draft, name)
        if day is None:
            continue
        if str(day.day) in written and str(day.year) in written:
            values[name] = day
        else:
            violations.append("NUMBER_NOT_IN_FACTS")
    lists = {
        "platforms": list(dict.fromkeys(draft.platforms)),
        "content_types": list(dict.fromkeys(draft.content_types)),
        "geographies": [g.strip() for g in draft.geographies if 0 < len(g.strip()) <= 60],
        "languages": [x.lower() for x in draft.languages if LANGUAGE.match(x.lower())],
        "preferred_categories": [c for c in draft.preferred_categories if c in category_ids],
        "mandatory_constraints": [c.strip() for c in draft.mandatory_constraints
                                  if 0 < len(c.strip()) <= 120
                                  and not ungrounded_numbers(c, brief)],
    }
    if len(lists["mandatory_constraints"]) < len([c for c in draft.mandatory_constraints
                                                   if c.strip()]):
        violations.append("NUMBER_NOT_IN_FACTS")
    values.update({name: items[:LIST_LIMITS.get(name, len(items))]
                   for name, items in lists.items() if items})

    suggestions = []
    for name, value in values.items():
        reading = readings.get(name)
        confidence = (round(min(1.0, max(0.0, reading.confidence)), 2) if reading
                      else DEFAULT_CONFIDENCE)
        quote = reading.quote[:TEXT_LIMIT] if (reading and reading.quote
                                               and reading.quote.lower() in lower) else None
        suggestions.append(BriefSuggestion(field=name, value=_plain(value), confidence=confidence,
                                           sure=confidence >= SURE, quote=quote))

    def clean(text: str | None) -> str | None:
        if not text or not text.strip():
            return None
        if ungrounded_numbers(text, brief):
            violations.append("NUMBER_NOT_IN_FACTS")
            return None
        return text.strip()[:TEXT_LIMIT]

    texts = {
        "target_audience": clean(draft.target_audience),
        "key_messages": [m for m in (clean(x) for x in draft.key_messages)
                         if m][:LIST_LIMITS["key_messages"]],
        "unmapped_text": [m for m in (clean(x) for x in draft.unmapped_text)
                          if m][:LIST_LIMITS["unmapped_text"]],
    }
    return suggestions, texts, sorted(set(violations))


class BriefParseService:
    def __init__(self, db: Session, *, model: Any = DEFAULT_MODEL, campaigns: Any = None,
                 brands: Any = None, router: Any = None) -> None:
        self._db = db
        self._model = model
        self._campaigns = campaigns or CampaignRepository(db)
        self._brands = brands or BrandRepository(db)
        self._router = router or DataRouter(db)

    @timed_step("chain.campaign_parser_v1")
    def parse(self, actor: User, campaign_id: UUID, *,
              correlation_id: str | None = None) -> BriefDraftOut:
        started = time.perf_counter()
        with step("chain.build_facts"):
            campaign = self._campaigns.get(campaign_id)
            brand = self._brands.get_by_user(actor.id)
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise BriefParseNotFound("Campaign not found.")
        brief = (campaign.raw_brief or "").strip()
        if len(brief) < MIN_BRIEF:
            raise BriefParseRejected("Write and save the campaign brief first.")
        category_ids = taxonomy.ids("category")
        route = self._router.route(Subjects.of(brands=[brand.id], campaigns=[campaign_id]))
        names = Placeholders.build(brands=[getattr(brand, "brand_name", None)],
                                   people=[getattr(brand, "contact_name", None)])
        run = parse_campaign_brief(
            brief, platforms=[str(p) for p in campaign.preferred_platforms or []],
            deliverables=[str(d) for d in campaign.content_formats or []],
            category_ids=sorted(category_ids), route=route, placeholders=names,
            model=self._model)
        suggestions, texts, violations = ([], {}, [])
        with step("chain.parse_validate"):
            if run.output is not None:
                suggestions, texts, violations = check_draft(run.output, brief, category_ids)
        with step("chain.log_write"):
            run_id = log_chain(self._db, workflow=WORKFLOW, actor_user_id=actor.id,
                               subject_type="campaign", subject_id=campaign_id,
                               prompt_version=PROMPT_VERSION, run=run,
                               fallback_reason=run.failure, violations=violations,
                               latency_ms=round((time.perf_counter() - started) * 1000),
                               correlation_id=correlation_id, route=route)
            if run.output is not None:
                self._keep_confidence(campaign_id, suggestions, run_id)
            self._db.commit()
        return BriefDraftOut(
            campaign_id=campaign_id, parser_version=PROMPT_VERSION, suggestions=suggestions,
            target_audience=texts.get("target_audience"),
            key_messages=texts.get("key_messages", []),
            unmapped_text=texts.get("unmapped_text", []),
            ai_used=run.output is not None,
            note=note_for(run.failure, "the rule-based reading above"), run_id=run_id)

    def _keep_confidence(self, campaign_id: UUID, suggestions: list[BriefSuggestion],
                         run_id: UUID | None) -> None:
        """The AI confidence map next to the rules' one; requirement values are not touched."""
        requirements = self._campaigns.get_requirements(campaign_id)
        if requirements is None:
            return
        stored = dict(requirements.extraction_confidence or {})
        stored["ai"] = {
            "parser_version": PROMPT_VERSION,
            "parsed_at": datetime.now(UTC).isoformat(),
            "run_id": str(run_id) if run_id else None,
            "confidence": {s.field: s.confidence for s in suggestions},
        }
        requirements.extraction_confidence = stored
