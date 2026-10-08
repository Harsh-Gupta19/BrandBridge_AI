import json
"""Read source metadata without importing model code or loading weights."""
import ast
import importlib.metadata
import os
from pathlib import Path

from .history import git_info


def migration_heads(root):
    revisions, parents = set(), set()
    for path in (root / 'backend/alembic/versions').glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ('revision', 'down_revision'):
                        value = ast.literal_eval(node.value)
                        values = value if isinstance(value, (tuple, list)) else [value]
                        (revisions if target.id == 'revision' else parents).update(v for v in values if v)
    return sorted(revisions - parents)


def model_inventory(root):
    base = root / 'backend/app/ml/embedding_models'
    registry = base / 'registry.py'
    if not registry.is_file():
        return []
    tree = ast.parse(registry.read_text(encoding='utf-8'))
    imports = {}
    names = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imports[alias.asname or alias.name] = node.module
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'MODELS' for t in node.targets):
            if isinstance(node.value, ast.Dict):
                for key, value in zip(node.value.keys, node.value.values):
                    if isinstance(value, ast.Name):
                        names[ast.literal_eval(key)] = value.id
    cache = Path(os.getenv('HF_HUB_CACHE') or os.getenv('HUGGINGFACE_HUB_CACHE') or
                 str(Path(os.getenv('HF_HOME') or str(Path(os.getenv('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'huggingface')) / 'hub'))
    rows = []
    for key, class_name in names.items():
        module = imports.get(class_name)
        if not module:
            rows.append({'key': key, 'model_id': 'Unknown: unsupported registry declaration'})
            continue
        path = root / 'backend' / (module.replace('.', '/') + '.py')
        info = {'key': key, 'task': 'embedding', 'implementation': str(path),
                'documentation': str(root / 'docs/text-embeddings.md'), 'class': class_name,
                'model_id': 'Unknown', 'dimensions': 'Unknown', 'weights': 'Unknown'}
        if path.is_file():
            nodes = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(nodes):
                if isinstance(node, ast.ClassDef) and node.name == class_name:
                    for assignment in node.body:
                        if isinstance(assignment, ast.Assign) and isinstance(assignment.value, ast.Call):
                            call = assignment.value
                            if isinstance(call.func, ast.Name) and call.func.id == 'ModelSpec' and len(call.args) >= 4:
                                _, model_id, width, max_tokens = [ast.literal_eval(arg) for arg in call.args[:4]]
                                info.update(model_id=model_id, dimensions=width, max_tokens=max_tokens)
            if info['model_id'] != 'Unknown':
                repo_cache = cache / ('models--' + info['model_id'].replace('/', '--'))
                snapshots = repo_cache / 'snapshots'
                commits = sorted(p.name for p in snapshots.iterdir() if p.is_dir()) if snapshots.is_dir() else []
                info['weights'] = str(repo_cache) if commits else 'Not downloaded in the configured cache'
                info['cache_checked'] = str(cache)
                info['cached_revisions'] = commits
                info['cache_note'] = 'Snapshot presence is not proof that all weights/tokenizer files are complete.'
        else:
            info['availability'] = 'Missing adapter file'
        packages = {}
        for package in ('sentence-transformers', 'torch', 'transformers', 'huggingface-hub'):
            try:
                packages[package] = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                packages[package] = 'Not installed in this interpreter'
        info['packages'] = packages
        rows.append(info)
    classifier = root / 'tools/caption_classifier/model.json'
    if classifier.is_file():
        entry = json.loads(classifier.read_text(encoding='utf-8'))
        entry['implementation'] = str(root / entry['implementation'])
        entry['documentation'] = str(root / entry['documentation'])
        entry['weights'] = str(cache / ('models--' + entry['model_id'].replace('/', '--')))
        rows.append(entry)
    return rows


def local_overview(root):
    return {'repository': str(root), 'git': git_info(root),
            'expected_migration_heads': migration_heads(root)}
