"""The pure parts of the human-label evaluation: loading, resolving several ratings of one
pair, the two label groups, pools and grades, and the scorers that need no training.

    pytest tests/unit/test_human_eval.py
"""

from __future__ import annotations

import json
from uuid import UUID, uuid4

from app.modeldev.human_eval import (
    ADJUDICATED,
    RUBRIC_SOURCE,
    TEAM,
    category_scorer,
    describe,
    label_group,
    load_labels,
    pools_and_grades,
    random_scorer,
    resolve_pairs,
)
from app.modeldev.train_ladder import Pair

C1, C2 = uuid4(), uuid4()
A, B, D, E, F = (uuid4() for _ in range(5))


def _row(campaign: UUID, creator: UUID, relevant: bool, source: str, brand=2, creator_rating=2):
    return {
        "campaign_id": str(campaign),
        "creator_id": str(creator),
        "mutually_relevant": relevant,
        "label_source": source,
        "brand_rating": brand,
        "creator_rating": creator_rating,
        "campaign_split": "test",
    }


def test_resolution_adjudication_majority_tie_and_rubric(tmp_path):
    rows = [
        # A: two team raters disagree, adjudication says yes -> relevant, decided by adjudication
        _row(C1, A, False, TEAM, 1, 1),
        _row(C1, A, False, TEAM, 0, 1),
        _row(C1, A, True, ADJUDICATED, 2, 2),
        # B: team majority no (2 of 3)
        _row(C1, B, True, TEAM, 2, 2),
        _row(C1, B, False, TEAM, 1, 0),
        _row(C1, B, False, TEAM, 0, 1),
        # D: a tie (1 yes, 1 no) with a high mean rating -> relevant
        _row(C1, D, True, TEAM, 3, 3),
        _row(C1, D, False, TEAM, 2, 1),
        # E: rubric only -> a negative decided by the rubric
        _row(C1, E, False, RUBRIC_SOURCE, 1, 1),
        # F on another campaign: rubric negative AND a human rating -> the human wins
        _row(C2, F, False, RUBRIC_SOURCE, 1, 1),
        _row(C2, F, True, TEAM, 2, 2),
        # a non-test row would be a mistake in the file and is ignored
        {**_row(C2, A, True, TEAM), "campaign_split": "train"},
    ]
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"pair_labels": rows}), encoding="utf-8")

    labels = load_labels(path)
    assert len(labels) == 11
    resolved = resolve_pairs(labels)
    assert len(resolved) == 5
    assert resolved[(C1, A)].relevant is True and resolved[(C1, A)].source == ADJUDICATED
    assert resolved[(C1, A)].raters == 3
    assert resolved[(C1, B)].relevant is False and resolved[(C1, B)].source == TEAM
    assert resolved[(C1, D)].relevant is True
    assert resolved[(C1, E)].relevant is False and resolved[(C1, E)].source == RUBRIC_SOURCE
    assert resolved[(C2, F)].relevant is True and resolved[(C2, F)].source == TEAM

    human = label_group(resolved, "human")
    assert {(r.campaign_id, r.creator_id) for r in human} == {(C1, A), (C1, B), (C1, D), (C2, F)}
    everything = label_group(resolved, "human+rubric")
    assert len(everything) == 5

    pools, grades = pools_and_grades(everything)
    assert set(pools[C1]) == {A, B, D, E} and pools[C2] == [F]
    assert grades == {C1: {A: 1, D: 1}, C2: {F: 1}}

    facts = describe(labels, resolved)
    assert facts["pairs"] == 5 and facts["relevant_pairs"] == 3 and facts["campaigns"] == 2
    assert facts["multi_rater_pairs"] == 4
    assert facts["decided_by"] == {ADJUDICATED: 1, TEAM: 3, RUBRIC_SOURCE: 1}


def test_untrained_scorers_are_deterministic():
    pairs = [
        Pair(C1, A, {"category_overlap": 0.2}, 0, False, "LAUNCH", 0.5, 0, None),
        Pair(C1, B, {"category_overlap": 0.9}, 1, False, "LAUNCH", 0.5, 0, None),
    ]
    assert category_scorer(pairs) == {A: 0.2, B: 0.9}
    first, second = random_scorer(3)(pairs), random_scorer(3)(pairs)
    assert first == second and set(first) == {A, B}
