"""Loads what the pair engine reads and scores pairs in either direction.

The engine itself is pure (app/services/pair_engine.py). This service gathers the facts with a
fixed number of queries and scores:

- ``score_campaign``: one campaign against the discoverable creators (Discover);
- ``score_creator``: one creator against live campaigns (Opportunities).

A pair gets the same scores in both directions: the same facts, the same ``today`` and the same
pool. The pool for reach and engagement percentiles is every discoverable creator's best account
on the campaign's platforms, so it does not depend on which direction (or which creators) is being
scored. It writes nothing: storing a set is DiscoveryService's job.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.matching.config import MatchingConfig
from app.core.profiling import span, stage_clock
from app.repositories.content_intelligence_repo import CONTENT_TASKS, ContentIntelligenceRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.schemas.matching import PairResult
from app.services import creator_table
from app.services import eligibility_v4 as rules
from app.services.content_signals import usable_for_matching
from app.services.matching_config import active_matching_config
from app.services.pair_engine import (
    MODELS_NOT_ACTIVE,
    ClusterSignal,
    ContentSignals,
    PairEngine,
    PairInput,
    PoolStats,
    ScoringFacts,
    Vector,
    wanted_intents,
)


@dataclass(frozen=True)
class ScoredSet:
    campaign: rules.CampaignFacts
    run: rules.EligibilityRun
    pool: PoolStats
    run_id: str
    results: list[PairResult]  # scored pairs in rank order, then the excluded ones
    # T5_EVIDENCE_LAZY: results are LightResults; full(result) makes the full PairResult of a
    # pair (components and evidence) with the same inputs, for the pairs that are stored.
    full_of: Any = None

    @property
    def ranked(self) -> list[PairResult]:
        return [r for r in self.results if r.scored]

    @property
    def lazy(self) -> bool:
        return self.full_of is not None

    def full(self, result: Any) -> PairResult:
        return result if self.full_of is None else self.full_of(result.creator_id)


@dataclass(frozen=True)
class RunInputs:
    """T5_INPUTS_ONCE: what campaign_inputs reads that does not depend on the campaign, for
    every discoverable creator of one generate-all run: her vector of the search encoder, her
    content signals (or why there are none), and the pool per campaign platform list."""

    vectors: dict[UUID, Vector | None]
    content: dict[UUID, tuple]
    pools: dict[tuple, PoolStats]


@dataclass(frozen=True)
class RunState:
    """T5_WORKERS (M2): what one generate-all run shares with each worker process once (the
    broadcast): the matching config, the creator facts cache (T5_FACTS_ONCE), the creator table
    (T5_RULES_VEC, else None) and the run inputs (T5_INPUTS_ONCE). Picklable."""

    config: MatchingConfig
    facts: rules.CreatorFactsCache
    table: creator_table.CreatorTable | None
    inputs: RunInputs


@dataclass(frozen=True)
class CampaignBundle:
    """T5_WORKERS prefetch (M2): one campaign's database reads, made by the main process and
    sent with the task, so a worker scores the campaign without a database: the campaign facts,
    its creators' deals and competitor posts, and the campaign's search vector."""

    campaign: rules.CampaignFacts
    parts: rules.CampaignParts
    campaign_vector: Vector | None


@dataclass(frozen=True)
class CampaignInputs:
    """One campaign's loaded facts: what score_campaign scores, reusable under other configs."""

    campaign: rules.CampaignFacts
    run: rules.EligibilityRun
    pool: PoolStats
    inputs: dict[UUID, PairInput]  # creator -> the engine's input, in the loaded order


@dataclass(frozen=True)
class CreatorSet:
    """One creator against several campaigns (Opportunities)."""

    creator_id: UUID
    runs: dict[UUID, rules.EligibilityRun]  # campaign -> eligibility of this one pair
    run_id: str
    results: list[PairResult]  # scored pairs in rank order, then the excluded ones

    @property
    def ranked(self) -> list[PairResult]:
        return [r for r in self.results if r.scored]


def rank_key(result: PairResult) -> tuple:
    """Sr first; evidence coverage breaks a tie (design §6.4); the ids make it stable."""
    coverage = result.components.coverage
    return (-(result.reciprocal_score or 0.0),
            -((coverage.brand + coverage.creator) if coverage else 0.0),
            str(result.creator_id), str(result.campaign_id))


def relax(run: rules.EligibilityRun, code: str | Collection[str]) -> rules.EligibilityRun:
    """The run as it would be if rule ``code`` did not exclude: a pair whose only FAILs are that
    rule becomes REVIEW. In memory only, for the recovery suggestion (E03); never stored.
    Several codes (Topic 8 E8) relax each pair whose only FAIL is one of them, which for that
    pair is the same as relaxing its own rule alone."""
    codes = {code} if isinstance(code, str) else set(code)
    pairs = {}
    for creator_id, result in run.pairs.items():
        fails = {o.code for o in result.outcomes if o.outcome == rules.Outcome.FAIL}
        if result.status != rules.PairStatus.EXCLUDED or len(fails) != 1 or not fails <= codes:
            pairs[creator_id] = result
            continue
        outcomes = tuple(replace(o, outcome=rules.Outcome.REVIEW) if o.code in fails else o
                         for o in result.outcomes)
        pairs[creator_id] = replace(result, outcomes=outcomes, status=rules.PairStatus.REVIEW)
    return replace(run, pairs=pairs)


class ScoringTimeout(Exception):
    """A run went past its deadline; nothing was written."""


class PairScoringService:
    def __init__(self, db: Session, config: MatchingConfig | None = None) -> None:
        self._db = db
        self._config = config or active_matching_config(db)  # else scoring-v1
        self._eligibility = rules.EligibilityV4Service(db)
        self._matches = MatchRepository(db)
        self._creators = CreatorRepository(db)
        self._content = ContentIntelligenceRepository(db)
        self._engine = PairEngine()
        self._pool_accounts: dict[UUID, list[rules.Account]] | None = None
        self._run_inputs: RunInputs | None = None
        self._run_inputs_enabled = False
        self._bundle: CampaignBundle | None = None

    @property
    def config(self) -> MatchingConfig:
        return self._config

    # ---- T5_WORKERS (M2): the run's shared state and prefetched campaigns --------------------

    def run_state(self) -> RunState:
        """Build the run caches now (facts, table, inputs) and return them as one picklable
        broadcast. generate-all only, with T5_FACTS_ONCE and T5_INPUTS_ONCE enabled."""
        cache = self._eligibility.prime_run_cache()
        creators = rules.facts_from_parts(cache, rules.CampaignParts({}, {}))
        table = self._creator_table(creators) if settings.t5_rules_vec else None
        return RunState(self._config, cache, table, self._inputs_for_run(creators))

    def adopt_run_state(self, state: RunState) -> None:
        """A worker takes the main process's broadcast as its own run caches (same values, so
        the same results as the serial run); nothing is read from the database for them."""
        self._config = state.config
        self._eligibility.adopt_run_cache(state.facts)
        self._run_inputs_enabled, self._run_inputs = True, state.inputs
        if state.table is not None:
            self._table, self._table_cache = state.table, state.facts

    def prefetch(self, campaign_id: UUID, *, today: date | None = None) -> CampaignBundle:
        """The database reads of one campaign for a worker without a database (raises
        EligibilityV4Error, as score_campaign would, for an unconfirmed brief)."""
        campaign = self._eligibility.campaign_facts([campaign_id], today=today)[campaign_id]
        parts = self._eligibility.campaign_parts(self._eligibility.prime_run_cache(),
                                                 [campaign])
        row = self._matches.campaign_representations([campaign_id]).get(campaign_id)
        return CampaignBundle(campaign, parts, self._vector(row, "embedding"))

    def use_bundle(self, bundle: CampaignBundle | None) -> None:
        """The next score_campaign of bundle's campaign reads it instead of the database."""
        self._bundle = bundle

    def _bundle_for(self, campaign_id: UUID,
                    creator_ids: Sequence[UUID] | None) -> CampaignBundle | None:
        b = self._bundle
        if b is None or creator_ids is not None or b.campaign.campaign_id != campaign_id:
            return None
        return b

    def use_run_inputs_cache(self) -> None:
        """generate-all only (T5_INPUTS_ONCE): creator vectors, content signals and pools are
        built once per run (they do not depend on the campaign); never for a request."""
        self._run_inputs_enabled = True
        self._run_inputs = None

    def _inputs_for_run(self, creators: Sequence[rules.CreatorFacts]) -> RunInputs:
        """Every discoverable creator's vector and content signals, once per run: one query
        for the vectors and one for the clusters instead of one per campaign."""
        if self._run_inputs is None:
            rows = self._matches.creator_representations([c.creator_id for c in creators])
            self._run_inputs = RunInputs(
                vectors={i: self._vector(row, "overall_embedding") for i, row in rows.items()},
                content=self._content_for(creators), pools={})
        return self._run_inputs

    def _creator_table(self, creators: Sequence[rules.CreatorFacts]
                       ) -> creator_table.CreatorTable | None:
        """The creator table (T5_RULES_VEC): built once per run from the run's facts cache, or,
        for a request (no run cache), from that request's own facts for this call only (never
        kept, so nothing is shared across requests)."""
        cache = self._eligibility.run_cache
        if cache is None:
            return creator_table.build(SimpleNamespace(creators=tuple(creators)))
        if getattr(self, "_table", None) is None or self._table_cache is not cache:
            self._table, self._table_cache = creator_table.build(cache), cache
        return self._table

    def use_run_facts_cache(self) -> None:
        """generate-all only (T5_FACTS_ONCE): see EligibilityV4Service.enable_run_cache."""
        self._eligibility.enable_run_cache()

    @property
    def run_facts_cache(self) -> rules.CreatorFactsCache | None:
        return self._eligibility.run_cache

    # ---- the shared pool --------------------------------------------------------------------

    def _discoverable_accounts(self) -> dict[UUID, list[rules.Account]]:
        """Every discoverable creator's accounts (loaded once per service)."""
        if self._pool_accounts is None:
            ids = [p.id for p in self._creators.list_discoverable()]
            rows = self._matches.accounts_for(ids, now=datetime.now(UTC))
            self._pool_accounts = {i: [rules.account_fact(a) for a in rows.get(i, [])]
                                   for i in ids}
        return self._pool_accounts

    def pool_for(self, platforms: Sequence[str],
                 creators: Sequence[rules.CreatorFacts] | None = None) -> PoolStats:
        """Reach and engagement percentiles over every discoverable creator on the platforms.
        ``creators`` may pass the already loaded facts of all discoverable creators."""
        if creators is not None:
            return PoolStats.build(creators, platforms)
        return PoolStats.from_accounts(self._discoverable_accounts().values(), platforms)

    # ---- inputs -----------------------------------------------------------------------------

    def _content_for(self, creators: Sequence[rules.CreatorFacts]) -> dict:
        """creator -> (ContentSignals or None, reason): signals only with all models active."""
        active = self._content.active_models()
        all_active = set(active) == set(CONTENT_TASKS)
        active_ids = {str(m.id) for m in active.values()}
        clusters = (self._matches.current_clusters_for([c.creator_id for c in creators])
                    if all_active else {})
        out = {}
        for creator in creators:
            content, reason = None, MODELS_NOT_ACTIVE
            if all_active:
                summary = creator.content_summary
                if usable_for_matching(summary, active_ids):
                    removed = set(summary.get("removed_categories") or [])
                    content = ContentSignals(
                        category_shares=dict(summary.get("category_shares") or {}),
                        sponsored_share=summary.get("sponsored_share"),
                        clusters=[
                            ClusterSignal(
                                label=c.label, share=float(c.share),
                                vector=Vector(list(c.embedding), c.encoder_revision or "",
                                              id=c.id),
                                category_id=c.category_id, engagement=c.engagement,
                                exemplar_item_ids=tuple(c.exemplar_item_ids or ()), id=c.id)
                            for c in clusters.get(creator.creator_id, [])
                            # a category the creator removed is not matched on
                            if c.category_id not in removed
                        ],
                        model_ids=sorted(active_ids),
                        intent_shares=summary.get("intent_shares"),
                        intent_posts=int(summary.get("intent_posts") or 0),
                    )
                else:
                    reason = "no content summary from the active models"
            out[creator.creator_id] = (content, reason)
        return out

    @staticmethod
    def _vector(row, field: str) -> Vector | None:
        if row is None:
            return None
        return Vector(list(getattr(row, field)), row.encoder_revision,
                      row.representation_version, row.id)

    def _scoring(self, creator: rules.CreatorFacts, campaign: rules.CampaignFacts,
                 creator_row, campaign_row, content) -> ScoringFacts:
        return ScoringFacts(
            creator_vector=self._vector(creator_row, "overall_embedding"),
            campaign_vector=self._vector(campaign_row, "embedding"),
            creator_categories=creator.categories,
            accepted_categories=creator.accepted_categories,
            preferred_categories=campaign.preferred_categories,
            content=content[0], content_reason=content[1],
        )

    # ---- one campaign -> creators -----------------------------------------------------------

    def campaign_inputs(self, campaign_id: UUID, *, creator_ids: Sequence[UUID] | None = None,
                        today: date | None = None,
                        relax_rule: str | Collection[str] | None = None,
                        require_confirmed: bool = True) -> CampaignInputs:
        """Everything the engine reads for one campaign and the discoverable creators (or
        ``creator_ids``): the rules' run, the shared pool and one PairInput per creator. The
        evaluation harness scores the same inputs under several configurations; it reads the
        labelled campaigns as stored (``require_confirmed=False``), matching never does."""
        bundle = self._bundle_for(campaign_id, creator_ids)
        with span("match.load_facts"):
            if bundle is not None:  # T5_WORKERS prefetch: the main process read the database
                campaign = bundle.campaign
                creators = rules.facts_from_parts(self._eligibility.run_cache, bundle.parts)
            else:
                campaign = self._eligibility.campaign_facts(
                    [campaign_id], today=today, require_confirmed=require_confirmed)[campaign_id]
                creators = self._eligibility.creator_facts([campaign], creator_ids=creator_ids)
        with span("match.rules"):
            table = (self._creator_table(creators) if settings.t5_rules_vec
                     and creator_ids is None else None)
            if table is not None:  # T5_RULES_VEC: seven rules decided over the run's arrays
                run = creator_table.evaluate_all(table, creators, campaign,
                                                 self._config.eligibility,
                                                 self._config.files["eligibility"].sha256)
            else:
                run = rules.evaluate_all(creators, campaign, self._config.eligibility,
                                         self._config.files["eligibility"].sha256)
            if relax_rule:
                run = relax(run, relax_rule)
        with span("match.features"):
            if self._run_inputs_enabled and creator_ids is None:  # T5_INPUTS_ONCE
                return CampaignInputs(campaign, run, *self._inputs_from_run(campaign, creators,
                                                                            run, bundle))
            pool = self.pool_for(campaign.platforms, creators if creator_ids is None else None)
            scorable = [c for c in creators if c.creator_id in run.scorable]
            creator_rows = self._matches.creator_representations([c.creator_id for c in scorable])
            campaign_row = self._matches.campaign_representations([campaign_id]).get(campaign_id)
            content = self._content_for(scorable)
            inputs = {
                creator.creator_id: PairInput(
                    rules.PairFacts(creator, campaign),
                    self._scoring(creator, campaign, creator_rows.get(creator.creator_id),
                                  campaign_row,
                                  content.get(creator.creator_id, (None, MODELS_NOT_ACTIVE))))
                for creator in creators
            }
        return CampaignInputs(campaign, run, pool, inputs)

    def _inputs_from_run(self, campaign: rules.CampaignFacts,
                         creators: Sequence[rules.CreatorFacts],
                         run: rules.EligibilityRun,
                         bundle: CampaignBundle | None = None) -> tuple[PoolStats, dict]:
        """The same pool and PairInputs as the per-campaign path, from the run's inputs: a
        scorable creator gets her vector and content signals, an excluded one none (as before)."""
        cached = self._inputs_for_run(creators)
        key = tuple(campaign.platforms)
        if key not in cached.pools:
            cached.pools[key] = self.pool_for(campaign.platforms, creators)
        if bundle is not None:
            campaign_vector = bundle.campaign_vector
        else:
            campaign_row = self._matches.campaign_representations(
                [campaign.campaign_id]).get(campaign.campaign_id)
            campaign_vector = self._vector(campaign_row, "embedding")
        none = (None, MODELS_NOT_ACTIVE)
        inputs = {}
        for creator in creators:
            scorable = creator.creator_id in run.scorable
            content = cached.content.get(creator.creator_id, none) if scorable else none
            inputs[creator.creator_id] = PairInput(
                rules.PairFacts(creator, campaign),
                ScoringFacts(
                    creator_vector=cached.vectors.get(creator.creator_id) if scorable else None,
                    campaign_vector=campaign_vector,
                    creator_categories=creator.categories,
                    accepted_categories=creator.accepted_categories,
                    preferred_categories=campaign.preferred_categories,
                    content=content[0], content_reason=content[1]))
        return cached.pools[key], inputs

    def eligibility_run(self, campaign_id: UUID, *, creator_ids: Sequence[UUID] | None = None,
                        today: date | None = None) -> rules.EligibilityRun:
        """The rules alone for one campaign (no scoring): who is excluded or needs review, and
        why. The same facts and config score_campaign evaluates, so the same decisions."""
        campaign = self._eligibility.campaign_facts([campaign_id], today=today)[campaign_id]
        creators = self._eligibility.creator_facts([campaign], creator_ids=creator_ids)
        return rules.evaluate_all(creators, campaign, self._config.eligibility,
                                  self._config.files["eligibility"].sha256)

    def creator_eligibility(self, creator_id: UUID, campaign_ids: Sequence[UUID], *,
                            today: date | None = None) -> dict[UUID, rules.EligibilityRun]:
        """The rules alone for one creator against these campaigns (as score_creator runs them)."""
        facts = self._eligibility.campaign_facts(list(campaign_ids), today=today)
        campaigns = [facts[i] for i in campaign_ids if i in facts]
        creators = self._eligibility.creator_facts(campaigns, creator_ids=[creator_id])
        if not creators:
            return {}
        return {c.campaign_id: rules.evaluate_all(creators, c, self._config.eligibility,
                                                  self._config.files["eligibility"].sha256)
                for c in campaigns}

    def score_campaign(self, campaign_id: UUID, *, creator_ids: Sequence[UUID] | None = None,
                       today: date | None = None, run_id: str | None = None,
                       relax_rule: str | Collection[str] | None = None,
                       deadline: float | None = None, lazy: bool = False) -> ScoredSet:
        """Score the discoverable creators (or ``creator_ids``). ``relax_rule`` scores the pairs
        that only that rule excludes as if it did not (in memory; the recovery suggestion).
        ``lazy`` (generate-all with T5_EVIDENCE_LAZY on): LightResults for every pair, and the
        full result only on request (ScoredSet.full) for the pairs that are stored."""
        lazy = lazy and settings.t5_evidence_lazy
        loaded = self.campaign_inputs(campaign_id, creator_ids=creator_ids, today=today,
                                      relax_rule=relax_rule)
        campaign, run, pool = loaded.campaign, loaded.run, loaded.pool
        run_id = run_id or str(uuid4())
        results = []
        with span("match.score") as sp, stage_clock(sp) as clock:
            # T5_BRIEF_ONCE: the brief is the same for every creator, so its intents are read
            # once here instead of once per pair (generate-all and the confirm request both
            # come through this method). The engine copies them for each pair.
            wanted = (wanted_intents(campaign.objective, campaign.brief,
                                     self._config.scoring.intent)
                      if settings.t5_brief_once else None)
            for i, (creator_id, pair_input) in enumerate(loaded.inputs.items()):
                if deadline is not None and i % 100 == 0 and time.monotonic() > deadline:
                    raise ScoringTimeout(
                        f"scoring stopped after {i} of {len(loaded.inputs)} creators")
                results.append(self._engine.score(pair_input, self._config, pool, run_id=run_id,
                                                  eligibility=run.pairs[creator_id],
                                                  clock=clock, wanted=wanted, light=lazy))
            scored = sorted((r for r in results if r.scored), key=rank_key)

        def full_of(creator_id: UUID) -> PairResult:
            return self._engine.score(loaded.inputs[creator_id], self._config, pool,
                                      run_id=run_id, eligibility=run.pairs[creator_id],
                                      wanted=wanted)

        return ScoredSet(campaign, run, pool, run_id,
                         scored + [r for r in results if not r.scored],
                         full_of=full_of if lazy else None)

    # ---- one creator -> campaigns -----------------------------------------------------------

    def score_creator(self, creator_id: UUID, campaign_ids: Sequence[UUID], *,
                      today: date | None = None, run_id: str | None = None) -> CreatorSet:
        """Score one creator against the given campaigns (each with confirmed requirements). Each
        campaign's pool is the same one score_campaign uses, so a pair scores the same both ways."""
        with span("match.load_facts"):
            facts = self._eligibility.campaign_facts(list(campaign_ids), today=today)
            campaigns = [facts[i] for i in campaign_ids if i in facts]
            creators = self._eligibility.creator_facts(campaigns, creator_ids=[creator_id])
        run_id = run_id or str(uuid4())
        if not creators or not campaigns:
            return CreatorSet(creator_id, {}, run_id, [])
        creator = creators[0]
        with span("match.features"):
            creator_row = self._matches.creator_representations([creator_id]).get(creator_id)
            campaign_rows = self._matches.campaign_representations(
                [c.campaign_id for c in campaigns])
            content = self._content_for([creator])[creator_id]
        pools: dict[tuple[str, ...], PoolStats] = {}
        runs, results = {}, []
        # One creator: the rules, pool and score of each campaign run together in this loop.
        with span("match.score", includes="rules,pool"):
            for campaign in campaigns:
                run = rules.evaluate_all([creator], campaign, self._config.eligibility,
                                         self._config.files["eligibility"].sha256)
                runs[campaign.campaign_id] = run
                key = tuple(sorted(campaign.platforms))
                if key not in pools:
                    pools[key] = self.pool_for(campaign.platforms)
                results.append(self._engine.score(
                    PairInput(rules.PairFacts(creator, campaign),
                              self._scoring(creator, campaign, creator_row,
                                            campaign_rows.get(campaign.campaign_id), content)),
                    self._config, pools[key], run_id=run_id, eligibility=run.pairs[creator_id]))
            scored = sorted((r for r in results if r.scored), key=rank_key)
        return CreatorSet(creator_id, runs, run_id, scored + [r for r in results if not r.scored])
