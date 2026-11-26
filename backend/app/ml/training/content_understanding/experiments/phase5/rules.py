"""Phase 5 rules: commercial intent (disclosure, affiliate, self-selling) and language scripts.

Rules read pinned YAML files (sha256 recorded in every run); first match wins, in file order.
A rule is kept if its validation precision (point estimate) is >= 0.90; the creator-bootstrap
95% interval is always reported and the rule is flagged when its lower bound is < 0.90 (D112).
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import regex
import yaml

from app.ml.training.content_understanding.experiments.data import script_shares

CONFIG = Path(__file__).resolve().parents[2] / "config"
COMMERCIAL_RULES = CONFIG / "commercial_rules_v1.yaml"
LANGUAGE_RULES = CONFIG / "language_rules_v1.yaml"
KEEP_PRECISION = 0.90
NO_RULE = ""


@dataclass(frozen=True)
class RuleSet:
    version: str
    sha256: str
    rules: tuple[dict[str, Any], ...]

    @property
    def names(self) -> list[str]:
        return [r["name"] for r in self.rules]

    def label_of(self, name: str) -> str:
        return next(r["label"] for r in self.rules if r["name"] == name)


def load_rules(path: Path) -> RuleSet:
    raw = Path(path).read_bytes()
    cfg = yaml.safe_load(raw)
    return RuleSet(cfg["version"], hashlib.sha256(raw).hexdigest(), tuple(cfg["rules"]))


def _any_pattern(texts: pd.Series, patterns: list[str]) -> np.ndarray:
    if not patterns:
        return np.zeros(len(texts), bool)
    compiled = [regex.compile(p) for p in patterns]
    return np.array([any(c.search(t) for c in compiled) for t in texts.fillna("")], bool)


def _any_count(frame: pd.DataFrame, columns: list[str]) -> np.ndarray:
    out = np.zeros(len(frame), bool)
    for c in columns:
        out |= frame[c].to_numpy(dtype=float) > 0
    return out


def commercial_fired(frame: pd.DataFrame, rules: RuleSet) -> pd.DataFrame:
    """Which rules match each post (independently of order). Needs body_clean,
    hashtags_disclosure and the typed-link counts / affiliate_flag columns named in the file."""
    out = {}
    body = frame.body_clean
    tags = frame.hashtags_disclosure
    for r in rules.rules:
        hit = np.zeros(len(frame), bool)
        if r.get("hashtags"):
            wanted = set(r["hashtags"])
            hit |= np.array(
                [any(h in wanted for h in (hs if hs is not None else [])) for hs in tags]
            )
        hit |= _any_pattern(body, r.get("patterns", []))
        hit |= _any_count(frame, r.get("link_counts", []) + r.get("flags", []))
        for combo in r.get("combos", []):
            context = _any_count(frame, combo.get("link_counts", [])) | _any_pattern(
                body, combo.get("context_patterns", [])
            )
            hit |= _any_pattern(body, combo["patterns"]) & context
        out[r["name"]] = hit
    return pd.DataFrame(out, index=frame.index)


def language_fired(texts: pd.Series, rules: RuleSet) -> pd.DataFrame:
    """Script rules on letter shares of `texts` (language_input)."""
    shares = np.array([script_shares(t) for t in texts.fillna("")])  # devanagari, latin, other
    dev, lat, oth = shares[:, 0], shares[:, 1], shares[:, 2]
    letters = np.array([bool(regex.search(r"\p{L}", t)) for t in texts.fillna("")])
    out = {}
    for r in rules.rules:
        hit = np.ones(len(texts), bool)
        if r.get("no_letters"):
            hit &= ~letters
        else:
            hit &= letters
        if "min_other_indic" in r:
            hit &= oth >= r["min_other_indic"]
        if "min_devanagari" in r:
            hit &= dev >= r["min_devanagari"]
        if "max_devanagari" in r:
            hit &= dev < r["max_devanagari"]
        if "min_latin" in r:
            hit &= lat >= r["min_latin"]
        out[r["name"]] = hit
    return pd.DataFrame(out, index=texts.index)


def first_match(fired: pd.DataFrame, order: list[str], kept: set[str] | None = None) -> np.ndarray:
    """rule_name per post: the first rule (in `order`, among `kept`) that matches, else ''."""
    names = np.full(len(fired), NO_RULE, dtype=object)
    for name in order:
        if kept is not None and name not in kept:
            continue
        free = names == NO_RULE
        names[free & fired[name].to_numpy()] = name
    return names


def precision_ci(
    hit: np.ndarray,
    correct: np.ndarray,
    weights: np.ndarray,
    creators: np.ndarray,
    *,
    n_boot: int = 1000,
    seed: int = 20261126,
) -> dict[str, Any]:
    """Weighted precision of a rule (correct / fired) with a creator-bootstrap 95% interval."""
    hit, correct = hit.astype(bool), correct.astype(bool)
    n_fired = int(hit.sum())
    if n_fired == 0:
        return {"fired": 0, "precision": None, "ci95": [None, None], "correct": 0}
    codes, inv = np.unique(creators[hit], return_inverse=True)
    w = weights[hit]
    num = np.bincount(inv, weights=w * correct[hit], minlength=len(codes))
    den = np.bincount(inv, weights=w, minlength=len(codes))
    rng = np.random.default_rng(seed)
    mult = rng.multinomial(len(codes), np.full(len(codes), 1 / len(codes)), size=n_boot)
    boot = (mult @ num) / np.maximum(mult @ den, 1e-12)
    return {
        "fired": n_fired,
        "correct": int(correct[hit].sum()),
        "creators": int(len(codes)),
        "precision": float(num.sum() / den.sum()),
        "ci95": [float(np.quantile(boot, 0.025)), float(np.quantile(boot, 0.975))],
    }


def keep_decision(p: dict[str, Any]) -> dict[str, Any]:
    """D112: kept if precision >= 0.90; flagged when the interval's lower bound is < 0.90."""
    kept = p["precision"] is not None and p["precision"] >= KEEP_PRECISION
    flag = kept and p["ci95"][0] is not None and p["ci95"][0] < KEEP_PRECISION
    return {**p, "kept": bool(kept), "flag_lower_bound": bool(flag)}


def evaluate_rules(
    frame: pd.DataFrame, fired: pd.DataFrame, rules: RuleSet, dimension: str
) -> dict[str, Any]:
    """Per rule, as applied (first match among all rules, in file order): precision for its label
    on `frame` (labelled posts of the dimension), weighted by the prose weights."""
    names = first_match(fired, rules.names)
    gold = frame[dimension].to_numpy()
    w = frame.sample_weight.to_numpy(float)
    cr = frame.creator_pid.to_numpy()
    out = {}
    for name in rules.names:
        hit = names == name
        res = precision_ci(hit, gold == rules.label_of(name), w, cr)
        res["matched_any_order"] = int(fired[name].sum())
        res["label"] = rules.label_of(name)
        out[name] = keep_decision(res)
    return out


def rule_scores(names: np.ndarray, rules: RuleSet, labels: list[str]) -> np.ndarray:
    """One-hot scores for posts a kept rule decided (zeros elsewhere)."""
    out = np.zeros((len(names), len(labels)))
    idx = {lab: i for i, lab in enumerate(labels)}
    for i, n in enumerate(names):
        if n:
            out[i, idx[rules.label_of(n)]] = 1.0
    return out


def override(model_scores: np.ndarray, names: np.ndarray, rules: RuleSet, labels: list[str]):
    """Rules decide where a kept rule fired (decided_by RULE), the model elsewhere (MODEL)."""
    fired = names != NO_RULE
    out = np.asarray(model_scores, dtype=float).copy()
    out[fired] = rule_scores(names[fired], rules, labels)
    return out, np.where(fired, "RULE", "MODEL")
