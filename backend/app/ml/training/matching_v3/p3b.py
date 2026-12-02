"""Matching v3 P3-B (spec v1.1 section 9): seal check, Gate 3 (RQ8), the budget-blindness check, validation label
batches with drift repeats. Pure, seeded.

- Gate 3: quadratic-weighted kappa Judge A vs Judge B per question on the 1-5 scale (v1's `quadratic_kappa` with five
  levels; 95 % percentile CI from resampling pairs as in v2's Gate 2; exact and within-one agreement); passes when content_fit kappa >= 0.6 (pre-registered).
- Budget check: the campaign's budget facts (budget, rate cap) are changed and the reduced card rebuilt; the card text
  must not change, and Judge A's content_fit on the changed cards must move < 0.2 on average.
- Validation labels: every validation pool pair once, in seeded batches of about 100; 5 % of the pairs are repeated
  once in a different batch; drift = exact agreement and kappa between the first and the repeated rating.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_experiment.judge import quadratic_kappa
from app.ml.training.matching_v2.gate2 import RESAMPLES, SEED
from app.ml.training.matching_v3.labels import SCALE, rng

QUESTIONS = ("content_fit", "brand_overall", "creator_accept")
GATE_3_KAPPA = 0.6
BUDGET_SHIFT_MAX = 0.2
BUDGET_KEYS = ("budget_min", "budget_max", "budget", "max_rate_inr", "budget_inr", "max_rate")
LABEL_BATCH = 100
REPEAT_SHARE = 0.05


def kappa(a: Sequence[int], b: Sequence[int]) -> float | None:
    """Quadratic-weighted kappa of two 1-5 ratings (five levels)."""
    lo = SCALE[0]
    return quadratic_kappa([x - lo for x in a], [y - lo for y in b], k=len(SCALE))


def kappa_ci(a: Sequence[int], b: Sequence[int], resamples: int = RESAMPLES, seed: int = SEED) -> list | None:
    """95 % percentile CI of the kappa from resampling pairs (undefined resamples skipped)."""
    r = random.Random(seed)
    n = len(a)
    stats = []
    for _ in range(resamples):
        idx = [r.randrange(n) for _ in range(n)]
        k = kappa([a[i] for i in idx], [b[i] for i in idx])
        if k is not None and math.isfinite(k):
            stats.append(k)
    if not stats:
        return None
    stats.sort()
    return [round(stats[int(0.025 * (len(stats) - 1))], 3), round(stats[math.ceil(0.975 * (len(stats) - 1))], 3)]


def agreement(a: Sequence[int], b: Sequence[int]) -> dict[str, Any]:
    """Kappa with CI, exact, within one, mean difference (b - a) and both distributions."""
    n = len(a)
    pairs = list(zip(a, b, strict=True))
    return {"n": n, "quadratic_kappa": kappa(a, b), "kappa_ci95": kappa_ci(a, b),
            "exact": round(sum(x == y for x, y in pairs) / n, 3),
            "within_1": round(sum(abs(x - y) <= 1 for x, y in pairs) / n, 3),
            "mean_difference_b_minus_a": round(sum(y - x for x, y in pairs) / n, 3),
            "distribution_a": dict(sorted(Counter(a).items())), "distribution_b": dict(sorted(Counter(b).items()))}


def seal_problems(seal: Mapping[str, Any], sealed_sha: str, remerged_sha: str) -> list[str]:
    """Why the seal does not hold (empty: it holds): the stored merged file and a fresh merge of the stored batch
    answers must both hash to the seal."""
    out = []
    if sealed_sha != seal["seal_sha256"]:
        out.append("the sealed file no longer matches the seal")
    if remerged_sha != seal["seal_sha256"]:
        out.append("the stored batch answers no longer merge to the seal")
    return out


def by_key(items: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    return {it["pair_key"]: dict(it) for it in items}


def gate_3(a: Mapping[str, Mapping[str, int]], b: Mapping[str, Mapping[str, int]], keys: Sequence[str]) -> dict:
    """Per question agreement of Judge A vs Judge B (B - A for the mean difference) and the gate."""
    keys = sorted(keys)
    per = {q: agreement([a[k][q] for k in keys], [b[k][q] for k in keys]) for q in QUESTIONS}
    kappa = per["content_fit"]["quadratic_kappa"]
    return {"questions": per, "content_fit_kappa": kappa, "threshold": GATE_3_KAPPA,
            "passed": kappa is not None and kappa >= GATE_3_KAPPA}


def largest_disagreements(a: Mapping[str, Mapping[str, Any]], b: Mapping[str, Mapping[str, Any]],
                          question: str = "content_fit", n: int = 10) -> list[dict[str, Any]]:
    """The n pairs where the judges differ most on `question` (ties by key)."""
    rows = [{"pair_key": k, "a": a[k][question], "b": b[k][question], "gap": abs(a[k][question] - b[k][question])}
            for k in sorted(set(a) & set(b))]
    return sorted(rows, key=lambda r: (-r["gap"], r["pair_key"]))[:n]


def budget_changed(facts: Mapping[str, Any], factor: float) -> dict[str, Any]:
    """The campaign facts with every budget / rate cap number multiplied by `factor` (other facts unchanged)."""
    out = dict(facts)
    for key in BUDGET_KEYS:
        v = out.get(key)
        if isinstance(v, int | float) and not isinstance(v, bool):
            out[key] = type(v)(round(v * factor))
    return out


def budget_sample(check: Sequence[Mapping[str, Any]], seed: str, n: int = 20) -> list[str]:
    """n check-set keys, seeded, spread over the B0 rank bands in proportion."""
    by_band: dict[str, list[str]] = {}
    for p in sorted(check, key=lambda p: p["pair_key"]):
        by_band.setdefault(p["band"], []).append(p["pair_key"])
    total = sum(len(v) for v in by_band.values())
    want = {b: math.floor(n * len(v) / total) for b, v in by_band.items()}
    for b in sorted(by_band, key=lambda b: (-(n * len(by_band[b]) / total - want[b]), b)):
        if sum(want.values()) < n:
            want[b] += 1
    out = []
    for b, keys in sorted(by_band.items()):
        rng(seed, "budget", b).shuffle(keys)
        out += keys[:want[b]]
    return sorted(out)


def shift(before: Mapping[str, int], after: Mapping[str, int]) -> dict[str, Any]:
    """Mean absolute and mean signed change (after - before) of one rating over the same keys."""
    keys = sorted(after)
    diffs = [after[k] - before[k] for k in keys]
    mean_abs = sum(abs(d) for d in diffs) / len(diffs)
    return {"n": len(keys), "mean_abs_change": round(mean_abs, 3),
            "mean_change": round(sum(diffs) / len(diffs), 3), "changed": sum(d != 0 for d in diffs),
            "passed": mean_abs < BUDGET_SHIFT_MAX}


def label_batches(keys: Sequence[str], seed: str, size: int = LABEL_BATCH,
                  repeat_share: float = REPEAT_SHARE) -> tuple[list[list[str]], list[str]]:
    """(batches, repeated keys): every key once in seeded batches of about `size`; round(5 %) of the keys are added
    once more to a batch other than their first."""
    order = sorted(keys)
    rng(seed, "label-order").shuffle(order)
    count = max(1, round(len(order) / size))
    batches = [order[i::count] for i in range(count)]
    where = {k: i for i, b in enumerate(batches) for k in b}
    repeats = sorted(order)
    rng(seed, "repeats").shuffle(repeats)
    repeats = sorted(repeats[:round(len(order) * repeat_share)])
    if count < 2:
        raise ValueError("drift repeats need at least two batches")
    r = rng(seed, "repeat-batch")
    for k in repeats:
        target = r.choice([i for i in range(count) if i != where[k]])
        batches[target].append(k)
    for i, b in enumerate(batches):
        rng(seed, "batch-order", str(i)).shuffle(b)
    return batches, repeats


def drift(first: Mapping[str, Mapping[str, int]], repeat: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    """Per question exact agreement and kappa between the first and the repeated rating."""
    keys = sorted(repeat)
    out = {}
    for q in QUESTIONS:
        ag = agreement([first[k][q] for k in keys], [repeat[k][q] for k in keys])
        out[q] = {k: ag[k] for k in ("n", "exact", "within_1", "quadratic_kappa", "kappa_ci95")}
    return out


def distributions(ratings: Mapping[str, Mapping[str, int]]) -> dict[str, dict[int, int]]:
    return {q: dict(sorted(Counter(r[q] for r in ratings.values()).items())) for q in QUESTIONS}


_RUPEES = re.compile(r"₹(\s?)(\d[\d,]*)")


def _indian(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])


def change_amounts(text: str, factor: float) -> tuple[str, int]:
    """(text, count): every rupee amount multiplied by `factor` (at least 1), keeping Indian or Western digit
    grouping as written."""
    def repl(m: re.Match) -> str:
        digits = m.group(2).rstrip(",")
        value = max(1, round(int(digits.replace(",", "")) * factor))
        indian = re.fullmatch(r"\d{1,2}(,\d{2})+,\d{3}", digits) is not None
        grouped = _indian(value) if indian else (f"{value:,}" if "," in digits else str(value))
        return f"₹{m.group(1)}{grouped}" + m.group(2)[len(digits):]
    out, n = _RUPEES.subn(repl, text)
    return out, n


def budget_factors(keys: Sequence[str]) -> dict[str, float]:
    """Alternately x10 and x0.1 over the sorted keys (budgets much higher and much lower)."""
    return {k: (10.0 if i % 2 == 0 else 0.1) for i, k in enumerate(sorted(keys))}


def budget_cards(reduced: Mapping[str, str], full: Mapping[str, str], factor: float) -> dict[str, Any]:
    """The pair's cards with every rupee amount changed: the full card's budget / rate cap line and the brief. The
    reduced card changes only where its brief states an amount (it has no budget line)."""
    red, n_red = change_amounts(reduced["campaign"], factor)
    ful, n_full = change_amounts(full["campaign"], factor)
    return {"reduced": {"campaign": red, "creator": reduced["creator"]},
            "full": {"campaign": ful, "creator": full["creator"]},
            "amounts_changed": {"reduced": n_red, "full": n_full}}


def has_brief_amount(reduced_campaign: str) -> bool:
    return bool(_RUPEES.search(reduced_campaign.split("Brief:", 1)[-1]))
