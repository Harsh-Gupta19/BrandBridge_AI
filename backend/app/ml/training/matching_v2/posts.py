"""Per-post predictions of the NEW bundle (v1.1), read as the seven content dimensions, and their coverage. Pure.

Rows are the v1 prediction files' rows (one per post and output type: OUTPUT01, COMMERCIAL_INTENT, LANGUAGE;
`result_json` as stored by the production `schema_v2` mappers). Per dimension a post has values and confidences:
- category: OUTPUT01 `label`, confidence `label_score` (the calibrated marginal; production's `ItemSignals.confidence`);
- subcategory: OUTPUT01 `sublabel`, confidence `result.subcategory_score`;
- subject tags / editorial formats: `result.subject_tags` / `result.editorial_formats`, each with its own score;
- intent: `result.intent` {id, score};
- commercial intent / language: the row's `label`, confidence `label_score`.
A value exists only on a COMPLETED row, as `signals.resolve_item` reads them. Abstain flags are reported, not applied
(production does not apply them either).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

DIMENSIONS = ("category", "subcategory", "subject_tags", "editorial_formats", "intent", "commercial_intent", "language")
SOURCE = {"category": "OUTPUT01", "subcategory": "OUTPUT01", "subject_tags": "OUTPUT01", "editorial_formats": "OUTPUT01",
          "intent": "OUTPUT01", "commercial_intent": "COMMERCIAL_INTENT", "language": "LANGUAGE"}
ABSTAIN_KEYS = {"category": "category_abstain", "subcategory": "subcategory_abstain", "intent": "intent_abstain"}


def _result(row: Mapping[str, Any]) -> dict[str, Any]:
    raw = row.get("result_json")
    return json.loads(raw) if isinstance(raw, str) and raw else dict(raw or {})


def _scored(items: Any) -> list[tuple[str, float | None]]:
    out = []
    for item in items or []:
        if isinstance(item, Mapping):
            out.append((str(item["id"]), None if item.get("score") is None else float(item["score"])))
        else:
            out.append((str(item), None))
    return out


def post_values(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """One post's status, values and confidences per dimension, and abstain flags, from its prediction rows."""
    by_type = {r["output_type"]: r for r in rows}
    out01 = by_type.get("OUTPUT01")
    status = out01["status"] if out01 is not None else "PENDING"
    values: dict[str, list[tuple[str, float | None]]] = {d: [] for d in DIMENSIONS}
    abstain: dict[str, bool] = {}
    if out01 is not None and status == "COMPLETED":
        result = _result(out01)
        if out01.get("label"):
            values["category"] = [(out01["label"], out01.get("label_score"))]
        if out01.get("sublabel"):
            values["subcategory"] = [(out01["sublabel"], result.get("subcategory_score"))]
        values["subject_tags"] = _scored(result.get("subject_tags"))
        values["editorial_formats"] = _scored(result.get("editorial_formats"))
        if result.get("intent"):
            values["intent"] = _scored([result["intent"]])
        for dimension, key in ABSTAIN_KEYS.items():
            abstain[dimension] = bool(result.get(key, False))
    for dimension, output_type in (("commercial_intent", "COMMERCIAL_INTENT"), ("language", "LANGUAGE")):
        row = by_type.get(output_type)
        if row is not None and row["status"] == "COMPLETED" and row.get("label"):
            values[dimension] = [(row["label"], row.get("label_score"))]
            abstain[dimension] = bool(_result(row).get("abstain", False))
    row_status = {t: r["status"] for t, r in by_type.items()}
    return {"status": status, "row_status": row_status, "values": values, "abstain": abstain}


def group_rows(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Prediction rows by post id."""
    out: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        out[row["post_id"]].append(row)
    return out


def quantiles(values: Sequence[float], qs: Sequence[float] = (0.1, 0.25, 0.5, 0.75, 0.9)) -> dict[str, float] | None:
    """Nearest-rank quantiles, mean and the share >= 0.5 (None when empty)."""
    if not values:
        return None
    s = sorted(values)
    out = {f"p{int(q * 100)}": round(s[min(len(s) - 1, int(q * len(s)))], 4) for q in qs}
    out["mean"] = round(sum(s) / len(s), 4)
    out["share_ge_0_5"] = round(sum(v >= 0.5 for v in s) / len(s), 4)
    return out


def coverage(posts: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Per dimension: posts with a prediction, the gated share, abstain counts, values per post and the confidence
    distribution (every predicted value's score)."""
    n = len(posts)
    status = Counter(p["status"] for p in posts.values())
    out: dict[str, Any] = {"posts": n, "output01_status": dict(sorted(status.items())),
                           "gated_share": round(status.get("GATED", 0) / n, 6) if n else None, "dimensions": {}}
    for dimension in DIMENSIONS:
        with_value = [p for p in posts.values() if p["values"][dimension]]
        scores = [s for p in with_value for _, s in p["values"][dimension] if s is not None]
        per_post = Counter(len(p["values"][dimension]) for p in with_value)
        gated = sum(p["row_status"].get(SOURCE[dimension]) == "GATED" for p in posts.values())
        out["dimensions"][dimension] = {
            "source": SOURCE[dimension],
            "posts_with_prediction": len(with_value),
            "gated": gated, "gated_share": round(gated / n, 6) if n else None,
            "share_of_posts": round(len(with_value) / n, 6) if n else None,
            "abstained": sum(bool(p["abstain"].get(dimension)) for p in posts.values()),
            "values_per_post": dict(sorted(per_post.items())),
            "distinct_values": len({v for p in with_value for v, _ in p["values"][dimension]}),
            "missing_scores": sum(s is None for p in with_value for _, s in p["values"][dimension]),
            "confidence": quantiles(scores)}
    return out
