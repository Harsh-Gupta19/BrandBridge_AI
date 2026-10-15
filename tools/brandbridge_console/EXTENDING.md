# Registering a future facility

Add a `Facility` to the explicit list returned by `registry.facilities()`. For the generic controls, use Data ingestion, Embeddings, Search and comparison,
Annotation or Portable inference. The generic page builds fields, validates them,
shows prerequisites and calls its entry point in a fresh process. Use an existing
section in version 1, or add a new section/page in `ui.py` if your workflow needs it.

Every declaration specifies a stable ID, display name/description, section, entry
point, execution type, working directory, typed fields/defaults/validation,
dependencies, documentation and outputs. Mark database access/writes separately.
`output_flag` adds an automatically unique destination; `external_outputs` records
fixed legacy locations. CLI output directories are not inferred from model names.

The following is an **illustration**, not an implemented command in this repository.
Register it only after you implement and verify its actual backend CLI:

```python
Facility(
    id='classify_posts',
    name='Classify creator posts',
    section='Embeddings',
    description='Run the implemented classifier; keep predictions separate from human decisions.',
    entry_point='app.ml.post_classifier',
    command=('run',),
    cwd='backend',
    execution='cli',
    inputs=(
        Input('model', 'Registered classifier key', flag='--model', required=True),
        Input('limit', 'Sample limit', 'int', '', '--limit'),
        Input('operator', 'Operator', flag='--operator', required=True),
    ),
    docs=('docs/post-classification.md',),
    packages=DB_PACKAGES,
    needs_database=True,
    writes_database=True,
    output_flag='--output',
)
```

This would refer to `backend/app/ml/post_classifier/__main__.py`. Set package checks
to the actual dependencies, and align every option with the real parser. The model
string above is intentionally not a fictitious Hugging Face identifier.

Input kinds are `text`, `multiline`, `int`, `bool`, `choice`, `multi`, `configs`,
`file` and `directory`. `configs` accepts stored UUIDs; `multi` validates declared
choices. Integers support minimum/maximum; text supports required/maximum_length.
For task-specific cross-field constraints add focused validation in `validate()`;
do not place model/business logic there. A wrapper entry point can adapt a legacy
script without rewriting its algorithm, as `bridge.py` does for packaging.

The Models and code page reads the current embedding model registry and literal
`ModelSpec` definitions using AST, not code execution. If a future classifier has a
different registry/spec contract, extend `model_inventory()` with that actual
contract. A facility declaration alone does not make its model appear in this table.

For a write requiring prior validation, set `requires_validation` and implement a
matching content signature/gate in History and the supervisor. The portable gate is
specific to source bundles/result directories; do not pretend it validates other
input types.

Add meaningful synthetic checks for argument construction, validation, missing
prerequisites and output handling. Test expensive inference separately with a small
approved dataset; do not download models merely to test the console plumbing.
