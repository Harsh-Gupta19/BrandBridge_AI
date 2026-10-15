"""Explicit facility declarations and shell-free commands for inspected repository CLIs."""
from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID

SECTIONS = ('Overview', 'Connections and workspaces', 'Core data',
            'Research extraction and collections', 'Completeness and enrichment',
            'Annotation and policies', 'Datasets, references and splits',
            'Models and inference', 'Evaluation and comparisons', 'Models and code',
            'Runs and artifacts', 'Backup/export and recovery')
SECTION_MAP = {'Data ingestion': 'Core data', 'Embeddings': 'Models and inference',
               'Classification': 'Models and inference', 'Portable inference': 'Models and inference',
               'Search and comparison': 'Evaluation and comparisons',
               'Annotation': 'Annotation and policies', 'Datasets & evaluation': 'Datasets, references and splits'}
DB_PACKAGES = ('sqlalchemy', 'psycopg', 'pgvector', 'pydantic_settings', 'dotenv')
ML_PACKAGES = (*DB_PACKAGES, 'numpy', 'sentence_transformers', 'transformers', 'huggingface_hub')
SOURCE_HELP = 'Completed identical jobs are reused. There is no force-regeneration flag. '
SOURCE_HELP += 'Changing code alone does not invalidate stored vectors; version changed processing in the backend.'


@dataclass(frozen=True)
class Input:
    name: str
    label: str
    kind: str = 'text'
    default: object = ''
    flag: str | None = None
    required: bool = False
    choices: tuple[str, ...] = ()
    minimum: int = 1
    maximum: int | None = None
    help: str = ''
    maximum_length: int | None = None


@dataclass(frozen=True)
class Facility:
    id: str
    name: str
    section: str
    description: str
    entry_point: str
    command: tuple[str, ...] = ()
    cwd: str = 'backend'
    execution: str = 'cli'
    inputs: tuple[Input, ...] = ()
    docs: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    writes_database: bool = False
    needs_database: bool = False
    output_flag: str | None = None
    output_name: str = 'outputs'
    external_outputs: tuple[str, ...] = ()
    requires_validation: str | None = None
    cancellable: bool = True
    unavailable: str = ''
    tool: str = ''


def sources():
    return (
        Input('types', 'Sources', 'multi', ('caption', 'bio'), '--types', True,
              ('caption', 'bio')),
        Input('limit', 'Sample limit (blank = all)', 'int', '', '--limit'),
        Input('include_synthetic', 'Include synthetic data', 'bool', False, '--include-synthetic'),
    )


def model_inputs(portable=False):
    return (
        Input('model', 'Model', 'choice', 'bge', '--model', True,
              ('bge', 'e5', 'qwen') if portable else ('bge', 'e5', 'qwen', 'all')),
        Input('revision', 'Weight revision', 'text', '' if portable else 'main', '--revision', True,
              help='Portable inference requires a 40-character immutable commit.' if portable
              else 'main resolves to an immutable weight commit. Use a recorded commit for repeatability.'),
        Input('dimensions', 'Qwen dimensions' if not portable else 'Dimensions (blank = native)',
              'int', '' if portable else 1024,
              '--dimensions' if portable else '--qwen-dimensions', False, minimum=32, maximum=1024),
        Input('chunk_tokens', 'Chunk token budget', 'int', 480, '--chunk-tokens', True, minimum=16),
        Input('batch_size', 'Batch size', 'int', 2, '--batch-size', True),
        Input('device', 'Device', 'choice', 'cpu', '--device', True, ('cpu', 'mps', 'cuda')),
        Input('offline', 'Cached weights only (offline)', 'bool', False, '--offline'),
    )


OPERATOR = Input('operator', 'Operator name', flag='--operator', required=True, maximum_length=160)
BUNDLE = Input('bundle', 'Source bundle JSON', 'file', '', '--bundle', True)
RESULTS = Input('results', 'Returned results folder', 'directory', '', '--results', True)


def facilities():
    """Declare preserved legacy launch contracts and explicit research workspace launchers."""
    worker = 'app.ml.embedding_worker'
    review = 'app.ml.embedding_review'
    portable = 'app.ml.embedding_portable'
    embedding_docs = ('docs/text-embeddings.md',)
    portable_docs = ('docs/portable-embeddings.md',)
    definitions = [
        Facility('importer', 'Open bulk importer', 'Data ingestion',
                 'Choose a ZIP and uploader in the existing importer. Validate there before importing. '
                 'Console history tracks the window session; internal validations/imports retain their own reports. '
                 'Close the importer when finished. Cancellation is disabled to preserve its Docker write/copy workflow.',
                 'tools/bulk_import_console/console.py', cwd='.', execution='desktop', tool='importer',
                 docs=('tools/bulk_import_console/README.md',), packages=('tkinter',),
                 files=('tools/bulk_import_console/console.py', 'docker-compose.yml'),
                 writes_database=True, cancellable=False),
        Facility('preview', 'Preview source coverage', 'Embeddings',
                 'Read database source counts without loading a model or downloading weights.',
                 worker, ('preview',), inputs=sources(), docs=embedding_docs,
                 packages=DB_PACKAGES, needs_database=True),
        Facility('embed', 'Generate / resume embeddings', 'Embeddings', SOURCE_HELP,
                 worker, ('run',), inputs=(*sources(), *model_inputs(), OPERATOR),
                 docs=embedding_docs, packages=ML_PACKAGES, needs_database=True,
                 writes_database=True, output_flag='--report-dir'),
        Facility('embedding_status', 'Read configurations and database run audits', 'Embeddings',
                 'Read stored configuration UUIDs, revisions and recent backend run audits. No model load.',
                 worker, ('status',), docs=embedding_docs, packages=DB_PACKAGES, needs_database=True),
        Facility('regenerate', 'Force regeneration (not implemented)', 'Embeddings', SOURCE_HELP,
                 '', unavailable='The current worker has no supported force-regeneration option. '
                 'A versioned backend processing change is required; the console will not delete jobs/vectors.'),
        Facility('search', 'Search / compare configurations', 'Search and comparison',
                 'Select several stored UUIDs for the same query. Compare evidence and human judgments, '
                 'rather than raw cosine scores between models.', review, ('search',),
                 inputs=(Input('config', 'Stored configurations', 'configs', (), '--config', True),
                         Input('query', 'Campaign brief / query', 'multiline', '', '--query', True),
                         Input('instruction', 'Qwen query instruction', 'text',
                               'Retrieve creator captions and biographies relevant to the campaign requirements.',
                               '--instruction', True),
                         Input('top_k', 'Top-k', 'int', 10, '--top-k', True),
                         Input('unit', 'Retrieval unit', 'choice', 'source', '--unit', True, ('source', 'creator')),
                         Input('device', 'Device', 'choice', 'cpu', '--device', True, ('cpu', 'mps', 'cuda')),
                         Input('offline', 'Cached weights only (offline)', 'bool', False, '--offline')),
                 docs=embedding_docs, packages=ML_PACKAGES, needs_database=True, output_flag='--output'),
        Facility('metrics', 'Evaluate human judgments', 'Search and comparison',
                 'Calculate existing retrieval metrics from saved results and human-judgment JSON files.',
                 review, ('metrics',),
                 inputs=(Input('results', 'Search results JSON', 'file', '', '--results', True),
                         Input('judgments', 'Human judgments JSON', 'file', '', '--judgments', True),
                         Input('k', 'Evaluation k', 'int', 10, '--k', True),
                         Input('total_relevant', 'Known exhaustive relevant count (optional)', 'int', '',
                               '--total-relevant')),
                 docs=embedding_docs, packages=(*DB_PACKAGES, 'numpy'),
                 output_flag='--output', output_name='metrics.json'),
        Facility('annotation', 'Open annotation facility', 'Annotation',
                 'Use the existing task manager to select fixed datasets, label captions and export decisions. '
                 'History tracks the window session; decisions and task history remain in the facility database. '
                 'Save your work before closing or cancelling this window.',
                 'tools.annotation_facility', cwd='backend', execution='desktop',
                 docs=('tools/annotation_facility/README.md',), packages=(*DB_PACKAGES, 'tkinter'),
                 writes_database=True, needs_database=True,
                 external_outputs=('tools/annotation_facility/annotation_outputs',)),
        Facility('portable_export', 'Export source bundle', 'Portable inference',
                 'Read the configured database and export the selected captions/bios to a portable JSON bundle.',
                 portable, ('export',), inputs=sources(), docs=portable_docs,
                 packages=(*DB_PACKAGES, 'numpy'), needs_database=True,
                 output_flag='--output', output_name='sources.json'),
        Facility('portable_package', 'Package inference runtime', 'Portable inference',
                 'Run the existing packaging script, then copy its fixed-location runtime ZIP into this run folder.',
                 'scripts/package_embedding_runtime.py', cwd='.', execution='script',
                 tool='package', docs=portable_docs,
                 files=('scripts/package_embedding_runtime.py',),
                 external_outputs=('backend/embedding_outputs/portable/embedding_runtime.zip',)),
        Facility('portable_infer', 'Run portable inference locally', 'Portable inference',
                 'Run the existing inference module without database access. A fresh output folder is used each time. '
                 'For remote GPU use, open the portable guide/notebook and transfer the bundle/runtime yourself.',
                 portable, ('infer',), inputs=(BUNDLE, *model_inputs(True)), docs=portable_docs,
                 packages=('numpy', 'sentence_transformers', 'transformers', 'huggingface_hub'),
                 output_flag='--output'),
        Facility('portable_validate', 'Validate returned results (rollback)', 'Portable inference',
                 'Run the existing portable importer without --commit. Review the validation log before committing.',
                 portable, ('import',), inputs=(BUNDLE, RESULTS, OPERATOR), docs=portable_docs,
                 packages=(*DB_PACKAGES, 'numpy'), needs_database=True),
        Facility('portable_commit', 'Import validated results — writes database', 'Portable inference',
                 'Requires a completed validation of the same operator, paths and file contents. '
                 'The backend revalidates current database sources inside its transaction.',
                 portable, ('import', '--commit'), inputs=(BUNDLE, RESULTS, OPERATOR), docs=portable_docs,
                 packages=(*DB_PACKAGES, 'numpy'), needs_database=True, writes_database=True,
                 requires_validation='portable_validate'),
        Facility('classification', 'Open caption classification (mDeBERTa)', 'Classification',
                 'Load an annotation task, database selection or caption JSON. Freeze a dataset, then run Topic/Purpose classification locally or in Colab.',
                 'tools.caption_classifier', ('gui',), cwd='.', execution='desktop',
                 docs=('tools/caption_classifier/README.md',), packages=('tkinter',), writes_database=True,
                 output_flag='--output-root'),
    ]
    definitions.append(Facility('classification_datasets', 'Open datasets and evaluation', 'Datasets & evaluation', 'Inspect per-dimension label coverage, freeze reference versions and evaluate saved runs.', 'tools.caption_classifier', ('gui', '--tab', 'datasets'), cwd='.', execution='desktop', docs=('tools/caption_classifier/README.md',), packages=('tkinter',), writes_database=True, output_flag='--output-root'))
    definitions.append(Facility('dataset_preparation', 'Prepare dataset and splits', 'Datasets & evaluation',
        'Inspect frozen dataset/reference coverage, preview creator-separated splits, freeze and export versions.',
        'tools.dataset_preparation', cwd='.', execution='desktop',
        docs=('tools/dataset_preparation/README.md',), packages=(*DB_PACKAGES, 'tkinter'),
        needs_database=True, writes_database=True, output_flag='--output-root'))
    definitions.append(Facility('split_classification', 'Run model on saved split', 'Classification',
        'Choose model, frozen dataset, saved split and partition; run inference and evaluate against its frozen reference.',
        'tools.caption_classifier', ('split-gui',), cwd='.', execution='desktop',
        docs=('tools/caption_classifier/README.md',), packages=(*DB_PACKAGES,'tkinter'),
        needs_database=True, writes_database=True, output_flag='--output-root'))
    definitions = [replace(f, description=('CORE · existing application connection. Reads CORE; ' +
        ('writes existing CORE facility tables. ' if f.writes_database else 'no database writes. ') + f.description))
        if f.needs_database or f.writes_database else f for f in definitions]
    definitions.append(Facility('research_workspace', 'Open CORE / RESEARCH workspace', 'Research extraction and collections',
        'Explicit named connections; read-only CORE extraction; separate research snapshots, annotations, '
        'enrichment, releases, inference and evaluation. No automatic schema setup or CORE fallback.',
        'tools.research_workspace', ('gui',), cwd='.', execution='desktop',
        docs=('tools/research_workspace/README.md',), packages=('sqlalchemy', 'numpy', 'tkinter'),
        writes_database=True, output_flag='--output-root', cancellable=False))
    for section, action in (
        ('Connections and workspaces', 'connections'), ('Core data', 'core_preview'),
        ('Completeness and enrichment', 'inspect'), ('Annotation and policies', 'reference'),
        ('Datasets, references and splits', 'release_preview'), ('Models and inference', 'catalogue'),
        ('Evaluation and comparisons', 'classification_evaluate'), ('Backup/export and recovery', 'release_export')):
        definitions.append(Facility('research_' + action, 'Research: ' + section, section,
            'Open the workspace at this workflow. Every operation declares its read/write targets; '
            'research actions never fall back to CORE. Review JSON previews before saving.',
            'tools.research_workspace', ('gui', '--initial', action), cwd='.', execution='desktop',
            docs=('tools/research_workspace/README.md',), packages=('sqlalchemy', 'numpy', 'tkinter'),
            writes_database=True, cancellable=False))
    return definitions


def core_facilities():
    """Return preserved application facilities while excluding isolated research operations."""
    return [facility for facility in facilities()
            if facility.id != 'research_workspace' and not facility.id.startswith('research_')]


def prerequisites(facility, root):
    checks = []
    if facility.unavailable:
        return [facility.unavailable]
    files = list(facility.files)
    if facility.entry_point:
        if facility.tool or facility.execution == 'script':
            files.append(facility.entry_point)
        elif facility.entry_point.startswith('app.'):
            files.append('backend/' + facility.entry_point.replace('.', '/') + '/__main__.py')
        elif facility.entry_point.startswith('tools.'):
            files.append(facility.entry_point.replace('.', '/') + '/__main__.py')
    for name in dict.fromkeys(files):
        if not (root / name).is_file():
            checks.append(f'Missing file: {name}')
    for name in facility.packages:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            checks.append(f'Missing Python package: {name}')
    if facility.id == 'importer' and not shutil.which('docker'):
        checks.append('Docker command unavailable. Install Docker Desktop and reopen your terminal.')
    return checks


def validate(facility, values, root):
    clean = {}
    for spec in facility.inputs:
        value = values.get(spec.name, spec.default)
        if spec.kind == 'bool':
            if not isinstance(value, bool):
                raise ValueError(f'{spec.label}: expected a checkbox value')
            clean[spec.name] = value
            continue
        if spec.kind in ('configs', 'multi'):
            if isinstance(value, str):
                value = value.replace(',', ' ').split()
            if not isinstance(value, (tuple, list)):
                raise ValueError(f'{spec.label}: select one or more values')
            value = list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))
            if spec.kind == 'configs':
                try:
                    value = [str(UUID(item)) for item in value]
                except ValueError as exc:
                    raise ValueError('Configurations must be valid database UUIDs') from exc
            elif any(item not in spec.choices for item in value):
                raise ValueError(f'{spec.label}: unsupported selection')
            if spec.required and not value:
                raise ValueError(f'{spec.label}: select at least one value')
            clean[spec.name] = value
            continue
        value = '' if value is None else str(value).strip()
        if spec.required and not value:
            raise ValueError(f'{spec.label} is required')
        if not value:
            clean[spec.name] = None
            continue
        if '\x00' in value:
            raise ValueError(f'{spec.label}: invalid null character')
        if spec.maximum_length and len(value) > spec.maximum_length:
            raise ValueError(f'{spec.label}: maximum {spec.maximum_length} characters')
        if spec.kind == 'int':
            try:
                value = int(value)
            except ValueError as exc:
                raise ValueError(f'{spec.label}: enter an integer') from exc
            if value < spec.minimum or (spec.maximum is not None and value > spec.maximum):
                raise ValueError(f'{spec.label}: outside allowed range {spec.minimum}–{spec.maximum or "unbounded"}')
        elif spec.kind == 'choice' and value not in spec.choices:
            raise ValueError(f'{spec.label}: unsupported choice')
        elif spec.kind in ('file', 'directory'):
            path = Path(value).expanduser()
            path = (root / path).resolve() if not path.is_absolute() else path.resolve()
            if not (path.is_file() if spec.kind == 'file' else path.is_dir()):
                raise ValueError(f'{spec.label}: choose an existing {spec.kind}')
            value = str(path)
        clean[spec.name] = value
    if facility.id in ('embed', 'portable_infer'):
        model, revision = clean['model'], clean['revision']
        if facility.id == 'embed' and model == 'all' and revision != 'main':
            raise ValueError('An immutable weight revision belongs to one model; select a single model')
        if facility.id == 'portable_infer':
            if not re.fullmatch(r'[0-9a-f]{40}', revision):
                raise ValueError('Portable inference requires a recorded 40-character weight commit')
            dimensions = clean.get('dimensions')
            if model in ('bge', 'e5') and dimensions not in (None, 384):
                raise ValueError('BGE and E5 require 384 dimensions')
    if facility.id == 'search' and ('\n' in clean['instruction'] or '\r' in clean['instruction']):
        raise ValueError('Qwen instruction must be a single line')
    return clean


def build_command(facility, values, root, run_dir):
    if facility.unavailable:
        raise ValueError(facility.unavailable)
    clean = validate(facility, values, root)
    if facility.tool:
        args = [sys.executable, '-u', '-m', 'tools.brandbridge_console.bridge',
                facility.tool, '--run-dir', str(run_dir)]
    elif facility.execution == 'script':
        args = [sys.executable, '-u', str(root / facility.entry_point)]
    else:
        args = [sys.executable, '-u', '-m', facility.entry_point, *facility.command]
    for spec in facility.inputs:
        value = clean[spec.name]
        if value is None or value is False or value == []:
            continue
        if spec.kind == 'bool':
            args.append(spec.flag)
        else:
            args.append(spec.flag)
            args.extend(value if isinstance(value, list) else [str(value)])
    outputs = [str(run_dir)]
    if facility.output_flag:
        output = run_dir / facility.output_name
        args.extend([facility.output_flag, str(output)])
        outputs.append(str(output))
    outputs.extend(str(root / name) for name in facility.external_outputs)
    return args, root / facility.cwd, clean, list(dict.fromkeys(outputs))
