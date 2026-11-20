"""Output03 fixture-only contracts; no real sources, model downloads or Test data."""

import copy
import csv
import json
from pathlib import Path

import joblib
import numpy as np
import pytest
from experiments.output_03.brandbridge_output03.artifacts import export_predictions, seal
from experiments.output_03.brandbridge_output03.baseline import mapping
from experiments.output_03.brandbridge_output03.config import CLASSES, boolean, load_config
from experiments.output_03.brandbridge_output03.data import (
    eligibility,
    frozen_membership,
    workbook_labels,
)
from experiments.output_03.brandbridge_output03.evaluation import basic, bootstrap, evaluate
from experiments.output_03.brandbridge_output03.features import Features
from experiments.output_03.brandbridge_output03.inference import load_bundle, predict_prepared
from experiments.output_03.brandbridge_output03.rules import constrain, iso_output, route
from experiments.output_03.brandbridge_output03.text import (
    lang_text,
    prepare_record,
    script_evidence,
)
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def config():
    return load_config(ROOT / "experiments/output_03/configs/method_01.yaml")


@pytest.fixture
def asset(config):
    return {
        "reach_list": [],
        "patterns": {"DISCLOSURE": r"^ad$", "MARKETPLACE": r"^amazon$", "COMMERCIAL": r"^sale$"},
        "url_placeholder": "[URL]",
        "handle_placeholder": "@user",
        "input_template": "query: {body} {hashtags}",
    }


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Aaj ka workout bahut tough tha", "Latin"),
        ("आज बनाएंगे आलू पराठा", "Devanagari"),
        ("আজকের রেসিপি", "Other Indic"),
        ("✨✨", "None"),
        ("abअब", "Mixed"),
        ("中文", "Mixed"),
    ],
)
def test_scripts(text, expected, config):
    assert script_evidence(lang_text(text), config)["script"] == expected


def test_roman_hinglish_and_repeated_tokens(config, asset):
    r = prepare_record({"caption": "Aaj ka workout bahut tough tha"}, config, asset)
    assert r["hinglish_word_rate"] > 0.3
    r = prepare_record({"caption": "hai hai hello"}, config, asset)
    assert r["hinglish_word_count"] == 2 and r["hinglish_word_rate"] == pytest.approx(2 / 3)


def test_text_span_removal():
    assert lang_text("#हिंदी #English") == ""
    result = lang_text("Hello#हिंदी world https://a.in/hi#hai @someone 123 [URL] ✨")
    assert result == "Hello world"
    assert lang_text("hello123world") == "hello world"


def test_marks_unrecognised_and_ties(config):
    r = script_evidence("\u0301a\u0301文\u0301", config)
    assert r["letter_count"] == 4 and r["unrecognised_letter_count"] == 2
    assert r["script_shares"]["Latin"] == 0.5
    r = script_evidence("অअ", config)
    assert r["script"] == "Mixed"
    r = script_evidence("অஅ", config)
    assert r["dominant_other_script"] == "Bengali" and r["dominant_other_script_tie"]
    assert iso_output(3, r)[0] == ["und"]


def test_legacy_rules_probability_constraints_and_iso(config, asset):
    bengali = prepare_record({"caption": "আজকের রেসিপি"}, config, asset)
    assert route(bengali)[:2] == (3, "other_indic_script")
    assert iso_output(3, bengali)[:3] == (["bn"], "provisional_script_compatibility", True)
    no_text = prepare_record({"caption": "✨✨"}, config, asset)
    assert route(no_text)[0] == 4 and iso_output(4, no_text)[0] == []
    hindi = prepare_record({"caption": "आज बनाएंगे आलू पराठा"}, config, asset)
    # The archived v1 config must remain reproducible; the new policy has a separate test.
    assert route(hindi)[2] == [2, 3]
    p, zero = constrain([0.8, 0.1, 0.08, 0.02], [2, 3])
    assert p[:2].sum() == 0 and p[2] == pytest.approx(0.8) and not zero
    p, zero = constrain([1, 0, 0, 0], [2, 3])
    assert zero and p[2] == p[3] == 0.5
    assert iso_output(1, hindi)[0] == ["hi", "en"]
    arabic = prepare_record({"caption": "السلام"}, config, asset)
    assert "does not prove Urdu" in iso_output(3, arabic)[3]


@pytest.mark.parametrize(
    "value,expected", [("false", False), ("true", True), ("0", False), ("1", True), (False, False)]
)
def test_boolean(value, expected):
    assert boolean(value) is expected


def label_row(detail="english", group="english", finalized="true", split="train"):
    return dict(
        language_detail=detail,
        language_group=group,
        finalized=finalized,
        split=split,
        gate_unclear=False,
        script="Latin",
    )


def test_eligibility_and_iso(config):
    assert eligibility(label_row(finalized="false"), config)["primary"] is False
    assert eligibility(label_row(detail="unclear", group="unclear"), config)["train"] is False
    assert eligibility(label_row(detail="en", group="english"), config)["train"] is False
    enabled = dict(config, use_iso_labels=True)
    r = eligibility(label_row(detail="hi-Latn", group="hinglish"), enabled)
    assert r["train"] and r["source_weight"] == 0.3
    assert not eligibility(label_row(detail="en", split="validation"), enabled)["train"]
    assert (
        eligibility(label_row(group="hindi"), config)["reason"]
        == "quarantine_language_group_mismatch"
    )
    assert (
        eligibility(label_row(detail="xx"), enabled)["reason"]
        == "quarantine_unknown_language_detail"
    )
    assert eligibility(label_row(), enabled)["source_weight"] == 1
    with pytest.raises(ValueError):
        eligibility(label_row(finalized="perhaps"), config)


def fixture_records(config, asset):
    texts = [
        "English language healthy fitness training today",
        "aaj ka bahut acha hai bhai",
        "आज हम बनाएंगे स्वादिष्ट खाना",
        "hamar bhojpuri gaon hamar sansar",
    ]
    records = []
    for label, text in enumerate(texts):
        for i in range(4):
            r = prepare_record(
                dict(
                    post_id=f"p{label}_{i}", creator_id=f"c{label}_{i}", caption=text, split="train"
                ),
                config,
                asset,
            )
            r.update(train=True, target=label, primary=True, label_provenance={}, source_weight=1)
            records.append(r)
    return records


def test_features_train_only_and_roundtrip(tmp_path, config, asset):
    records = fixture_records(config, asset)
    features = Features().fit(records)
    assert features.transform(records).format == "csr"
    old_vocab = features.vectorizer.vocabulary_.copy()
    val = copy.deepcopy(records)
    for r in val:
        r["split"] = "validation"
        r["lang_text"] += " zzzunseenvalidationword"
    features.transform(val)
    assert features.vectorizer.vocabulary_ == old_vocab
    with pytest.raises(ValueError):
        Features().fit(val)
    model = LogisticRegression(max_iter=500).fit(
        features.transform(records), [r["target"] for r in records]
    )
    p = predict_prepared(val, features, model, config, "fixture")
    extra = [prepare_record(dict(post_id="rule", creator_id="c", caption="✨✨"), config, asset)]
    rule = predict_prepared(extra, features, model, config, "fixture")[0]
    assert rule["language_probs"] == {} and rule["language_confidence"] is None
    assert rule["needs_review"] and rule["iso_languages"] == []
    export_predictions(tmp_path / "output", p + [rule])
    with (tmp_path / "output/predictions.csv").open(newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert json.loads(csv_rows[-1]["language_probs"]) == {}
    assert json.loads(csv_rows[-1]["language_confidence"]) is None
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "config.json").write_text(json.dumps(config))
    (bundle / "preprocessing.json").write_text(json.dumps(asset))
    joblib.dump(
        dict(features=features, model=model, model_version="fixture"), bundle / "model.joblib"
    )
    seal(bundle, {"fixture": True})
    loaded = load_bundle(bundle)
    inputs = [{k: r[k] for k in ["post_id", "creator_id", "raw_caption", "split"]} for r in records]
    before = predict_prepared(records, features, model, config, "fixture")
    after = loaded.predict_batch(inputs)
    assert [r["language_probs"] for r in before] == [r["language_probs"] for r in after]
    for row in p:
        if row["script"] == "Devanagari":
            assert row["language_group"] not in ["English", "Hinglish"]


def test_unclear_counts_as_error_and_bootstrap(config):
    row = dict(post_id="a", creator_id="c", true_language_group="English", language_group="Unclear")
    metrics = basic([row])
    assert metrics["n_eval"] == 1 and metrics["accuracy"] == 0 and metrics["macro_f1"] == 0
    assert metrics["confusion"][0][4] == 1
    assert bootstrap([row], config)["interval"] is None


def test_baseline_coverage():
    assert mapping("hi", "Latin") == 1 and mapping("hi", "Devanagari") == 2
    assert mapping("hi", "Mixed") is None
    assert mapping("de", "Latin") == 0
    assert mapping("xx", "Mixed") is None


def test_workbook_and_membership_test_never_resolved(tmp_path, config):
    # XML has an intentionally malformed forbidden Test label: reader must not retain it.
    from tools.commercial_intent_labelling.workbook import MetadataWorkbook

    columns = ["post_id", "creator_id", "language_detail", "language_group", "finalized"]
    book = tmp_path / "book"
    (book / "xl/_rels").mkdir(parents=True)
    (book / "xl/worksheets").mkdir()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    (book / "xl/workbook.xml").write_text(
        f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Post Rows (mapped)" r:id="r1"/></sheets></workbook>'
    )
    (book / "xl/_rels/workbook.xml.rels").write_text(
        '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>'
    )
    data = [
        columns,
        ["train", "creator", "english", "english", "true"],
        ["test", "protected", "FORBIDDEN_TEST_LABEL", "also forbidden", "invalid"],
    ]

    def xmlrow(n, values):
        return (
            f'<row r="{n}">'
            + "".join(
                f'<c r="{chr(65 + i)}{n}" t="inlineStr"><is><t>{v}</t></is></c>'
                for i, v in enumerate(values)
            )
            + "</row>"
        )

    (book / "xl/worksheets/sheet1.xml").write_text(
        f'<worksheet xmlns="{ns}"><sheetData>'
        + "".join(xmlrow(n, v) for n, v in enumerate(data, 1))
        + "</sheetData></worksheet>"
    )
    cfg = copy.deepcopy(config)
    cfg["inputs"]["workbook"] = str(book)
    labels, _ = workbook_labels(cfg, {"train": {"creator_id": "creator"}})
    assert set(labels) == {"train"} and labels["train"]["language_detail"] == "english"
    assert MetadataWorkbook(book).headers()["A"] == "post_id"
    members = tmp_path / "membership.csv"
    components = tmp_path / "components.csv"
    headers = ["post_id", "creator_id", "identity_component_id", "split", "reason"]
    with members.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        w.writerows(
            [
                dict(
                    post_id="train",
                    creator_id="creator",
                    identity_component_id="c1",
                    split="train",
                    reason="",
                ),
                dict(
                    post_id="test",
                    creator_id="protected",
                    identity_component_id="c2",
                    split="test",
                    reason="",
                ),
            ]
        )
    with components.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers[1:4])
        w.writeheader()
        w.writerows(
            [
                dict(creator_id="creator", identity_component_id="c1", split="train"),
                dict(creator_id="protected", identity_component_id="c2", split="test"),
            ]
        )
    cfg["inputs"].update(membership=str(members), components=str(components))
    safe, _ = frozen_membership(cfg)
    assert set(safe) == {"train"}


def test_source_loader_fetches_only_safe_ids(monkeypatch, config, asset):
    from contextlib import contextmanager

    from experiments.output_03.brandbridge_output03 import data

    safe = {
        "safe": {"creator_id": "creator", "split": "train", "identity_component_id": "component"}
    }
    monkeypatch.setattr(data, "frozen_membership", lambda c: (safe, {"test_metadata": 1}))
    monkeypatch.setattr(
        data,
        "workbook_labels",
        lambda c, a: (
            {
                "safe": {
                    "post_id": "safe",
                    "creator_id": "creator",
                    "language_detail": "english",
                    "language_group": "english",
                    "finalized": "true",
                }
            },
            {},
        ),
    )
    fetched = []

    class Source:
        def identity(self):
            return {"read_only": "on"}

        def metadata(self):
            return [
                dict(post_id="safe", creator_id="creator", role="pool", record_role=None),
                dict(post_id="test", creator_id="protected", role="pool", record_role=None),
            ]

        def fetch(self, ids, approved):
            assert ids == ["safe"] and set(approved) == {"safe"}
            fetched.extend(ids)
            return [
                dict(
                    post_id="safe", creator_id="creator", caption="Hello natural words", hashtags=[]
                )
            ]

    @contextmanager
    def source(holder):
        yield Source()

    monkeypatch.setattr(data, "training", source)
    rows, audit = data.load_dataset(config, asset)
    assert fetched == ["safe"] and len(rows) == 1 and audit["failures"] == []


def test_all_metrics_keep_rule_abstentions_and_raw_calibration(config, asset):
    records = fixture_records(config, asset)
    features = Features().fit(records)
    model = LogisticRegression(max_iter=500).fit(
        features.transform(records), [r["target"] for r in records]
    )
    for r in records:
        r["split"] = "validation"
    predictions = predict_prepared(records, features, model, config, "fixture")
    # Force one true-English row to a rule abstention, with no invented probability.
    predictions[0].update(
        language_group="Unclear",
        language_probs={},
        raw_language_probs={},
        language_confidence=None,
        label_source="RULE",
        rule_name="no_letters",
        needs_review=True,
    )
    metrics = evaluate(predictions, dict(config, bootstrap_resamples=5))
    assert metrics["n_eval"] == 16 and metrics["confusion"][0][4] == 1
    assert metrics["calibration"]["language_probs"]["n_eval"] == 15
    assert len(metrics["calibration"]["language_probs"]["bins"]) == 10
    assert metrics["creator_bootstrap"]["resamples"] == 5
    assert metrics["threshold_coverage"]
    with pytest.raises(ValueError):
        bootstrap(predictions, config, list(reversed(predictions)))


def test_training_constants_and_no_unclear(config, asset):
    from experiments.output_03.brandbridge_output03.training import fit_candidates

    records = fixture_records(config, asset)
    # Eligibility, not a guessed label string, controls entry into training.
    unclear = prepare_record(
        dict(
            post_id="unclear",
            creator_id="u",
            caption="✨✨",
            split="train",
            language_detail="unclear",
            language_group="unclear",
            finalized="true",
        ),
        config,
        asset,
    )
    unclear.update(eligibility(unclear, config))
    assert not unclear["train"]
    fitted = list(fit_candidates(records + [unclear], config))
    assert len(fitted) == 3 and all(x[2]["converged"] for x in fitted)
    assert [x[2]["C"] for x in fitted] == [0.3, 1, 3]
    assert all(x[2]["weights"]["rows"] == 16 for x in fitted)
    with pytest.raises(ValueError, match="four classes"):
        list(fit_candidates(records[:4], config))


def test_public_input_validation():
    from experiments.output_03.brandbridge_output03.schema import CaptionInput
    from pydantic import ValidationError

    assert (
        CaptionInput.model_validate(dict(post_id="p", creator_id="c", raw_caption="हेलो")).caption
        == "हेलो"
    )
    for bad in [
        dict(post_id=1, creator_id="c"),
        dict(post_id="p", creator_id=7),
        dict(post_id="p", creator_id="c", hashtags="not a list"),
    ]:
        with pytest.raises(ValidationError):
            CaptionInput.model_validate(bad)


def test_fixture_full_workflow_and_portable_code(tmp_path, monkeypatch, config, asset):
    import subprocess
    import sys
    from zipfile import ZipFile

    from experiments.output_03.brandbridge_output03 import data, workflow

    cfg = copy.deepcopy(config)
    cfg["bootstrap_resamples"] = 5
    cfg["baseline"]["engine"] = "none"
    for name in ["membership", "components", "preprocessing_asset"]:
        path = tmp_path / name
        path.write_text(
            json.dumps(asset) if name == "preprocessing_asset" else "fixture metadata only"
        )
        cfg["inputs"][name] = str(path)
    train = fixture_records(cfg, asset)
    validation = copy.deepcopy(train)
    for r in validation:
        r["split"] = "validation"
        r["post_id"] = "v_" + r["post_id"]
        r["creator_id"] = "v_" + r["creator_id"]
        r["train"] = False
    rows = train + validation
    for r in rows:
        r.setdefault("hashtags", [])
        r.update(
            language_detail=["english", "hinglish", "hindi", "other"][r["target"]],
            language_group=CLASSES[r["target"]],
            finalized=True,
            reason="fixture",
        )
    audit = dict(finalized_counts={"train": 16, "validation": 16}, workbook_hashes={}, failures=[])
    monkeypatch.setattr(data, "load_dataset", lambda c, a: (rows, audit))
    monkeypatch.setattr(workflow, "OUTPUT", tmp_path / "private")
    root = workflow.run(cfg)
    assert json.loads((root / "completion.json").read_text())["status"] == "complete"
    loaded = load_bundle(root / "bundle")
    assert (
        len(
            loaded.predict_batch(
                [dict(post_id="new", creator_id="new_creator", caption="aaj bahut acha hai")]
            )
        )
        == 1
    )
    extracted = tmp_path / "standalone"
    extracted.mkdir()
    with ZipFile(root / "bundle/code_bundle.zip") as archive:
        archive.extractall(extracted)
    # -I removes cwd/PYTHONPATH: code must load without this repository on sys.path.
    script = (
        "import sys;sys.path.insert(0,"
        + repr(str(extracted))
        + ");from experiments.output_03.brandbridge_output03.inference import load_bundle;b=load_bundle("
        + repr(str(root / "bundle"))
        + ');assert len(b.predict_batch([dict(post_id="x",creator_id="c",caption="aaj bahut acha hai")]))==1'
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture
def round1_config():
    return load_config(ROOT / "experiments/output_03/configs/method_01_round1.yaml")


def test_new_devanagari_routing_allows_hinglish(round1_config, asset):
    from experiments.output_03.brandbridge_output03.config import numeric_names

    text = "आज हम सीखेंगे सही अभ्यास यह बहुत उपयोगी है शरीर के लिए इसे नियमित करना चाहिए और स्वस्थ रहना चाहिए। Welcome to this complete morning workout."
    row = prepare_record(
        dict(post_id="dev", creator_id="creator", caption=text), round1_config, asset
    )
    assert row["script"] == "Devanagari"
    assert route(row)[2] == [1, 2, 3]
    assert row["devanagari_latin_sentence"] == 1
    assert 0 < row["devanagari_english_token_share"] < 1

    class Matrix:
        def transform(self, records):
            return np.zeros((len(records), len(numeric_names(round1_config))))

    class Model:
        classes_ = np.array([0, 1, 2, 3])

        def predict_proba(self, matrix):
            return np.tile([0.8, 0.15, 0.04, 0.01], (matrix.shape[0], 1))

    result = predict_prepared([row], Matrix(), Model(), round1_config, "fixture")[0]
    assert result["language_group"] == "Hinglish"
    assert result["language_probs"]["English"] == 0
    assert result["language_probs"]["Hinglish"] == pytest.approx(0.75)
    assert sum(result["language_probs"].values()) == pytest.approx(1)


def test_cross_script_feature_boundaries(round1_config, asset):
    from experiments.output_03.brandbridge_output03.config import numeric_names
    from experiments.output_03.brandbridge_output03.features import numeric
    from experiments.output_03.brandbridge_output03.text import mixing_evidence

    evidence = mixing_evidence(
        "आज हम घर पर सही अभ्यास करें। Welcome to this morning class.", "Devanagari", round1_config
    )
    assert (
        evidence["devanagari_latin_sentence"] == 1
        and evidence["devanagari_english_token_share"] > 0
    )
    assert (
        mixing_evidence("आज हम ठीक हैं। hello world. good morning.", "Devanagari", round1_config)[
            "devanagari_latin_sentence"
        ]
        == 0
    )
    assert (
        mixing_evidence("आज हम ठीक हैं।", "Devanagari", round1_config)[
            "devanagari_english_token_share"
        ]
        == 0
    )
    assert mixing_evidence("aaj ka bahut acha hai", "Latin", round1_config) == dict(
        devanagari_english_token_share=0.0, devanagari_latin_sentence=0.0
    )
    row = prepare_record(
        dict(caption="आज हम घर पर सही अभ्यास करें। Welcome to this morning class."),
        round1_config,
        asset,
    )
    assert numeric([row], numeric_names(round1_config)).shape == (1, 7)
    assert numeric([row]).shape == (1, 5)  # Original vector order retained.


def test_overlay_requires_explicit_approval(tmp_path, config, asset):
    from experiments.output_03.brandbridge_output03.improvement import apply_overlay, reference_view

    rows = fixture_records(config, asset)
    for r in rows:
        r["label_provenance"] = {}
    fields = [
        "post_id",
        "creator_id",
        "split",
        "original_language_group",
        "reviewed_language_group",
        "approved",
    ]
    entry = dict(
        post_id=rows[0]["post_id"],
        creator_id=rows[0]["creator_id"],
        split="train",
        original_language_group="English",
        reviewed_language_group="Hinglish",
        approved="false",
    )
    path = tmp_path / "overlay.csv"

    def write(record):
        with path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerow(record)

    out = tmp_path / "output"
    out.mkdir()
    write(entry)
    result, audit = apply_overlay(rows, path, out)
    assert audit["approved_rows"] == 0 and result[0]["target"] == 0
    entry["approved"] = "true"
    write(entry)
    result, audit = apply_overlay(rows, path, out)
    assert audit["approved_train"] == 1 and result[0]["target"] == 1 and rows[0]["target"] == 0
    assert result[0]["original_target"] == 0
    predicted = [dict(post_id=rows[0]["post_id"], true_language_group="English")]
    assert reference_view(predicted, result, True)[0]["true_language_group"] == "English"
    assert reference_view(predicted, result, False)[0]["true_language_group"] == "Hinglish"
    entry["approved"] = "1"
    write(entry)
    with pytest.raises(ValueError, match="literal"):
        apply_overlay(rows, path, out)
    entry["post_id"] = "protected_test"
    entry["approved"] = "true"
    write(entry)
    with pytest.raises(ValueError, match="safe"):
        apply_overlay(rows, path, out)


def test_historical_feature_instance_without_order_preserved(config, asset):
    records = fixture_records(config, asset)
    features = Features().fit(records)
    matrix = features.transform(records)
    del features.feature_order  # Existing pre-round1 serialized Features has no attribute.
    assert (features.transform(records) != matrix).nnz == 0


def test_dual_reference_comparison_and_source_drift(tmp_path, config, asset):
    from experiments.output_03.brandbridge_output03.artifacts import atomic_json
    from experiments.output_03.brandbridge_output03.improvement import compare_previous

    rows = fixture_records(config, asset)
    features = Features().fit(rows)
    model = LogisticRegression(max_iter=500).fit(
        features.transform(rows), [r["target"] for r in rows]
    )
    for row in rows:
        row.update(
            split="validation",
            identity_component_id=row["creator_id"],
            original_target=row["target"],
        )
    predictions = predict_prepared(rows, features, model, config, "fixture_old")
    old = tmp_path / "previous"
    old.mkdir()
    export_predictions(old / "selected_predictions", predictions)
    fingerprints = dict(membership="m", components="c", data="d", workbook={})
    atomic_json(old / "fingerprints.json", fingerprints)
    atomic_json(old / "resolved_config.json", dict(config, bootstrap_resamples=5))
    atomic_json(old / "selection.json", {"selected": "fixture"})
    current = tmp_path / "current"
    current.mkdir()
    atomic_json(current / "fingerprints.json", fingerprints)
    rows[0]["target"] = 1
    cfg = dict(config, reference_run=str(old), bootstrap_resamples=5)
    result = compare_previous(current, predictions, rows, cfg, {"approved_rows": 1})
    original = result["views"]["original"]
    corrected = result["views"]["original_plus_approved_overlay"]
    assert original["current"]["n_eval"] == corrected["current"]["n_eval"] == 16
    assert original["current"]["per_class"][0]["support"] == 4
    assert corrected["current"]["per_class"][0]["support"] == 3
    assert corrected["previous"]["per_class"][0]["support"] == 3
    drift = tmp_path / "drift"
    drift.mkdir()
    atomic_json(drift / "fingerprints.json", dict(fingerprints, data="changed"))
    with pytest.raises(ValueError, match="drift"):
        compare_previous(drift, predictions, rows, cfg, {})


def test_round1_seven_feature_model_save_load(tmp_path, round1_config, asset):
    from experiments.output_03.brandbridge_output03.config import numeric_names

    rows = fixture_records(round1_config, asset)
    features = Features(numeric_names(round1_config)).fit(rows)
    assert features.scaler.n_features_in_ == 7
    model = LogisticRegression(max_iter=500).fit(
        features.transform(rows), [r["target"] for r in rows]
    )
    before = predict_prepared(rows, features, model, round1_config, "fixture_round1")
    path = tmp_path / "seven.joblib"
    joblib.dump(dict(features=features, model=model), path)
    restored = joblib.load(path)
    after = predict_prepared(
        rows, restored["features"], restored["model"], round1_config, "fixture_round1"
    )
    assert [r["language_probs"] for r in before] == [r["language_probs"] for r in after]
    assert restored["features"].feature_order == numeric_names(round1_config)
    for row in after:
        if row["script"] == "Devanagari":
            assert row["language_group"] != "English"
