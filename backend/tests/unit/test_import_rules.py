"""Layer rule: app.ml and app.ai never import the database layer.

Checked statically (ast), so it covers every module, including ones no test imports.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app"
FORBIDDEN = ("app.database", "app.models", "app.repositories")


def _imports(source: str, package: str) -> list[str]:
    """Every module name ``source`` imports; relative imports resolved against ``package``."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = parts[: len(parts) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            names.append(module)
            names.extend(f"{module}.{alias.name}" for alias in node.names)
    return names


def _forbidden(name: str) -> bool:
    return any(name == f or name.startswith(f + ".") for f in FORBIDDEN)


@pytest.mark.parametrize("layer", ["ml", "ai"])
def test_layer_does_not_import_the_database_layer(layer):
    files = sorted((APP / layer).rglob("*.py"))
    assert files, f"no Python files under app/{layer}"
    violations = []
    for path in files:
        package = ".".join(path.relative_to(APP.parent).with_suffix("").parts[:-1])
        for name in _imports(path.read_text(encoding="utf-8"), package):
            if _forbidden(name):
                violations.append(f"{path.relative_to(APP.parent)}: {name}")
    assert violations == []


@pytest.mark.parametrize(
    "source",
    [
        "from app.models import user",
        "import app.repositories.creator_repo",
        "from app import database",
        "from ...database import session",
        "from ...models.user import User",
    ],
)
def test_the_rule_catches_each_import_form(source):
    assert any(_forbidden(n) for n in _imports(source, "app.ml.training"))


def test_allowed_imports_pass():
    assert not any(_forbidden(n) for n in _imports("from app.core.config import settings", "app.ml"))
