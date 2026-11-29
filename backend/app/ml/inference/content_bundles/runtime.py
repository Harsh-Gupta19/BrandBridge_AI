"""Production runtime of the content-understanding bundles v1.1 (D201, D202), CPU, batched.

    rt = BundleRuntime.load(bundles_dir, encoder_dir)
    results = rt.predict_batch([{"caption": "...", "stored_hashtags": [...]}, ...])

- output01: C1 (subcategory, subject tags, editorial format, intent) on the pinned base e5 with
  the LoRA update added at load time in plain PyTorch; category = the parent of C1's subcategory
  (S2) with the calibrated marginal as confidence.
- commercial_intent: A (TF-IDF + logistic regression) + the kept disclosure rule.
- language: A (char n-grams + extras) + the kept other-Indic script rule.

Every bundle file, the preprocess config and the base e5 (id, revision, weights SHA-256) are
checked before anything loads; any mismatch raises BundleError and nothing runs. No caption text
is ever logged: only counts and timings.
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.inference.content_bundles.bundle import NAMES, BundleError, verify_set
from app.ml.inference.content_bundles.decide import (
    S2_RULE,
    decide_multi,
    decide_s2,
    decide_single,
    marginal,
)
from app.ml.inference.content_bundles.parts import APart, LanguagePart
from app.ml.inference.content_bundles.rules import (
    commercial_fired,
    first_match,
    language_fired,
    load_rules,
    override,
)

logger = logging.getLogger(__name__)

DIMENSIONS = ("category", "subcategory", "subject_tags", "editorial_format", "intent",
              "commercial_intent", "language")
C1_DIMS = ("subcategory", "subject_tags", "editorial_format", "intent")
GATE_LABEL = "unclear"
PREPROCESS_FILES = ("preprocess_v2.json", "link_domains_v1.yaml", "hashtag_stoplist_v1.json",
                    "unigram_counts_v1.json.gz", "language_hashtags_v1.json",
                    "hashtag_prior_table_v1.json")


@dataclass
class PostResult:
    """One post's decisions. Single-label dims: label, confidence (calibrated), abstain,
    decided_by, rule_name. Multi-label dims: labels + raw scores."""

    gate_unclear: bool
    preprocess: dict[str, Any]
    final: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class BundleRuntime:
    manifests: dict[str, dict]
    decisions: dict[str, dict]
    assets: Any
    prior_table: dict[str, np.ndarray]
    c1: Any
    commercial: APart
    language: LanguagePart
    rulesets: dict[str, Any]
    parent: np.ndarray

    # ---- load ----

    @classmethod
    def load(cls, bundles_dir: Path, encoder_dir: Path, *, batch_size: int = 64,
             taxonomy_ids=None) -> BundleRuntime:
        from app.ml.inference.content_bundles.c1 import C1Model
        from app.ml.inference.content_bundles.preprocess import load_assets
        from app.ml.inference.content_bundles.preprocess.tokenizer import PinnedTokenizer

        bundles_dir, encoder_dir = Path(bundles_dir), Path(encoder_dir)
        manifests = verify_set(bundles_dir)
        first = bundles_dir / NAMES[0] / "preprocess_v2"
        for name in NAMES[1:]:  # every bundle carries the same preprocess files
            for fn in PREPROCESS_FILES:
                if (bundles_dir / name / "preprocess_v2" / fn).read_bytes() != (first / fn).read_bytes():
                    raise BundleError(f"{name}: preprocess file {fn} differs between bundles")
        decisions: dict[str, dict] = {}
        for name in NAMES:
            for fn in ("calibration.json", "d141_rules.json"):
                f = bundles_dir / name / fn
                if f.exists():
                    decisions.update(json.loads(f.read_text())["dimensions"])
        missing = [d for d in DIMENSIONS if d not in decisions]
        if missing:
            raise BundleError(f"no bundle covers {missing}")
        if decisions["category"].get("rule") != S2_RULE:
            raise BundleError("output01 v1.1 must decide the category by S2")
        if taxonomy_ids is not None:
            kinds = {"category": "category", "subcategory": "subcategory",
                     "subject_tags": "subject_tag", "editorial_format": "editorial_format",
                     "intent": "intent", "commercial_intent": "commercial_intent",
                     "language": "language"}
            for dim, kind in kinds.items():
                unknown = set(decisions[dim]["labels"]) - set(taxonomy_ids(kind))
                if unknown:
                    raise BundleError(f"{dim}: labels outside the taxonomy: {sorted(unknown)[:5]}")
        with gzip.open(first / "unigram_counts_v1.json.gz", "rt") as fh:
            counts = json.load(fh)
        lang_tags = [t["tag"] for t in json.loads((first / "language_hashtags_v1.json").read_text())]
        stop = json.loads((first / "hashtag_stoplist_v1.json").read_text())
        generic = [c["tag"] for c in stop.get("candidates", [])
                   if c.get("reviewed") and c.get("generic", True)]
        assets = load_assets(first, PinnedTokenizer(encoder_dir), counts, generic,
                             language_tags=lang_tags)
        table = json.loads((first / "hashtag_prior_table_v1.json").read_text())["tags"]
        c1 = C1Model(bundles_dir / "output01" / "c1", encoder_dir, batch_size=batch_size)
        for dim in ("category", *C1_DIMS):
            if c1.labels[dim] != decisions[dim]["labels"]:
                raise BundleError(f"c1 label order differs from the decisions for {dim}")
        cats, subs = decisions["category"]["labels"], decisions["subcategory"]["labels"]
        parent = np.array([cats.index(s.split("__")[0]) for s in subs])
        rulesets = {
            "commercial": load_rules(bundles_dir / "commercial_intent" / "rules" / "commercial_rules_v1.yaml"),
            "language": load_rules(bundles_dir / "language" / "rules" / "language_rules_v1.yaml"),
        }
        rt = cls(manifests, decisions, assets, {t: np.asarray(v) for t, v in table.items()}, c1,
                 APart.load(bundles_dir / "commercial_intent" / "a" / "commercial_intent"),
                 LanguagePart.load(bundles_dir / "language" / "a" / "language"), rulesets, parent)
        logger.info("content bundles v1.1 loaded: %s", {n: m["bundle_id"][:12] for n, m in manifests.items()})
        return rt

    @property
    def bundle_ids(self) -> dict[str, str]:
        return {n: m["bundle_id"] for n, m in self.manifests.items()}

    # ---- batch ----

    def preprocess(self, posts: list[dict[str, Any]]) -> pd.DataFrame:
        from app.ml.inference.content_bundles.preprocess import preprocess_post

        rows = []
        for p in posts:
            tags = p.get("stored_hashtags")
            row = preprocess_post({"caption": p.get("caption"),
                                   "stored_hashtags": list(tags) if tags is not None else None},
                                  self.assets)
            row.pop("private", None)  # raw handles and removed-line text never leave preprocess
            rows.append(row)
        return pd.DataFrame(rows)

    def _prior(self, feats: pd.DataFrame) -> np.ndarray:
        from app.ml.inference.content_bundles.preprocess.prior import post_prior

        return np.stack([post_prior(list(tags), self.prior_table, 14)[0]
                         for tags in feats.hashtags_content]).astype(np.float32)

    def raw_scores(self, feats: pd.DataFrame) -> dict[str, np.ndarray]:
        out = {"commercial_intent": self.commercial.proba(feats, self._prior(feats)),
               "language": self.language.proba(feats)}
        c = self.c1.proba(feats.model_input_256.tolist())
        for dim in C1_DIMS:
            out[dim] = c[dim]
        out["category"] = marginal(c["subcategory"], self.parent, len(self.decisions["category"]["labels"]))
        return out

    def _rule_names(self, feats: pd.DataFrame, dim: str) -> np.ndarray:
        which = "commercial" if dim == "commercial_intent" else "language"
        rs = self.rulesets[which]
        fired = (commercial_fired(feats, rs) if which == "commercial"
                 else language_fired(feats.language_input, rs))
        return first_match(fired, rs.names, set(self.decisions[dim]["rules_kept"]))

    def decide(self, feats: pd.DataFrame, raw: dict[str, np.ndarray]) -> dict[str, dict]:
        out = {}
        for dim in DIMENSIONS:
            d = self.decisions[dim]
            if dim == "category":
                out[dim] = decide_s2(raw["subcategory"], self.parent, len(d["labels"]),
                                     d["temperature"], d["tau"])
                out[dim]["rule_names"] = np.array([""] * len(feats), dtype=object)
            elif "decision_rule" in d:
                pred, thr = decide_multi(raw[dim], d["decision_rule"], dim)
                out[dim] = {"pred": pred, "thresholds": thr}
            else:
                scores = raw[dim]
                decided = np.array(["MODEL"] * len(scores), dtype=object)
                names = np.array([""] * len(scores), dtype=object)
                if d.get("rules_kept"):
                    which = "commercial" if dim == "commercial_intent" else "language"
                    names = self._rule_names(feats, dim)
                    scores, decided = override(scores, names, self.rulesets[which], d["labels"])
                out[dim] = {**decide_single(scores, decided, d["temperature"], d["tau"]),
                            "rule_names": names}
        return out

    def predict_batch(self, posts: list[dict[str, Any]]) -> list[PostResult]:
        """posts: [{caption, stored_hashtags}] -> one PostResult each (same order)."""
        if not posts:
            return []
        t0 = time.perf_counter()
        feats = self.preprocess(posts)
        raw = self.raw_scores(feats)
        dec = self.decide(feats, raw)
        out = []
        for i in range(len(posts)):
            gate = bool(feats.gate_unclear.iat[i])
            res = PostResult(gate_unclear=gate, preprocess={
                "tokens": int(feats.tokens_256.iat[i]), "body_tokens": int(feats.body_tokens.iat[i]),
                "truncated": bool(feats.truncated_256.iat[i]),
                "language_input_empty": not str(feats.language_input.iat[i] or "").strip()})
            for dim in DIMENSIONS:
                d, r = self.decisions[dim], dec[dim]
                labels = d["labels"]
                if "pred" in r:
                    chosen = np.flatnonzero(r["pred"][i])
                    order = sorted(chosen, key=lambda j: (-raw[dim][i, j], labels[j]))
                    res.final[dim] = {"labels": [labels[j] for j in order],
                                      "scores": [float(raw[dim][i, j]) for j in order],
                                      "decided_by": "MODEL", "component": d["component"]}
                    continue
                k = int(r["index"][i])
                rule = str(r["rule_names"][i]) or None
                res.final[dim] = {"label": labels[k], "confidence": float(r["confidence"][i]),
                                  "abstain": bool(r["abstain"][i]),
                                  "decided_by": str(r["decided_by"][i]), "rule_name": rule,
                                  "component": d["component"],
                                  "calibrated": {lab: float(p) for lab, p in zip(labels, r["calibrated"][i], strict=True)}}
            cat_raw = raw["category"][i]
            top = np.argsort(-cat_raw)[:3]
            res.final["category"]["top3"] = [{"id": self.decisions["category"]["labels"][j],
                                              "score": float(cat_raw[j])} for j in top]
            out.append(res)
        logger.info("content bundles v1.1: %d posts in %.1f s", len(posts), time.perf_counter() - t0)
        return out
