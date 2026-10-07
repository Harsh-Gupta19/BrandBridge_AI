"""Judgment coverage is explicit; missing labels never become negative labels."""


def evaluate(results, judgments, *, k=10, total_relevant=None):
    labels = {}
    valid = {"relevant", "irrelevant", "unsure"}
    for row in judgments["judgments"]:
        if row["label"] not in valid:
            raise ValueError("Labels must be relevant, irrelevant or unsure")
        if row["label"] != "unsure" and not row.get("reviewer", "").strip():
            raise ValueError("Judged results require a reviewer name")
        if row["result_id"] in labels:
            raise ValueError("Duplicate result judgment")
        labels[row["result_id"]] = row
    reports = []
    if total_relevant is not None and total_relevant <= 0:
        raise ValueError("Exhaustive total relevant must be positive")
    for panel in results:
        hits = panel["hits"][:k]
        judged = relevant = 0
        for hit in hits:
            row = labels.get(hit["result_id"])
            if row is None:
                continue
            for key, expected in [
                ("configuration_id", panel["configuration_id"]),
                ("query_id", panel["query_id"]),
                ("source_key", hit["source_key"]),
                ("source_hash", hit["source_hash"]),
            ]:
                if row.get(key) != expected:
                    raise ValueError("Judgment belongs to a different retrieval/source snapshot")
            judged += row["label"] != "unsure"
            relevant += row["label"] == "relevant"
        if total_relevant is not None and relevant > total_relevant:
            raise ValueError("Relevant hits exceed the supplied exhaustive relevant total")
        complete = len(hits) > 0 and judged == len(hits)
        reports.append(
            dict(
                configuration_id=panel["configuration_id"],
                query=panel["query"],
                unit=panel["unit"],
                requested_k=k,
                available_hits=len(hits),
                judged=judged,
                relevant=relevant,
                judgment_coverage=judged / len(hits) if hits else 0,
                precision_at_effective_k=relevant / len(hits) if complete else None,
                recall_at_effective_k=relevant / total_relevant
                if complete and total_relevant
                else None,
                total_relevant=total_relevant,
                note=(
                    "Recall requires exhaustive relevant judgments "
                    "for the same candidate universe and unit."
                ),
            )
        )
    return reports
