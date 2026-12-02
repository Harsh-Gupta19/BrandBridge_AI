"""Monastery Phase B data (D185, D186): taxonomy, pipeline map and the walkthrough steps.

    OUTPUT01_ENCODER_DIR=<pinned encoder folder> python -m \
        app.ml.training.content_understanding.experiments.phase10.phase_b

writes two local caches that snapshot v9 reads (no metric changes):

- `phase10/per_label_validation.json`: the chosen system's per-label F1 on VALIDATION, from the
  stored Phase 9 refit predictions with the record's rules and decision rules (the same scoring
  as the selection; the pooled primary is checked against the record). Per-label test F1 was not
  computed in the one-time test run and is not computed now (the test split is not read again).
- `phase10/synthetic_walkthrough.json`: synthetic captions (written for this file, D105) run
  through the real preprocess_v2, step by step. Links become `[link]` and handles `@user` in the
  stored text, so the snapshot stays free of links and handles.

The taxonomy section reads the pinned taxonomy (SHA-256 checked) and the committed support policy
(`support_policy_v1.json`: posts / creators per split, trainable / measurable); the map is written
by hand and quotes only numbers already in the final report.
"""

import gzip
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from app.ml.training.content_understanding import CONFIG_DIR
from app.ml.training.content_understanding.embed import _cues_from_regex
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, KIND, PRIMARY
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.taxonomy import (
    GATE_CATEGORY,
    TAXONOMY_FILE,
    TAXONOMY_SHA256,
    load_taxonomy,
)

LOCAL = ROOT / "data/content_understanding"
DOCS = ROOT / "docs/ml/content-understanding"
CACHE = LOCAL / "phase10"
PER_LABEL = CACHE / "per_label_validation.json"
WALKTHROUGH = CACHE / "synthetic_walkthrough.json"
SUPPORT = DOCS / "support_policy_v1.json"
FEATURES = LOCAL / "features/preprocess_v2"
QUERY = "query: "
LINK = re.compile(r'(?i)(?:https?://|www\.)[^\s<>"\']+')
HANDLE = re.compile(r"(?<![\w.])@(?!user\b)[A-Za-z0-9_.]{2,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def mask(text: str | None, links: bool = False) -> str:
    """Handles and emails -> @user; with `links`, links -> [link] (for committed text)."""
    if not text:
        return ""
    text = HANDLE.sub("@user", EMAIL.sub("@user", text))
    return LINK.sub("[link]", text) if links else text


def _list(v: Any) -> list:
    return [] if v is None else list(v)


# ---------- taxonomy ----------


def taxonomy_pin() -> dict:
    """Both copies of the taxonomy must match the pin (load_taxonomy checks the config copy)."""
    load_taxonomy()
    copy = LOCAL / "dataset_v1" / TAXONOMY_FILE.name
    copy_sha = hashlib.sha256(copy.read_bytes()).hexdigest() if copy.exists() else None
    if copy_sha not in (None, TAXONOMY_SHA256):
        raise SystemExit("dataset_v1 taxonomy copy differs from the pinned taxonomy")
    return {"file": TAXONOMY_FILE.name, "sha256": TAXONOMY_SHA256,
            "dataset_copy_matches": copy_sha == TAXONOMY_SHA256 if copy_sha else None}  # fmt: skip


def commercial_cues() -> dict[str, dict]:
    rules = yaml.safe_load((CONFIG_DIR / "commercial_rules_v1.yaml").read_text())["rules"]
    out = {}
    for r in rules:
        words = ["#" + h for h in r.get("hashtags", [])]
        words += [re.sub(r"\(\?i\)|\\b|\\s\+|\\s\?|[()?]", " ", p).split("|")[0].strip()
                  for p in r.get("patterns", [])]  # fmt: skip
        out[r["label"]] = {"cues": [" ".join(w.split()) for w in words], "rule": r["name"]}
    return out


LANGUAGE_CUES = {
    "other_indian_languages_and_dialects": "Script rule L_other_indic: ≥ 30% of letters in another Indic script (kept).",
    "hindi": "Script rule L_devanagari: ≥ 90% Devanagari letters (not kept; precision < 0.90).",
    "hinglish": "Script rule L_mixed: 10–60% Devanagari with Latin letters (not kept).",
    "unclear": "Script rule L_no_letters: no letters at all (not kept).",
}


def cues_of(term: dict, children: dict[str, list[str]], commercial: dict) -> tuple[list[str], str]:
    rules = term.get("rules") or {}
    kind = term["kind"]
    if kind in ("subject_tag", "editorial_format"):
        return _cues_from_regex(rules.get("regex") or rules.get("topic_regex")), "taxonomy regex"
    if kind == "category":
        return children.get(term["id"], []), "subcategory names (as in Z)"
    if kind == "commercial_intent" and term["id"] in commercial:
        c = commercial[term["id"]]
        return c["cues"], f"rule {c['rule']}"
    if kind == "language" and term["id"] in LANGUAGE_CUES:
        return [], LANGUAGE_CUES[term["id"]]
    return [], "none"


def taxonomy_section(per_label: dict | None, support: dict | None = None) -> dict:
    """Every label of the pinned taxonomy with its support and the chosen system's F1."""
    support = support or json.loads(SUPPORT.read_text())
    terms = load_taxonomy()["terms"]
    names = {t["id"]: t["name"] for t in terms}
    children: dict[str, list[str]] = {}
    for t in terms:
        if t["kind"] == "subcategory" and t["parent_id"]:
            children.setdefault(t["parent_id"], []).append(t["name"])
    commercial = commercial_cues()
    dims: dict[str, Any] = {}
    for dim in DIMENSIONS:
        kind = KIND[dim]
        pl = (per_label or {}).get(dim, {})
        f1 = {r["label"]: r for r in pl.get("per_label", [])}
        rows = []
        for t in (x for x in terms if x["kind"] == kind):
            sp = support["dimensions"][dim].get(t["id"])
            cues, cue_source = cues_of(t, children, commercial)
            gate = dim in ("category", "intent") and t["id"] == GATE_CATEGORY
            row = {
                "id": t["id"], "name": t["name"], "dimension": dim,
                "parent": t["parent_id"], "parent_name": names.get(t["parent_id"]),
                "definition": t["definition"], "cues": cues[:20], "cue_source": cue_source,
                "definition_status": (t.get("rules") or {}).get("definition_status", "final"),
                "head_class": not gate,
                "train": sp["train"] if sp else None,
                "validation": sp["validation"] if sp else None,
                "test": sp["test"] if sp else None,
                "trainable": sp["trainable"] if sp else False,
                "measurable": sp["measurable"] if sp else False,
                "low_support": bool(sp) and not sp["measurable"],
                "f1_validation": f1[t["id"]]["f1"] if t["id"] in f1 else None,
                "f1_test": None,
            }  # fmt: skip
            if gate:
                row["note"] = "Rule-gate label, not a trained class; not in the support policy."
            rows.append(row)
        dims[dim] = {
            "labels": rows,
            "chosen_system": pl.get("system"),
            "primary_metric": PRIMARY[dim],
            "validation_primary": pl.get("primary"),
            "record_primary": pl.get("record_primary"),
        }
    return {
        "pin": taxonomy_pin(),
        "support_policy": support["policy"],
        "notes": [
            "Measurable: ≥ 20 posts from ≥ 5 creators in validation and in test; trainable: ≥ 50 "
            "posts from ≥ 10 creators in train. Low support = trainable or not, but not measurable.",
            "Posts and creators per split come from support_policy_v1.json (computed at the freeze).",
            "Validation F1: the chosen system (record v1) on all validation posts labelled for the "
            "dimension, with its rules and decision rules, creator-weighted as in the report.",
            "Test F1 per label was not computed in the one-time test run (only pooled and "
            "per-platform scores); it is left empty rather than recomputed from the test split.",
            "Definitions of subcategories and subject tags are draft d1 (review pending).",
        ],
        "dimensions": dims,
    }


# ---------- per-label validation F1 (local cache) ----------


def per_label_validation() -> dict:
    """Chosen system per dimension, scored like phase9.select (rules, D141 cross-fitted rule)."""
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments import decision_rules as DR
    from app.ml.training.content_understanding.experiments import metrics as M
    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase3 import DATASET
    from app.ml.training.content_understanding.experiments.phase5 import rules as R
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
    from app.ml.training.content_understanding.experiments.phase10 import validation_page as VP

    rec = TR.locked_record()
    ds = load_dataset(DATASET, ("validation",))  # validation only
    feats = pd.read_parquet(FEATURES / "features_trainval.parquet")
    frame = ds.merge(feats[["post_id"] + [c for c in feats.columns if c not in ds.columns]],
                     on="post_id", how="left", validate="one_to_one")  # fmt: skip
    frame = frame.sort_values("post_id").reset_index(drop=True)
    out: dict[str, Any] = {"record_sha256": TR.RECORD_SHA256, "split": "validation"}
    for dim in DIMENSIONS:
        s = spec(dim)
        sel = rec["selection"][TR.SELECTION]["final"][dim]["system"]
        c = next(x for x in rec["systems"][dim] if x["name"] == sel)
        f = frame[s.mask(frame)].reset_index(drop=True)
        file = (
            "predictions_val.parquet"
            if "_C_" not in c["run_id"]
            else f"predictions_val_{dim}.parquet"
        )
        sc = VP._scores(c["run_id"], file, f, dim)
        if dim in ("commercial_intent", "language"):
            which = "commercial" if dim == "commercial_intent" else "language"
            rs, names = TR._rule_names(f, which, rec["rules"][which]["kept"])
            sc, _ = R.override(sc, names, rs, list(s.labels))
        thr = None
        if s.multi:
            thr, _ = DR.cross_fit_rule(c["decision_rule"]["rule"], s, f, sc)
        ev = M.evaluate(s, f, sc, thr, n_boot=1)
        primary = ev["subsets"]["pooled"][PRIMARY[dim]]["value"]
        out[dim] = {
            "system": sel,
            "posts": ev["posts"],
            "creators": ev["creators"],
            "primary": primary,
            "record_primary": c["primary"],
            "matches_record": bool(abs(primary - c["primary"]) < 1e-6),
            "per_label": ev["per_label"],
        }
    return out


# ---------- pipeline map (hand-written; numbers from final_report.md only) ----------

MAP_NODES: list[dict[str, Any]] = [
    {"id": "caption", "label": "Caption", "group": "input",
     "text": "A post's caption and its stored hashtags: the only input. No images, audio or "
             "engagement numbers are used.",
     "links": ["data"]},
    {"id": "preprocess_v2", "label": "preprocess_v2", "group": "input",
     "text": "Removes boilerplate lines, types links, splits hashtags into content / generic / "
             "disclosure and builds a 256-token input with Tags and Links sections. Hand check: "
             "150 / 150 posts OK; 35.4% of YouTube train captions are cut at 256 tokens.",
     "links": ["phase2", "walkthrough"]},
    {"id": "B0", "label": "B0", "group": "reference",
     "text": "Reference floor: class prior or majority. Best B0 category macro-F1 on validation "
             "0.069.",
     "links": ["leaderboards.phase3"]},
    {"id": "Z", "label": "Z", "group": "reference",
     "text": "Zero-shot reference: similarity between the post's e5 vector and label names, "
             "definitions and cue words. No training. Best Z category 0.665.",
     "links": ["leaderboards.phase3", "taxonomy"]},
    {"id": "A", "label": "A", "group": "model",
     "text": "TF-IDF word and character n-grams + logistic regression with structured features. "
             "Chosen for category, commercial intent and language (character model). Test "
             "category 0.815.",
     "links": ["leaderboards", "test"]},
    {"id": "B", "label": "B", "group": "model",
     "text": "Linear probe, kNN or MLP heads on frozen multilingual-e5-small vectors. Never "
             "selected.",
     "links": ["leaderboards.phase3"]},
    {"id": "B+", "label": "B+", "group": "model",
     "text": "B plus the structured features (links, hashtag classes, disclosure). Never "
             "selected.",
     "links": ["leaderboards.phase3"]},
    {"id": "C1", "label": "C1", "group": "model",
     "text": "e5-small with LoRA adapters, one multi-task model with six heads. Chosen for "
             "subcategory, subject tags, editorial format and intent (tie with C2 went to the "
             "simpler C1, D158).",
     "links": ["phase4", "leaderboards", "test"]},
    {"id": "C2", "label": "C2", "group": "model",
     "text": "e5-small with the top 4 encoder layers unfrozen. C2 − C1 = +0.0011 "
             "[−0.0044, +0.0072] on validation: a tie, so not chosen.",
     "links": ["phase4"]},
    {"id": "rules", "label": "Rules (M4)", "group": "decision",
     "text": "Kept only with validation precision ≥ 0.90: the disclosure rule for commercial "
             "intent and the other-Indic script rule for language. They override the model "
             "where they fire (decided_by = RULE), for auditability rather than accuracy.",
     "links": ["phase5"]},
    {"id": "calibration", "label": "Calibration + abstain", "group": "decision",
     "text": "Temperature scaling, then an abstain threshold τ for 90% coverage on validation. "
             "Tags and formats use shrunk per-label thresholds (D141) instead.",
     "links": ["phase5", "test.abstain"]},
    {"id": "creator_profile", "label": "Creator profile", "group": "output",
     "text": "M1: plain counts of a creator's predicted posts. Top-1 niche matches the label-"
             "based profile for 98.0% of public-majority validation creators and 92.3% of test "
             "creators.",
     "links": ["profiles"]},
    {"id": "matching", "label": "Matching", "group": "output",
     "text": "The profile feeds creator-brand matching: niche, content areas, language and "
             "sponsored share. Matching itself was not evaluated in this experiment.",
     "links": ["profiles"]},
]  # fmt: skip

DIMENSION_TEXT = {
    "category": (
        "A",
        "14 categories + unclear (rule gate). Test 0.815, −0.026† vs production today.",
    ),
    "subcategory": ("C1", "74 subcategories under the categories. Test 0.636, +0.040†."),
    "subject_tags": ("C1", "90 subject tags, multi-label. Test 0.677, +0.247†."),
    "editorial_format": ("C1", "16 formats, multi-label (micro-F1). Test 0.812, +0.183†."),
    "intent": ("C1", "7 intents (6 trained + unclear). Test 0.746, +0.043†."),
    "commercial_intent": ("A", "4 classes, with the disclosure rule. Test 0.696, +0.073†."),
    "language": ("A", "5 language groups, character model + script rule. Test 0.735, +0.032†."),
}


def pipeline_map(explain: dict | None = None) -> dict:
    """`explain`: "How it works" per node (v10, D193); v9 was built without it."""
    nodes = [dict(n) for n in MAP_NODES]
    for dim, (system, text) in DIMENSION_TEXT.items():
        nodes.append({"id": dim, "label": dim.replace("_", " "), "group": "dimension",
                      "chosen": system, "text": text,
                      "links": ["taxonomy." + dim, "test", "leaderboards"]})  # fmt: skip
    edges = [["caption", "preprocess_v2"]]
    edges += [["preprocess_v2", m] for m in ("B0", "Z", "A", "B", "B+", "C1", "C2")]
    edges += [["B", "B+"]]
    for dim, (system, _) in DIMENSION_TEXT.items():
        edges.append([system, dim])
    edges += [["commercial_intent", "rules"], ["language", "rules"]]
    edges += [[d, "calibration"] for d in ("category", "subcategory", "intent")]
    edges += [["rules", "calibration"], ["subject_tags", "calibration"],
              ["editorial_format", "calibration"], ["calibration", "creator_profile"],
              ["creator_profile", "matching"]]  # fmt: skip
    ids = {n["id"] for n in nodes}
    assert all(a in ids and b in ids for a, b in edges), "edge to an unknown node"
    for n in nodes:
        if explain and n["id"] in explain:
            n["explain"] = explain[n["id"]]
    return {
        "nodes": nodes,
        "edges": [{"from": a, "to": b} for a, b in edges],
        "notes": ["Numbers quoted from final_report.md; † = 95% interval excludes 0. "
                  "Test deltas are vs production today (possible overlap)."],
    }  # fmt: skip


# ---------- walkthrough steps (shared by the snapshot and the private pack) ----------


def cut_point(body: str, model_input: str) -> dict:
    """Where the 256-token budget cut the body: kept prefix length and the dropped tail."""
    rest = model_input[len(QUERY) :] if model_input.startswith(QUERY) else model_input
    n = 0
    for a, b in zip(body, rest, strict=False):
        if a != b:
            break
        n += 1
    n = len(body[:n].rstrip())  # the separator's space is not body
    return {"kept_chars": n, "body_chars": len(body), "dropped": body[n:]}


def walkthrough_steps(raw: str, feat: dict, removed: list[dict], *, links_masked: bool) -> dict:
    """One post through preprocess_v2, from its stored (or freshly computed) features."""
    m = lambda t: mask(t, links=links_masked)  # noqa: E731
    truncated = bool(feat["truncated_256"])
    return {
        "raw": m(raw),
        "removed_lines": [{"rule": r["rule"], "text": m(r["text"])} for r in removed],
        "links": [
            {
                "type": x["type"],
                "domain": x["domain"],
                "affiliate": bool(x.get("affiliate")),
                "source": x.get("source"),
            }
            for x in _list(feat["links"])
        ],  # fmt: skip
        "hashtags": {
            "content": _list(feat["hashtags_content"]),
            "content_segmented": _list(feat["content_tags_segmented"]),
            "generic": _list(feat["hashtags_generic"]),
            "disclosure": _list(feat["hashtags_disclosure"]),
            "inline": _list(feat["inline_tags"]),
            "trailing": _list(feat["trailing_tags"]),
        },
        "handles_masked": int(feat["mention_count"]),
        "body": m(feat["body_clean"]),
        "tags_section": _list(feat["tags_section"]),
        "links_section": _list(feat["links_section"]),
        "budget": {
            "max_tokens": 256,
            "tokens_used": int(feat["tokens_256"]),
            "body_tokens": int(feat["body_tokens"]),
            "truncated": truncated,
            "tags_kept": int(feat["tags_kept_256"]),
            "links_kept": int(feat["links_kept_256"]),
        },  # fmt: skip
        "cut": (lambda c: {**c, "dropped": m(c["dropped"])})(
            cut_point(feat["body_clean"], feat["model_input_256"])
        )
        if truncated
        else None,
        "model_input": m(feat["model_input_256"]),
        "language_input": m(feat["language_input"]),
        "gate_unclear": bool(feat["gate_unclear"]),
    }


# Synthetic captions written for the committed walkthrough (D105): brands and links are
# illustrative; handles are placeholders that the pipeline masks.
SYNTHETIC_CAPTIONS: list[dict[str, Any]] = [
    {"ref": "wt01", "platform": "INSTAGRAM", "shows": "hashtag classes, disclosure tag, handle mask",
     "caption": "Monsoon skincare routine that actually works for oily skin 🌧️ thanks @glowlab_in "
                "for the kit!\n.\n.\n#ad #skincareroutine #oilyskin #monsoonskincare #reels "
                "#explorepage #instagood",
     "stored_hashtags": ["ad", "skincareroutine", "oilyskin", "monsoonskincare", "reels",
                         "explorepage", "instagood"]},
    {"ref": "wt02", "platform": "YOUTUBE", "shows": "boilerplate lines removed, typed links, Links section",
     "caption": "5 budget earbuds under ₹2000 tested for calls, bass and battery.\n"
                "Which one would you pick? Tell me in the comments.\n\n"
                "Products in this video (affiliate links):\n"
                "Earbuds A: https://amzn.to/3xYzAb1\nEarbuds B: https://www.flipkart.com/item/p/itm123\n\n"
                "Follow me on Instagram: https://instagram.com/example_creator_tech\n"
                "Subscribe for more reviews! Like, share and subscribe.\n"
                "Business enquiries: hello@example.com\n\n#earbuds #techreview #budgettech",
     "stored_hashtags": []},
    {"ref": "wt03", "platform": "YOUTUBE", "shows": "the 256-token cut on a long description",
     "caption": " ".join(["Day 3 of our Spiti road trip: we left Kaza at dawn, crossed Kunzum Pass "
                           "in fresh snow, stopped for maggi and chai at Batal, and reached "
                           "Chandratal by afternoon after a slow, rocky drive along the Chandra "
                           "river."] * 6)
                + "\nGear we used: https://www.example-gear.in/spiti-kit\n#spiti #roadtrip #himachal",
     "stored_hashtags": []},
    {"ref": "wt04", "platform": "INSTAGRAM", "shows": "Hinglish caption, inline content hashtag",
     "caption": "Aaj ghar pe banaya #pavbhaji bilkul Mumbai street style 😋 recipe chahiye toh "
                "comment karo!\n#mumbaifood #streetfood #foodie #instafood",
     "stored_hashtags": ["pavbhaji", "mumbaifood", "streetfood", "foodie", "instafood"]},
]  # fmt: skip


def load_assets_for_walkthrough():
    """The frozen preprocess_v2 assets, as preprocess.run builds them (train-learned files)."""
    from app.ml.training.content_understanding.preprocess import load_assets
    from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

    art = FEATURES / "artifacts"
    with gzip.open(art / "unigram_counts_v1.json.gz", "rt") as f:
        counts = json.load(f)
    lang = json.loads((art / "language_hashtags_v1.json").read_text())
    tags = [t["tag"] for t in (lang["tags"] if isinstance(lang, dict) else lang)]
    return load_assets(PinnedTokenizer.from_env(), counts, language_tags=tags)


def synthetic_walkthrough(assets=None) -> list[dict]:
    from app.ml.training.content_understanding.preprocess import preprocess_post

    assets = assets or load_assets_for_walkthrough()
    out = []
    for ex in SYNTHETIC_CAPTIONS:
        row = preprocess_post(
            {"caption": ex["caption"], "stored_hashtags": ex["stored_hashtags"]}, assets
        )
        steps = walkthrough_steps(
            ex["caption"], row, row["private"]["removed_lines"], links_masked=True
        )
        out.append({"ref": ex["ref"], "platform": ex["platform"], "provenance": "SYNTHETIC",
                    "shows": ex["shows"], **steps})  # fmt: skip
    return out


def read_cache(path: Path) -> Any:
    return json.loads(path.read_text()) if path.exists() else None


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    pl = per_label_validation()
    PER_LABEL.write_text(json.dumps(pl, indent=1, default=float) + "\n")
    wt = synthetic_walkthrough()
    WALKTHROUGH.write_text(json.dumps(wt, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({d: {k: pl[d][k] for k in ("system", "primary", "record_primary", "matches_record")}
                      for d in DIMENSIONS}, indent=1))  # fmt: skip
    print(json.dumps({"walkthrough": [w["ref"] for w in wt]}))


if __name__ == "__main__":
    main()
