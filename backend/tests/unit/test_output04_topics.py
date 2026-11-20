"""Tiny unsupervised fixtures only: no source captions, DB writes or model downloads."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
from experiments.output_04.brandbridge_output04.artifacts import review_page, save_bundle
from experiments.output_04.brandbridge_output04.assignment import TopicAssigner, assign
from experiments.output_04.brandbridge_output04.cluster import (
    deduplicate,
    discover,
    match_stability,
    normalize,
    quality,
)
from experiments.output_04.brandbridge_output04.config import load_config
from experiments.output_04.brandbridge_output04.phrases import (
    PhraseCache,
    ctfidf,
    encoder,
    mmr,
    post_keyphrases,
)
from experiments.output_04.brandbridge_output04.text import phrase_vocabulary, tokens
from tools.output01_viewer.repository import ReadRepository

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def config():
    return load_config(ROOT / "experiments/output_04/configs/method_01_pilot.yaml")


def vector(i=0):
    v = np.zeros(384, dtype=np.float32)
    v[i] = 1
    return v


def row(i, creator=None, provenance="public_observable"):
    return dict(
        post_id=str(i),
        creator_id=creator or str(i % 10),
        status="completed",
        vector_index=i,
        model_text_hash=str(i),
        provenance=provenance,
        reason="",
        body="UPSC preparation polity exam",
        hashtags=[],
    )


def test_readonly_context_never_commits():
    c = MagicMock()
    c.scalar.return_value = "on"
    repo = ReadRepository.__new__(ReadRepository)
    repo.engine = MagicMock()
    repo.engine.connect.return_value.__enter__.return_value = c
    with repo.read():
        pass
    assert (
        c.exec_driver_sql.call_args[0][0]
        == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
    )
    c.commit.assert_not_called()
    c.rollback.assert_called_once()
    c.scalar.return_value = "off"
    with pytest.raises(RuntimeError, match="Read-only"):
        with repo.read():
            pass


def test_dedup_mapping_and_same_assignments():
    rows = [row(0), dict(row(1), model_text_hash="0"), dict(row(2), status="gated")]
    vectors = np.stack([vector(), vector(), vector(1)])
    reps, x, groups, diff = deduplicate(rows, vectors, "all")
    assert len(reps) == 1 and len(groups["0"]) == 2 and x.shape == (1, 384) and diff == 0
    result = assign(
        x,
        ["education"],
        [dict(topic_id="edu_1", category_id="education", threshold=0.8)],
        np.stack([vector()]),
    )
    mapping = {r["post_id"]: result[0]["topic_id"] for r in groups["0"]}
    assert mapping["0"] == mapping["1"] == "edu_1"
    with pytest.raises(ValueError, match="conflicting"):
        deduplicate(rows, np.stack([vector(), vector(1), vector(2)]), "all")


def test_quality_dissolves_tiny_single_creator_synthetic(config):
    rows = [row(i, creator="only") for i in range(40)]
    x = np.stack([vector() for _ in rows])
    labels = np.zeros(40, dtype=int)
    kept, dissolved = quality(labels, rows, x, config)
    assert not kept and "fewer_than_5_creators" in dissolved[0]["dissolve_reasons"]
    kept, dissolved = quality(np.zeros(20, dtype=int), [row(i) for i in range(20)], x[:20], config)
    assert not kept and "size_below_30_unique" in dissolved[0]["dissolve_reasons"]
    kept, dissolved = quality(
        labels, [row(i, provenance="synthetic") for i in range(40)], x, config
    )
    assert not kept and "flag_synthetic" in dissolved[0]["dissolve_reasons"]
    kept, dissolved = quality(labels, [row(i) for i in range(40)], x, config)
    assert len(kept) == 1 and not dissolved and kept[0]["threshold"] >= 0.8


def test_category_threshold_second_and_bundle(tmp_path):
    catalog = [
        dict(topic_id="a", category_id="education", threshold=0.8),
        dict(topic_id="b", category_id="food", threshold=0.8),
        dict(topic_id="c", category_id="education", threshold=0.8),
    ]
    centers = np.stack([vector(), vector(1), vector(2)])
    x = np.stack([vector(1), vector(), normalize(vector() + vector(2))])
    result = assign(x, ["education", "education", "education"], catalog, centers)
    assert result[0]["topic_id"] is None and result[0]["reason_if_none"] == "below_topic_threshold"
    assert result[1]["topic_id"] == "a" and result[1]["second_topic_id"] == "c"
    assert result[2]["topic_id"] is None
    root = tmp_path / "bundle"
    save_bundle(root, catalog, centers, {}, {"fixture": True})
    assert TopicAssigner(root).predict(x, ["education"] * 3) == result
    assert (
        assign(np.stack([vector()]), ["unknown"], catalog, centers)[0]["reason_if_none"]
        == "no_kept_topics_in_category"
    )


def test_stopwords_unicode_and_unsplit_hashtags(config):
    stop = set(config["stopwords"])
    r = dict(
        body="viral reels subscribe UPSC तैयारी पढ़ाई follow",
        hashtags=["CamelCaseTopic", "whole_topic", "viral"],
    )
    words = tokens(r, stop)
    assert "तैयारी" in words and "पढ़ाई" in words
    assert "camelcasetopic" in words and "whole_topic" in words and "camel" not in words
    assert not set(words) & {"viral", "reels", "subscribe", "follow"}
    vocabulary = phrase_vocabulary([words] * 3)
    assert not any(set(p.split()) & stop for p in vocabulary)
    labels = ctfidf([dict(member_indices=[0, 1, 2])], [words] * 3)
    assert not any(set(p["phrase"].split()) & stop for p in labels[0])


class FakeEncoder:
    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.extend(texts)
        assert all(t.startswith("query: ") and len(t.split()) <= 4 for t in texts)
        return np.stack([vector() for _ in texts])


def test_phrase_cache_encode_once_and_mmr(tmp_path, config):
    fake = FakeEncoder()
    cache = PhraseCache(tmp_path, config, fake)
    cache.ensure(["upsc polity", "upsc polity", "exam preparation"])
    cache.ensure(["upsc polity"])
    assert len(fake.calls) == 2 and cache.encoded == 2
    reloaded = PhraseCache(tmp_path, config)
    assert np.array_equal(cache.vectors(["upsc polity"]), reloaded.vectors(["upsc polity"]))
    result = mmr(
        ["upsc polity", "exam preparation"],
        cache.vectors(["upsc polity", "exam preparation"]),
        vector(),
        top_n=5,
    )
    assert len(result) == 2 and len({r["phrase"] for r in result}) == 2
    assert mmr(["bad"], np.stack([vector(1)]), vector(), floor=0.75) == []


def test_perpost_own_text_global_vocabulary_floor_and_gates(tmp_path, config):
    cache = PhraseCache(tmp_path, config, FakeEncoder())
    cache.ensure(["upsc", "polity", "unrelated"])
    r = row(0)
    words = ["upsc", "polity"]
    vocab = {"upsc": 3, "polity": 4, "unrelated": 100}
    values, reason = post_keyphrases(r, words, vocab, cache, vector(), config)
    assert {v["phrase"] for v in values} <= set(words) and "unrelated" not in {
        v["phrase"] for v in values
    }
    assert all(v["score"] >= 0.75 for v in values) and len(values) <= 5 and not reason
    values, reason = post_keyphrases(r, words, vocab, cache, vector(1), config)
    assert values == [] and reason == "below_phrase_similarity_floor"
    for status in ["gated", "failed"]:
        values, reason = post_keyphrases(
            dict(r, status=status, reason=status), words, vocab, cache, None, config
        )
        assert values == [] and reason == status


def test_offline_missing_assets_never_download(tmp_path):
    with pytest.raises(Exception, match="asset|Stage|directory"):
        encoder(tmp_path, {"bundle_root": tmp_path})


def test_hungarian_stability_and_grid_determinism(monkeypatch, config):
    from experiments.output_04.brandbridge_output04 import cluster

    reference = [dict(member_hashes=["a", "b"]), dict(member_hashes=["c", "d"])]
    assert match_stability(reference, list(reversed(reference))) == [1, 1]
    rows = [row(i) for i in range(60)]
    x = np.stack([vector() for _ in rows])
    groups = {r["model_text_hash"]: [r] for r in rows}
    monkeypatch.setattr(cluster, "reduce_vectors", lambda x, *a: x[:, :10])
    monkeypatch.setattr(
        cluster, "hdbscan", lambda reduced, *a: (np.zeros(len(reduced), dtype=int), "fixture")
    )
    a = discover(rows, x, groups, 60, config)
    b = discover(rows, x, groups, 60, config)
    assert (
        a[3] == b[3]
        and a[3]["coverage"] == 1
        and a[3]["n_neighbors"] == 15
        and a[3]["min_cluster_size"] == 20
    )


def test_empty_review_and_html_escaping(tmp_path):
    review_page(tmp_path / "review", [], {})
    page = (tmp_path / "review/review.html").read_text()
    assert "No topics passed" in page and "Export decisions CSV" in page


def test_fixture_complete_pilot_outputs(tmp_path, monkeypatch, config):
    import pyarrow.parquet as pq
    from experiments.output_04.brandbridge_output04 import workflow

    rows = []
    for i in range(60):
        r = row(i)
        r.update(
            caption="Fixture education sample",
            category="education_and_finance",
            subcategory=None,
            subject_tags=[],
            source_category=None,
            source_categories=[],
            language="unknown",
            input_hash=str(i),
        )
        rows.append(r)
    for i in range(60, 63):
        r = row(i)
        r.update(
            caption="Fixture outside pilot",
            category="food_and_cooking",
            subcategory=None,
            subject_tags=[],
            source_category=None,
            source_categories=[],
            language="unknown",
            input_hash=str(i),
            vector_index=None,
            body="unencoded science tutorial",
        )
        rows.append(r)
    for i, status in enumerate(["gated", "failed"], 63):
        r = row(i)
        r.update(
            caption="Fixture excluded",
            status=status,
            category="unclear" if status == "gated" else None,
            reason=status,
            body="",
            hashtags=[],
            model_text_hash=None,
            vector_index=None,
            language="unknown",
            input_hash=str(i),
        )
        rows.append(r)
    x = np.stack([vector() for _ in range(60)])
    metadata = {
        "preprocessing": {"reach_list": []},
        "taxonomy": {
            "label_indexes": {
                "category": [
                    {"id": "education_and_finance", "requested": "Education & finance"},
                    {"id": "food_and_cooking", "requested": "Food & cooking"},
                ]
            },
            "terms": [],
        },
        "model_version": "fixture_ac",
        "encoder_manifest": {},
    }
    audit = {"input_fingerprint": "fixture", "statuses": {"completed": 63, "gated": 1, "failed": 1}}
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    monkeypatch.setattr(workflow, "stage_inputs", lambda *a: (rows, x, metadata, audit))

    def fake_discover(reps, vectors, groups, n, c):
        kept, dissolved = quality(np.zeros(len(reps), dtype=int), reps, vectors, c)
        selected = dict(
            n_neighbors=15, min_cluster_size=30, coverage=1.0, selected=True, admissible=True
        )
        return kept, dissolved, [selected], selected

    def fake_stability(topics, *args):
        for topic in topics:
            topic.update(
                stability=1.0,
                stability_min=1.0,
                stability_by_seed={"7": 1.0, "2026": 1.0},
                flags=[],
            )
        return topics

    monkeypatch.setattr(workflow, "discover", fake_discover)
    monkeypatch.setattr(workflow, "stability", fake_stability)
    monkeypatch.setattr(workflow, "encoder", lambda *a: FakeEncoder())
    monkeypatch.setattr(workflow, "version", lambda *a: "fixture")
    monkeypatch.setattr(
        workflow.subprocess,
        "check_output",
        lambda *a, **k: "fixture" if k.get("text") else b"fixture",
    )
    monkeypatch.setenv("OUTPUT01_ENCODER_DIR", "fixture")
    monkeypatch.setenv("OUTPUT01_BUNDLE_DIR", "fixture")
    root = tmp_path / ".local/output_04/runs/fixture"
    metrics = workflow.run(config, root)
    assert metrics["topics"] == 1 and metrics["post_reencoding"] == 0
    topics = pq.read_table(root / "post_topics.parquet").to_pylist()
    assert len(topics) == 62 and sum(r["topic_id"] is None for r in topics) == 2
    keys = pq.read_table(root / "post_keyphrases.parquet").to_pylist()
    assert keys[-1]["keyphrases"] == [] and keys[-2]["keyphrases"] == []
    vocab = pq.read_table(root / "phrase_vocab.parquet").to_pylist()
    assert any(not r["encoded"] and r["vector"] is None for r in vocab)
    assert json.loads((root / "reload_parity.json").read_text())["passed"]
    assert (root / "review/review.html").is_file()


def test_source_resets_streaming_before_show(tmp_path, monkeypatch, config):
    from contextlib import contextmanager
    from uuid import uuid4

    from experiments.output_04.brandbridge_output04 import source

    from app.core.output01_inputs import source_input_hash

    post, creator = str(uuid4()), str(uuid4())
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps({"allowed_post_ids": [post]}))
    asset = dict(
        reach_list=[],
        patterns={"DISCLOSURE": "^ad$", "MARKETPLACE": "^amazon$", "COMMERCIAL": "^sale$"},
        url_placeholder="[URL]",
        handle_placeholder="@user",
        input_template="query: {body} {hashtags}",
    )
    metadata = dict(model_version="fixture", preprocessing=asset)
    data = dict(
        id=post,
        creator_id=creator,
        caption="Fixture education caption",
        metrics_json={},
        data_provenance="PUBLIC_OBSERVABLE",
        platform="YOUTUBE",
        input_hash=source_input_hash("Fixture education caption", {}),
        status="completed",
        category_id="education_and_finance",
        subcategory_id=None,
        subject_tags=[],
        gate_reason=None,
        error_code=None,
        truncated=False,
        original_token_count=8,
        embedding=json.dumps(vector().tolist()),
        encoder_id="intfloat/multilingual-e5-small",
        encoder_revision=config["encoder_revision"],
    )

    class Result:
        closed = False

        def mappings(self):
            return [data]

        def close(self):
            self.closed = True

    class Connection:
        streaming = False
        queries = []
        result = Result()

        def scalar(self, query):
            text = str(query)
            self.queries.append(text)
            if text.startswith("SHOW"):
                assert not self.streaming, "SHOW must not use a server-side cursor"
                return "on"
            assert text.startswith("SELECT")
            return "bb_output01_phase3_dev" if "current_database" in text else 1

        def execution_options(self, **options):
            self.streaming = options["stream_results"]
            return self

        def execute(self, query, params):
            assert self.streaming and str(query).startswith("SELECT")
            return self.result

    connection = Connection()

    class Repository:
        policy_path = policy_file

        def __init__(self, url):
            pass

        def validate(self, version):
            pass

        def policy(self):
            return {"creators": {creator}, "excluded": set()}

        def _metadata(self, *args):
            return [{"id": creator}]

        @contextmanager
        def read(self):
            yield connection

        def close(self):
            pass

    monkeypatch.setattr(source, "ReadRepository", Repository)
    monkeypatch.setattr(source, "verify_assets", lambda *args: metadata)
    rows, vectors, meta, audit = source.snapshot(
        dict(config, language_file=None), "fixture", "fixture", "fixture"
    )
    assert len(rows) == 1 and vectors.shape == (1, 384)
    assert connection.result.closed and not connection.streaming
    assert audit["database"]["before"] == audit["database"]["after"]
