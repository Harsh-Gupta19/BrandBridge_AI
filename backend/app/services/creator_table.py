"""T5_RULES_VEC: the discoverable creators as a structure of arrays, once per generate-all run,
and array decisions for seven eligibility rules (R1 geography, R2 platform, R3 content type,
R7 availability, R8 followers, R10 deal model, R13 workload).

Every pair still gets the same RuleOutcome as eligibility_v4 (reason, threshold snapshot,
confidence, evidence), built with the same text; only how the outcome is decided changes: the
per-creator work (places, platform counts, best accounts, rate keys, blocked days) is done once
per run, and each campaign's decision is a few NumPy operations over all creators. The other six
rules (R4, R5, R6, R9, R11, R12) call the eligibility_v4 functions per pair, unchanged. The table
is one self-contained, picklable object (NumPy arrays, tuples of the frozen fact types, no
session), so a process pool can receive it once per worker (M2).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import numpy as np

from app.core.matching.config import EligibilityConfig
from app.services import eligibility_v4 as v4
from app.services import places
from app.services.stretch_policy import (
    FOLLOWER_POLICY_VERSION,
    count,
    follower_fit,
    follower_floor,
    pct_under,
)

Outcome, PairStatus, Evidence = v4.Outcome, v4.PairStatus, v4.Evidence
_out, _upper = v4._out, v4._upper
DAY0 = date(1970, 1, 1)


@dataclass(frozen=True)
class CreatorTable:
    """One row per discoverable creator, in the CreatorFactsCache order."""

    ids: tuple[UUID, ...]
    # R1: the creator's place (country, canonical city, state) and the label in messages
    country: tuple[str | None, ...]
    state: tuple[str | None, ...]
    city: tuple[str, ...]
    where: tuple[str, ...]
    travel: np.ndarray  # bool
    # R2 / R8: per platform (column) counts and the best account by (followers, platform)
    platforms: tuple[str, ...]
    rate_count: np.ndarray  # int32 [n, P]
    account_count: np.ndarray  # int32 [n, P]
    verified_count: np.ndarray  # int32 [n, P]
    best_followers: np.ndarray  # int64 [n, P], -1 when no count
    # R3: rate keys (platform, content type) with an active rate
    rate_keys: tuple[tuple[str, str], ...]
    has_key: np.ndarray  # bool [n, K]
    # R7: blocked days as integer day intervals (ragged, in each creator's block order)
    block_start: np.ndarray  # int64 day number
    block_end: np.ndarray
    block_status: tuple[str, ...]  # upper-case status
    block_offsets: np.ndarray  # int64 [n + 1]
    # R10
    models: tuple[tuple[str, ...], ...]  # _upper(preferred_models) per creator, as stored
    # the frozen facts (evidence objects come from here)
    creators: tuple[v4.CachedCreator, ...]
    build_s: float = 0.0

    @property
    def size(self) -> int:
        return len(self.ids)


def _day(value: date) -> int:
    return (value - DAY0).days


def build(cache: v4.CreatorFactsCache, vectors: Any = None) -> CreatorTable:
    """The table from the run's CreatorFactsCache (same creators, same order)."""
    import time

    t0 = time.perf_counter()
    creators = cache.creators
    n = len(creators)
    platforms = sorted({r.platform.upper() for c in creators for r in c.rates}
                       | {a.platform.upper() for c in creators for a in c.accounts})
    col = {p: i for i, p in enumerate(platforms)}
    keys = sorted({(r.platform.upper(), r.content_type.upper()) for c in creators
                   for r in c.rates})
    kcol = {k: i for i, k in enumerate(keys)}
    rate_count = np.zeros((n, len(platforms)), dtype=np.int32)
    account_count = np.zeros_like(rate_count)
    verified_count = np.zeros_like(rate_count)
    best = np.full((n, len(platforms)), -1, dtype=np.int64)
    has_key = np.zeros((n, len(keys)), dtype=bool)
    country, state, city, where, travel, models = [], [], [], [], [], []
    starts, ends, statuses, offsets = [], [], [], [0]
    for i, c in enumerate(creators):
        here = places.creator_place(c.country_code, c.city)
        label = places.city_label(c.city)
        country.append(here.country)
        state.append(here.state)
        city.append(here.city)
        where.append(f"{label} ({here.state})" if label and here.state else here.state or label
                     or here.country or "unknown")
        travel.append(bool(c.travel_willingness))
        for r in c.rates:
            rate_count[i, col[r.platform.upper()]] += 1
            has_key[i, kcol[(r.platform.upper(), r.content_type.upper())]] = True
        for a in c.accounts:
            j = col[a.platform.upper()]
            account_count[i, j] += 1
            verified_count[i, j] += int(bool(a.verified))
            if a.followers is not None and a.followers > best[i, j]:
                best[i, j] = a.followers
        for b in c.availability:
            starts.append(_day(b.start_date))
            ends.append(_day(b.end_date))
            statuses.append(b.status.upper())
        offsets.append(len(starts))
        models.append(tuple(_upper(c.preferred_models)))
    return CreatorTable(
        ids=tuple(c.creator_id for c in creators), country=tuple(country), state=tuple(state),
        city=tuple(city), where=tuple(where), travel=np.array(travel, dtype=bool),
        platforms=tuple(platforms), rate_count=rate_count, account_count=account_count,
        verified_count=verified_count, best_followers=best, rate_keys=tuple(keys),
        has_key=has_key, block_start=np.array(starts, dtype=np.int64),
        block_end=np.array(ends, dtype=np.int64), block_status=tuple(statuses),
        block_offsets=np.array(offsets, dtype=np.int64), models=tuple(models),
        creators=creators, build_s=time.perf_counter() - t0)


# ---- the seven array rules ------------------------------------------------------------------


def _columns(table: CreatorTable, wanted: set[str]) -> list[int]:
    return [i for i, p in enumerate(table.platforms) if p in wanted]


def r1_geography(table: CreatorTable, facts: list[v4.CreatorFacts], campaign: v4.CampaignFacts,
                 cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    confidence = cfg.settings.get("review_confidence") or {}
    texts = cfg.settings.get("info_text") or {}
    n = table.size
    if not campaign.geographies:
        return [_out(code, Outcome.SKIPPED, "No geography required")] * n
    wanted = places.wanted_regions(campaign.geographies)
    if not wanted.countries and not wanted.states:
        return [_out(code, Outcome.SKIPPED,
                     "The campaign's places can't be placed on the map")] * n
    label = ", ".join(campaign.geographies[:6])
    presence = v4.needs_presence(campaign, cfg)
    city_level = cfg.settings.get("city_level")
    named = [places.resolve(g) for g in campaign.geographies if g and g.strip()]
    whole_state = {p.code for p in named if p.kind == "STATE"}
    unknown_text = texts.get("unknown_location", "Creator's location is not known")
    outside_text = texts.get("outside_target_area", "Creator based outside the target area")
    countries = wanted.countries | wanted.state_countries
    out = []
    for i in range(n):
        snapshot = (f"creator in {table.where[i]}; campaign wants {label}"
                    + ("; physical presence needed" if presence else ""))
        here_country, here_state = table.country[i], table.state[i]

        def unknown(snapshot=snapshot):
            if presence:
                return _out(code, Outcome.REVIEW, unknown_text, snapshot,
                            confidence.get("unknown", 0.5))
            return _out(code, Outcome.PASS, "Location not needed for this campaign", snapshot,
                        evidence=[Evidence("INFO", unknown_text, value_text=snapshot,
                                           source="creator")])

        def elsewhere(i=i, snapshot=snapshot):
            if not presence:
                return _out(code, Outcome.PASS, "Based outside the target area (information only)",
                            snapshot, evidence=[Evidence("INFO", outside_text, value_text=snapshot,
                                                         source="creator")])
            if table.travel[i]:
                return _out(code, Outcome.REVIEW, "Would have to travel to the campaign's place",
                            snapshot, confidence.get("willing_to_travel", 0.6))
            return _out(code, Outcome.FAIL, "Physical presence needed, based elsewhere", snapshot)

        if here_country is None:
            out.append(unknown())
            continue
        if here_country not in countries:
            out.append(_out(code, Outcome.FAIL, "Outside the campaign's countries", snapshot))
            continue
        in_country = here_country in wanted.countries
        in_state = here_state is not None and here_state in wanted.states
        if in_country or in_state:
            if city_level and not in_country:
                cities = {p.code for p in named
                          if p.kind == "CITY" and places.CITY_STATE.get(p.code) == here_state}
                if here_state not in whole_state and cities and table.city[i] not in cities:
                    out.append(elsewhere())
                    continue
            out.append(_out(code, Outcome.PASS, "In a target place", snapshot))
            continue
        out.append(unknown() if here_state is None else elsewhere())
    return out


def r2_platform(table: CreatorTable, facts, campaign, cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    wanted = set(_upper(campaign.platforms))
    n = table.size
    if not wanted:
        return [_out(code, Outcome.SKIPPED, "No platform required")] * n
    label = " / ".join(sorted(wanted))
    cols = _columns(table, wanted)
    rates_n = table.rate_count[:, cols].sum(axis=1) if cols else np.zeros(n, dtype=np.int64)
    accounts_n = table.account_count[:, cols].sum(axis=1) if cols else np.zeros(n, np.int64)
    verified_n = table.verified_count[:, cols].sum(axis=1) if cols else np.zeros(n, np.int64)
    require_verified = bool(cfg.settings.get("require_verified_account", False))
    counted_n = verified_n if require_verified else accounts_n
    texts = cfg.settings.get("review_detail") or {}
    out = []
    for i, c in enumerate(table.creators):
        accounts = [a for a in c.accounts if a.platform.upper() in wanted] if accounts_n[i] else []
        evidence = [
            Evidence("ACCOUNT", f"{a.platform.title()} account", "social_accounts", a.id,
                     value_text="verified" if a.verified else "not verified", source=a.source)
            for a in accounts
        ]
        if rates_n[i]:
            cheapest = min((r for r in c.rates if r.platform.upper() in wanted),
                           key=lambda r: r.amount)
            evidence.append(Evidence("PRICE", f"Active rate on {cheapest.platform.title()}",
                                     "rate_card_items", cheapest.id, value_numeric=cheapest.amount,
                                     source="creator"))
        snapshot = (f"wants {label}; active rates {rates_n[i]}; accounts {accounts_n[i]} "
                    f"({verified_n[i]} verified)")
        if rates_n[i] and counted_n[i]:
            out.append(_out(code, Outcome.PASS, "Rate and account on a required platform",
                            snapshot, evidence=evidence))
        elif rates_n[i]:
            reason = ("Numbers unverified" if require_verified and accounts_n[i]
                      else texts.get("rate_without_account", "No account to check reach"))
            out.append(_out(code, Outcome.REVIEW, reason.capitalize(), snapshot, 0.5, evidence))
        elif accounts_n[i]:
            reason = texts.get("account_without_rate", "Price unknown")
            if require_verified and not counted_n[i]:
                reason = f"{reason}, numbers unverified"
            out.append(_out(code, Outcome.REVIEW, reason.capitalize(), snapshot, 0.5, evidence))
        else:
            out.append(_out(code, Outcome.FAIL, "Not on the platform", snapshot))
    return out


def r3_content_type(table: CreatorTable, facts, campaign, cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    n = table.size
    required = list(dict.fromkeys(name for name, _ in v4.required_deliverables(campaign)))
    if not required:
        return [_out(code, Outcome.SKIPPED, "No content type required")] * n
    main = v4.main_deliverable(campaign)
    kcol = {k: i for i, k in enumerate(table.rate_keys)}
    have_m = np.zeros((n, len(required)), dtype=bool)
    for j, name in enumerate(required):
        k = v4.rate_key(name)
        if k in kcol:
            have_m[:, j] = table.has_key[:, kcol[k]]
    out = []
    for i, c in enumerate(table.creators):
        row = have_m[i]
        have = [name for j, name in enumerate(required) if row[j]]
        missing = [name for j, name in enumerate(required) if not row[j]]
        snapshot = (f"main {main}; needs {', '.join(required)}; active rate for "
                    f"{', '.join(have) or 'none'}"
                    + (f"; missing: {', '.join(missing)}" if missing else ""))
        if not have:
            out.append(_out(code, Outcome.FAIL, "Offers none of the required deliverables",
                            snapshot))
            continue
        offered = {(r.platform.upper(), r.content_type.upper()): r for r in c.rates}
        evidence = [
            Evidence("PRICE", f"Active rate for {name}", "rate_card_items",
                     offered[v4.rate_key(name)].id,
                     value_numeric=offered[v4.rate_key(name)].amount, source="creator")
            for name in have
        ]
        if missing:
            evidence.append(Evidence("MISSING", "No active rate",
                                     value_text=f"missing: {', '.join(missing)}"))
        if main in have:
            reason = ("Offers every required deliverable" if not missing
                      else "Offers the main deliverable")
            out.append(_out(code, Outcome.PASS, reason, snapshot, evidence=evidence))
        else:
            out.append(_out(code, Outcome.REVIEW,
                            f"No active rate for the main deliverable ({main})", snapshot, 0.5,
                            evidence))
    return out


def r7_availability(table: CreatorTable, facts, campaign, cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    n = table.size
    attend = campaign.physical_attendance and bool(campaign.attendance_city)
    window = campaign.starts_on is not None and campaign.ends_on is not None
    if not attend and not window:
        return [_out(code, Outcome.SKIPPED, "No dates or attendance required")] * n
    blocked_n = np.zeros(n, dtype=np.int64)
    away_n = np.zeros(n, dtype=np.int64)
    total = 0
    if window:
        start, end = _day(campaign.starts_on), _day(campaign.ends_on)
        total = end - start + 1
        unreachable = {x.upper() for x in cfg.settings.get("full_cover_fail_statuses")
                       or ("AWAY",)}
        status = np.array(table.block_status, dtype=object)
        active = (status != v4.AVAILABLE) & (table.block_end >= start) & (table.block_start <= end)
        first = np.maximum(table.block_start, start)
        last = np.minimum(table.block_end, end)
        away = active & np.isin(status, list(unreachable))
        owner = np.repeat(np.arange(n), np.diff(table.block_offsets))
        blocked_n = _union_days(owner, first, last, active, n)
        away_n = _union_days(owner, first, last, away, n)
    minimum = float(cfg.settings.get("review_min_overlap_share", 0.5))
    partial_review = cfg.settings.get("partial_overlap", "review") == "review"
    unknown_review = cfg.settings.get("attendance_city_unknown", "review") == "review"
    attendance_city = places.city_name(campaign.attendance_city) if attend else ""
    out = []
    for i, c in enumerate(table.creators):
        review = None
        if attend and not c.travel_willingness:
            mine = places.city_name(c.city)
            if not mine:
                if unknown_review:
                    review = _out(code, Outcome.REVIEW, "City unknown",
                                  f"must attend in {campaign.attendance_city}; no city on the "
                                  "profile", 0.5)
            elif mine != attendance_city:
                out.append(_out(code, Outcome.FAIL, "Cannot attend in person",
                                f"must attend in {campaign.attendance_city}; creator in {c.city}, "
                                "does not travel"))
                continue
        note, evidence = "", []
        if window:
            s, e = campaign.starts_on, campaign.ends_on
            evidence = [Evidence("AVAILABILITY", f"Marked {b.status}", "creator_availability",
                                 b.id, value_text=v4._dates(b.start_date, b.end_date),
                                 source="creator")
                        for b in c.availability
                        if b.status.upper() != v4.AVAILABLE and not (b.end_date < s
                                                                      or b.start_date > e)]
            blocked, away = int(blocked_n[i]), int(away_n[i])
            share = blocked / total if total > 0 else 0.0
            note = (f"blocked {blocked} of {total} days ({share:.0%}), {away} of them away; "
                    f"window {v4._dates(s, e)}; review from {minimum:.0%}")
            if total > 0 and away >= total:
                out.append(_out(code, Outcome.FAIL, "Away for the whole campaign", note,
                                evidence=evidence))
                continue
            if share >= minimum and partial_review:
                reason = ("Booked or away for the whole campaign" if blocked >= total
                          else "Blocked for much of the campaign")
                out.append(_out(code, Outcome.REVIEW, reason, note, min(round(share, 3), 0.95),
                                evidence))
                continue
        out.append(review or _out(code, Outcome.PASS, "Available", note, evidence=evidence))
    return out


def _union_days(owner: np.ndarray, first: np.ndarray, last: np.ndarray, mask: np.ndarray,
                n: int) -> np.ndarray:
    """Per creator, the number of distinct days covered by the masked inclusive intervals."""
    out = np.zeros(n, dtype=np.int64)
    if not mask.any():
        return out
    o, f, la = owner[mask], first[mask], last[mask]
    order = np.lexsort((f, o))
    o, f, la = o[order], f[order], la[order]
    # running end within each creator; a new segment starts after the running end
    for k in np.unique(o):
        sel = slice(np.searchsorted(o, k), np.searchsorted(o, k, side="right"))
        fs, ls = f[sel], la[sel]
        total, cur_s, cur_e = 0, fs[0], ls[0]
        for a, b in zip(fs[1:], ls[1:], strict=True):
            if a > cur_e + 1:
                total += cur_e - cur_s + 1
                cur_s, cur_e = a, b
            elif b > cur_e:
                cur_e = b
        out[k] = total + cur_e - cur_s + 1
    return out


def r8_followers(table: CreatorTable, facts, campaign, cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    n = table.size
    minimum = campaign.min_followers
    if not minimum or minimum <= 0:
        return [_out(code, Outcome.SKIPPED, "No minimum followers set")] * n
    wanted = set(_upper(campaign.platforms))
    cols = _columns(table, wanted) if wanted else list(range(len(table.platforms)))
    floor = follower_floor(minimum)
    thresholds = f"minimum {count(minimum)}; floor {count(floor)} ({FOLLOWER_POLICY_VERSION})"
    where = " / ".join(sorted(wanted)) if wanted else "any platform"
    best_n = (table.best_followers[:, cols].max(axis=1) if cols
              else np.full(n, -1, dtype=np.int64))
    out = []
    for i, c in enumerate(table.creators):
        if best_n[i] < 0:
            out.append(_out(code, Outcome.REVIEW, "Follower count unknown",
                            f"no count on {where}; {thresholds}", 0.5))
            continue
        known = [a for a in c.accounts
                 if a.followers is not None and (not wanted or a.platform.upper() in wanted)]
        best = max(known, key=lambda a: (a.followers, a.platform))
        evidence = [Evidence("REACH", f"Followers on {best.platform.title()}",
                             "social_metric_snapshots", best.snapshot_id,
                             value_numeric=v4.Decimal(best.followers), source=best.source)]
        snapshot = f"{count(best.followers)} on {best.platform}; {thresholds}"
        if best.followers >= minimum:
            out.append(_out(code, Outcome.PASS, "Meets the minimum", snapshot, evidence=evidence))
            continue
        under = f"{snapshot}; {pct_under(best.followers, minimum)}% under"
        if best.followers >= floor:
            fit = follower_fit(best.followers, minimum) or 0.0
            out.append(_out(code, Outcome.REVIEW, "Under the minimum, above the floor", under,
                            max(v4.MIN_REVIEW_CONFIDENCE, round(1 - fit, 3)), evidence))
            continue
        out.append(_out(code, Outcome.FAIL, "Below the follower floor", under, evidence=evidence))
    return out


def r10_deal_model(table: CreatorTable, facts, campaign, cfg) -> list[v4.RuleOutcome]:
    code = cfg.code
    n = table.size
    model = (campaign.collaboration_model or "").upper()
    if not model:
        return [_out(code, Outcome.SKIPPED, "No deal model set on the campaign")] * n
    out = []
    for i, c in enumerate(table.creators):
        preferred = table.models[i]
        if not preferred:
            out.append(_out(code, Outcome.SKIPPED, "The creator stated no preferred deal model"))
            continue
        joined = ", ".join(sorted(preferred))
        snapshot = f"campaign offers {model}; the creator takes {joined}"
        evidence = [Evidence("PREFERENCE", "Preferred deal models", "creator_preferences",
                             c.creator_id, value_text=joined, source="creator")]
        if model in preferred:
            out.append(_out(code, Outcome.PASS, "Deal model accepted", snapshot,
                            evidence=evidence))
        else:
            out.append(_out(code, Outcome.REVIEW,
                            f"{model.title()} is not a deal the creator prefers", snapshot, 0.5,
                            evidence))
    return out


def r13_workload(table: CreatorTable, facts: list[v4.CreatorFacts], campaign, cfg
                 ) -> list[v4.RuleOutcome]:
    code = cfg.code
    month_start = (campaign.starts_on or campaign.today).replace(day=1)
    month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    signed = set(v4.load_signed_statuses(cfg))
    out = []
    for c, f in zip(table.creators, facts, strict=True):
        limit = c.max_campaigns_month
        if limit is None or limit <= 0:
            out.append(_out(code, Outcome.SKIPPED, "The creator set no monthly limit"))
            continue
        busy = sum(1 for d in f.deals
                   if str(getattr(d.status, "value", d.status)) in signed
                   and (d.starts_on or date.min) <= month_end
                   and (d.ends_on or date.max) >= month_start)
        snapshot = (f"{busy} collaboration(s) in {month_start:%b %Y}; the creator's limit "
                    f"{limit} a month")
        if busy >= limit:
            out.append(_out(code, Outcome.REVIEW, "At the creator's monthly limit", snapshot, 0.5,
                            [Evidence("PREFERENCE", "Campaigns a month", "creator_preferences",
                                      c.creator_id, value_numeric=v4.Decimal(limit),
                                      source="creator")]))
        else:
            out.append(_out(code, Outcome.PASS, "Has room this month", snapshot))
    return out


ARRAY_RULES = {
    "R1_GEOGRAPHY": r1_geography, "R2_PLATFORM": r2_platform, "R3_CONTENT_TYPE": r3_content_type,
    "R7_AVAILABILITY": r7_availability, "R8_FOLLOWERS": r8_followers,
    "R10_DEAL_MODEL": r10_deal_model, "R13_WORKLOAD": r13_workload,
}


def evaluate_all(table: CreatorTable | None, creators: list[v4.CreatorFacts],
                 campaign: v4.CampaignFacts, config: EligibilityConfig,
                 config_sha256: str) -> v4.EligibilityRun:
    """eligibility_v4.evaluate_all with seven rules decided over arrays. Creators must be the
    table's, in its order; anything else (a subset, another order) uses the per-pair path."""
    if table is None or tuple(c.creator_id for c in creators) != table.ids:
        return v4.evaluate_all(creators, campaign, config, config_sha256)
    columns = []
    for key, rule in v4.RULES:
        cfg = config.rules[key]
        if key in ARRAY_RULES:
            outcomes = ARRAY_RULES[key](table, creators, campaign, cfg)
        else:
            outcomes = [rule(v4.PairFacts(c, campaign), cfg) for c in creators]
        if cfg.mode == "soft":  # a soft rule can only flag, as in evaluate()
            outcomes = [replace(o, outcome=Outcome.REVIEW) if o.outcome == Outcome.FAIL else o
                        for o in outcomes]
        columns.append((cfg.mode, outcomes))
    pairs = {}
    for i, c in enumerate(creators):
        row = tuple(col[1][i] for col in columns)
        hard_fail = any(o.outcome == Outcome.FAIL and mode != "soft"
                        for (mode, _), o in zip(columns, row, strict=True))
        if hard_fail:
            status = PairStatus.EXCLUDED
        elif any(o.outcome == Outcome.REVIEW for o in row):
            status = PairStatus.REVIEW
        else:
            status = PairStatus.ELIGIBLE
        pairs[c.creator_id] = v4.PairResult(campaign.campaign_id, c.creator_id, row, status)
    return v4.EligibilityRun(campaign_id=campaign.campaign_id, rule_version=config.version,
                             config_sha256=config_sha256, pairs=pairs)
