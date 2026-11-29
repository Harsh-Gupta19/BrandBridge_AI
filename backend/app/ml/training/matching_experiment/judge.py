"""The pair judge of the matching dataset (Stage 3 onwards): rubric, prompt, sampling, cards,
blind batches, recording and comparison.

Scripts do everything except the rating itself: they sample the pairs, build the cards with the
same renderer as the v4 AI labels (`app.ml.labels.pair_cards.compact` over `PairCardRepository`
facts), cut blind shuffled batches, check every returned batch with `validate_batch` and compare.
The rater only sees the prompt and the card texts: never ids, eligibility hints, failing rules,
matching or model scores, or any existing label of the pair.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.ml.labels import pair_cards as pc

RUBRIC_VERSION = "pair-rubric-v1"
# pair-rubric-v1, verbatim (M07). Never edit: clarifications go in the prompt's NOTES block.
RUBRIC_TEXT = (
    'Brand side — "would this brand want this creator?": 0 No · 1 Weak · 2 Good · 3 Excellent.\n'
    'Creator side — "would this creator take this campaign?": 0 Refuse · 1 Unlikely · 2 Likely · '
    "3 Jump at it.\n"
    "mutually_relevant = both >= 2.\n"
    "Tick unsure when the card doesn't give enough; skip when the pair makes no sense.\n"
    "Rubric version pair-rubric-v1.\n"
)
BATCH_SIZE = 25
REPEAT_SHARE = 0.10
SIDES = ("brand_rating", "creator_rating")
SKIP_MARK = "skip:"

NOTES_V1 = """\
- Rate each card on its own, only from the facts on the card. "-" means the card does not say.
- Brand side: take the brand's view. How well do the creator's categories, topics, languages,
  country / city, reach, platforms and engagement fit the campaign's categories, languages,
  geographies, minimum followers, platforms, content types, audience and brief?
- Creator side: take the creator's view. Does the campaign fall within what the creator accepts
  and outside what they exclude? Does the deal type match their deals? Does the pay (max rate,
  budget) reach their minimum rate and rates? Does it fit their categories, topics and values?
- A missing fact is not by itself a reason for a low rating. Set "unsure": true when facts the
  rating depends on are missing.
- Skip: if the pair makes no sense, rate it 0 / 0, set "unsure": true and start the rationale
  with "skip:".
"""

# Revision after the dev1 disagreements (aggregate reasons in the Stage 3 report).
NOTES_V2 = """\
- Rate each card on its own, only from the facts on the card. "-" means the card does not say.
- Brand side: take the brand's view only. How well do the creator's categories, topics, languages,
  country / city, reach, platforms and engagement fit the campaign's categories, languages,
  geographies, minimum followers, platforms, content types, audience and brief? The creator's own
  preferences (deals, rates, accepts / excludes) never lower the brand side.
- Brand 3 (Excellent): the creator meets every stated requirement and their content clearly suits
  the brief. Brand 2: a good fit with at most a minor gap.
- Creator side: take the creator's view. Does the campaign fall within what the creator accepts
  and outside what they exclude? Does the deal type match their deals? Does the pay (max rate,
  budget) reach their minimum rate and rates? Does it fit their categories, topics and values?
- Creator 0 (Refuse) when any of these holds: the deal type is not among the creator's deals; the
  most the campaign pays per creator is clearly below their minimum rate; the product or category
  is in their excludes or goes against their values.
- Creator 3 (Jump at it): no such problem, the category is one they accept, and the pay is at or
  above their rate for the asked content.
- A missing fact is not by itself a reason for a low rating. Set "unsure": true only when a
  missing fact could change a rating by more than one step.
- Skip: if the pair makes no sense, rate it 0 / 0, set "unsure": true and start the rationale
  with "skip:".
"""
NOTES = {"v1": NOTES_V1, "v2": NOTES_V2}

OUTPUT_V1 = """\
Return ONLY a JSON list, one object per card, with exactly these keys:
  {"card_id": "<the id after ===>", "brand_rating": 0-3, "creator_rating": 0-3,
   "unsure": true|false, "rationale": "<= 240 characters"}
Every card in the batch exactly once. The rationale names the deciding facts briefly; it never
contains a person's or brand's name, an @handle, a URL or an email address.
"""


def prompt(notes: str = NOTES_V1, output: str = OUTPUT_V1) -> str:
    """The judge prompt: the rubric verbatim, then the separate NOTES block, then the format."""
    return (
        "You rate creator–campaign pairs for an influencer-marketing platform in India. Each card "
        "shows one campaign (with its brand) and one creator.\n\n"
        f"RUBRIC ({RUBRIC_VERSION}, verbatim)\n{RUBRIC_TEXT}\n"
        f"NOTES (clarifications of the rubric; they do not change it)\n{notes}\n"
        f"OUTPUT\n{output}"
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rng(*parts: str) -> random.Random:
    return random.Random(sha256_text("|".join(parts)))


# ---- sampling ------------------------------------------------------------------------------
def v4_class(brand: int, creator: int) -> int:
    """The v4 rating stratum: the lower side (0-3), which also decides mutually_relevant."""
    return min(int(brand), int(creator))


def allocate(sizes: Mapping[Any, int], n: int) -> dict[Any, int]:
    """Proportional allocation with the largest remainder (ties by key order); never above a size."""
    total = sum(sizes.values())
    if n > total:
        raise ValueError("sample larger than the population")
    raw = {k: n * s / total for k, s in sizes.items()}
    out = {k: math.floor(v) for k, v in raw.items()}
    rest = sorted(sizes, key=lambda k: (-(raw[k] - out[k]), str(k)))
    for k in rest[: n - sum(out.values())]:
        out[k] += 1
    return out


def stratified_sample(rows: Sequence[Mapping[str, Any]], n: int, seed: str,
                      exclude: Iterable[tuple[str, str]] = ()) -> list[dict[str, Any]]:
    """n pairs stratified by (objective, v4 class), seeded; `exclude` pairs are never drawn.

    rows: {campaign_id, creator_id, objective, brand_rating, creator_rating}, one per pair."""
    skip = set(exclude)
    strata: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["campaign_id"], r["creator_id"])):
        if (r["campaign_id"], r["creator_id"]) in skip:
            continue
        key = (str(r.get("objective") or "-"), v4_class(r["brand_rating"], r["creator_rating"]))
        strata[key].append(dict(r))
    quota = allocate({k: len(v) for k, v in strata.items()}, n)
    picked: list[dict[str, Any]] = []
    for key in sorted(strata, key=str):
        picked += _rng(seed, "sample", str(key)).sample(strata[key], quota[key])
    return picked


# ---- cards and batches ---------------------------------------------------------------------
def card_ids(prefix: str, n: int) -> list[str]:
    return [f"{prefix}{i:04d}" for i in range(1, n + 1)]


def plan(pairs: Sequence[tuple[str, str]], prefix: str, seed: str, share: float = REPEAT_SHARE,
         batch_size: int = BATCH_SIZE) -> dict[str, Any]:
    """Seeded order, card ids, repeats and blind batches.

    Card ids follow the shuffled order (they carry no information about the pair). Repeats get
    new ids and go to a later batch than their original, so a batch never holds both."""
    order = sorted(set(pairs))
    if len(order) != len(pairs):
        raise ValueError("the same pair twice")
    _rng(seed, prefix, "order").shuffle(order)
    ids = card_ids(prefix, len(order))
    pair_of = dict(zip(ids, order, strict=True))
    n_rep = math.ceil(len(ids) * share) if ids else 0
    originals = sorted(_rng(seed, prefix, "repeats").sample(ids, n_rep))
    repeats = {f"{prefix}{len(ids) + i + 1:04d}": o for i, o in enumerate(originals)}
    batches = [ids[i:i + batch_size] for i in range(0, len(ids), batch_size)]
    where = {cid: b for b, batch in enumerate(batches) for cid in batch}
    rng = _rng(seed, prefix, "repeat-batches")
    extra: list[list[str]] = []
    for rep, orig in sorted(repeats.items()):
        later = [b for b in range(len(batches)) if b > where[orig] and len(batches[b]) < batch_size]
        if later:
            b = rng.choice(later)
            batches[b].append(rep)
        else:
            if not extra or len(extra[-1]) >= batch_size:
                extra.append([])
            extra[-1].append(rep)
    batches += extra
    for b in batches:
        rng.shuffle(b)
    return {"pairs": {cid: list(p) for cid, p in pair_of.items()}, "repeats": repeats,
            "batches": batches}


def render_cards(plan_doc: Mapping[str, Any], campaigns: Mapping[str, Mapping[str, Any]],
                 creators: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """{card id: text} with exactly `pair_cards.compact`; a repeat shows its original's facts."""
    out: dict[str, str] = {}
    for cid in sorted(plan_doc["pairs"]) + sorted(plan_doc["repeats"]):
        src = plan_doc["repeats"].get(cid, cid)
        camp, cre = plan_doc["pairs"][src]
        out[cid] = pc.compact(cid, {"campaign": campaigns[camp], "creator": creators[cre]})
    return out


def batch_message(prompt_text: str, cards: Mapping[str, str], batch: Sequence[str]) -> str:
    """What one rater call receives: the prompt, then the batch's cards (already shuffled)."""
    return prompt_text + "\nCARDS\n\n" + "\n\n".join(cards[c] for c in batch) + "\n"


def check_blind(texts: Iterable[str], forbidden: Iterable[str]) -> list[str]:
    """Forbidden strings (ids, hint words) that appear in any card text."""
    bad = [f for f in forbidden if f]
    return sorted({f for t in texts for f in bad if f in t})


def record(items: Any, batch: Sequence[str], rated: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Validated ratings of one batch (all or nothing); every card must be present."""
    errors = pc.validate_batch(items, batch, set(rated))
    if not errors:
        missing = set(batch) - {it["card_id"] for it in items}
        errors = [f"{c}: missing" for c in sorted(missing)]
    if errors:
        raise ValueError("; ".join(errors[:10]))
    return {it["card_id"]: {"brand_rating": it["brand_rating"], "creator_rating": it["creator_rating"],
                            "unsure": bool(it.get("unsure", False)), "rationale": it["rationale"]}
            for it in items}


# ---- comparison ----------------------------------------------------------------------------
def confusion(a: Sequence[int], b: Sequence[int], k: int = 4) -> list[list[int]]:
    m = [[0] * k for _ in range(k)]
    for x, y in zip(a, b, strict=True):
        m[int(x)][int(y)] += 1
    return m


def quadratic_kappa(a: Sequence[int], b: Sequence[int], k: int = 4) -> float | None:
    """Quadratic-weighted kappa (symmetric in the two raters)."""
    n = len(a)
    if not n:
        return None
    m = confusion(a, b, k)
    ra = [sum(row) for row in m]
    cb = [sum(m[i][j] for i in range(k)) for j in range(k)]
    w = [[(i - j) ** 2 / (k - 1) ** 2 for j in range(k)] for i in range(k)]
    obs = sum(w[i][j] * m[i][j] for i in range(k) for j in range(k)) / n
    exp = sum(w[i][j] * ra[i] * cb[j] for i in range(k) for j in range(k)) / n / n
    return None if exp == 0 else round(1 - obs / exp, 3)


def _share(hits: int, n: int) -> float | None:
    return round(hits / n, 3) if n else None


def side_agreement(a: Sequence[int], b: Sequence[int]) -> dict[str, Any]:
    n = len(a)
    return {"n": n,
            "exact": _share(sum(x == y for x, y in zip(a, b, strict=True)), n),
            "within_1": _share(sum(abs(x - y) <= 1 for x, y in zip(a, b, strict=True)), n),
            "quadratic_kappa": quadratic_kappa(a, b),
            "same_side_of_positive": _share(
                sum((x >= 2) == (y >= 2) for x, y in zip(a, b, strict=True)), n),
            "confusion_judge_rows_v4_cols": confusion(a, b)}


def compare(judge: Mapping[str, Mapping[str, Any]], reference: Mapping[str, Mapping[str, Any]],
            repeats: Mapping[str, str]) -> dict[str, Any]:
    """Judge vs reference (v4) on the original cards, plus judge self-agreement on the repeats."""
    ids = sorted(c for c in judge if c not in repeats and c in reference)
    out: dict[str, Any] = {"cards_compared": len(ids)}
    for side in SIDES:
        out[side] = side_agreement([judge[c][side] for c in ids], [reference[c][side] for c in ids])

    def mutual(r: Mapping[str, Any]) -> bool:
        return r["brand_rating"] >= 2 and r["creator_rating"] >= 2

    jm = [mutual(judge[c]) for c in ids]
    rm = [mutual(reference[c]) for c in ids]
    out["mutually_relevant"] = {
        "agreement": _share(sum(x == y for x, y in zip(jm, rm, strict=True)), len(ids)),
        "judge_positive": sum(jm), "v4_positive": sum(rm),
        "both_positive": sum(x and y for x, y in zip(jm, rm, strict=True))}
    out["unsure_share"] = {
        "judge": _share(sum(bool(judge[c].get("unsure")) for c in ids), len(ids)),
        "v4": _share(sum(bool(reference[c].get("unsure")) for c in ids), len(ids))}
    out["judge_skips"] = sum(str(judge[c].get("rationale", "")).lower().startswith(SKIP_MARK) for c in ids)
    out["distribution"] = {
        who: {side: dict(sorted(Counter(src[c][side] for c in ids).items())) for side in SIDES}
        for who, src in (("judge", judge), ("v4", reference))}
    out["self_agreement"] = pc.agreement(judge, repeats)
    out["pooling_rule_within_1_ge_0_85_both_sides"] = all(
        (out[s]["within_1"] or 0) >= 0.85 for s in SIDES)
    return out


def disagreements(judge: Mapping[str, Mapping[str, Any]], reference: Mapping[str, Mapping[str, Any]],
                  repeats: Mapping[str, str], n: int, seed: str) -> list[str]:
    """n card ids where the judge and v4 differ most (sum of side gaps), seeded within ties."""
    ids = [c for c in judge if c not in repeats and c in reference]
    gap = {c: sum(abs(judge[c][s] - reference[c][s]) for s in SIDES) for c in ids}
    ids = [c for c in sorted(ids) if gap[c] > 0]
    _rng(seed, "disagreements").shuffle(ids)
    return sorted(ids, key=lambda c: -gap[c])[:n]


# ---- the one-time test check (M14) -------------------------------------------------------
PASS_MARGIN_KAPPA = 0.05
PASS_MARGIN_WITHIN_1 = 0.05
BOOTSTRAP = 2000
BOOTSTRAP_SEED = "matching-judge-test-bootstrap"


def first_rating_per_rater(rows: Iterable[Mapping[str, Any]]) -> dict[tuple[str, str], dict[str, dict]]:
    """{pair: {rater: row}} keeping each rater's earliest rating of a pair (M14 note 4)."""
    out: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    for r in sorted(rows, key=lambda r: (str(r["created_at"]), str(r["rater_id"]))):
        out[(r["campaign_id"], r["creator_id"])].setdefault(r["rater_id"], dict(r))
    return out


def _within(a: Sequence[int], b: Sequence[int]) -> float | None:
    return _share(sum(abs(x - y) <= 1 for x, y in zip(a, b, strict=True)), len(a))


def side_stats(pairs: Sequence[tuple[str, str]], judge: Mapping[tuple[str, str], Mapping[str, Any]],
               human: Mapping[tuple[str, str], Mapping[str, Mapping[str, Any]]], side: str,
               raters: Sequence[str]) -> dict[str, Any]:
    """Human-vs-human (pooled symmetric) and judge-vs-each-rater (mean) on a list of pairs (repeats
    allowed, for the bootstrap)."""
    ha, hb, ua, ub = [], [], [], []
    per: dict[str, tuple[list[int], list[int]]] = {r: ([], []) for r in raters}
    for p in pairs:
        hs = human.get(p, {})
        ids = sorted(hs)
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                a, b = hs[x][side], hs[y][side]
                ha += [a, b]
                hb += [b, a]
                ua.append(a)
                ub.append(b)
            if x in per:
                per[x][0].append(judge[p][side])
                per[x][1].append(hs[x][side])
    by_rater = {r: {"n": len(j), "quadratic_kappa": quadratic_kappa(j, h), "within_1": _within(j, h),
                    "exact": _share(sum(a == b for a, b in zip(j, h, strict=True)), len(j))}
                for r, (j, h) in per.items()}
    ks = [v["quadratic_kappa"] for v in by_rater.values() if v["quadratic_kappa"] is not None]
    ws = [v["within_1"] for v in by_rater.values() if v["within_1"] is not None]
    jk = round(sum(ks) / len(ks), 3) if ks else None
    jw = round(sum(ws) / len(ws), 3) if ws else None
    return {"pairs": len(pairs), "human_rater_pairs": len(ua),
            "human_kappa": quadratic_kappa(ha, hb), "human_within_1": _within(ua, ub),
            "judge_kappa_mean": jk, "judge_within_1_mean": jw, "by_rater": by_rater}


def _ci(xs: Sequence[float]) -> list[float] | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    lo, hi = xs[int(0.025 * (len(xs) - 1))], xs[int(round(0.975 * (len(xs) - 1)))]
    return [round(lo, 3), round(hi, 3)]


def test_check(judge: Mapping[tuple[str, str], Mapping[str, Any]],
               human: Mapping[tuple[str, str], Mapping[str, Mapping[str, Any]]],
               raters: Sequence[str], pairs: Sequence[tuple[str, str]] | None = None,
               n_boot: int = BOOTSTRAP, seed: str = BOOTSTRAP_SEED) -> dict[str, Any]:
    """M14 on the given pairs: point estimates, the per-side pass, campaign-bootstrap 95% CIs."""
    pairs = sorted(pairs if pairs is not None else judge)
    by_camp: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p in pairs:
        by_camp[p[0]].append(p)
    camps = sorted(by_camp)
    out: dict[str, Any] = {"pairs": len(pairs), "campaigns": len(camps)}
    rng = _rng(seed)
    boots = [[p for c in (rng.choice(camps) for _ in camps) for p in by_camp[c]] for _ in range(n_boot)]
    for side in SIDES:
        s = side_stats(pairs, judge, human, side, raters)
        s["pass_kappa"] = (s["judge_kappa_mean"] is not None and s["human_kappa"] is not None
                           and s["judge_kappa_mean"] >= s["human_kappa"] - PASS_MARGIN_KAPPA)
        s["pass_within_1"] = (s["judge_within_1_mean"] is not None and s["human_within_1"] is not None
                              and s["judge_within_1_mean"] >= s["human_within_1"] - PASS_MARGIN_WITHIN_1)
        s["pass"] = s["pass_kappa"] and s["pass_within_1"]
        if n_boot:
            bs = [side_stats(b, judge, human, side, raters) for b in boots]

            def diff(x: Mapping[str, Any], j: str, h: str) -> float | None:
                return None if x[j] is None or x[h] is None else x[j] - x[h]

            s["ci95"] = {
                "judge_kappa_mean": _ci([b["judge_kappa_mean"] for b in bs]),
                "human_kappa": _ci([b["human_kappa"] for b in bs]),
                "kappa_difference": _ci([diff(b, "judge_kappa_mean", "human_kappa") for b in bs]),
                "judge_within_1_mean": _ci([b["judge_within_1_mean"] for b in bs]),
                "human_within_1": _ci([b["human_within_1"] for b in bs]),
                "within_1_difference": _ci([diff(b, "judge_within_1_mean", "human_within_1") for b in bs]),
            }
        out[side] = s
    out["pass"] = all(out[s]["pass"] for s in SIDES)
    return out
