"""Feed a generation's content and the search vectors into loaded campaign inputs, without production edits.

`PairScoringService.campaign_inputs` gives frozen `CampaignInputs` (facts as stored; locally no
content model is active and no representation is stored). This module swaps, with
`dataclasses.replace` only:

* the creator and campaign vectors (from a search-vector index, M34), and
* for content on: each creator's `ContentSignals` (built as `PairScoringService._content_for`
  builds them, via `creator_content.content_signals`), her `language_shares` and `content_summary`
  in `CreatorFacts`, and R4's reading of the shares by mode (M36: `off` = as with content off,
  `production` = `content_models_active=True` with the shares as stored, `mapped` = shares re-keyed
  to ISO codes by an approved map); eligibility-v4 is then re-run on the changed facts. The
  content-off run is never reused when content is on.

Content off without vectors returns the inputs unchanged: today's behaviour exactly.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

NO_SUMMARY_REASON = "no content summary from the generation"


@dataclass(frozen=True)
class CreatorContentInput:
    """One creator's summary and cluster rows for a generation, with the model ids they came from."""

    summary: Mapping[str, Any]
    clusters: Sequence[Any]


@dataclass(frozen=True)
class VectorIndex:
    """Search vectors by (kind, key): {(kind, key): (values, representation_version)} and their encoder revision."""

    vectors: Mapping[tuple[str, str], tuple[Any, str]]
    encoder_revision: str

    def get(self, kind: str, key: str) -> Any:
        """The production `Vector` for (kind, key), or None."""
        from app.services.pair_engine import Vector

        found = self.vectors.get((kind, key))
        if found is None:
            return None
        values, version = found
        return Vector([float(v) for v in values], self.encoder_revision, version)


def content_for(entry: CreatorContentInput | None) -> tuple[Any, str]:
    """(ContentSignals, reason) for one creator: as `_content_for` builds them from her summary and clusters."""
    from app.ml.training.matching_experiment.content_rebuild.creator_content import content_signals

    if entry is None or not entry.summary:
        return None, NO_SUMMARY_REASON
    model_ids = [str(v) for v in (entry.summary.get("model_versions") or {}).values() if v]
    return content_signals(entry.summary, entry.clusters, model_ids), "content generation (experiment)"


def with_vectors(loaded: Any, vectors: VectorIndex, creator_key: Mapping[UUID, str]) -> Any:
    """The inputs with the creator and campaign vectors taken from the index (None where absent)."""
    campaign_vector = vectors.get("campaign", str(loaded.campaign.campaign_id))
    inputs = {cid: replace(pi, scoring=replace(pi.scoring, campaign_vector=campaign_vector,
                                                creator_vector=vectors.get("creator", creator_key[cid])))
              for cid, pi in loaded.inputs.items()}
    return replace(loaded, inputs=inputs)


R4_MODES = ("off", "production", "mapped")


class LanguageMapError(ValueError):
    """The mapped R4 mode was asked for without an approved language map."""


def mapped_shares(shares: Mapping[str, float], language_map: Sequence[tuple[str, Sequence[str]]]) -> dict[str, float]:
    """Language-group shares re-keyed to ISO codes: each code gets the sum of its groups' shares."""
    return {code: float(sum(shares.get(g, 0.0) for g in groups)) for code, groups in language_map}


def check_r4_mode(mode: str, language_map: Sequence[tuple[str, Sequence[str]]]) -> None:
    """Refuse an unknown R4 mode, or the mapped mode without an approved map (M36)."""
    if mode not in R4_MODES:
        raise ValueError(f"unknown R4 mode {mode!r}")
    if mode == "mapped" and not language_map:
        raise LanguageMapError("the mapped R4 mode needs an approved language map (M36)")


def r4_shares(summary: Mapping[str, Any] | None, mode: str,
              language_map: Sequence[tuple[str, Sequence[str]]]) -> dict[str, float] | None:
    """The creator's language_shares as R4 will see them in this mode (M36)."""
    shares = dict(summary["language_shares"]) if summary else None
    if mode == "mapped" and shares is not None:
        return mapped_shares(shares, language_map)
    return shares


def with_content(loaded: Any, content: Mapping[UUID, CreatorContentInput], eligibility_config: Any,
                 eligibility_sha256: str, *, r4_mode: str = "off",
                 language_map: Sequence[tuple[str, Sequence[str]]] = ()) -> Any:
    """Content on: swap content signals and language facts, set R4's reading of language shares by mode
    (M36), and re-run eligibility (never reusing the content-off run)."""
    from app.services import eligibility_v4 as rules

    check_r4_mode(r4_mode, language_map)
    campaign = replace(loaded.campaign, content_models_active=r4_mode != "off")
    inputs = {}
    for cid, pi in loaded.inputs.items():
        entry = content.get(cid)
        summary = dict(entry.summary) if entry is not None and entry.summary else None
        creator = replace(pi.pair.creator, content_summary=summary,
                          language_shares=r4_shares(summary, r4_mode, language_map))
        signals, reason = content_for(entry)
        inputs[cid] = replace(pi, pair=rules.PairFacts(creator, campaign),
                              scoring=replace(pi.scoring, content=signals, content_reason=reason))
    run = rules.evaluate_all([pi.pair.creator for pi in inputs.values()], campaign, eligibility_config,
                             eligibility_sha256)
    return replace(loaded, campaign=campaign, run=run, inputs=inputs)


def prepare(loaded: Any, *, content: Mapping[UUID, CreatorContentInput] | None, vectors: VectorIndex | None,
            creator_key: Mapping[UUID, str], config: Any, r4_mode: str = "off",
            language_map: Sequence[tuple[str, Sequence[str]]] = ()) -> Any:
    """The inputs for one mode: content off (content=None) or on, with or without swapped vectors."""
    out = loaded if vectors is None else with_vectors(loaded, vectors, creator_key)
    if content is not None:
        out = with_content(out, content, config.eligibility, config.files["eligibility"].sha256,
                           r4_mode=r4_mode, language_map=language_map)
    return out


def score(loaded: Any, config: Any, creator_ids: Sequence[UUID] | None = None) -> dict[UUID, Any]:
    """PairEngine results for the creators (all loaded ones by default), with the inputs' eligibility run."""
    from app.services.pair_engine import PairEngine

    engine = PairEngine()
    ids = list(loaded.inputs) if creator_ids is None else list(creator_ids)
    return {cid: engine.score(loaded.inputs[cid], config, loaded.pool, eligibility=loaded.run.pairs[cid])
            for cid in ids}
