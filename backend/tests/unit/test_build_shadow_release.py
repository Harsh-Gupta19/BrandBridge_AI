"""scripts/ops/build_shadow_release.py: the release folder the Azure shadow job downloads.
The bundles are stand-ins; verify_set (which checks the real manifests) is replaced."""

from pathlib import Path

import pytest

from scripts import fetch_models
from scripts.ops import build_shadow_release as build

NAMES = ("output01", "commercial_intent", "language")


@pytest.fixture
def sources(tmp_path, monkeypatch):
    bundles, encoder = tmp_path / "bundles_v1_1", tmp_path / "encoder_abc"
    for name in NAMES:
        (bundles / name / "preprocess_v2").mkdir(parents=True)
        (bundles / name / "manifest.json").write_text(f'{{"bundle_id": "{name}0123456789abcdef"}}')
        (bundles / name / "preprocess_v2" / "rules.json").write_text("{}")
        (bundles / name / "SHA256SUMS").write_text("a bundle's own checksum file")
    (bundles / "reference").mkdir()
    (bundles / "reference" / "pack.parquet").write_text("not needed to score")
    (bundles / "check_merged.json").write_text("{}")
    encoder.mkdir()
    (encoder / "model.safetensors").write_text("weights")
    monkeypatch.setattr(build, "verify_set", lambda root: {n: {"bundle_id": f"{n}0123456789abcdef"}
                                                           for n in NAMES})
    return bundles, encoder


def test_the_release_holds_the_bundles_the_encoder_and_a_checksum_file_the_job_accepts(sources, tmp_path):
    bundles, encoder = sources
    result = build.build(bundles, encoder, tmp_path / "out", "content_bundles_test")
    release = Path(result["path"])
    files = {p.relative_to(release).as_posix() for p in release.rglob("*") if p.is_file()}
    assert files == {"README.md", "SHA256SUMS", "encoder/model.safetensors",
                     *(f"bundles/{n}/manifest.json" for n in NAMES),
                     *(f"bundles/{n}/SHA256SUMS" for n in NAMES),  # listed, not skipped by name
                     *(f"bundles/{n}/preprocess_v2/rules.json" for n in NAMES)}  # no reference pack
    assert fetch_models.verify_release(release) is None  # the same check the job runs after download
    assert result["files"] == len(files)
    readme = (release / "README.md").read_text()
    assert "| output01 | `output010123` |" in readme  # the first 12 characters, as registered
    assert result["bundle_ids"]["output01"] == "output010123"


def test_a_changed_file_no_longer_verifies(sources, tmp_path):
    bundles, encoder = sources
    release = Path(build.build(bundles, encoder, tmp_path / "out", "r1")["path"])
    (release / "encoder" / "model.safetensors").write_text("tampered")
    assert "checksum mismatch" in fetch_models.verify_release(release)


def test_it_never_writes_into_an_existing_release_or_from_an_empty_encoder(sources, tmp_path):
    bundles, encoder = sources
    build.build(bundles, encoder, tmp_path / "out", "r1")
    with pytest.raises(SystemExit, match="exists already"):
        build.build(bundles, encoder, tmp_path / "out", "r1")
    empty = tmp_path / "empty_encoder"
    empty.mkdir()
    with pytest.raises(SystemExit, match="missing or empty"):
        build.build(bundles, empty, tmp_path / "out", "r2")
    assert not (tmp_path / "out" / "r2").exists()


def test_a_failure_while_building_leaves_no_half_release(sources, tmp_path, monkeypatch):
    bundles, encoder = sources
    calls = iter([None])  # the first verify_set (the sources) passes, the second (the copies) fails

    def verify_set(root):
        if next(calls, "second") == "second":
            raise RuntimeError("the copies are broken")
        return {n: {"bundle_id": f"{n}0123456789abcdef"} for n in NAMES}

    monkeypatch.setattr(build, "verify_set", verify_set)
    with pytest.raises(RuntimeError):
        build.build(bundles, encoder, tmp_path / "out", "r3")
    assert not (tmp_path / "out" / "r3").exists()
