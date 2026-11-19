"""Offline fake encoder/fault tests; no real model downloads or data embedding."""

import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from experiments.output_01.audit import digest
from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    validate_vectors,
    verify_completion,
)
from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
    REVISION,
    EmbeddingOOM,
    download_pinned,
    mean_pool,
    preflight,
)
from experiments.output_01.portable.brandbridge_output01.embeddings import encode_partition, plan
from experiments.output_01.portable.brandbridge_output01.schema import HEADS
from experiments.output_01.step4.release import ALLOWLIST, run

CFG = {
    "max_length": 128,
    "dtype": "float32",
    "dimension": 384,
    "pooling": "attention_mask_mean",
    "normalization": "l2",
    "batch_size": 2,
    "chunk_size": 2,
    "minimum_batch_size": 1,
    "allow_batch_reduction": False,
    "maximum_batch_reductions": 2,
    "device": "cpu",
}


class FakeEncoder:
    max_length = 128
    metadata = {"model_id": "fixture_only", "revision": "a" * 40, "artifact_bytes": 0}

    def __init__(self, fail_call=None, limit=100):
        self.calls = []
        self.fail_call = fail_call
        self.limit = limit

    def lengths(self, texts):
        return [len(text.split()) + 2 for text in texts]

    def encode(self, texts):
        self.calls.append(list(texts))
        if self.fail_call == len(self.calls) or len(texts) > self.limit:
            raise EmbeddingOOM("fixture fault")
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for i, text in enumerate(texts):
            vectors[i, int(hashlib.sha256(text.encode()).hexdigest(), 16) % 384] = 1
        return vectors


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "package"
    root.mkdir()
    for split in ("train", "validation"):
        rows = []
        for i in range(6):
            text = (
                "query: "
                + ("word " * 180 if i == 0 else "unchanged caption " + str(i))
                + " </s> food"
            )
            r = {
                "post_id": split + str(i),
                "split": split,
                "model_text": text,
                "input_hash": hashlib.sha256(text.encode()).hexdigest(),
                "gate_unclear": i == 4,
                "reason": "gate_unclear" if i == 4 else "",
                "language_group": "hindi" if i % 2 else "english",
                "preprocessing_version": "v1",
            }
            r.update({h + "_train_eligible": split == "train" and i < 4 for h in HEADS})
            r.update({h + "_eval_eligible": split == "validation" and i < 4 for h in HEADS})
            rows.append(r)
        pq.write_table(pa.Table.from_pylist(rows), root / (split + ".parquet"))
    (root / "membership_train_validation.csv").write_text("fixture membership\n")
    (root / "taxonomy.json").write_text("{}")
    files = {p.name: {"sha256": digest(p), "bytes": p.stat().st_size} for p in root.iterdir()}
    (root / "manifest.json").write_text(
        json.dumps({"files": files, "metadata": {"snapshot_version": "fixture"}})
    )
    return root


def encode(package, tmp_path, backend=None, config=None, resume=False, split="train"):
    return encode_partition(
        package,
        split,
        backend or FakeEncoder(),
        config or CFG,
        tmp_path / "local",
        tmp_path / "drive",
        resume=resume,
        environment={"fixture_only": True},
    )


def test_plan_no_test_no_fake_zero_and_no_double_prefix(package, tmp_path):
    backend = FakeEncoder()
    result = encode(package, tmp_path, backend)
    root = Path(result["path"])
    meta = json.loads((root / "complete.json").read_text())
    vectors = np.load(root / "embeddings.npy", allow_pickle=False)
    assert vectors.shape == (4, 384) and result["skipped_rows"] == 2
    assert verify_completion(root, meta["identity"])
    index = [json.loads(line) for line in (root / "index.jsonl").read_text().splitlines()]
    assert index[4]["status"] == "gate" and index[4]["embedding_index"] is None
    assert (
        index[5]["status"] == "unlabelled_or_no_eligible_head"
        and index[5]["embedding_index"] is None
    )
    assert index[0]["truncated"] is True
    assert [text for batch in backend.calls for text in batch] == [
        r["model_text"] for r in plan(package, "train")[0]
    ]
    with pytest.raises(ValueError, match="Train/validation"):
        plan(package, "test")
    with pytest.raises(ValueError, match="RESUME"):
        encode(package, tmp_path)
    resumed = FakeEncoder()
    assert encode(package, tmp_path, resumed, resume=True)["resumed_complete"]
    assert resumed.calls == []


def test_oom_keeps_completed_chunks_and_resumes(package, tmp_path):
    with pytest.raises(EmbeddingOOM):
        encode(package, tmp_path, FakeEncoder(fail_call=2))
    root = next((tmp_path / "drive").glob("*/train"))
    assert not (root / "complete.json").exists()
    assert len(list((root / "chunks").glob("*.complete.json"))) == 1
    assert json.loads((root / "recoverable_status.json").read_text())["state"] == "recoverable_oom"
    backend = FakeEncoder()
    result = encode(package, tmp_path, backend, resume=True)
    assert result["rows"] == 4 and len(backend.calls) == 1


def test_explicit_bounded_batch_reduction(package, tmp_path):
    config = {**CFG, "allow_batch_reduction": True}
    result = encode(package, tmp_path, FakeEncoder(limit=1), config=config)
    meta = json.loads((Path(result["path"]) / "complete.json").read_text())
    assert meta["batch_events"][0]["from"] == 2 and meta["batch_events"][0]["to"] == 1
    assert (
        meta["identity"]["settings"]["max_length"] == 128
        and meta["identity"]["settings"]["dtype"] == "float32"
    )


def test_partial_chunk_never_counts_complete(package, tmp_path):
    with pytest.raises(EmbeddingOOM):
        encode(package, tmp_path, FakeEncoder(fail_call=1))
    root = next((tmp_path / "drive").glob("*/train"))
    (root / "chunks").mkdir(exist_ok=True)
    (root / "chunks/000000000_000000002.npy").write_bytes(b"incomplete")
    backend = FakeEncoder()
    encode(package, tmp_path, backend, resume=True)
    assert len(backend.calls) == 2


def test_corrupt_complete_cache_rejected(package, tmp_path):
    result = encode(package, tmp_path)
    root = Path(result["path"])
    (root / "embeddings.npy").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="corruption"):
        encode(package, tmp_path, resume=True)


def test_changed_identity_refuses_resume(package, tmp_path):
    encode(package, tmp_path)
    with pytest.raises(ValueError, match="does not exist"):
        encode(package, tmp_path, resume=True, config={**CFG, "batch_size": 1})
    with pytest.raises(ValueError, match="max length"):
        encode(package, tmp_path, config={**CFG, "max_length": 64})


def test_label_only_change_reuses_embeddings_records_new_reference(package, tmp_path):
    first = encode(package, tmp_path)
    (package / "taxonomy.json").write_text('{"labels_changed":true}')
    m = json.loads((package / "manifest.json").read_text())
    m["files"]["taxonomy.json"] = {
        "sha256": digest(package / "taxonomy.json"),
        "bytes": (package / "taxonomy.json").stat().st_size,
    }
    (package / "manifest.json").write_text(json.dumps(m))
    second = encode(package, tmp_path, resume=True)
    assert first["cache_id"] == second["cache_id"]
    assert len(list((Path(second["path"]) / "supervised_references").glob("*.json"))) == 2


def test_vector_integrity():
    with pytest.raises(ValueError):
        validate_vectors(np.zeros((1, 384), dtype=np.float32), 1)
    with pytest.raises(ValueError):
        validate_vectors(np.full((1, 384), np.nan, dtype=np.float32), 1)
    with pytest.raises(ValueError):
        validate_vectors(np.ones((1, 384), dtype=np.float64), 1)


def test_frozen_pooling_excludes_padding():
    import torch

    hidden = torch.zeros(1, 3, 384)
    hidden[0, 0, 0] = 2
    hidden[0, 1, 1] = 2
    hidden[0, 2] = float("nan")
    value = mean_pool(hidden, torch.tensor([[1, 1, 0]]))
    assert value.dtype == torch.float32 and torch.isfinite(value).all()
    assert torch.allclose(value[0, :2], torch.tensor([2**-0.5, 2**-0.5]))


def test_download_explicit_pin_only(tmp_path):
    with pytest.raises(ValueError, match="explicit"):
        download_pinned(tmp_path)
    with pytest.raises(ValueError, match="immutable"):
        download_pinned(tmp_path, allow_download=True, revision="main")
    assert len(REVISION) == 40


def test_no_implicit_cpu_fallback(tmp_path, monkeypatch):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    with pytest.raises(RuntimeError, match="No GPU"):
        preflight("cuda", tmp_path, minimum_disk_gib=0)
    assert preflight("cpu", tmp_path, minimum_disk_gib=0)["device"] == "cpu"


def test_release_static_notebook_isolated_import(package, tmp_path, monkeypatch):
    config = {
        "step4": {
            "training_package": str(package),
            "training_manifest_sha256": digest(package / "manifest.json"),
            "output_env": "TEST_COLAB_RELEASE",
        }
    }
    file = tmp_path / "config.yaml"
    file.write_text(yaml.safe_dump(config))
    monkeypatch.setenv("TEST_COLAB_RELEASE", str(tmp_path / "releases"))
    out, passed = run(file)
    assert passed
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["isolated_import_passed"] and not manifest["colab_executed"]
    nb = json.loads((out / "BrandBridge_Output01_Frozen_Embeddings.ipynb").read_text())
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "<fixture>", "exec")
            assert not cell["outputs"] and cell["execution_count"] is None
    with zipfile.ZipFile(out / "code_bundle.zip") as z:
        assert set(z.namelist()) == {"brandbridge_output01/" + n for n in ALLOWLIST}
    assert all(digest(out / n) == info["sha256"] for n, info in manifest["files"].items())


def test_batch_reduction_history_survives_resume(package, tmp_path):
    config = {**CFG, "allow_batch_reduction": True}
    with pytest.raises(EmbeddingOOM):
        encode(package, tmp_path, FakeEncoder(limit=1, fail_call=4), config=config)
    backend = FakeEncoder(limit=1)
    result = encode(package, tmp_path, backend, config=config, resume=True)
    assert all(len(batch) == 1 for batch in backend.calls)
    complete = json.loads((Path(result["path"]) / "complete.json").read_text())
    assert len(complete["batch_events"]) == 1


def test_pinned_download_checks_git_and_lfs_bytes_without_network(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    import experiments.output_01.portable.brandbridge_output01.embedding_runtime as runtime

    files = {
        "config.json": b"{}",
        "model.safetensors": b"fixture weights",
        "tokenizer.json": b'{"a":0}',
        "tokenizer_config.json": b"{}",
        "special_tokens_map.json": b"{}",
    }
    siblings = []
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
        siblings.append(
            SimpleNamespace(
                rfilename=name,
                size=len(content),
                blob_id=hashlib.sha1(
                    b"blob " + str(len(content)).encode() + b"\0" + content
                ).hexdigest(),
                lfs={"sha256": hashlib.sha256(content).hexdigest()}
                if name == "tokenizer.json"
                else None,
            )
        )

    class Api:
        def __init__(self, token):
            assert token is False

        def model_info(self, model, revision, files_metadata):
            assert revision == REVISION and files_metadata
            return SimpleNamespace(sha=REVISION, siblings=siblings)

    def snapshot(model, **kwargs):
        assert kwargs["revision"] == REVISION and kwargs["token"] is False
        assert set(kwargs["allow_patterns"]) == set(files)
        return str(tmp_path)

    monkeypatch.setitem(
        sys.modules, "huggingface_hub", SimpleNamespace(HfApi=Api, snapshot_download=snapshot)
    )
    monkeypatch.setattr(runtime, "WEIGHTS_SHA256", digest(tmp_path / "model.safetensors"))
    _, metadata = runtime.download_pinned(tmp_path, allow_download=True)
    assert metadata["artifact_bytes"] == sum(map(len, files.values()))
    (tmp_path / "tokenizer.json").write_bytes(b'{"a":1}')
    with pytest.raises(ValueError, match="LFS"):
        runtime.download_pinned(tmp_path, allow_download=True)


def test_backend_frozen_eval_float32_no_grad_and_exact_input(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    import torch
    from experiments.output_01.portable.brandbridge_output01.embedding_runtime import FrozenE5

    calls = []

    class Model(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.weight = torch.nn.Parameter(torch.ones(1))
            self.config = SimpleNamespace(hidden_size=384)

        def forward(self, **batch):
            assert not torch.is_grad_enabled() and not self.training
            output = torch.ones(batch["input_ids"].shape[0], 3, 384)
            return SimpleNamespace(last_hidden_state=output)

    class Tokenizer:
        def __call__(self, texts, **kwargs):
            calls.extend(texts)
            assert kwargs["max_length"] == 128 and kwargs["truncation"] is True
            return {
                "input_ids": torch.ones(len(texts), 3, dtype=torch.long),
                "attention_mask": torch.tensor([[1, 1, 0]] * len(texts)),
            }

    model = Model()

    def load_model(root, **kwargs):
        assert (
            kwargs["local_files_only"]
            and kwargs["use_safetensors"]
            and not kwargs["trust_remote_code"]
        )
        assert kwargs["torch_dtype"] == torch.float32 and kwargs["attn_implementation"] == "eager"
        return model

    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            AutoModel=SimpleNamespace(from_pretrained=load_model),
            AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a, **k: Tokenizer()),
        ),
    )
    backend = FrozenE5(tmp_path, "cpu", {"fixture": True})
    assert not backend.model.training and all(
        not p.requires_grad for p in backend.model.parameters()
    )
    text = "query: unchanged fixture </s> tag"
    vector = backend.encode([text])
    validate_vectors(vector, 1)
    assert calls == [text]


def test_colab_setup_handles_observed_preinstalled_conflicts():
    from experiments.output_01.step4.release import notebook

    nb = notebook(
        {
            "snapshot_version": "fixture",
            "bundle_version": "fixture",
            "data_manifest_sha256": "a" * 64,
        },
        "b" * 64,
        "torch==2.6.0\n",
    )
    cell = next(
        "".join(c["source"])
        for c in nb["cells"]
        if c["cell_type"] == "code" and 'pip", "uninstall' in "".join(c["source"])
    )
    for package in ("fastai", "timm", "diffusers", "gradio", "jedi==0.19.2", "numba==0.61.2"):
        assert package in cell
