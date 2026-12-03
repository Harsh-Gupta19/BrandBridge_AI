"""One caption through the production content runtime v1.1, step by step, for Monastery's "Try a caption".

Built only from the runtime's own public pieces (`BundleRuntime` from app.ml.inference.content_bundles:
`preprocess_post` with the runtime's assets, `raw_scores`, `decide`, `override`), exactly as
`BundleRuntime.predict_batch` runs them; nothing in the production package changes. The final labels must
equal `predict_batch`'s (tested). Returns the trace format Monastery already draws ("Follow one caption"):
{platform, notes, path, steps, final, bundles}.

The v1.1 path (D201): preprocess_v2 -> A (commercial intent, language) and C1 (subcategory, subject tags,
editorial format, intent) -> category = the parent of C1's subcategory (S2) -> the kept rules -> calibration
and abstain -> the seven labels.

Privacy: the caption is the user's own text on their own machine. Links and handles are shown masked
(`[link: host/path]`, `@user`), as in the stored example; nothing is logged or kept.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from app.ml.inference.content_bundles.decide import MAX_LABELS
from app.ml.inference.content_bundles.preprocess import preprocess_post
from app.ml.inference.content_bundles.rules import override

PATH = ["caption", "preprocess_v2", "A", "C1", "category", "subcategory", "subject_tags",
        "editorial_format", "intent", "commercial_intent", "language", "rules", "calibration",
        "creator_profile", "matching"]  # fmt: skip
A_DIMS = ("commercial_intent", "language")
C1_DIMS = ("subcategory", "subject_tags", "editorial_format", "intent")
SINGLE = ("category", "subcategory", "intent", "commercial_intent", "language")
MULTI = ("subject_tags", "editorial_format")
FINAL_ORDER = ("category", "subcategory", "subject_tags", "editorial_format", "intent", "commercial_intent",
               "language")
RULE_SET = {"commercial_intent": "commercial", "language": "language"}
RULE_NAMES = {"commercial_intent": "C1_disclosure (disclosure rule)",
              "language": "L_other_indic (other-Indic script rule)"}  # fmt: skip
TOP_THRESHOLD_ROWS = 5
MODEL_INPUT = 256  # C1 reads model_input_256 (runtime.raw_scores)

NOTES = [
    "Your caption, run on this machine through the production content runtime v1.1 (C1 with S2 for the "
    "content dimensions; A for commercial intent and language).",
    "The platform does not change v1.1's result: it reads the caption and the hashtags.",
    "Nothing you type is logged, saved or cached.",
]

LINK = re.compile(r"(?i)(?:https?://|www\.)([^\s<>\"']+)")
HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{2,}")


def shown(text: str | None) -> str:
    """As in the stored example: a link -> [link: host/path], a handle -> @user."""
    return HANDLE.sub("@user", LINK.sub(lambda m: f"[link: {m.group(1)}]", text or ""))


def _r(x: Any, n: int = 4) -> Any:
    return round(float(x), n) if isinstance(x, (float, np.floating)) else x


def _top3(labels: list[str], scores: np.ndarray) -> list[list[Any]]:
    order = sorted(range(len(labels)), key=lambda j: (-scores[j], labels[j]))[:3]
    return [[labels[j], _r(scores[j])] for j in order]


def trace(rt: Any, caption: str, platform: str, hashtags: list[str] | None = None) -> dict[str, Any]:
    """`rt`: a loaded `BundleRuntime`. One caption -> the trace (see the module docstring)."""
    row = preprocess_post({"caption": caption, "stored_hashtags": list(hashtags) if hashtags is not None else None},
                          rt.assets)
    private = row.pop("private", {})  # the production runtime drops it; here it goes back to the typist only
    feats = pd.DataFrame([row])
    raw = rt.raw_scores(feats)
    dec = rt.decide(feats, raw)

    steps: dict[str, dict[str, Any]] = {}
    steps["caption"] = {"platform": platform.lower(), "text": shown(caption),
                        "lines": caption.count("\n") + 1, "words": len(caption.split())}  # fmt: skip
    truncated = bool(row[f"truncated_{MODEL_INPUT}"])
    steps["preprocess_v2"] = {
        "removed_lines": [{"rule": r["rule"], "text": shown(r["text"])} for r in private.get("removed_lines", [])],
        "links": [{k: link[k] for k in ("type", "domain", "affiliate", "source")} for link in row["links"]],
        "affiliate_flag": bool(row["affiliate_flag"]),
        "hashtags": {"content": list(row["hashtags_content"]), "content_segmented": list(row["content_tags_segmented"]),
                     "generic": list(row["hashtags_generic"]), "disclosure": list(row["hashtags_disclosure"]),
                     "inline": list(row["inline_tags"]), "trailing": list(row["trailing_tags"])},
        "handles_masked": int(row["mention_count"]),
        "body": shown(row["body_clean"]), "tags_section": list(row["tags_section"]),
        "links_section": list(row["links_section"]),
        "tokens": int(row[f"tokens_{MODEL_INPUT}"]), "max_tokens": MODEL_INPUT,
        "body_tokens": int(row["body_tokens"]), "truncated": truncated,
        "cut": None,  # v1.1 does not keep the dropped text; `truncated` says whether the input was cut
        "model_input": shown(row[f"model_input_{MODEL_INPUT}"]), "language_input": shown(row["language_input"]),
        "gate_unclear": bool(row["gate_unclear"]),
    }  # fmt: skip

    labels = {dim: list(rt.decisions[dim]["labels"]) for dim in rt.decisions}
    single: dict[str, dict[str, Any]] = {}
    final: dict[str, dict[str, Any]] = {}
    threshold_rows: dict[str, list[dict[str, Any]]] = {}

    for dim in MULTI:
        d, r, s = rt.decisions[dim], dec[dim], raw[dim][0]
        pred, thr = r["pred"][0], r["thresholds"][0]
        order = sorted(range(len(s)), key=lambda j: (-s[j], labels[dim][j]))
        threshold_rows[dim] = [{"label": labels[dim][j], "score": _r(s[j]), "threshold": _r(thr[j]),
                                "kept": bool(pred[j])} for j in order[:TOP_THRESHOLD_ROWS]]  # fmt: skip
        chosen = sorted(np.flatnonzero(pred), key=lambda j: (-s[j], labels[dim][j]))
        final[dim] = {"labels": [labels[dim][j] for j in chosen], "decided_by": "MODEL", "component": d["component"],
                      "scores": {labels[dim][j]: _r(s[j]) for j in chosen}}  # fmt: skip

    rule_rows: dict[str, dict[str, Any]] = {}
    for dim in SINGLE:
        d, r = rt.decisions[dim], dec[dim]
        model_scores = raw["subcategory"][0] if dim == "category" else raw[dim][0]
        k = int(r["index"][0])
        rule = str(r["rule_names"][0]) or None
        if dim == "category":  # S2: confidences on the category scale (the subcategory mass per parent)
            raw_scores_dim = raw["category"][0]
            after = raw_scores_dim
            model_label = labels[dim][int(np.argmax(raw_scores_dim))]
        else:
            raw_scores_dim = model_scores
            after = raw_scores_dim
            model_label = labels[dim][int(np.argmax(raw_scores_dim))]
            if dim in RULE_SET:
                after, _ = override(raw_scores_dim[None, :], np.array([rule or ""], dtype=object),
                                    rt.rulesets[RULE_SET[dim]], labels[dim])
                after = after[0]
                rule_rows[dim] = {"rule_fired": rule, "rule_label": labels[dim][k] if rule else None,
                                  "model_label": model_label,
                                  "overrides_model": bool(rule) and labels[dim][k] != model_label,
                                  "decided_by": str(r["decided_by"][0])}  # fmt: skip
        single[dim] = {"rule_fired": rule, "rule_label": labels[dim][k] if rule else None,
                       "temperature": _r(d["temperature"]),
                       "raw_confidence": _r(float(np.max(raw_scores_dim))),
                       "after_rules_confidence": _r(float(after[k])),
                       "calibrated_confidence": _r(float(r["confidence"][0])),
                       "tau": _r(d["tau"]), "abstain": bool(r["abstain"][0])}  # fmt: skip
        final[dim] = {"label": labels[dim][k], "confidence": _r(float(r["confidence"][0])),
                      "abstain": bool(r["abstain"][0]), "decided_by": str(r["decided_by"][0]),
                      "component": d["component"]}  # fmt: skip
        steps[dim] = {"component": d["component"], "final": final[dim],
                      "top3_raw": _top3(labels[dim], raw_scores_dim), "decide": single[dim]}  # fmt: skip
    for dim in MULTI:
        steps[dim] = {"component": rt.decisions[dim]["component"], "final": final[dim],
                      "vs_threshold": threshold_rows[dim]}

    steps["A"] = {"dimensions": {dim: {"top3_raw": steps[dim]["top3_raw"]} for dim in A_DIMS}}
    steps["C1"] = {"dimensions": {dim: ({"vs_threshold": threshold_rows[dim]} if dim in MULTI
                                        else {"top3_raw": steps[dim]["top3_raw"]}) for dim in C1_DIMS}}  # fmt: skip
    steps["category"]["s2"] = ("Category = the parent of C1's subcategory (rule S2): its confidence is the "
                               "calibrated subcategory mass over that parent's children.")
    steps["rules"] = {"dimensions": rule_rows,
                      "kept": {dim: RULE_NAMES[dim] for dim in A_DIMS
                               if rt.decisions[dim].get("rules_kept")}}  # fmt: skip
    steps["calibration"] = {
        "single": {dim: {k: single[dim][k] for k in ("temperature", "raw_confidence", "after_rules_confidence",
                                                     "calibrated_confidence", "tau", "abstain")} for dim in SINGLE},
        "multi": {dim: {"rule": rt.decisions[dim]["decision_rule"]["rule"], "cap": MAX_LABELS.get(dim)}
                  for dim in MULTI},
    }  # fmt: skip
    cat, sub = final["category"]["label"], final["subcategory"]["label"]
    steps["creator_profile"] = {
        "method": "M1 (hard counts)",
        "sentence": (f"This post adds one vote to its creator's profile: {cat} and {sub} in the "
                     "category and subcategory counts, plus its tags, formats, intent, commercial "
                     "intent and language; a profile is the share of votes over the creator's posts "
                     "(M1 counts every post's top label, abstained or not)."),
    }  # fmt: skip
    steps["matching"] = {"note": "Not evaluated in this experiment."}
    return {"platform": platform.lower(), "notes": NOTES, "path": PATH,
            "steps": [{"node": n, **steps[n]} for n in PATH],
            "final": {dim: final[dim] for dim in FINAL_ORDER},
            "bundles": dict(rt.bundle_ids)}  # fmt: skip
