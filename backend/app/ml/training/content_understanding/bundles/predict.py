"""Local loader and predict function (CPU, no server) over the three bundles (D189, D190).

    pipe = Pipeline.load(BUNDLES / "output01", BUNDLES / "commercial_intent",
                         BUNDLES / "language", encoder_dir=ENCODER)
    out = pipe.predict("caption …", platform="YOUTUBE", stored_hashtags=[...])

caption (+ platform, stored hashtags) → preprocess_v2 → per dimension the component the record
selected (A: category, commercial_intent, language; C1: subcategory, subject_tags,
editorial_format, intent) → kept rules (disclosure, other-Indic script) → temperature → abstain
(τ) / D141 decision rules → 7 final labels with confidence, decided_by and component, plus every
intermediate output (`trace`). Category `unclear` comes from the preprocess rule gate.

Every file is checked against its bundle's SHA256SUMS and manifest before anything loads; the
pinned base encoder, preprocess config, rule files and selection record are checked by hash too.
Any mismatch raises BundleError and nothing runs.
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp

from app.ml.training.content_understanding.bundles.components import LinearPart, Scaler, TfidfPart
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments.labels import MAX_LABELS, spec

DIMENSIONS = ("category", "subcategory", "subject_tags", "editorial_format", "intent",
              "commercial_intent", "language")  # fmt: skip
BUNDLE_KIND = "content_understanding_bundle_v1"
GATE_LABEL = "unclear"


class BundleError(RuntimeError):
    """A bundle file is missing or differs from its recorded hash."""


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_bundle(folder: Path) -> dict:
    """SHA256SUMS covers every file; the manifest's component hashes agree with it."""
    folder = Path(folder)
    sums_file = folder / "SHA256SUMS"
    if not sums_file.exists():
        raise BundleError(f"{folder.name}: no SHA256SUMS")
    sums = {}
    for line in sums_file.read_text().splitlines():
        digest, name = line.split(None, 1)
        sums[name] = digest
    present = {str(p.relative_to(folder)) for p in folder.rglob("*")
               if p.is_file() and p != folder / "SHA256SUMS" and not p.name.startswith(".")}  # fmt: skip
    if present != set(sums):
        raise BundleError(f"{folder.name}: files differ from SHA256SUMS "
                          f"(extra {sorted(present - set(sums))[:3]}, missing {sorted(set(sums) - present)[:3]})")  # fmt: skip
    for name, digest in sums.items():
        if sha256(folder / name) != digest:
            raise BundleError(f"{folder.name}: {name} changed")
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("kind") != BUNDLE_KIND:
        raise BundleError(f"{folder.name}: not a {BUNDLE_KIND}")
    for comp in manifest["components"]:
        for name, digest in comp["files"].items():
            if sums.get(name) != digest:
                raise BundleError(f"{folder.name}: manifest hash differs for {name}")
    return manifest


# ---------- components ----------


@dataclass
class APart:
    """A for category / commercial_intent: word + char TF-IDF of model_input_256 + structured."""

    dim: str
    labels: list[str]
    word: TfidfPart
    char: TfidfPart
    scaler: Scaler
    linear: LinearPart

    @classmethod
    def load(cls, folder: Path) -> "APart":
        meta = json.loads((folder / "component.json").read_text())
        return cls(meta["dimension"], meta["labels"], TfidfPart.load(folder, "tfidf_word"),
                   TfidfPart.load(folder, "tfidf_char"), Scaler.load(folder, "structured_scaler"),
                   LinearPart.load(folder, "linear"))  # fmt: skip

    def proba(self, feats: pd.DataFrame, prior: np.ndarray) -> np.ndarray:
        texts = feats.model_input_256.to_numpy()
        S = structured_rows(feats, prior)
        X = sp.hstack([self.word.transform(texts), self.char.transform(texts),
                       sp.csr_matrix(self.scaler.apply(S))], format="csr", dtype=np.float32)  # fmt: skip
        return self.linear.proba(X)


@dataclass
class LanguagePart:
    labels: list[str]
    char: TfidfPart
    scaler: Scaler
    linear: LinearPart
    lexicon: dict[str, float]

    @classmethod
    def load(cls, folder: Path) -> "LanguagePart":
        meta = json.loads((folder / "component.json").read_text())
        lex_file = folder / "romanised_hindi_v1.json"
        if sha256(lex_file) != meta["lexicon_sha256"]:
            raise BundleError("romanised-Hindi word list differs from its recorded hash")
        lex = json.loads(lex_file.read_text(encoding="utf-8"))["words"]
        return cls(meta["labels"], TfidfPart.load(folder, "tfidf_char"),
                   Scaler.load(folder, "extras_scaler"), LinearPart.load(folder, "linear"), lex)  # fmt: skip

    def extras(self, feats: pd.DataFrame) -> np.ndarray:
        import regex

        from app.ml.training.content_understanding.experiments.phase5 import language as LANG

        texts = feats.language_input.fillna("")
        sh = np.array([D.script_shares(t) for t in texts]).reshape(len(texts), 3)
        no_letters = np.array([not regex.search(r"\p{L}", t) for t in texts], dtype=float)
        ratio = np.array([LANG.ratio(t, self.lexicon) for t in texts])
        return np.column_stack([ratio, feats.has_language_hashtag.to_numpy(float), sh,
                                no_letters]).astype(np.float32)  # fmt: skip

    def proba(self, feats: pd.DataFrame) -> np.ndarray:
        texts = feats.language_input.fillna("").to_numpy()
        X = sp.hstack([self.char.transform(texts), sp.csr_matrix(self.scaler.apply(self.extras(feats)))],
                      format="csr", dtype=np.float32)  # fmt: skip
        return self.linear.proba(X)


def structured_rows(feats: pd.DataFrame, prior: np.ndarray) -> np.ndarray:
    """experiments.data.structured for posts outside the frame (category / commercial)."""
    f = feats.copy()
    shares = np.array([D.script_shares(t) for t in f.body_clean]).reshape(len(f), 3)
    for i, k in enumerate(D.SCRIPTS):
        f[f"script_{k}"] = shares[:, i]
    cols = []
    for c in D.STRUCTURED:
        x = f[c].to_numpy(dtype=np.float32)
        cols.append(np.log1p(x) if c.startswith(("n_", "mention", "body_tokens", "chars")) else x)
    return np.hstack([np.column_stack(cols), prior]).astype(np.float32)


class C1Part:
    """The C1 bundle (LoRA e5-small, six heads), CPU fp32."""

    def __init__(self, folder: Path, encoder_dir: Path):
        import torch
        from transformers import AutoTokenizer

        from app.ml.training.content_understanding.model_c.export import load_bundle

        torch.set_grad_enabled(False)
        self.model, self.cfg = load_bundle(folder, encoder_dir)  # checks SHA256SUMS + base weights
        self.tokenizer = AutoTokenizer.from_pretrained(str(encoder_dir), local_files_only=True)

    def proba(self, texts: list[str], batch_size: int = 64) -> dict[str, np.ndarray]:
        import torch

        with torch.inference_mode():  # any thread: a server runs requests in worker threads
            return self._proba(texts, batch_size)

    def _proba(self, texts: list[str], batch_size: int) -> dict[str, np.ndarray]:
        import torch

        from app.ml.training.content_understanding.model_c.model import head_scores

        enc = self.tokenizer(list(texts), truncation=True, max_length=self.cfg.max_length)[
            "input_ids"
        ]
        order = np.argsort([len(x) for x in enc], kind="stable")
        parts: dict[str, list] = {h: [] for h in self.cfg.heads}
        pad = self.tokenizer.pad_token_id
        for start in range(0, len(order), batch_size):
            idx = order[start : start + batch_size]
            n = max(len(enc[i]) for i in idx)
            ids = np.full((len(idx), n), pad, dtype=np.int64)
            mask = np.zeros((len(idx), n), dtype=np.int64)
            for r, i in enumerate(idx):
                ids[r, : len(enc[i])] = enc[i]
                mask[r, : len(enc[i])] = 1
            logits = self.model(torch.from_numpy(ids), torch.from_numpy(mask))
            for h, v in head_scores(logits).items():
                parts[h].append(v)
        back = np.empty(len(order), dtype=np.int64)
        back[order] = np.arange(len(order))
        return {h: np.concatenate(v)[back] for h, v in parts.items()}


# ---------- decisions ----------


def decide_single(probs: np.ndarray, decided: np.ndarray, temperature: float, tau: float) -> dict:
    from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL

    cal = CAL.apply_temperature(probs, temperature)
    k = cal.argmax(1)
    conf = cal[np.arange(len(cal)), k]
    return {"index": k, "confidence": conf, "raw_confidence": probs[np.arange(len(probs)), k],
            "abstain": conf < tau, "calibrated": cal, "decided_by": decided}  # fmt: skip


def decide_multi(
    scores: np.ndarray, rule: str, fitted: dict, dim: str
) -> tuple[np.ndarray, np.ndarray]:
    """D141 decision rule (fitted on all validation) + the evaluation cap (MAX_LABELS)."""
    from app.ml.training.content_understanding.experiments import decision_rules as DR

    fitted = {k: (np.asarray(v, float) if isinstance(v, list) else v) for k, v in fitted.items()}
    thr = DR.apply_rule(rule, fitted, scores)
    pred = scores >= thr
    k = MAX_LABELS.get(dim)
    if k:
        top = np.argsort(-scores, axis=1)[:, :k]
        keep = np.zeros_like(pred)
        np.put_along_axis(keep, top, True, axis=1)
        pred &= keep
    return pred, thr


@dataclass
class Pipeline:
    bundles: dict[str, dict]  # bundle name -> manifest
    folders: dict[str, Path]
    decisions: dict[str, dict]  # dimension -> system, temperature, tau, rule, ...
    assets: Any
    prior_table: dict[str, list[float]]
    a: dict[str, APart] = field(default_factory=dict)
    language: LanguagePart | None = None
    c1: C1Part | None = None
    rulesets: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, *folders: Path, encoder_dir: Path) -> "Pipeline":
        from app.ml.training.content_understanding.experiments.phase5 import rules as R
        from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
        from app.ml.training.content_understanding.preprocess import (
            CONFIG_SHA256,
            DOMAINS_SHA256,
            load_assets,
        )
        from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

        manifests, paths, decisions = {}, {}, {}
        for f in folders:
            m = verify_bundle(Path(f))
            if m["record_sha256"] != TR.RECORD_SHA256:
                raise BundleError(f"{m['name']}: built from another selection record")
            manifests[m["name"]], paths[m["name"]] = m, Path(f)
            for fn in ("calibration.json", "d141_rules.json"):
                fp = Path(f) / fn
                if fp.exists():
                    for dim, d in json.loads(fp.read_text())["dimensions"].items():
                        decisions[dim] = {**d, "bundle": m["name"]}
        first = paths[next(iter(paths))]
        pre = first / "preprocess_v2"
        if (
            sha256(pre / "preprocess_v2.json") != CONFIG_SHA256
            or sha256(pre / "link_domains_v1.yaml") != DOMAINS_SHA256
        ):
            raise BundleError("bundled preprocess_v2 config differs from the pinned version")
        for name, p in paths.items():  # every bundle carries the same preprocess files
            for fn in ("preprocess_v2.json", "link_domains_v1.yaml", "hashtag_stoplist_v1.json"):
                if sha256(p / "preprocess_v2" / fn) != sha256(pre / fn):
                    raise BundleError(f"{name}: preprocess file {fn} differs between bundles")
        ref = json.loads((Path(encoder_dir) / "encoder_reference.json").read_text())
        for name, m in manifests.items():
            if m["base_encoder"]["revision"] != ref.get("encoder_revision"):
                raise BundleError(f"{name}: encoder folder is not the pinned base")
        import gzip

        with gzip.open(pre / "unigram_counts_v1.json.gz", "rt") as fh:
            counts = json.load(fh)
        lang_tags = [t["tag"] for t in json.loads((pre / "language_hashtags_v1.json").read_text())]
        stop = json.loads((pre / "hashtag_stoplist_v1.json").read_text())
        generic = [
            c["tag"]
            for c in stop.get("candidates", [])
            if c.get("reviewed") and c.get("generic", True)
        ]
        assets = load_assets(
            PinnedTokenizer(Path(encoder_dir)), counts, generic, language_tags=lang_tags
        )
        table = json.loads((pre / "hashtag_prior_table_v1.json").read_text())
        pipe = cls(manifests, paths, decisions, assets, table["tags"])
        for name, p in paths.items():
            comps = {c["name"]: c for c in manifests[name]["components"]}
            for dim in ("category", "commercial_intent"):
                if f"a_{dim}" in comps:
                    pipe.a[dim] = APart.load(p / "a" / dim)
            if "a_language" in comps:
                pipe.language = LanguagePart.load(p / "a" / "language")
            if "c1" in comps:
                pipe.c1 = C1Part(p / "c1", Path(encoder_dir))
            for which in ("commercial", "language"):
                f = p / "rules" / f"{which}_rules_v1.yaml"
                if f.exists():
                    pipe.rulesets[which] = R.load_rules(f)
        missing = [d for d in DIMENSIONS if d not in decisions]
        if missing:
            raise BundleError(f"no bundle covers {missing}")
        return pipe

    # ---- batch (validation check) ----

    def preprocess(self, posts: pd.DataFrame) -> pd.DataFrame:
        from app.ml.training.content_understanding.preprocess import preprocess_post

        rows = []
        for r in posts.itertuples(index=False):
            tags = getattr(r, "stored_hashtags", None)
            row = preprocess_post({"caption": r.caption,
                                   "stored_hashtags": list(tags) if tags is not None else None}, self.assets)  # fmt: skip
            row["post_id"] = r.post_id
            rows.append(row)
        return pd.DataFrame(rows)

    def prior(self, feats: pd.DataFrame) -> np.ndarray:
        from app.ml.training.content_understanding.preprocess import learn

        table = {t: np.asarray(v) for t, v in self.prior_table.items()}
        return np.stack([learn._post_prior(list(tags), table, 14)[0] for tags in feats.hashtags_content]
                        ).astype(np.float32)  # fmt: skip

    def raw_scores(self, feats: pd.DataFrame) -> dict[str, np.ndarray]:
        prior = self.prior(feats)
        out = {dim: part.proba(feats, prior) for dim, part in self.a.items()}
        if self.language is not None:
            out["language"] = self.language.proba(feats)
        if self.c1 is not None:
            c = self.c1.proba(feats.model_input_256.tolist())
            for dim in ("subcategory", "subject_tags", "editorial_format", "intent"):
                out[dim] = c[dim]
        return out

    def rule_names(self, feats: pd.DataFrame, dim: str) -> np.ndarray:
        from app.ml.training.content_understanding.experiments.phase5 import rules as R

        which = "commercial" if dim == "commercial_intent" else "language"
        rs = self.rulesets[which]
        fired = (
            R.commercial_fired(feats, rs)
            if which == "commercial"
            else R.language_fired(feats.language_input, rs)
        )
        return R.first_match(fired, rs.names, set(self.decisions[dim]["rules_kept"]))

    def decide_one(self, dim: str, feats: pd.DataFrame, scores: np.ndarray) -> dict:
        """Record decisions for one dimension: rules → temperature → τ, or the D141 rule."""
        from app.ml.training.content_understanding.experiments.phase5 import rules as R

        d, s = self.decisions[dim], spec(dim)
        res: dict[str, Any] = {"component": d["component"], "raw": scores}
        if s.multi:
            pred, thr = decide_multi(
                scores, d["decision_rule"]["rule"], d["decision_rule"]["fitted"], dim
            )
            res.update(pred=pred, thresholds=thr, decided_by=np.array(["MODEL"] * len(scores)))
            return res
        sc = scores
        decided = np.array(["MODEL"] * len(sc), dtype=object)
        names = np.array([""] * len(sc), dtype=object)
        if d.get("rules_kept"):
            which = "commercial" if dim == "commercial_intent" else "language"
            names = self.rule_names(feats, dim)
            sc, decided = R.override(sc, names, self.rulesets[which], list(s.labels))
        res.update(
            decide_single(sc, decided, d["temperature"], d["tau"]), rule_names=names, after_rules=sc
        )
        return res

    def decide(self, feats: pd.DataFrame, raw: dict[str, np.ndarray]) -> dict[str, dict]:
        return {dim: self.decide_one(dim, feats, raw[dim]) for dim in DIMENSIONS}

    def run(
        self, posts: pd.DataFrame
    ) -> tuple[pd.DataFrame, dict[str, np.ndarray], dict[str, dict]]:
        """posts: post_id, caption, platform, stored_hashtags. Returns (features, raw, decisions)."""
        feats = self.preprocess(posts)
        raw = self.raw_scores(feats)
        return feats, raw, self.decide(feats, raw)

    # ---- one caption, with its trace ----

    def predict(self, caption: str, *, platform: str = "YOUTUBE", stored_hashtags=None) -> dict:
        from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB

        post = pd.DataFrame([{"post_id": "caption", "caption": caption, "platform": platform,
                              "stored_hashtags": stored_hashtags}])  # fmt: skip
        feats, raw, dec = self.run(post)
        row = feats.iloc[0]
        prep = PB.walkthrough_steps(
            caption, row, row["private"]["removed_lines"], links_masked=False
        )
        prep.update(tokens=int(row.tokens_256), model_input=row.model_input_256,
                    affiliate_flag=bool(row.affiliate_flag), hashtag_prior_tags_used=int(
                        sum(t in self.prior_table for t in set(row.hashtags_content))))  # fmt: skip
        final, models, decide = {}, {}, {}
        for dim in DIMENSIONS:
            s, d, r = spec(dim), self.decisions[dim], dec[dim]
            labels = list(s.labels)
            top = np.argsort(-raw[dim][0])[:3]
            models[dim] = {"component": d["component"],
                           "top3_raw": [[labels[j], float(raw[dim][0, j])] for j in top]}  # fmt: skip
            if s.multi:
                scores, thr, pred = raw[dim][0], r["thresholds"][0], r["pred"][0]
                passing = [j for j in np.argsort(-scores) if scores[j] >= thr[j]]
                models[dim]["vs_threshold"] = [
                    {"label": labels[j], "score": float(scores[j]), "threshold": float(thr[j]),
                     "kept": bool(pred[j])} for j in list(passing) + [j for j in np.argsort(-scores)[:5] if j not in passing]
                ][:8]  # fmt: skip
                chosen = [labels[j] for j in np.flatnonzero(pred)]
                decide[dim] = {"rule": d["decision_rule"]["rule"], "cap": MAX_LABELS.get(dim)}
                final[dim] = {"labels": chosen, "decided_by": "MODEL", "component": d["component"],
                              "scores": {lab: float(scores[labels.index(lab)]) for lab in chosen}}  # fmt: skip
                continue
            k = int(r["index"][0])
            rule = str(r["rule_names"][0]) or None
            decide[dim] = {"rule_fired": rule, "rule_label": labels[k] if rule else None,
                           "temperature": d["temperature"], "raw_confidence": float(raw[dim][0].max()),
                           "after_rules_confidence": float(r["after_rules"][0].max()),
                           "calibrated_confidence": float(r["confidence"][0]), "tau": d["tau"],
                           "abstain": bool(r["abstain"][0])}  # fmt: skip
            final[dim] = {"label": labels[k], "confidence": float(r["confidence"][0]),
                          "abstain": bool(r["abstain"][0]), "decided_by": str(r["decided_by"][0]),
                          "component": d["component"]}  # fmt: skip
        if bool(row.gate_unclear):
            final["category"] = {**final["category"], "label": GATE_LABEL, "decided_by": "RULE",
                                 "abstain": False, "note": "rule gate: no letters after cleanup"}  # fmt: skip
            decide["category"]["gate_unclear"] = True
        return {"platform": platform, "prepare": prep, "models": models, "decide": decide,
                "final": final, "bundles": {n: m["bundle_id"] for n, m in self.bundles.items()}}  # fmt: skip
