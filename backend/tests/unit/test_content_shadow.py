"""Content bundles v1.1 in shadow mode (D201-D205): runtime pieces, result schema v2,
registration as candidates and the candidate catch-up job (synthetic captions, fake runtime,
in-memory SQLite). The real bundles are checked by `scripts.content_shadow check`."""

import hashlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.core import taxonomy
from app.ml.inference.content_bundles import schema_v2 as S
from app.ml.inference.content_bundles.bundle import KIND, BundleError, verify_bundle
from app.ml.inference.content_bundles.c1 import LORA_PREFIX, apply_lora
from app.ml.inference.content_bundles.decide import (
    apply_temperature,
    decide_multi,
    decide_s2,
    marginal,
)
from app.ml.inference.content_bundles.rules import RuleSet, first_match, override
from app.ml.inference.content_bundles.runtime import PostResult
from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.models.creator_profile import CreatorProfile
from app.models.enums import Platform
from app.models.model_version import ModelVersion
from app.services import content_shadow as CS
from tests.support.content_db import creator

# ---- runtime pieces ------------------------------------------------------------------------


def _toy_lora(tmp_path, **conf_overrides):
    import torch
    from safetensors.torch import save_file

    torch.manual_seed(0)
    enc = torch.nn.Module()
    enc.layer = torch.nn.ModuleList()
    for _ in range(2):
        block = torch.nn.Module()
        block.query, block.value, block.other = (torch.nn.Linear(6, 5) for _ in range(3))
        enc.layer.append(block)
    state = {}
    for i in range(2):
        for m in ("query", "value"):
            state[f"{LORA_PREFIX}layer.{i}.{m}.lora_A.weight"] = torch.randn(2, 6)
            state[f"{LORA_PREFIX}layer.{i}.{m}.lora_B.weight"] = torch.randn(5, 2)
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    save_file(state, str(adapter / "adapter_model.safetensors"))
    conf = {"peft_type": "LORA", "r": 2, "lora_alpha": 8, "target_modules": ["query", "value"],
            "use_rslora": False, "use_dora": False, "fan_in_fan_out": False, "bias": "none",
            "rank_pattern": {}, "alpha_pattern": {}, "modules_to_save": None, **conf_overrides}
    (adapter / "adapter_config.json").write_text(json.dumps(conf))
    return enc, adapter, state


def test_apply_lora_adds_scale_b_a_to_targets_only(tmp_path):
    import torch

    enc, adapter, state = _toy_lora(tmp_path)
    before = {n: p.detach().clone() for n, p in enc.named_parameters()}
    info = apply_lora(enc, adapter)
    assert info["modules"] == 4 and info["scale"] == 4.0
    for n, p in enc.named_parameters():
        module = n[: -len(".weight")]
        if n.endswith(".weight") and module.split(".")[-1] in ("query", "value"):
            a, b = state[f"{LORA_PREFIX}{module}.lora_A.weight"], state[f"{LORA_PREFIX}{module}.lora_B.weight"]
            assert torch.allclose(p, before[n] + 4.0 * (b @ a))
        else:
            assert torch.equal(p, before[n])


@pytest.mark.parametrize("override_", [{"use_dora": True}, {"use_rslora": True},
                                       {"target_modules": ["query", "value", "other"]}])
def test_apply_lora_refuses_what_it_does_not_implement(tmp_path, override_):
    enc, adapter, _ = _toy_lora(tmp_path, **override_)
    with pytest.raises(BundleError):
        apply_lora(enc, adapter)


def test_the_runtime_never_imports_peft():
    import pathlib

    for f in pathlib.Path(apply_lora.__code__.co_filename).parent.rglob("*.py"):
        code = f.read_text()
        assert "import peft" not in code and "from peft" not in code, f


def test_temperature_and_s2_category():
    parent = np.array([0, 0, 1])  # two categories; subcategories 0,1 -> 0 and 2 -> 1
    sub = np.array([[0.3, 0.2, 0.5], [0.1, 0.1, 0.8]])
    r = decide_s2(sub, parent, 2, temperature=1.0, tau=0.6)
    assert r["index"].tolist() == [1, 1]
    assert np.allclose(r["confidence"], [0.5, 0.8]) and r["abstain"].tolist() == [True, False]
    assert np.allclose(marginal(sub, parent, 2), [[0.5, 0.5], [0.2, 0.8]])
    assert np.allclose(apply_temperature(np.array([[0.5, 0.5, 0.0]]), 0.5), [[0.5, 0.5, 0.0]])


def test_multi_label_shrunk_thresholds_and_the_format_cap():
    scores = np.array([[0.9, 0.8, 0.7, 0.1]])
    rule = {"rule": "shrunk", "fitted": {"thr": [0.5, 0.5, 0.5, 0.5]}}
    pred, _ = decide_multi(scores, rule, "editorial_format")
    assert pred.tolist() == [[True, True, False, False]]  # at most 2 formats
    pred, _ = decide_multi(scores, rule, "subject_tags")
    assert pred.sum() == 3
    with pytest.raises(ValueError):
        decide_multi(scores, {"rule": "top_k", "fitted": {}}, "subject_tags")


def test_kept_rule_overrides_the_model():
    rs = RuleSet("v1", "x", ({"name": "R1", "label": "brand_sponsored"},
                             {"name": "R2", "label": "organic"}))
    fired = pd.DataFrame({"R1": [True, False, True], "R2": [True, True, False]})
    names = first_match(fired, rs.names, kept={"R1"})
    assert names.tolist() == ["R1", "", "R1"]
    labels = ["brand_sponsored", "affiliate_marketplace", "self_promotion", "organic"]
    scores, decided = override(np.full((3, 4), 0.25), names, rs, labels)
    assert scores[0].tolist() == [1, 0, 0, 0] and decided.tolist() == ["RULE", "MODEL", "RULE"]


def test_verify_bundle_checks_every_hash(tmp_path):
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "x.txt").write_text("x")

    def write():
        digest = hashlib.sha256(b"x").hexdigest()
        (folder / "manifest.json").write_text(json.dumps(
            {"kind": KIND, "components": [{"name": "x", "files": {"x.txt": digest}}]}))
        (folder / "SHA256SUMS").write_text("".join(
            f"{hashlib.sha256((folder / n).read_bytes()).hexdigest()}  {n}\n"
            for n in ("manifest.json", "x.txt")))

    write()
    assert verify_bundle(folder)["kind"] == KIND
    (folder / "x.txt").write_text("changed")
    with pytest.raises(BundleError):
        verify_bundle(folder)


# ---- result schema v2 ----------------------------------------------------------------------


def _ids(kind, n=1):
    return sorted(taxonomy.ids(kind))[:n]


def fake_result(caption: str, *, gate=False, commercial=("organic", 0.9, "MODEL"),
                language="english", abstain=False) -> PostResult:
    sub = "food_and_cooking__recipes"
    single = lambda label, conf=0.9, by="MODEL", comp="C1", rule=None: {  # noqa: E731
        "label": label, "confidence": conf, "abstain": abstain, "decided_by": by,
        "rule_name": rule, "component": comp, "calibrated": {label: conf}}
    final = {
        "category": {**single("food_and_cooking"), "top3": [{"id": "food_and_cooking", "score": 0.9}]},
        "subcategory": single(sub),
        "subject_tags": {"labels": _ids("subject_tag"), "scores": [0.7], "decided_by": "MODEL", "component": "C1"},
        "editorial_format": {"labels": _ids("editorial_format", 3), "scores": [0.9, 0.8, 0.7],
                             "decided_by": "MODEL", "component": "C1"},
        "intent": single("inform"),
        "commercial_intent": single(commercial[0], commercial[1], commercial[2], "A",
                                    "C1_disclosure" if commercial[2] == "RULE" else None),
        "language": single(language, 0.9, "MODEL", "A"),
    }
    return PostResult(gate_unclear=gate, preprocess={"tokens": 10, "body_tokens": 10,
                                                     "truncated": False, "language_input_empty": False},
                      final=final)


def test_output01_keeps_every_read_field_and_adds_abstain_and_components():
    o = S.output01(fake_result("a caption"))
    assert o["status"] == "COMPLETED" and o["label"] == "food_and_cooking"
    assert o["sublabel"] == "food_and_cooking__recipes"
    r = o["result"]
    for key in ("subject_tags", "editorial_formats", "intent", "category_top3", "subcategory_score"):
        assert key in r
    assert len(r["editorial_formats"]) == 2 and r["intent"] == {"id": "inform", "score": 0.9}
    assert r["components"]["category"] == "C1" and r["category_rule"] == "S2_subcategory_first"
    assert S.output01(fake_result("x", abstain=True))["result"]["review_flags"] == [
        "category_abstain", "subcategory_abstain", "intent_abstain"]


def test_gated_output01_is_unclear_and_decided_by_the_gate():
    o = S.output01(fake_result("🔥", gate=True))
    assert (o["status"], o["label"], o["decided_by"], o["sublabel"]) == ("GATED", "unclear", "RULE", None)


@pytest.mark.parametrize("label, conf, by, band, sponsored", [
    ("brand_sponsored", 1.0, "RULE", "high", "SPONSORED"),
    ("brand_sponsored", 0.95, "MODEL", "high", "SPONSORED"),
    ("affiliate_marketplace", 0.7, "MODEL", "medium", "UNKNOWN"),
    ("self_promotion", 0.99, "MODEL", "high", "UNKNOWN"),
    ("organic", 0.3, "MODEL", "low", "ORGANIC"),
])
def test_commercial_band_and_sponsored_candidate(label, conf, by, band, sponsored):
    c = S.commercial(fake_result("x", commercial=(label, conf, by)), tau=0.8161)
    assert c["result"]["confidence_band"] == band and c["result"]["sponsored_candidate"] == sponsored
    assert "probabilities" in c["result"] and c["decided_by"] == by


@pytest.mark.parametrize("caption, group, script, iso", [
    ("Weekend recipe for a quick pasta dinner", "english", "Latin", ["en"]),
    ("आज की रेसिपी बहुत आसान है", "hindi", "Devanagari", ["hi"]),
    ("இன்று ஒரு சுவையான சமையல்", "other_indian_languages_and_dialects", "Other Indic", ["ta"]),
])
def test_language_gets_output03_script_label_iso_codes_and_shares(caption, group, script, iso):
    out = S.language(fake_result(caption, language=group), caption)
    assert out["sublabel"] == script and out["result"]["iso_codes"] == iso
    assert set(out["result"]["script_shares"]) >= {"Latin", "Devanagari", "other_indic"}


# ---- registration and catch-up (fake runtime, SQLite) -------------------------------------

BUNDLE_IDS = {"output01": "a" * 64, "commercial_intent": "b" * 64, "language": "c" * 64}


class FakeRuntime:
    def __init__(self, fail_on: str | None = None):
        self.bundle_ids = BUNDLE_IDS
        self.decisions = {"commercial_intent": {"tau": 0.8161}}
        self.c1 = SimpleNamespace(lora={"applied_by": "plain PyTorch at load time"})
        self.fail_on = fail_on
        self.calls = 0

    def predict_batch(self, posts):
        self.calls += 1
        if self.fail_on and any(self.fail_on in (p["caption"] or "") for p in posts):
            raise RuntimeError("model failed")
        return [fake_result(p["caption"] or "", gate=(p["caption"] or "").strip() in ("", "🔥"))
                for p in posts]


def _manifests(tmp_path):
    out = {}
    for name, bid in BUNDLE_IDS.items():
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "manifest.json").write_text(json.dumps({"bundle_id": bid}))
        out[name] = {"bundle_id": bid, "kind": KIND, "created_at": "2026-11-29T00:00:00+00:00",
                     "addendum_sha256": "d" * 64}
    return out


PASSING = {"kind": CS.REPORT_KIND, "passed": True, "bundle_ids": BUNDLE_IDS, "posts": 3,
           "reference_sha256": "e" * 64}


@pytest.fixture
def db(content_db):
    return content_db


def _register(db, tmp_path):
    rows = CS.ShadowRegistration(db).register(tmp_path, _manifests(tmp_path), PASSING, "report.json")
    db.commit()
    return rows


def test_registration_needs_a_passing_reproduction_and_writes_candidates_only(db, tmp_path):
    reg = CS.ShadowRegistration(db)
    with pytest.raises(CS.ShadowError):
        reg.register(tmp_path, _manifests(tmp_path), {**PASSING, "passed": False}, None)
    with pytest.raises(CS.ShadowError):
        reg.register(tmp_path, _manifests(tmp_path), {**PASSING, "bundle_ids": {}}, None)
    rows = _register(db, tmp_path)
    assert {r.task for r in rows} == set(CS.TASKS.values())
    assert all(r.status == "candidate" and not r.is_active for r in rows)
    assert db.scalar(select(ModelVersion).where(ModelVersion.is_active.is_(True))) is None
    with pytest.raises(CS.ShadowError):
        CS.ShadowRegistration(db).register(tmp_path, _manifests(tmp_path), PASSING, None)


def _posts(db):
    return creator(db, ["Weekend pasta recipe", "🔥", "आज की रेसिपी बहुत आसान है"])


def test_catch_up_writes_three_rows_per_post_and_links_commercial_to_output01(db, tmp_path):
    _register(db, tmp_path)
    profile, _ = _posts(db)
    profile_id = profile.id
    before = db.get(CreatorProfile, profile_id).content_analysis
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=2)
    out = job.run()
    assert out["posts"] == 3 and out["rows_written"] == 9 and out["gated"] == 1 and out["failed"] == 0
    rows = list(db.scalars(select(ContentItemPrediction)))
    by = {(r.content_item_id, r.output_type): r for r in rows}
    for (item, kind), row in by.items():
        if kind == "COMMERCIAL_INTENT":
            assert row.dependency_prediction_id == by[(item, "OUTPUT01")].id
    assert sorted(r.status for r in rows if r.output_type == "OUTPUT01") == ["COMPLETED", "COMPLETED", "GATED"]
    # shadow mode touches nothing else
    assert db.scalar(select(ContentItemEmbedding)) is None
    assert db.get(CreatorProfile, profile_id).content_analysis == before
    assert job.status()["output01_missing_or_failed"] == 0


def test_catch_up_is_idempotent_and_resumes(db, tmp_path):
    _register(db, tmp_path)
    _posts(db)
    rt = FakeRuntime()
    job = CS.ShadowCatchUp(db, rt, batch_size=1)
    assert job.run(limit=2)["posts"] == 2
    assert job.run()["posts"] == 1  # resumes with the remaining post
    again = job.run()
    assert again["posts"] == 0 and again["rows_written"] == 0


def test_a_failing_batch_is_recorded_and_retried_only_on_request(db, tmp_path):
    _register(db, tmp_path)
    _posts(db)
    out = CS.ShadowCatchUp(db, FakeRuntime(fail_on="pasta"), batch_size=1).run()
    assert out["failed"] == 1 and out["errors"] == {"RuntimeError": 1} and out["posts"] == 3
    assert CS.ShadowCatchUp(db, FakeRuntime(), batch_size=1).run()["posts"] == 0
    retry = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=1).run(retry_failed=True)
    assert retry["posts"] == 1 and retry["failed"] == 0


def test_a_post_whose_failure_cannot_be_recorded_stays_queued_and_the_run_goes_on(db, tmp_path):
    """The database timed out on a post and again on marking it FAILED (seen on Supabase): the
    run keeps the other posts and the post is scored by the next pass."""
    from sqlalchemy.exc import OperationalError

    _register(db, tmp_path)
    _, items = _posts(db)
    stuck = items[0].id
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=1)
    real = job.storage.record_prediction

    def slow_db(p):
        if p.content_item_id == stuck:
            raise OperationalError("SELECT ... FOR UPDATE", {}, Exception("statement timeout"))
        return real(p)

    job.storage.record_prediction = slow_db
    out = job.run()
    assert out["posts"] == 3 and out["failed"] == 1 and out["rows_written"] == 6
    assert db.scalar(select(ContentItemPrediction)
                     .where(ContentItemPrediction.content_item_id == stuck)) is None
    job.storage.record_prediction = real
    again = job.run()
    assert again["posts"] == 1 and again["failed"] == 0


def test_stop_request_stops_between_batches(db, tmp_path):
    _register(db, tmp_path)
    _posts(db)
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 1

    assert CS.ShadowCatchUp(db, FakeRuntime(), batch_size=1, should_stop=stop).run()["posts"] == 1


def test_other_platforms_are_not_queued(db, tmp_path):
    _register(db, tmp_path)
    creator(db, ["a bluesky post"], platform=Platform.BLUESKY)
    assert CS.ShadowCatchUp(db, FakeRuntime()).run()["posts"] == 0


def test_posts_of_excluded_users_are_never_scored_revised_or_counted(db, tmp_path):
    from app.models.creator_content_item import CreatorContentItem
    from app.models.user import User

    _register(db, tmp_path)
    _, kept_items = _posts(db)
    skipped, skipped_items = creator(db, ["kept for a manual check", "another one"])
    email = db.get(User, skipped.user_id).email
    job = CS.ShadowCatchUp(db, FakeRuntime(), excluded_emails=[f"  {email.upper()} "])
    assert job.run()["posts"] == 3
    scored = {r.content_item_id for r in db.scalars(select(ContentItemPrediction))}
    assert scored == {i.id for i in kept_items}
    status = job.status()
    assert status["eligible_posts"] == 3 and status["excluded_profiles"] == 1
    assert status["output01_missing_or_failed"] == 0
    # an edited caption of an excluded user is not picked up by the revision pass either
    db.get(CreatorContentItem, skipped_items[0].id).caption = "edited"
    db.commit()
    assert job.run()["posts"] == 0
    # without the exclusion the same posts are queued
    assert CS.ShadowCatchUp(db, FakeRuntime()).run()["posts"] == 2


def test_profiles_in_excluded_splits_are_left_alone(db, tmp_path):
    from datetime import UTC, datetime

    _register(db, tmp_path)
    train, train_items = creator(db, ["a train post"])
    held_out, _ = creator(db, ["a test post", "another test post"])
    unsplit, unsplit_items = creator(db, ["no split yet"])
    now = datetime.now(UTC)
    train.ml_split, train.ml_split_assigned_at = "train", now
    held_out.ml_split, held_out.ml_split_assigned_at = "test", now
    db.commit()
    job = CS.ShadowCatchUp(db, FakeRuntime(), excluded_splits=["test"])
    assert job.run()["posts"] == 2
    scored = {r.content_item_id for r in db.scalars(select(ContentItemPrediction))}
    assert scored == {train_items[0].id, unsplit_items[0].id}
    status = job.status()
    assert status["eligible_posts"] == 2 and status["excluded_splits"] == ["test"]
    assert status["output01_missing_or_failed"] == 0


def test_catch_up_refuses_unregistered_bundles(db):
    with pytest.raises(CS.ShadowError):
        CS.ShadowCatchUp(db, FakeRuntime())


def test_the_script_refuses_catch_up_when_the_flag_is_off(monkeypatch):
    from scripts import content_shadow as script

    monkeypatch.setattr(script, "_runtime", lambda args: FakeRuntime())
    monkeypatch.setattr("app.core.config.get_settings", lambda: SimpleNamespace(
        content_shadow_enabled=False, content_shadow_batch_size=8))
    deps = SimpleNamespace(target=lambda: ("db", 5432, "/x"), session=None)
    out = script.run(script.parser().parse_args(["catch-up"]), deps)
    assert "CONTENT_SHADOW_ENABLED" in out["refused"]


def _pending(db, monkeypatch, **excluded):
    """What `content_shadow pending` answers for this database (no model is loaded)."""
    from contextlib import contextmanager

    from scripts import content_shadow as script

    @contextmanager
    def session():
        yield db

    monkeypatch.setattr(script, "_excluded", lambda: {"excluded_emails": [], "excluded_splits": [],
                                                      **excluded})
    return script._pending(SimpleNamespace(session=session))


def test_pending_is_one_while_a_post_is_unscored_and_zero_after_the_catch_up(db, tmp_path, monkeypatch):
    _register(db, tmp_path)
    _posts(db)
    assert _pending(db, monkeypatch) == {"pending": 1}
    CS.ShadowCatchUp(db, FakeRuntime(), batch_size=8).run()
    assert _pending(db, monkeypatch) == {"pending": 0}
    creator(db, ["A new post since the last pass"])  # a sync brought one more
    db.commit()
    assert _pending(db, monkeypatch) == {"pending": 1}


def test_pending_ignores_excluded_splits_and_needs_a_registered_candidate(db, tmp_path, monkeypatch):
    assert "not registered" in _pending(db, monkeypatch)["refused"]
    _register(db, tmp_path)
    profile, _ = _posts(db)
    profile.ml_split, profile.ml_split_assigned_at = "test", datetime.now(UTC)
    db.commit()
    assert _pending(db, monkeypatch, excluded_splits=["test"]) == {"pending": 0}
    assert _pending(db, monkeypatch) == {"pending": 1}


# ---- reproduction check --------------------------------------------------------------------


def _pack(tmp_path, *, wrong=False):
    rows = []
    for cap in ("Weekend pasta recipe", "🔥"):
        r = fake_result(cap, gate=cap == "🔥")
        row = {"post_id": str(uuid4()), "caption": cap, "platform": "INSTAGRAM",
               "stored_hashtags": None, "gate_unclear": r.gate_unclear}
        for d in CS.SINGLE:
            f = r.final[d]
            row |= {f"{d}_label": f["label"], f"{d}_abstain": f["abstain"],
                    f"{d}_confidence": f["confidence"], f"{d}_decided_by": f["decided_by"]}
        for d in CS.MULTI:
            row[f"{d}_labels"] = r.final[d]["labels"]
        rows.append(row)
    if wrong:
        rows[0]["intent_label"] = "entertain"
    f = tmp_path / "pack.parquet"
    pd.DataFrame(rows).to_parquet(f)
    (tmp_path / "pack.parquet.json").write_text(json.dumps(
        {"bundle_ids": BUNDLE_IDS, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}))
    return f


def test_reproduction_passes_only_at_100_percent(tmp_path):
    ok = CS.reproduce(FakeRuntime(), _pack(tmp_path))
    assert ok["passed"] and ok["posts"] == 2 and ok["kind"] == CS.REPORT_KIND
    bad = CS.reproduce(FakeRuntime(), _pack(tmp_path, wrong=True))
    assert not bad["passed"] and bad["dimensions"]["intent"]["label"] == 0.5


def test_reproduction_refuses_a_pack_for_other_bundles(tmp_path):
    f = _pack(tmp_path)
    (tmp_path / "pack.parquet.json").write_text(json.dumps({"bundle_ids": {}, "sha256": "x"}))
    with pytest.raises(CS.ShadowError):
        CS.reproduce(FakeRuntime(), f)


def test_registered_versions_record_the_shadow_metadata(db, tmp_path):
    rows = _register(db, tmp_path)
    out01 = next(r for r in rows if r.task == "output01_caption")
    assert out01.model_version == f"output01-bundle-v1.1@{'a' * 12}"
    assert out01.metrics["shadow"] is True and out01.output_schema_version == S.SCHEMA_VERSION
    assert out01.trained_at.replace(tzinfo=UTC) == datetime(2026, 11, 29, tzinfo=UTC)


# ---- edited captions (revision pass) -------------------------------------------------------


def _edit(db, item, caption):
    item.caption = caption
    db.commit()


def test_an_edited_caption_gets_a_new_current_row_and_keeps_the_old_one(db, tmp_path):
    _register(db, tmp_path)
    _, items = _posts(db)
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=2)
    job.run()
    edited = items[0]
    old = {r.output_type: r for r in db.scalars(select(ContentItemPrediction).where(
        ContentItemPrediction.content_item_id == edited.id, ContentItemPrediction.is_current.is_(True)))}
    _edit(db, edited, "A new caption about a pasta recipe")
    out = job.run()
    assert out["revised"] == 1 and out["posts"] == 1 and out["rows_written"] == 3
    rows = list(db.scalars(select(ContentItemPrediction).where(
        ContentItemPrediction.content_item_id == edited.id)))
    current = {r.output_type: r for r in rows if r.is_current}
    assert len(rows) == 6 and len(current) == 3  # three new current rows, three kept as history
    for kind, row in old.items():
        db.refresh(row)
        assert row.is_current is False and current[kind].id != row.id
    assert current["COMMERCIAL_INTENT"].dependency_prediction_id == current["OUTPUT01"].id
    # the other posts were not touched
    others = list(db.scalars(select(ContentItemPrediction).where(
        ContentItemPrediction.content_item_id != edited.id)))
    assert all(r.is_current for r in others) and len(others) == 6


def test_unchanged_captions_are_not_rescored_by_the_revision_pass(db, tmp_path):
    _register(db, tmp_path)
    _posts(db)
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=2)
    job.run()
    rt_calls = job.runtime.calls
    out = job.run()
    assert out["revised"] == 0 and out["rows_written"] == 0 and job.runtime.calls == rt_calls


def test_skip_revisions_leaves_edited_captions_for_a_later_run(db, tmp_path):
    _register(db, tmp_path)
    _, items = _posts(db)
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=2)
    job.run()
    _edit(db, items[1], "Now with words")
    assert job.run(revisions=False)["posts"] == 0
    assert job.run()["revised"] == 1


def test_an_edited_stored_hashtag_list_also_counts_as_a_new_revision(db, tmp_path):
    _register(db, tmp_path)
    _, items = _posts(db)
    job = CS.ShadowCatchUp(db, FakeRuntime(), batch_size=3)
    job.run()
    items[2].metrics_json = {"hashtags": ["#recipe", "#hindi"]}
    db.commit()
    assert job.run()["revised"] == 1


def test_a_targeted_catch_up_scores_only_the_named_creators(db, tmp_path):
    from app.models.user import User

    _register(db, tmp_path)
    picked, picked_items = creator(db, ["picked one", "picked two"])
    _posts(db)
    email = db.get(User, picked.user_id).email
    out = CS.ShadowCatchUp(db, FakeRuntime(), only_emails=[email]).run()
    assert out["posts"] == 2
    assert {r.content_item_id for r in db.scalars(select(ContentItemPrediction))} == {
        i.id for i in picked_items}
    with pytest.raises(CS.ShadowError):
        CS.ShadowCatchUp(db, FakeRuntime(), only_emails=["nobody@example.test"])


def test_the_v1_1_summary_and_the_comparison_are_computed_without_writing(db, tmp_path):
    _register(db, tmp_path)
    profile, _ = _posts(db)
    assert CS.shadow_summary(db, profile.id) == (None, {})  # nothing scored yet
    CS.ShadowCatchUp(db, FakeRuntime()).run()
    before = db.get(CreatorProfile, profile.id).content_analysis
    summary, models = CS.shadow_summary(db, profile.id)
    assert summary["posts"]["completed"] == 2 and summary["posts"]["gated"] == 1
    assert set(summary["category_shares"]) == {"food_and_cooking"}
    assert {m.status for m in models.values()} == {"candidate"}
    report = CS.compare_creator(db, profile.id)
    assert report["new"]["posts"]["total"] == 3
    assert report["posts_compared"] == 0  # no active (old) model in this database
    assert db.get(CreatorProfile, profile.id).content_analysis == before


def test_preview_creators_see_the_v1_1_summary_on_their_screen(db, tmp_path):
    from types import SimpleNamespace as NS

    from app.models.user import User
    from app.services.creator_content_analysis import CreatorContentAnalysisService

    _register(db, tmp_path)
    profile, _ = _posts(db)
    CS.ShadowCatchUp(db, FakeRuntime()).run()
    owner = db.get(User, profile.user_id)
    plain = CreatorContentAnalysisService(db, NS(content_analysis_enabled=True,
                                                 content_shadow_preview_emails=""))
    assert plain.read(owner, profile.id).status == "pending"  # the stored (old) summary: none
    preview = CreatorContentAnalysisService(db, NS(content_analysis_enabled=True,
                                                   content_shadow_preview_emails=owner.email.upper()))
    out = preview.read(owner, profile.id)
    assert out.status == "ready" and out.usable_for_matching is False
    assert {m.status for m in out.models} == {"candidate"}
    assert out.summary.category_shares == {"food_and_cooking": 1.0}


def test_the_preview_all_flag_shows_every_creator_the_v1_1_summary_and_nothing_else_changes(db, tmp_path):
    from types import SimpleNamespace as NS

    from app.models.user import User
    from app.services.creator_content_analysis import CreatorContentAnalysisService

    _register(db, tmp_path)
    scored, _ = _posts(db)
    unscored, _ = creator(db, ["posted after the last catch-up"])  # no v1.1 row yet
    CS.ShadowCatchUp(db, FakeRuntime(), only_profile_ids=[scored.id]).run()
    owner, other = db.get(User, scored.user_id), db.get(User, unscored.user_id)

    def service(**flags):
        return CreatorContentAnalysisService(db, NS(content_analysis_enabled=True,
                                                    content_shadow_preview_emails="", **flags))

    off = service(content_shadow_preview_all=False)
    assert off.read(owner, scored.id).status == "pending"  # flag off: nobody is previewed
    on = service(content_shadow_preview_all=True)
    out = on.read(owner, scored.id)  # a creator who is on no list at all
    assert out.status == "ready" and out.usable_for_matching is False
    assert {m.status for m in out.models} == {"candidate"} and out.summary.posts.total == 3
    assert on.read(other, unscored.id).status == "pending"  # no v1.1 rows: the usual answer
    # the old per-email list keeps working with the flag off
    listed = CreatorContentAnalysisService(db, NS(content_analysis_enabled=True,
                                                  content_shadow_preview_emails=owner.email,
                                                  content_shadow_preview_all=False))
    assert listed.read(owner, scored.id).status == "ready"
    assert listed.read(other, unscored.id).status == "pending"
