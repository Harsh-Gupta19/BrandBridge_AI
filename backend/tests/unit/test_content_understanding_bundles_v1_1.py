"""Bundles v1.1 loader pieces (D199-D202) on synthetic scores; no bundle files needed."""

import json

import numpy as np
import pytest

from app.ml.training.content_understanding.bundles import predict as P
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL


def _sub_probs(n=40, seed=0):
    return np.random.default_rng(seed).dirichlet(np.ones(len(spec("subcategory").labels)), n)


def test_every_subcategory_has_a_parent_category():
    parent = P.subcategory_parent()
    cats, subs = spec("category").labels, spec("subcategory").labels
    assert len(parent) == len(subs)
    assert all(subs[i].startswith(cats[c] + "__") for i, c in enumerate(parent))


def test_marginal_sums_children_and_keeps_mass():
    sub = _sub_probs()
    m = P.marginal(sub, P.subcategory_parent(), len(spec("category").labels))
    assert np.allclose(m.sum(1), 1.0)


def test_s2_category_is_the_parent_and_confidence_the_calibrated_marginal():
    sub, t, tau = _sub_probs(), 0.84, 0.3
    r = P.decide_s2(sub, t, tau)
    parent = P.subcategory_parent()
    cal = CAL.apply_temperature(sub, t)
    assert (r["index"] == parent[cal.argmax(1)]).all()
    rows = np.arange(len(sub))
    m = P.marginal(cal, parent, len(spec("category").labels))
    assert np.allclose(r["confidence"], m[rows, r["index"]])
    assert (r["abstain"] == (r["confidence"] < tau)).all()
    assert set(r["decided_by"]) == {"MODEL"}


def test_s2_is_recognised_from_the_calibration_entry():
    assert P.is_s2({"rule": P.S2_RULE, "derived_from": "subcategory"})
    assert not P.is_s2({"temperature": 1.0, "tau": 0.7})


def test_verify_bundle_accepts_v1_1_and_rejects_other_kinds(tmp_path):
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "x.txt").write_text("x")

    def write(kind):
        (folder / "manifest.json").write_text(json.dumps(
            {"kind": kind, "components": [{"name": "x", "files": {"x.txt": P.sha256(folder / "x.txt")}}]}))
        (folder / "SHA256SUMS").write_text("".join(
            f"{P.sha256(folder / n)}  {n}\n" for n in ("manifest.json", "x.txt")))

    write(P.BUNDLE_KIND_V1_1)
    assert P.verify_bundle(folder)["kind"] == P.BUNDLE_KIND_V1_1
    write("something_else")
    with pytest.raises(P.BundleError):
        P.verify_bundle(folder)


def test_the_addendum_is_pinned_and_approved():
    from app.ml.training.content_understanding import CONFIG_DIR

    assert len(P.addendum_sha256()) == 64
    add = json.loads((CONFIG_DIR / P.ADDENDUM).read_text())
    assert add["status"].startswith("APPROVED")
    assert add["follow_up_D200"]["S2_category"]["tau_90pct_coverage"]["final"] == pytest.approx(0.8301, abs=1e-4)


def _tiny_encoder_and_adapter(tmp_path, conf_overrides=None):
    """A two-layer toy 'encoder' with query/value Linears and a matching LoRA adapter folder."""
    import torch
    from safetensors.torch import save_file

    torch.manual_seed(0)
    enc = torch.nn.Module()
    enc.layer = torch.nn.ModuleList()
    for _ in range(2):
        block = torch.nn.Module()
        block.query = torch.nn.Linear(6, 5)
        block.value = torch.nn.Linear(6, 5)
        block.other = torch.nn.Linear(6, 5)  # not a target: must stay unchanged
        enc.layer.append(block)
    r, alpha = 2, 8
    state = {}
    for i in range(2):
        for m in ("query", "value"):
            state[f"{P.LORA_PREFIX}layer.{i}.{m}.lora_A.weight"] = torch.randn(r, 6)
            state[f"{P.LORA_PREFIX}layer.{i}.{m}.lora_B.weight"] = torch.randn(5, r)
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    save_file(state, str(adapter / "adapter_model.safetensors"))
    conf = {"peft_type": "LORA", "r": r, "lora_alpha": alpha, "target_modules": ["query", "value"],
            "use_rslora": False, "use_dora": False, "fan_in_fan_out": False, "bias": "none",
            "rank_pattern": {}, "alpha_pattern": {}, "modules_to_save": None, **(conf_overrides or {})}
    (adapter / "adapter_config.json").write_text(json.dumps(conf))
    return enc, adapter, state, alpha / r


def test_apply_lora_adds_scale_times_b_a_to_every_target(tmp_path):
    import torch

    enc, adapter, state, scale = _tiny_encoder_and_adapter(tmp_path)
    before = {n: p.detach().clone() for n, p in enc.named_parameters()}
    info = P.apply_lora(enc, adapter)
    assert info["modules"] == 4 and info["scale"] == scale
    for n, p in enc.named_parameters():
        module = n[: -len(".weight")]
        if n.endswith(".weight") and module.split(".")[-1] in ("query", "value"):
            a = state[f"{P.LORA_PREFIX}{module}.lora_A.weight"]
            b = state[f"{P.LORA_PREFIX}{module}.lora_B.weight"]
            assert torch.allclose(p, before[n] + scale * (b @ a))
        else:
            assert torch.equal(p, before[n])  # biases and non-target modules untouched


def test_apply_lora_refuses_variants_it_does_not_implement(tmp_path):
    enc, adapter, _, _ = _tiny_encoder_and_adapter(tmp_path, {"use_dora": True})
    with pytest.raises(P.BundleError):
        P.apply_lora(enc, adapter)


def test_apply_lora_refuses_an_adapter_that_misses_a_target(tmp_path):
    enc, adapter, _, _ = _tiny_encoder_and_adapter(tmp_path, {"target_modules": ["query", "value", "other"]})
    with pytest.raises(P.BundleError):
        P.apply_lora(enc, adapter)


def test_the_v1_1_loader_never_imports_peft():
    import inspect

    # docstrings may mention peft; the code may not (loading is also checked by check_v1_1 --no-peft)
    for fn in (P.apply_lora, P.load_c1_plain):
        code = inspect.getsource(fn).split('"""')[-1]
        assert "import peft" not in code and "from peft" not in code
