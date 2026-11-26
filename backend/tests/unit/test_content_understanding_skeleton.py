"""Content understanding skeleton: pins, layout and output-free notebooks."""

import json
from pathlib import Path

from app.ml.training import content_understanding as cu

REPO = Path(__file__).resolve().parents[3]
NOTEBOOKS = REPO / "notebooks" / "model_experiments" / "content_understanding"


def test_encoder_pin_is_the_shared_content_policy_pin():
    assert cu.ENCODER_NAME == "intfloat/multilingual-e5-small"
    assert cu.ENCODER_REVISION == "fd1525a9fd15316a2d503bf26ab031a61d056e98"


def test_seven_dimensions_and_taxonomy_version():
    assert len(cu.DIMENSIONS) == len(set(cu.DIMENSIONS)) == 7
    assert cu.TAXONOMY_VERSION == "1.1-draft"


def test_config_folder_ships_with_the_package():
    assert cu.CONFIG_DIR.is_dir()


def test_colab_requirements_keep_the_worker_pins():
    lines = (REPO / "backend" / "requirements-colab.txt").read_text().splitlines()
    assert "torch==2.6.0" in lines
    assert "transformers==4.48.3" in lines


def _committed_notebooks():
    """The notebooks as committed (HEAD); working copies may hold local run outputs, which the
    nbstripout filter removes at commit time. Falls back to the working files without git."""
    import subprocess

    rel = NOTEBOOKS.relative_to(REPO)
    try:
        names = subprocess.run(
            ["git", "ls-files", str(rel)], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.split()
        for name in names:
            if name.endswith(".ipynb"):
                blob = subprocess.run(
                    ["git", "show", f"HEAD:{name}"],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
                yield Path(name).name, json.loads(blob)
    except (subprocess.CalledProcessError, FileNotFoundError):
        for path in NOTEBOOKS.rglob("*.ipynb"):
            if ".ipynb_checkpoints" not in path.parts:
                yield path.name, json.loads(path.read_text(encoding="utf-8"))


def test_committed_notebooks_have_no_outputs():
    seen = 0
    for name, nb in _committed_notebooks():
        seen += 1
        for cell in nb.get("cells", []):
            assert not cell.get("outputs"), f"{name}: strip outputs before committing"
            assert cell.get("execution_count") is None, f"{name}: execution counts left"
    assert seen >= 3
