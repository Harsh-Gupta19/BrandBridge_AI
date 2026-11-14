import importlib
import os
from pathlib import Path

import pytest

from app.core.config import Settings


def test_settings_env_path_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    expected = Path(__file__).resolve().parents[3] / ".env"
    assert Settings.model_config["env_file"] == expected
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost/test")
    assert Settings().database_url == "postgresql+psycopg://test:test@localhost/test"


@pytest.mark.parametrize(
    "module_name",
    [
        # youtube_data_api_all_fields is now a standalone collector script with no .env loader.
        "app.integrations.instagram.instagram_api_all_fields",
        "app.integrations.bsky.bskydatacollector",
        "app.integrations.social_oauth.config",
    ],
)
def test_integration_loaders_use_only_root_env(tmp_path, monkeypatch, module_name):
    module = importlib.import_module(module_name)
    monkeypatch.setattr(module, "PROJECT_ROOT", tmp_path)
    (tmp_path / ".env").write_text("ENV_LOADING_TEST=root\n", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text(
        "ENV_LOADING_TEST=backend\nBACKEND_ONLY_TEST=ignored\n", encoding="utf-8"
    )
    if module_name.endswith("social_oauth.config"):
        monkeypatch.delenv("ENV_LOADING_TEST", raising=False)
        monkeypatch.delenv("BACKEND_ONLY_TEST", raising=False)
        module.load_env_files()
        assert os.environ["ENV_LOADING_TEST"] == "root"
        assert "BACKEND_ONLY_TEST" not in os.environ
        monkeypatch.setenv("ENV_LOADING_TEST", "shell")
        module.load_env_files()
        assert os.environ["ENV_LOADING_TEST"] == "shell"
    else:
        assert module.load_dotenv_values() == {"ENV_LOADING_TEST": "root"}
