"""Predeclared quality/constraint recommendation; never auto-accept or promote."""

from __future__ import annotations

from .common import digest, file_hash, json_verified, now, read_json, seal, verify_seal


def recommend(evidence):
    p = evidence.get("protocol", {})
    reasons = []
    selected = None
    if not evidence.get("comparable"):
        return {
            "status": "draft",
            "selection": "unresolved",
            "reasons": ["Incomplete candidate coverage"],
        }
    if p["evaluation_role"] != "held_out_selection":
        return {
            "status": "draft",
            "selection": "unresolved",
            "reasons": ["Confirmation cannot select or reselect a candidate"],
        }
    scenario = p["primary_scenario"]
    values = evidence["results"][scenario]
    policy = p["selection_policy"]
    if p["practical_constraints"]["status"] not in {"specified", "not_required"}:
        reasons.append("Practical constraints have not been explicitly resolved")
    ranked = sorted(values, key=lambda k: values[k]["metrics"].get("macro_f1", -1), reverse=True)
    candidate = ranked[0] if ranked else None
    if not candidate:
        reasons.append("No eligible quality evidence")
    else:
        if (
            values[candidate]["metrics"]["supported_labels"]
            < policy["minimum_supported_categories"]
        ):
            reasons.append("Category coverage weaker than predeclared selection requirement")
        uncertainty = evidence["uncertainty"][scenario]
        if not uncertainty.get("available"):
            reasons.append("Insufficient group uncertainty evidence")
        else:
            for other in ranked[1:]:
                direct = uncertainty["paired_differences"].get(candidate + "__minus__" + other)
                reverse = uncertainty["paired_differences"].get(other + "__minus__" + candidate)
                interval = direct or (
                    {"low": -reverse["high"], "high": -reverse["low"]} if reverse else None
                )
                if not interval or interval["low"] <= 0:
                    reasons.append("Paired differences do not establish dominance over " + other)
        limits = p["practical_constraints"].get("limits", {})
        op = evidence.get("operational", {}).get(candidate, {})
        for field, maximum in limits.items():
            if field not in {
                "load_seconds",
                "inference_seconds",
                "peak_process_rss_bytes",
                "peak_cuda_allocated_bytes",
            }:
                reasons.append("Unknown practical constraint field: " + field)
                continue
            measured = op.get(field)
            if measured is None or measured > maximum:
                reasons.append("Constraint unmeasured or exceeded: " + field)
    if not reasons:
        selected = candidate
    return {
        "status": "recommended" if selected else "draft",
        "selection": "recommended" if selected else "unresolved",
        "selected_candidate": selected,
        "reasons": reasons,
        "primary_scenario": scenario,
        "primary_metric": p["primary_metric"],
    }


def decision(
    report_dir, target, *, owner=None, accept_candidate=None, restrictions=None, fallback=None
):
    verify_seal(report_dir)
    if not (report_dir / "metrics.json").is_file():
        incomplete = read_json(report_dir / "readiness.json")
        if incomplete.get("comparable") is not False:
            raise ValueError("No validated comparison evidence")
        if accept_candidate:
            raise ValueError("Cannot accept a candidate from incomplete coverage")
        record = {
            "decision_id": digest([str(target), now()]),
            "decision_date": now(),
            "decision_owner": owner,
            "candidate_identity": None,
            "protocol_evaluation_refs": incomplete,
            "intended_scope": None,
            "taxonomy": None,
            "evidence_uncertainty": None,
            "known_weak_categories": None,
            "hardware_requirements": None,
            "restrictions": restrictions,
            "fallback_candidate": fallback,
            "confirmation_evaluation_status": "Not executed",
            "status": "draft",
            "selection": "unresolved",
            "selected_candidate": None,
            "reasons": ["Incomplete candidate predictions; primary comparison unavailable"],
            "coverage": incomplete["coverage"],
            "production_changed": False,
        }
        json_verified(target / "decision.json", record)
        seal(target)
        return record
    evidence = read_json(report_dir / "metrics.json")
    recommendation = recommend(evidence)
    identity = read_json(report_dir / "report_identity.json")
    if file_hash(report_dir / "metrics.json") != identity["metrics_sha256"]:
        raise ValueError("Evidence identity changed")
    if accept_candidate and (
        not owner or accept_candidate != recommendation.get("selected_candidate")
    ):
        raise ValueError(
            "Accept only the supported recommendation with an explicit decision owner; unresolved selection is not auto-overridden"
        )
    candidates = {c["candidate_id"]: c for c in evidence["candidates"]}
    if fallback and fallback not in candidates:
        raise ValueError("Fallback must explicitly reference a frozen candidate")
    record = {
        "decision_id": digest([str(target), now()]),
        "decision_date": now(),
        **recommendation,
        "status": "accepted" if accept_candidate else recommendation["status"],
        "decision_owner": owner,
        "selected_candidate": recommendation.get("selected_candidate"),
        "candidate_identity": candidates.get(recommendation.get("selected_candidate")),
        "historical_development_winner": "method01_logistic_regression; original Development macro-F1; unchanged",
        "method03_role": "Provisional demo/exploratory choice only; no automatic promotion",
        "intended_scope": evidence["protocol"]["intended_product_use"],
        "taxonomy": evidence["primary_scenario"],
        "protocol_evaluation_refs": identity,
        "criteria_tradeoffs": evidence["protocol"]["selection_policy"],
        "evidence_uncertainty": evidence["uncertainty"][evidence["primary_scenario"]],
        "known_weak_categories": {
            k: [v for v in e["per_category"] if not v["supported"] or v["recall"] == 0]
            for k, e in evidence["results"][evidence["primary_scenario"]].items()
        },
        "hardware_requirements": evidence["operational"],
        "restrictions": restrictions,
        "fallback_candidate": fallback,
        "selection_profile_user_ids": sorted(
            set(
                evidence["source_sampling_annotation_audit"]
                .get("profile_identity_assignments", {})
                .values()
            )
        ),
        "selection_identity_groups": sorted(
            set(evidence["source_sampling_annotation_audit"]["group_assignments"].values())
        ),
        "confirmation_evaluation_status": "Not executed; reserve untouched confirmation population",
        "caveat": evidence["selection_caveat"],
        "production_changed": False,
    }
    json_verified(target / "decision.json", record)
    seal(target)
    return record
