"""T5_WORKERS (M2): the parts of parallel generate-all that decide its results.

The worker processes themselves run in the performance harness (four checks at p=1 and p=4 on
the throwaway copy); here: the broadcast and prefetch give a database-free worker the same
results, LPT order, load imbalance, and the worker-local creator tops never lose a pair of the
run's final tops.
"""

from __future__ import annotations

import pickle
import random
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from app.models.campaign_requirement import CampaignRequirement
from app.services import match_storage as storage
from app.services.pair_scoring import PairScoringService
from app.services.parallel_discovery import imbalance, lpt_order
from tests.unit import test_eligibility_service as v3
from tests.unit import test_match_repo as repo_tests
from tests.unit.test_pair_scoring import _world

db = repo_tests.db


@pytest.mark.parametrize("rules_vec", [False, True])
def test_a_worker_with_the_broadcast_and_a_prefetched_campaign_scores_the_same_without_a_database(
        db, monkeypatch, rules_vec):
    from app.core.config import settings

    monkeypatch.setattr(settings, "t5_rules_vec", rules_vec)
    first, _ = _world(db, creators=4)
    others = [v3.campaign(db) for _ in range(2)]
    for row in others:
        db.get(CampaignRequirement, row.id).collaboration_model = "PAID"
    db.commit()
    ids = [first.id] + [c.id for c in others]

    def dump(scored):
        return [r.model_dump_json() for r in scored.results]

    plain = [dump(PairScoringService(db).score_campaign(i, run_id="t5-m2")) for i in ids]
    main = PairScoringService(db)
    main.use_run_inputs_cache()
    main._eligibility.enable_run_cache()
    state = pickle.loads(pickle.dumps(main.run_state()))  # as the worker receives it
    worker = PairScoringService(Session(), config=state.config)  # unbound: no query can run
    worker.adopt_run_state(state)
    for i, expected in zip(ids, plain, strict=True):
        bundle = pickle.loads(pickle.dumps(main.prefetch(i)))
        worker.use_bundle(bundle)
        assert dump(worker.score_campaign(i, run_id="t5-m2")) == expected
        worker.use_bundle(None)


def test_lpt_order_puts_the_slowest_first_and_unknown_campaigns_at_the_median():
    ids = [UUID(int=n) for n in range(5)]
    hint = {str(ids[0]): 1.0, str(ids[1]): 5.0, str(ids[2]): 3.0, str(ids[3]): 5.0}
    # ids[4] unknown -> median of [1, 3, 5, 5] (upper middle) = 5; ties keep the usual order
    assert lpt_order(ids, hint) == [1, 3, 4, 2, 0]
    assert lpt_order(ids, {}) == [0, 1, 2, 3, 4]


def test_load_imbalance_is_max_over_mean_busy_time_per_worker():
    tasks = [{"pid": 1, "busy_s": 3.0}, {"pid": 1, "busy_s": 1.0}, {"pid": 2, "busy_s": 2.0}]
    out = imbalance(tasks)
    assert out["busy_s"] == {"1": 4.0, "2": 2.0}
    assert out["max_over_mean"] == pytest.approx(4.0 / 3.0, abs=1e-4)
    assert imbalance([])["max_over_mean"] is None


@pytest.mark.parametrize("workers", [1, 2, 3, 4])
def test_worker_local_tops_then_one_merge_give_the_serial_final_tops(workers):
    """Each worker keeps only the pairs that enter its own tops; the main process adds them in
    campaign order. Any split of the campaigns gives the serial run's final tops."""
    rng = random.Random(workers)
    creators = [uuid4() for _ in range(30)]
    campaigns = [uuid4() for _ in range(25)]
    items = {c: [(cr, ("new", (rng.random(), str(c)), [])) for cr in creators
                 if rng.random() < 0.7] for c in campaigns}

    def key(item):  # unique per creator: ends with the campaign id
        return item[1]

    limit = 3

    serial = storage.CreatorTops(key, limit)
    for c in campaigns:
        for cr, item in items[c]:
            if serial.would_enter(cr, item):
                serial.add(cr, item)

    order = list(range(len(campaigns)))
    rng.shuffle(order)  # any scheduling
    local = [storage.CreatorTops(key, limit) for _ in range(workers)]
    returned: dict[int, list] = {}
    for n, i in enumerate(order):
        tops = local[n % workers]
        kept = []
        for cr, item in items[campaigns[i]]:
            if tops.would_enter(cr, item):
                tops.add(cr, item)
                kept.append((cr, item))
        returned[i] = kept
    merged = storage.CreatorTops(key, limit)
    for i in range(len(campaigns)):  # the one writer, in campaign order
        for cr, item in returned[i]:
            merged.add(cr, item)
    for cr in creators:
        assert merged.top(cr) == serial.top(cr)


def test_final_requests_send_each_worker_only_its_new_pairs_in_the_final_tops():
    from types import SimpleNamespace

    from app.services.parallel_discovery import final_requests

    c1, c2, c3 = uuid4(), uuid4(), uuid4()
    owner = {str(c1): (0, 1), str(c2): (1, 0), str(c3): (2, 1)}  # campaign -> (index, worker)
    creator = uuid4()
    tops = storage.CreatorTops(lambda item: item[1].key, limit=2)
    for key, cid in ((0.1, c1), (0.2, c2), (0.9, c3)):  # c3 falls outside the top 2
        tops.add(creator, ("new", SimpleNamespace(key=(key, str(cid)), campaign_id=cid), []))
    assert final_requests(tops, owner, workers=2) == [{1: [creator]}, {0: [creator]}]
