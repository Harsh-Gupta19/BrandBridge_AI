"""Shared true-parent training masks and predicted-parent output constraints."""

import numpy as np

from .schema import HEADS


def masked_probabilities(values, allowed, *, logits):
    out = np.zeros_like(values, dtype=np.float64)
    if not np.isfinite(values).all():
        raise ValueError("nonfinite head values")
    if logits:
        valid = allowed.any(axis=1)
        if valid.any():
            v = np.where(allowed[valid], values[valid], -np.inf)
            exp = np.exp(v - v.max(axis=1, keepdims=True))
            out[valid] = exp / exp.sum(axis=1, keepdims=True)
    else:
        out = np.where(allowed, values, 0).astype(np.float64)
        sums = out.sum(axis=1, keepdims=True)
        np.divide(out, sums, out=out, where=sums > 0)
    return out


def constrain(raw, labels, parents, available, *, logits=False, oracle_parent=None):
    n = len(raw["category"])
    p = {}
    for h in HEADS:
        v = np.asarray(raw[h], dtype=np.float64)
        if v.shape != (n, len(labels[h])) or not np.isfinite(v).all():
            raise ValueError("invalid full-taxonomy head shape/values")
        if h in ("subject_tags", "editorial_format"):
            p[h] = np.exp(-np.logaddexp(0, -v)) if logits else v.copy()
        else:
            p[h] = masked_probabilities(v, np.ones_like(v, dtype=bool), logits=logits)
        if not available[h]:
            p[h][:] = 0
    category = (
        np.argmax(p["category"], axis=1) if available["category"] else np.full(n, -1)
    )
    parent = category if oracle_parent is None else np.asarray(oracle_parent)
    sub_allowed = parents["subcategory"][None, :] == parent[:, None]
    p["subcategory"] = (
        masked_probabilities(np.asarray(raw["subcategory"]), sub_allowed, logits=logits)
        if available["subcategory"]
        else np.zeros_like(p["subcategory"])
    )
    tag_allowed = (parents["subject_tags"][None, :] < 0) | (
        parents["subject_tags"][None, :] == parent[:, None]
    )
    p["subject_tags"] = np.where(tag_allowed, p["subject_tags"], 0)
    return p


def style_predictions(probabilities, thresholds, label_ids):
    result = np.zeros_like(probabilities, dtype=bool)
    for i, row in enumerate(probabilities):
        selected = [j for j in range(len(row)) if row[j] >= thresholds[j]]
        selected = sorted(selected, key=lambda j: (-row[j], label_ids[j]))[:2]
        result[i, selected] = True
    return result


def predictions(probabilities, thresholds, labels):
    out = {}
    for h, p in probabilities.items():
        if h in ("subject_tags", "editorial_format"):
            t = np.asarray(thresholds.get(h, [0.5] * p.shape[1]))
            out[h] = (
                style_predictions(p, t, labels[h])
                if h == "editorial_format"
                else p >= t
            )
        else:
            out[h] = np.where(p.sum(axis=1) > 0, p.argmax(axis=1), -1)
    suppressed = set(thresholds.get("_suppressed_subject_tag_ids", []))
    unknown = suppressed - set(labels["subject_tags"])
    if unknown:
        raise ValueError("suppression contains unknown tags")
    for j, tag in enumerate(labels["subject_tags"]):
        if tag in suppressed:
            out["subject_tags"][:, j] = False
    return out
