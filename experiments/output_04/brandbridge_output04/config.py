"""Explicit pilot configuration and unchanged upstream identities."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
METHOD = "output_04_method_01_UMAP_HDBSCAN_CTFIDF_KEYBERT"
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"


def load_config(path):
    config = yaml.safe_load(Path(path).read_text())
    if config["method"] != METHOD or config["encoder_revision"] != REVISION:
        raise ValueError("Method/encoder identity mismatch")
    if config["fit_provenance"] not in ["all", "public_only"]:
        raise ValueError("Choose all or public_only explicitly")
    if not 0 <= config["topic_floor"] <= 1 or not 0 <= config["phrase_floor"] <= 1:
        raise ValueError("Invalid cosine thresholds")
    if config["min_cluster_sizes"] != [20, 30, 50] or config["neighbors"] != [15, 30]:
        raise ValueError("This pilot uses the declared six-config grid")
    return config
