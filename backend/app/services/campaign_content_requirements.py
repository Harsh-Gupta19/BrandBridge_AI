"""Campaign content requirements for HY matching: derive, check, store, and the requirement vector.

Seven fields on campaign_requirements (migration 0024): subcategories, subject_tags,
formats_wanted, formats_not_wanted (never derived; empty), intents, commercial_intents and
language_groups, all taxonomy ids. They come from one of two sources, recorded in
``extraction_confidence["content"]``:

- ``campaign_parser_v2`` (the LLM, prompt campaign_parser_v2.md) on D08 confirmation, for
  app-created and new campaigns, when CAMPAIGN_CONTENT_REQUIREMENTS_ENABLED is on;
- ``annotation_v2_1``: the existing campaigns' guide-v2.1 annotations, imported by
  scripts/backfill_campaign_requirements.py (the values Matching v3 validated).

Both go through ``check_values``. The requirement text (Matching v3's template with all seven
dimensions) is encoded with the pinned e5 search recipe in the query role, as the experiment did;
its SHA-256 and the encoder revision are stored with the vector. A failure is logged and never
fails a save: matching then scores the campaign as scoring-v2.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.campaign_content import parse_campaign_content
from app.ai.prompts.campaign_parser_v2 import PROMPT_VERSION, ContentDraftOutput
from app.ai.routing import Placeholders, Subjects
from app.core import content_policy, taxonomy
from app.core.taxonomy.normalise import normalise_category
from app.models.campaign_requirement import CampaignRequirement
from app.services.ai_chain_support import log_chain

log = logging.getLogger(__name__)

WORKFLOW = "CAMPAIGN_CONTENT"
SOURCE_PARSER = PROMPT_VERSION
SOURCE_ANNOTATION = "annotation_v2_1"
MIN_CONFIDENCE = 0.5
# dimension (draft / annotation) -> (requirement field, taxonomy kind, at most)
DIMENSIONS: dict[str, tuple[str, str, int]] = {
    "subcategories": ("subcategories", "subcategory", 3),
    "subject_tags": ("subject_tags", "subject_tag", 5),
    "editorial_formats": ("formats_wanted", "editorial_format", 3),
    "intents": ("intents", "intent", 2),
    "commercial_intents": ("commercial_intents", "commercial_intent", 2),
    "language_groups": ("language_groups", "language", 4),
}
FIELDS = ("subcategories", "subject_tags", "formats_wanted", "formats_not_wanted", "intents",
          "commercial_intents", "language_groups")
NOT_PROMOTION = {"organic", "self_promotion"}  # not a brand's campaign (guide v2.1 section 4)
# guide v2.1's annotation keys -> the draft's dimensions
ANNOTATION_KEYS = {"subcategories": "subcategories", "subject_tags": "subject_tags",
                   "editorial_formats": "editorial_formats", "intent": "intents",
                   "commercial_intent": "commercial_intents", "language_groups": "language_groups"}
# Matching v3's requirement-text words (app/ml/training/matching_v3/requirements.py)
PLATFORMS = {"INSTAGRAM": "Instagram", "YOUTUBE": "YouTube"}
FORMAT_WORDS = {"STORY": "stories", "REEL": "reels", "POST": "posts", "VIDEO": "videos",
                "SHORT": "shorts", "CAROUSEL": "carousels"}
COMMERCIAL = {"brand_sponsored": "brand-sponsored promotion",
              "affiliate_marketplace": "affiliate or marketplace promotion with codes or links",
              "organic": "organic content", "self_promotion": "self-promotion"}
REGIONAL = "other_indian_languages_and_dialects"
REQUIRED_GROUP = {"en": "english", "hi": "hindi"}


# ---- vocabulary and checks ------------------------------------------------------------------


@lru_cache(maxsize=1)
def _terms() -> dict[str, dict[str, str]]:
    """kind -> {id: name} of the selectable taxonomy terms."""
    out: dict[str, dict[str, str]] = {}
    for term in taxonomy.load()["terms"]:
        rules = term.get("rules") or {}
        if rules.get("selectable", True):
            out.setdefault(term["kind"], {})[term["id"]] = term.get("name") or term["id"]
    return out


def vocabulary() -> dict[str, list[tuple[str, str]]]:
    """dimension -> (id, name) the model may use."""
    terms = _terms()
    out = {}
    for dim, (_, kind, _) in DIMENSIONS.items():
        allowed = terms.get(kind, {})
        out[dim] = [(i, n) for i, n in sorted(allowed.items())
                    if not (dim == "commercial_intents" and i in NOT_PROMOTION)]
    return out


def required_groups(languages: Iterable[str]) -> list[str]:
    """Each required ISO code's group (guide v2.1: the M36 mapping without its hinglish part)."""
    out = []
    for code in languages:
        code = (code or "").strip().lower()
        if not code:
            continue
        group = REQUIRED_GROUP.get(code)
        if group is None:
            groups = taxonomy.language_groups_for_iso(code) - {"hinglish"}
            group = REGIONAL if REGIONAL in groups else (sorted(groups)[0] if groups else None)
        if group and group not in out:
            out.append(group)
    return out


def check_values(values: Mapping[str, Sequence[Mapping[str, Any]]],
                 languages: Sequence[str] = ()) -> tuple[dict[str, list[str]], dict[str, dict],
                                                         list[str]]:
    """(fields, confidence per kept id, dropped reasons) from per-dimension values
    [{id, confidence, evidence}], in order, deduplicated and capped."""
    terms = _terms()
    fields: dict[str, list[str]] = {f: [] for f in FIELDS}
    confidence: dict[str, dict] = {}
    dropped: list[str] = []
    for dim, (field_name, kind, limit) in DIMENSIONS.items():
        kept: dict[str, float] = {}
        for value in values.get(dim) or []:
            ident = str(value.get("id") or "")
            conf = float(value.get("confidence") or 0.0)
            evidence = str(value.get("evidence") or "")
            if ident not in terms.get(kind, {}):
                dropped.append(f"{dim}: unknown id")
                continue
            if dim == "commercial_intents" and ident in NOT_PROMOTION:
                dropped.append(f"{dim}: {ident} is not a campaign's promotion")
                continue
            deal_type = dim == "commercial_intents" and evidence == "inferred_from_deal_type"
            if conf < MIN_CONFIDENCE and not deal_type:
                continue
            if ident not in kept and len(kept) < limit:
                kept[ident] = round(conf, 2)
        fields[field_name] = list(kept)
        confidence[field_name] = kept
    for group in required_groups(languages):
        if group not in fields["language_groups"] and len(fields["language_groups"]) < 4:
            fields["language_groups"].append(group)
            confidence["language_groups"][group] = None
    return fields, confidence, dropped


def from_annotation(record: Mapping[str, Any]) -> dict[str, list[dict]]:
    """A guide-v2.1 annotation record in the draft's shape ("not_stated" -> empty)."""
    out: dict[str, list[dict]] = {}
    for key, dim in ANNOTATION_KEYS.items():
        value = record.get(key)
        out[dim] = [] if value in (None, "not_stated") else [dict(v) for v in value]
    return out


def from_draft(draft: ContentDraftOutput) -> dict[str, list[dict]]:
    return {dim: [v.model_dump() for v in getattr(draft, dim)] for dim in DIMENSIONS}


# ---- the requirement text and vector --------------------------------------------------------


def _join(words: Sequence[str]) -> str:
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def declared_categories(requirements: CampaignRequirement) -> list[str]:
    out = []
    for value in requirements.preferred_categories or []:
        ref = normalise_category(value) if value else None
        if ref is not None and not ref.needs_confirmation and ref.category_id not in out:
            out.append(ref.category_id)
    return out


def requirement_text(requirements: CampaignRequirement) -> str:
    """Matching v3's structured requirement text (v2's arm C template with all seven dimensions);
    empty parts are left out."""
    names = {i: n for kind in _terms().values() for i, n in kind.items()}
    names.update({t["id"]: t.get("name") or t["id"] for t in taxonomy.load()["terms"]})
    f = {name: list(getattr(requirements, name) or []) for name in FIELDS}
    platforms = _join([PLATFORMS.get(p, str(p).title()) for p in requirements.platforms or []])
    formats: list[str] = []
    for ct in requirements.content_types or []:
        w = FORMAT_WORDS.get(str(ct).split("_")[-1].upper())
        if w and w not in formats:
            formats.append(w)
    head = " ".join(x for x in (platforms, _join(formats) or "posts") if x)
    categories = declared_categories(requirements)
    if categories:
        head += " in " + _join([names.get(c, c) for c in categories])
    if f["subcategories"]:
        head += " about " + _join([names.get(s, s) for s in f["subcategories"]])
    parts = [head]
    if f["subject_tags"]:
        parts.append("topics: " + _join([names.get(t, t) for t in f["subject_tags"]]))
    if f["formats_wanted"]:
        parts.append("style: " + _join([names.get(t, t) for t in f["formats_wanted"]]))
    if f["formats_not_wanted"]:
        parts.append("not: " + _join([names.get(t, t) for t in f["formats_not_wanted"]]))
    if f["intents"]:
        parts.append("purpose: " + _join([names.get(t, t) for t in f["intents"]]))
    commercial = [COMMERCIAL.get(v, v) for v in f["commercial_intents"]]
    if commercial:
        parts.append(_join(commercial))
    if f["language_groups"]:
        parts.append("language: " + _join([names.get(v, v) for v in f["language_groups"]]))
    return "; ".join(parts) + "."


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _encoder():
    """One encoder per process (the pinned e5 search recipe); weights load on the first use."""
    from app.ai.embeddings.search_encoder import E5SearchEncoder
    from app.core.config import settings

    return E5SearchEncoder(settings.search_model_path)


def refresh_vector(requirements: CampaignRequirement, encoder: Any = None) -> bool:
    """Rebuild the requirement text; encode it when it changed or has no current vector. True when
    the row changed. The caller commits."""
    text = requirement_text(requirements)
    digest = text_hash(text)
    current = (requirements.requirement_text_hash == digest
               and requirements.requirement_embedding is not None
               and requirements.requirement_encoder_revision == content_policy.ENCODER_REVISION)
    if current:
        return False
    encoder = encoder or _encoder()
    vector = [float(x) for x in encoder.query(text)]
    requirements.requirement_text = text
    requirements.requirement_text_hash = digest
    requirements.requirement_embedding = vector
    requirements.requirement_encoder_revision = encoder.revision
    return True


def store(requirements: CampaignRequirement, fields: Mapping[str, list[str]],
          confidence: Mapping[str, dict], *, source: str, **provenance: Any) -> None:
    """Write the fields and their provenance (``extraction_confidence["content"]``). The caller
    refreshes the vector and commits."""
    for name in FIELDS:
        setattr(requirements, name, list(fields.get(name) or []))
    stored = dict(requirements.extraction_confidence or {})
    stored["content"] = {"source": source, "at": datetime.now(UTC).isoformat(),
                         "confidence": {k: dict(v) for k, v in confidence.items()}, **provenance}
    requirements.extraction_confidence = stored


# ---- deriving on confirmation ---------------------------------------------------------------


class CampaignContentRequirements:
    def __init__(self, db: Session, *, model: Any = DEFAULT_MODEL, router: Any = None,
                 encoder: Any = None) -> None:
        self._db = db
        self._model = model
        self._router = router
        self._encoder = encoder

    def derive(self, campaign: Any, requirements: CampaignRequirement, brand: Any,
               actor_user_id: UUID | None = None) -> str:
        """Read the brief with campaign_parser_v2 and store the result, unless the stored values
        come from an annotation of the same brief. Returns what happened."""
        brief = (campaign.raw_brief or campaign.brief or "").strip()
        brief_sha = text_hash(brief)
        previous = (requirements.extraction_confidence or {}).get("content") or {}
        if previous.get("source") == SOURCE_ANNOTATION and previous.get("brief_sha256") in (None, brief_sha):
            outcome = "kept the imported annotation"
        elif previous.get("source") == SOURCE_PARSER and previous.get("brief_sha256") == brief_sha:
            outcome = "brief unchanged"
        else:
            outcome = self._parse(campaign, requirements, brand, brief, brief_sha, actor_user_id)
        try:
            refresh_vector(requirements, self._encoder)
        except Exception:  # noqa: BLE001 - a missing model never fails the save
            log.warning("requirement vector not refreshed for campaign %s", campaign.id,
                        exc_info=True)
            return outcome + "; vector not refreshed"
        return outcome

    def _parse(self, campaign: Any, requirements: CampaignRequirement, brand: Any, brief: str,
               brief_sha: str, actor_user_id: UUID | None) -> str:
        from app.services.ai_data_router import DataRouter

        if len(brief) < 20:
            return "no brief"
        started = time.perf_counter()
        router = self._router or DataRouter(self._db)
        route = router.route(Subjects.of(brands=[brand.id], campaigns=[campaign.id]))
        names = Placeholders.build(brands=[getattr(brand, "brand_name", None)],
                                   people=[getattr(brand, "contact_name", None)])
        context = {
            "objective": str(campaign.objective or ""),
            "platforms": ", ".join(requirements.platforms or []),
            "deliverables": ", ".join(requirements.content_types or []),
            "deal_type": str(requirements.collaboration_model or ""),
            "required_languages": ", ".join(requirements.languages or []),
            "declared_categories": ", ".join(declared_categories(requirements)),
        }
        run = parse_campaign_content(brief, context=context, vocabulary=vocabulary(),
                                     route=route, placeholders=names, model=self._model)
        dropped: list[str] = []
        if run.output is not None:
            fields, confidence, dropped = check_values(from_draft(run.output),
                                                       requirements.languages or [])
        run_id = log_chain(self._db, workflow=WORKFLOW, actor_user_id=actor_user_id,
                           subject_type="campaign", subject_id=campaign.id,
                           prompt_version=PROMPT_VERSION, run=run, fallback_reason=run.failure,
                           violations=sorted(set(dropped)),
                           latency_ms=round((time.perf_counter() - started) * 1000), route=route)
        if run.output is None:
            return f"parser not available ({run.failure})"
        store(requirements, fields, confidence, source=SOURCE_PARSER, brief_sha256=brief_sha,
              run_id=str(run_id) if run_id else None)
        return "derived"
