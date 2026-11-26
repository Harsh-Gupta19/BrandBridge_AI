"""Embedding inputs (one prefix, label texts) and Colab staging (hashes, sealed test file)."""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from app.ml.training.content_understanding import colab, embed


def test_model_input_is_never_prefixed_again():
    frame = pd.DataFrame({"model_input_256": ["query: hello"], "language_input": ["hello"]})
    assert embed.query_texts(frame, "model_input") == ["query: hello"]
    assert embed.query_texts(frame, "language_input") == ["query: hello"]
    empty = pd.DataFrame({"model_input_256": ["query:"]})  # empty gated post in preprocess_v2
    assert embed.query_texts(empty, "model_input") == ["query:"]
    with pytest.raises(embed.PrefixError):
        embed.query_texts(pd.DataFrame({"model_input_256": ["hello"]}), "model_input")
    with pytest.raises(embed.PrefixError):
        embed.query_texts(pd.DataFrame({"model_input_256": ["query: query: x"]}), "model_input")


def test_label_texts_use_passage_prefix_and_head_classes():
    for variant in embed.VARIANTS:
        texts = embed.label_texts(variant)
        assert {d: len(r) for d, r in texts.items()} == {
            "category": 14,
            "subcategory": 74,
            "subject_tags": 90,
            "editorial_format": 16,
            "intent": 6,
            "commercial_intent": 4,
            "language": 5,
        }
        assert all(t.startswith("passage: ") for rows in texts.values() for _, t in rows)
        assert "unclear" not in [i for i, _ in texts["category"]] + [i for i, _ in texts["intent"]]
    cue = dict(embed.label_texts("name_definition_cues")["subject_tags"])["baking_and_desserts"]
    assert "Keywords:" in cue and "cake" in cue


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


@pytest.fixture()
def drive(tmp_path):
    root = tmp_path / "drive"
    ds = root / colab.DATASET_FOLDER
    lines = [f"{_write(ds / n, n.encode())}  ./{n}" for n in colab.DATASET_FILES]
    lines.append(
        f"{_write(ds / 'dataset_v1' / colab.TEST_FILE, b'sealed')}  ./dataset_v1/{colab.TEST_FILE}"
    )
    (ds / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    ft = root / colab.FEATURES_FOLDER
    (ft / "SHA256SUMS").parent.mkdir(parents=True)
    (ft / "SHA256SUMS").write_text(
        "\n".join(
            f"{_write(ft / n, n.encode())}  {n}"
            for n in ["features_trainval.parquet", "artifacts/a.json"]
        )
        + "\n"
    )
    enc = root / "encoder" / colab.ENCODER_FOLDER
    ref = {
        "files": {"model.safetensors": {"sha256": _write(enc / "model.safetensors", b"weights")}}
    }
    (enc / "encoder_reference.json").write_text(json.dumps(ref))
    return root


def test_stage_inputs_copies_and_verifies_without_test(drive, tmp_path):
    out = colab.stage_inputs(drive, tmp_path / "work")
    assert out["checked"] == {"dataset": 3, "features": 2, "encoder": 1}
    assert not list((tmp_path / "work").rglob("*test*"))


def test_stage_inputs_detects_a_changed_file(drive, tmp_path):
    (drive / colab.FEATURES_FOLDER / "artifacts" / "a.json").write_bytes(b"changed")
    with pytest.raises(colab.StagingError):
        colab.stage_inputs(drive, tmp_path / "work")


def test_the_test_file_is_refused(tmp_path):
    src = tmp_path / colab.TEST_FILE
    src.write_bytes(b"x")
    with pytest.raises(colab.StagingError):
        colab._copy(src, tmp_path / "out" / src.name)


def test_publish_verifies_on_the_target(tmp_path):
    local = tmp_path / "local"
    (local / "SHA256SUMS").parent.mkdir()
    (local / "SHA256SUMS").write_text(f"{_write(local / 'v.npy', b'vec')}  v.npy\n")
    assert colab.publish(local, tmp_path / "drive_out") == {"v.npy": "OK"}
