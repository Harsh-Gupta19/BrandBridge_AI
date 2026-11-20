"""Output02 fixture tests; no genuine dataset fitting or Test evaluation."""

import copy
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest
from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import seal, verified
from experiments.output_02.brandbridge_output02.artifacts import (
    code_bundle,
    load_bundle,
    save_bundle,
)
from experiments.output_02.brandbridge_output02.cache import Cache
from experiments.output_02.brandbridge_output02.config import CLASSES, MODELS, VARIANTS, load_config
from experiments.output_02.brandbridge_output02.data import (
    assemble,
    hand_labels,
    membership,
    read_rows,
)
from experiments.output_02.brandbridge_output02.evaluation import (
    evaluate,
    paired,
    point,
    probabilities,
)
from experiments.output_02.brandbridge_output02.features import (
    matrix,
    prepare_record,
    scalar_features,
)
from experiments.output_02.brandbridge_output02.inference import combine, predict, prepare_inference
from experiments.output_02.brandbridge_output02.rules import boolean
from experiments.output_02.brandbridge_output02.rules import evaluate as rule_eval
from experiments.output_02.brandbridge_output02.schema import write_outputs
from experiments.output_02.brandbridge_output02.thresholds import tune
from experiments.output_02.brandbridge_output02.training import fit, weights

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def config():
    return load_config(ROOT / "experiments/output_02/configs/method_01.yaml")


@pytest.fixture
def asset():
    return json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())


def prepared(text, asset, config, **extra):
    row = {
        "post_id": "p",
        "creator_id": "creator",
        "identity_component_id": "creator",
        "split": "train",
        "caption": text,
        **extra,
    }
    pre = prepare_record(row, asset)
    tab, flags = scalar_features(pre, config)
    rule = rule_eval(pre, row.get("platform_paid_partnership"), config)
    rule.evidence["flags"] = {k: v for k, v in flags.items() if v}
    return dict(
        row,
        _pre=pre,
        _tabular=tab,
        _rule=rule,
        _target=0,
        _source="hand",
        _train=True,
        _eval=False,
        _weight=1.0,
        _provenance={
            "source": "hand_label_file",
            "labeller": "fixture",
            "unsure": False,
            "independently_reviewed": False,
        },
    )


@pytest.mark.parametrize(
    "tag,target",
    [
        ("#ad", 0),
        ("#affiliate", 1),
        ("#affiliatelink", 1),
        ("#commissionsearned", 1),
        ("#gympartner", None),
        ("#ideal", None),
    ],
)
def test_disclosure_exception_and_boundaries(config, asset, tag, target):
    row = prepared("A caption " + tag, asset, config)
    assert row["_rule"].class_id == target
    if tag == "#ideal":
        assert row["_pre"]["ht_commercial"] == 0


def test_mixed_precedence_and_gate_rules(config, asset):
    row = prepared("#affiliate #ad", asset, config)
    rule = row["_rule"]
    assert rule.class_id == 0 and {m["class_id"] for m in rule.matches} == {0, 1}
    ad = prepared("#ad", asset, config)
    assert ad["_pre"]["gate_unclear"] and ad["_rule"].class_id == 0
    gated = prepared("✨✨", asset, config)
    out = combine(gated, None, {}, config, "fixture")
    assert (
        out["commercial_intent"] == "Organic"
        and out["confidence_band"] == "low"
        and out["needs_review"]
    )
    assert out["ci_probs"] == {} and out["organic_or_sponsored"] == "ORGANIC"


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ("", None),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("true", True),
        (False, False),
    ],
)
def test_strict_booleans(value, expected):
    assert boolean(value) is expected


def test_platform_unknown_false_and_true(config, asset):
    for value in (None, "false", False):
        assert (
            prepared("An ordinary caption", asset, config, platform_paid_partnership=value)[
                "_rule"
            ].class_id
            is None
        )
    assert (
        prepared("An ordinary caption", asset, config, platform_paid_partnership="true")[
            "_rule"
        ].class_id
        == 0
    )
    with pytest.raises(ValueError):
        boolean("maybe")


def test_phrase_uses_handles_before_replacement_and_ambiguity(config, asset):
    row = prepared("Thanks to @realbrand for gifting this item", asset, config)
    assert "@user" in row["_pre"]["body"]
    assert row["_rule"].class_id == 0 and "@realbrand" in row["_rule"].evidence["phrases"][0]
    assert prepared("An affiliate link is below", asset, config)["_rule"].class_id == 1
    ambiguous = prepared(
        'A tutorial: "not sponsored by anyone" means a disclosure example', asset, config
    )["_rule"]
    assert ambiguous.class_id == 0 and ambiguous.needs_review
    assert set(ambiguous.evidence["ambiguity_warnings"]) == {
        "possible_negated_mention",
        "possible_quoted_mention",
        "possible_educational_mention",
    }


@pytest.mark.parametrize(
    "name,positive,negative",
    [
        ("HAS_URL", "See https://example.test", "No address today"),
        ("LINK_IN_BIO", "link is in my bio", "A biologist speaks"),
        ("DISCOUNT_CODE", "use code RIYA10", "The code is poetic"),
        ("PRICE", "Only ₹499 today", "A priceless memory"),
        ("DISCOUNT_WORDS", "20% off", "The office is open"),
        ("SELF_PROMO", "subscribe karo", "A submarine arrived"),
        ("MARKETPLACE_TXT", "amazon finds", "Amazonian forests"),
    ],
)
def test_exact_pattern_features(config, asset, name, positive, negative):
    for text, expected in ((positive, True), (negative, False)):
        pre = prepare_record({"caption": text}, asset)
        tab, flags = scalar_features(pre, config)
        assert flags[name] is expected and tab.shape == (13,)


def test_feature_dimensions_and_token_mentions(config, asset):
    row = prepared("Talk to @first and @second #food", asset, config)
    assert row["_tabular"][-1] == pytest.approx(np.log1p(2))
    pre = dict(row["_pre"], body="prefix@userish @user @user_extra @user")
    assert scalar_features(pre, config)[0][-1] == pytest.approx(np.log1p(2))

    class C:
        def lookup(self, row):
            return np.r_[1.0, np.zeros(383)].astype("float32")

    for variant, dimension in [("embedding", 384), ("tabular", 13), ("full", 397)]:
        assert matrix([row], variant, C()).shape == (1, dimension)
    with pytest.raises(ValueError, match="zero fallback"):
        matrix([row], "full")


def source_rows(asset, config, n=16, split="train"):
    rows = []
    members = {}
    labels = {}
    for i in range(n):
        identity = f"{split}_{i}"
        creator = f"{split}_creator{i % 4}"
        row = {
            "post_id": identity,
            "creator_id": creator,
            "identity_component_id": creator,
            "split": split,
            "raw_caption": f"A plain story {i}",
            "hashtags": [],
            "reason": "",
        }
        pre = prepare_record(row, asset)
        row["model_text"] = pre["model_text"]
        row["gate_unclear"] = pre["gate_unclear"]
        rows.append(row)
        members[identity] = {
            k: row[k] for k in ("post_id", "creator_id", "identity_component_id", "split")
        }
        labels[identity] = {
            "commercial_intent": CLASSES[i % 4],
            "unsure": False,
            "labeller": "fixture",
        }
    return rows, members, labels


def test_hand_overrides_weak_conflicts_unsure_and_heldout(config, asset, tmp_path):
    rows, member, label = source_rows(asset, config, n=4)
    val, vm, vl = source_rows(asset, config, n=4, split="validation")
    rows += val
    member.update(vm)
    label.update(vl)
    label["validation_1"]["unsure"] = True
    aux = {
        r["post_id"]: {
            "commercial_intent_status": "weak_label",
            "commercial_intent_weak": "Organic",
        }
        for r in rows
    }
    del label["train_2"]
    del label["validation_2"]
    data, audit = assemble(rows, member, label, {"train_3"}, aux, asset, config)
    by = {r["post_id"]: r for r in data}
    assert by["train_0"]["_source"] == "hand" and by["train_0"]["_target"] == 0
    assert by["train_2"]["_source"] == "weak" and by["train_2"]["_weight"] == 0.3
    assert (
        not by["train_3"]["_train"] and by["train_3"]["_reason"] == "conflicting_hand_annotations"
    )
    assert not by["validation_1"]["_eval"] and not by["validation_2"]["_eval"]
    assert all(not r["_train"] for r in data if r["split"] != "train")
    path = tmp_path / "labels.csv"
    path.write_text(
        "post_id,commercial_intent,unsure,labeller\ntrain_0,Organic,false,a\ntrain_0,Organic,false,a\ntrain_0,Brand-sponsored,true,b\n"
    )
    _, conflict, counts = hand_labels(path, member, {"train", "validation"})
    assert conflict == {"train_0"} and counts["identical_duplicates_resolved"] == 1
    path.write_text("post_id,commercial_intent,unsure,labeller\ntrain_0,Organic,maybe,a\n")
    with pytest.raises(ValueError):
        hand_labels(path, member, {"train"})


def test_weak_cap_deterministic_and_gate_eval_included(config, asset):
    rows, member, _ = source_rows(asset, config, n=20)
    aux = {
        r["post_id"]: {
            "commercial_intent_status": "weak_label",
            "commercial_intent_weak": "Organic",
        }
        for r in rows
    }
    config["weights"]["maximum_weak_organic"] = 3
    a, _ = assemble(rows, member, {}, set(), aux, asset, config)
    b, _ = assemble(rows, member, {}, set(), aux, asset, config)
    assert sum(r["_train"] for r in a) == 3
    assert [r["post_id"] for r in a if r["_train"]] == [r["post_id"] for r in b if r["_train"]]
    rows, member, labels = source_rows(asset, config, n=1, split="validation")
    rows[0].update(raw_caption="#ad", reason="gate_unclear")
    rows[0].pop("model_text")
    rows[0].pop("gate_unclear")
    data, _ = assemble(rows, member, labels, set(), {}, asset, config)
    assert data[0]["_eval"] and data[0]["_rule"].class_id == 0


def test_membership_creator_leakage_and_test_reader_denied(tmp_path):
    path = tmp_path / "membership.csv"
    path.write_text(
        "post_id,creator_id,identity_component_id,split\na,c,g,train\nb,d,g,validation\n"
    )
    with pytest.raises(ValueError, match="leakage"):
        membership(path)
    # No actual protected package is opened; explicit Test read is refused.
    package = tmp_path / "package"
    package.mkdir()
    seal(package, {})
    with pytest.raises(ValueError, match="Test is forbidden"):
        read_rows(package, ["test"])


def train_fixture(asset, config):
    rows, member, labels = source_rows(asset, config, n=24)
    data, _ = assemble(rows, member, labels, set(), {}, asset, config)
    for i, row in enumerate(data):
        row["_tabular"] = np.r_[float(i % 4), np.zeros(12)].astype("float32")
    return data


def test_train_only_scaler_and_weights_applied_once(config, asset):
    rows = train_fixture(asset, config)
    rows[0]["_weight"] = 0.5
    effective, info = weights(rows)
    assert effective[0] == pytest.approx(info["class_weights"][0] * 0.5)
    estimator, summary = fit("lr", "tabular", rows, [], None, config)
    assert estimator.named_steps["model"].class_weight is None
    assert np.allclose(
        estimator.named_steps["scaler"].mean_, np.stack([r["_tabular"] for r in rows]).mean(axis=0)
    )
    assert estimator.named_steps["scaler"].n_samples_seen_ == len(rows)
    bad = copy.deepcopy(rows)
    bad[0]["split"] = "validation"
    with pytest.raises(ValueError, match="TRAIN"):
        weights(bad)
    with pytest.raises(ValueError, match="four-class"):
        weights([r for r in rows if r["_target"] != 3])


def test_threshold_lowest_support_fallback_and_suppression(config, asset):
    scores = np.r_[0.45, 0.5, np.linspace(0.6, 0.95, 10)]
    prob = np.stack([scores, (1 - scores) / 3, (1 - scores) / 3, (1 - scores) / 3], axis=1)
    y = np.r_[3, 3, np.zeros(10, int)]
    groups = ["c" + str(i % 3) for i in range(12)]
    thresholds, search = tune(y, prob, groups, config)
    assert thresholds[CLASSES[0]]["high"]["threshold"] == pytest.approx(0.5)
    assert thresholds[CLASSES[0]]["medium"]["threshold"] == pytest.approx(0.45)
    assert thresholds[CLASSES[1]]["high"]["threshold"] == 1.01
    none, _ = tune(y, prob, ["same"] * 12, config)
    assert none[CLASSES[0]]["high"]["threshold"] == 1.01
    row = prepared("Ordinary caption", asset, config)
    out = combine(row, np.array([0.4, 0.2, 0.2, 0.2]), none, config, "fixture")
    assert (
        out["commercial_intent"] == "Organic"
        and out["suppressed_non_organic"]
        and out["needs_review"]
    )
    assert (
        out["raw_top_class"] == CLASSES[0]
        and out["raw_top_probability"] == 0.4
        and len(out["ci_probs"]) == 4
    )
    rule = combine(prepared("#ad", asset, config), None, {}, config, "fixture")
    assert (
        rule["ci_probs"] == {}
        and rule["raw_top_probability"] is None
        and rule["organic_or_sponsored"] == "SPONSORED"
    )


def test_undefined_precision_and_probability_metrics_no_rule_onehot(config, asset):
    thresholds = {
        name: {"high": {"threshold": 1.01}, "medium": {"threshold": 1.01}} for name in CLASSES[:3]
    }
    r = combine(
        prepared("Plain caption", asset, config),
        np.array([0.1, 0.1, 0.1, 0.7]),
        thresholds,
        config,
        "fixture",
    )
    assert point([r])["brand_high"]["precision"] is None
    rule = combine(prepared("#ad", asset, config), None, {}, config, "fixture")
    assert probabilities([rule])[CLASSES[0]]["n_eval"] == 0
    config["metrics"]["bootstrap_resamples"] = 40
    metrics, reps = evaluate([rule], config)
    assert metrics["intervals"]["brand_high_precision"]["lower"] is None
    assert metrics["breakdowns"][0]["small_sample_warning"]
    assert paired(reps, reps)["macro_f1"]["lower"] is None


def test_csv_parquet_and_bundle_reload(config, asset, tmp_path):
    rows = train_fixture(asset, config)
    estimator, _ = fit("lr", "tabular", rows, [], None, config)
    thresholds = {
        name: {"high": {"threshold": 0.5}, "medium": {"threshold": 0.3}} for name in CLASSES[:3]
    }
    bundle = {
        "estimator": estimator,
        "config": config,
        "variant": "tabular",
        "model_version": "fixture",
        "thresholds": thresholds,
    }
    before = predict(bundle, rows[:4])
    save_bundle(tmp_path / "bundle", bundle, asset, {"fixture": True})
    restored, _ = load_bundle(tmp_path / "bundle")
    after = predict(restored, rows[:4])
    assert before == after
    write_outputs(before, tmp_path)
    with (tmp_path / "predictions.csv").open() as f:
        csv_rows = list(csv.DictReader(f))
    assert json.loads(csv_rows[0]["ci_probs"]) == before[0]["ci_probs"]
    assert pq.read_table(tmp_path / "predictions.parquet").num_rows == 4


def cache_fixture(path, split, records, config):
    path.mkdir()
    index = []
    for j, row in enumerate(records):
        index.append(
            {
                "post_id": row["post_id"],
                "input_hash": hashlib.sha256(row["_pre"]["model_text"].encode()).hexdigest(),
                "split": split,
                "embedding_index": j,
                "status": "encoded_input",
            }
        )
    job = {
        "split": split,
        "encoder": {
            "model_id": config["embedding"]["model_id"],
            "encoder_revision": config["embedding"]["revision"],
            "tokenizer_revision": config["embedding"]["revision"],
        },
        "settings": {
            k: config["embedding"][k]
            for k in ("dimension", "dtype", "max_length", "pooling", "normalization")
        },
        "preprocessing_versions": ["output01_preprocess_v1"],
    }
    (path / "job.json").write_text(json.dumps(job))
    (path / "index.jsonl").write_text("".join(json.dumps(r) + "\n" for r in index))
    np.save(
        path / "embeddings.npy",
        np.tile(np.r_[1.0, np.zeros(383)].astype("float32"), (len(records), 1)),
        allow_pickle=False,
    )
    files = {
        p.name: {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in path.iterdir()
    }
    (path / "complete.json").write_text(
        json.dumps({"state": "complete", "identity": job, "files": files, "rows": len(records)})
    )


def test_cache_alignment_missing_stale_and_integrity(config, asset, tmp_path):
    rows = train_fixture(asset, config)
    cache_fixture(tmp_path / "train", "train", rows, config)
    cache = Cache({"train": tmp_path / "train"}, config)
    assert cache.lookup(rows[0]).shape == (384,)
    stale = copy.deepcopy(rows[0])
    stale["_pre"]["model_text"] += " changed"
    with pytest.raises(ValueError, match="Stale"):
        cache.lookup(stale)
    missing = dict(rows[0], post_id="absent")
    with pytest.raises(ValueError, match="Missing"):
        cache.lookup(missing)
    with pytest.raises(ValueError, match="Test cache"):
        Cache({"test": tmp_path / "train"}, config)
    with (tmp_path / "train/embeddings.npy").open("ab") as f:
        f.write(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        Cache({"train": tmp_path / "train"}, config)


def test_inference_heldout_and_quarantine_denied(config, asset):
    rows, member, _ = source_rows(asset, config, n=1, split="test")
    with pytest.raises(ValueError, match="Test inference"):
        prepare_inference(rows, asset, config, member)
    rows, member, _ = source_rows(asset, config, n=1)
    member[rows[0]["post_id"]]["reason"] = "duplicate_conflict"
    with pytest.raises(ValueError, match="Quarantine"):
        prepare_inference(rows, asset, config, member)


def test_normal_workflow_never_opens_test_and_no_forced_winner(
    config, asset, tmp_path, monkeypatch
):
    import pyarrow as pa
    from experiments.output_02.brandbridge_output02 import workflow

    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    train, tm, tl = source_rows(asset, config, n=24)
    val, vm, vl = source_rows(asset, config, n=12, split="validation")
    members = {**tm, **vm}
    labels = {**tl, **vl}
    records, _ = assemble(train + val, members, labels, set(), {}, asset, config)
    package = tmp_path / "package"
    package.mkdir()
    for split, rows in [("train", train), ("validation", val)]:
        pq.write_table(pa.Table.from_pylist(rows), package / (split + ".parquet"))
    seal(package, {"fixture": True})
    membership_path = tmp_path / "membership.csv"
    with membership_path.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["post_id", "creator_id", "identity_component_id", "split"]
        )
        writer.writeheader()
        writer.writerows(members.values())
    label_path = tmp_path / "labels.csv"
    with label_path.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["post_id", "commercial_intent", "unsure", "labeller"]
        )
        writer.writeheader()
        writer.writerows(dict(post_id=i, **r) for i, r in labels.items())
    asset_path = tmp_path / "asset.json"
    asset_path.write_text(json.dumps(asset))
    for split in ("train", "validation"):
        cache_fixture(tmp_path / split, split, [r for r in records if r["split"] == split], config)
    config["inputs"].update(
        training_package=str(package),
        membership_csv=str(membership_path),
        hand_labels_csv=str(label_path),
        preprocessing_asset=str(asset_path),
        train_cache=str(tmp_path / "train"),
        validation_cache=str(tmp_path / "validation"),
    )
    config["outputs"]["root"] = str(tmp_path / "runs")
    config["metrics"]["bootstrap_resamples"] = 40
    env = workflow.environment()
    env["versions"]["lightgbm"] = "fixture-interface-only"
    monkeypatch.setattr(workflow, "environment", lambda: env)
    calls = []
    real_fit = workflow.fit

    def fixture_fit(model, variant, *args):
        calls.append((model, variant))
        return real_fit("lr", variant, *args)

    monkeypatch.setattr(workflow, "fit", fixture_fit)
    run = workflow.train(config)
    verified(run)
    assert calls == [(model, variant) for model in MODELS for variant in VARIANTS]
    selection = json.loads((run / "selection.json").read_text())
    assert selection["winner"] is None and selection["test_accessed"] is False
    assert not list(run.rglob("*test*.parquet"))
    with pytest.raises(ValueError, match="execute-test"):
        workflow.evaluate_test(config, run, Path("never-open-test"), Path("never-open-cache"))

    # The real importer can combine original and reused-vector cache roots.
    # Transfer must materialize only eligible Train/Validation vectors.
    import zipfile

    from experiments.output_02.brandbridge_output02.transfer import prepare_upload

    config["inputs"]["train_cache"] = [config["inputs"]["train_cache"]]
    upload = prepare_upload(config, tmp_path / "upload.zip", ROOT)
    with zipfile.ZipFile(upload) as archive:
        assert not any("test" in name or ".env" in name for name in archive.namelist())
        portable = json.loads(archive.read("config.yaml"))
        assert portable["inputs"]["train_cache"] == "caches/train"
        index = [json.loads(line) for line in archive.read("caches/train/index.jsonl").splitlines()]
        assert {r["post_id"] for r in index} == {r["post_id"] for r in records if r["_train"]}


def test_portable_code_allowlist(tmp_path):
    import zipfile

    destination = tmp_path / "code.zip"
    code_bundle(ROOT, destination)
    with zipfile.ZipFile(destination) as z:
        names = z.namelist()
        assert "experiments/output_02/brandbridge_output02/training.py" in names
        assert all(
            ".env" not in name and "parquet" not in name and "safetensors" not in name
            for name in names
        )
