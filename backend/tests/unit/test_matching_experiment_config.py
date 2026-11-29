"""Content-rebuild config: defaults, YAML overrides, hashing."""

from __future__ import annotations

import pytest

from app.ml.training.matching_experiment.config import (
    ConfigError,
    RebuildConfig,
    config_hash,
    from_mapping,
    load_config,
    to_dict,
)


def test_defaults_carry_the_recorded_decisions():
    config = RebuildConfig()
    assert config.output01.batch_size == 64 and config.output01.platforms == ("instagram", "youtube")
    assert config.output01.vector_dtype == "float32"
    assert config.parity.min_cosine == 0.9999 and config.parity.min_label_agreement == 0.999
    assert config.parity.sample_size == 2000 and config.disk.min_free_gb == 3.0


def test_the_hash_is_stable_and_changes_with_any_value():
    assert config_hash(RebuildConfig()) == config_hash(RebuildConfig())
    assert config_hash(from_mapping({"output01": {"device": "cpu"}})) != config_hash(RebuildConfig())


def test_overrides_apply_to_nested_sections_and_keep_tuples():
    config = from_mapping({"output01": {"device": "cpu", "platforms": ["instagram"]}})
    assert config.output01.device == "cpu" and config.output01.platforms == ("instagram",)
    assert config.output01.batch_size == 64


@pytest.mark.parametrize("values", [{"nope": 1}, {"output01": {"nope": 1}}, {"output01": 5}])
def test_unknown_keys_or_bad_shapes_are_refused(values):
    with pytest.raises(ConfigError):
        from_mapping(values)


def test_yaml_file_loads_over_the_defaults(tmp_path):
    path = tmp_path / "rebuild.yaml"
    path.write_text("parity:\n  sample_size: 10\n")
    assert load_config(path).parity.sample_size == 10
    assert load_config(None) == RebuildConfig()


def test_to_dict_is_json_ready():
    assert to_dict(RebuildConfig())["output01"]["platforms"] == ["instagram", "youtube"]
