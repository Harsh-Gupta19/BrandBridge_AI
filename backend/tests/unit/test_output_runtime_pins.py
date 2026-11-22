"""Pins shared by the Output01/02/03 runtimes, plus real-bundle smoke checks.

The fixture tests need no model files. The real-bundle checks run only when the staged bundles are
configured (OUTPUT01_BUNDLE_DIR + OUTPUT01_ENCODER_DIR, OUTPUT02_BUNDLE_DIR, OUTPUT03_BUNDLE_DIR)
and skip otherwise; bundles are never part of the repository.
"""

import copy
import os
import re
from pathlib import Path

import pytest

from app.core import content_policy as policy
from app.ml.inference import output01_ac_assets as assets
from app.ml.inference import output02_03_assets as aux
from app.ml.inference.repository_path import REPOSITORY_ROOT

EMBEDDING_RUNTIME = (
    REPOSITORY_ROOT / "experiments/output_01/portable/brandbridge_output01/embedding_runtime.py"
)


def test_output01_lock_and_frozen_encoder_use_the_content_policy_pin():
    assert assets.selection_lock()["encoder_revision"] == policy.ENCODER_REVISION
    source = EMBEDDING_RUNTIME.read_text()
    assert re.search(r'^MODEL_ID = "([^"]+)"', source, re.M).group(1) == policy.ENCODER_NAME
    assert re.search(r'^REVISION = "([0-9a-f]{40})"', source, re.M).group(1) == (
        policy.ENCODER_REVISION
    )


def test_a_lock_with_another_encoder_is_refused_before_any_file_is_read(tmp_path):
    lock = copy.deepcopy(assets.selection_lock())
    lock["encoder_revision"] = "0" * 40
    with pytest.raises(assets.Output01InitializationError) as error:
        assets.verify_assets(tmp_path / "missing", tmp_path / "missing", lock=lock)
    assert error.value.code == "encoder_pin_mismatch"


def test_pinned_frozen_sources_are_byte_identical():
    for name, sha in assets.selection_lock()["source_code_sha256"].items():
        assert assets.digest(REPOSITORY_ROOT / name) == sha, name
    for name, sha in aux.selection("source_hashes").items():
        assert assets.digest(REPOSITORY_ROOT / name) == sha, name


def _configured(*keys):
    values = [os.environ.get(key) for key in keys]
    if not all(values):
        pytest.skip("Set " + " and ".join(keys) + " to check the staged bundle")
    return [Path(value) for value in values]


def test_staged_output01_bundle_verifies():
    bundle, encoder = _configured("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR")
    metadata = assets.verify_assets(bundle, encoder)
    assert metadata["model_version"].endswith(assets.selection_lock()["bundle_manifest_sha256"])
    assert metadata["encoder_reference"]["encoder_revision"] == policy.ENCODER_REVISION


@pytest.mark.parametrize("output", ["02", "03"])
def test_staged_output02_03_bundle_verifies(output):
    (bundle,) = _configured("OUTPUT" + output + "_BUNDLE_DIR")
    assert aux.verify(output, bundle)["files"]
